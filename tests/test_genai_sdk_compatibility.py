import json

import httpx2
import pytest
from google.genai import types
from pydantic import BaseModel

from backend.llm import providers


class Answer(BaseModel):
    answer: str


@pytest.mark.parametrize(
    ("vertex", "host", "model_path"),
    [
        (False, "generativelanguage.googleapis.com", "/v1beta/models/fake-model:generateContent"),
        (True, "aiplatform.googleapis.com", "/v1beta1/publishers/google/models/fake-model:generateContent"),
    ],
)
def test_api_key_clients_send_tool_history_and_structured_requests(monkeypatch, vertex, host, model_path):
    # Exercise the real SDK's URL selection and request/response conversion with
    # an in-memory transport. The fake key never leaves this process.
    for name in (
        "GOOGLE_GENAI_API_VERSION",
        "GOOGLE_GENAI_USE_ENTERPRISE",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_GEMINI_BASE_URL",
        "GOOGLE_VERTEX_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GOOGLE_GENAI_HTTP_CLIENT", "httpx2")
    signature = "dG9vbC1zaWduYXR1cmU="
    tool_part = {
        "functionCall": {"id": "lookup-1", "name": "list_docs", "args": {"query": "budget"}},
        "thoughtSignature": signature,
    }
    responses = iter([tool_part, {"text": "I found the budget."}, {"text": '{"answer":"Budget found"}'}])
    requests = []

    def respond(request):
        requests.append(request)
        return httpx2.Response(
            200,
            json={"candidates": [{"content": {"role": "model", "parts": [next(responses)]}}]},
        )

    original_client = providers.genai.Client
    with httpx2.Client(transport=httpx2.MockTransport(respond)) as http_client:

        def client_with_fake_transport(*, http_options=None, **kwargs):
            options = (http_options or types.HttpOptions()).model_copy(update={"httpx_client": http_client})
            return original_client(http_options=options, **kwargs)

        monkeypatch.setattr(providers.genai, "Client", client_with_fake_transport)
        provider = providers.GeminiProvider(api_key="fake-api-key", model="fake-model", vertexai=vertex)
        history = [types.Content(role="user", parts=[types.Part(text="Find Budget")])]
        declarations = [{"name": "list_docs", "description": "Find Drive documents"}]

        call = provider.generate_content(
            contents=history, system_instruction="Use Workspace.", function_declarations=declarations
        )
        assert call.function_calls == [providers.LLMFunctionCallRequest("lookup-1", "list_docs", {"query": "budget"})]
        assert call.model_content.parts[0].thought_signature == b"tool-signature"
        history += [
            call.model_content,
            types.Content(
                role="user",
                parts=[
                    types.Part(
                        function_response=types.FunctionResponse(
                            id="lookup-1", name="list_docs", response={"files": [{"id": "doc-1"}]}
                        )
                    ),
                ],
            ),
        ]
        reply = provider.generate_content(
            contents=history, system_instruction="Use Workspace.", function_declarations=declarations
        )
        decision = provider.generate_structured(
            schema=Answer, system_instruction="Give an answer.", contents=history[:1]
        )

    assert reply.text == "I found the budget."
    assert decision == Answer(answer="Budget found")
    assert [(request.method, request.url.host, request.url.path) for request in requests] == [
        ("POST", host, model_path)
    ] * 3
    assert all(request.headers["x-goog-api-key"] == "fake-api-key" for request in requests)
    first, followup, structured = [json.loads(request.content) for request in requests]
    assert first["tools"][0]["functionDeclarations"] == declarations
    assert first["toolConfig"]["functionCallingConfig"]["mode"] == "VALIDATED"
    assert followup["contents"][1]["parts"] == [tool_part]
    assert followup["contents"][2]["parts"][0]["functionResponse"] == {
        "id": "lookup-1",
        "name": "list_docs",
        "response": {"files": [{"id": "doc-1"}]},
    }
    config = structured["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseSchema"]["required"] == ["answer"]
