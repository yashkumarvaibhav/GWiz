import json
from types import SimpleNamespace
from unittest.mock import Mock, call

import httpx
import pytest
from google.genai import types
from pydantic import BaseModel

from backend.llm import providers


class Decision(BaseModel):
    answer: str


@pytest.fixture
def sdk(monkeypatch):
    constructor = Mock()
    monkeypatch.setattr(providers.genai, "Client", constructor)
    return constructor


@pytest.fixture
def completion_http(monkeypatch):
    requests = []
    results = []

    def send(request):
        requests.append(request)
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        monkeypatch.setattr(providers.httpx, "post", client.post)
        yield requests, results


def gemini_response(*parts):
    return SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(role="model", parts=list(parts)))])


def completion(message):
    return httpx.Response(200, json={"choices": [{"message": message}]})


@pytest.mark.parametrize("vertex", [False, True])
def test_gemini_preserves_model_turn_and_only_sanitizes_vertex_tool_results(sdk, vertex):
    generate = sdk.return_value.models.generate_content
    signature = b"signature-from-gemini"
    response = gemini_response(
        types.Part(text="I found the schema."),
        types.Part(
            function_call=types.FunctionCall(name="list_docs", args={"query": "café"}), thought_signature=signature
        ),
    )
    generate.return_value = response
    provider = providers.GeminiProvider(api_key="fake-gemini-key", model="fake-model", vertexai=vertex)
    raw_tool_payload = {"fields": [{"$ref": "document"}]}
    history = [
        types.Content(role="user", parts=[types.Part(text="What fields are available?")]),
        types.Content(
            role="user",
            parts=[
                types.Part(text="Schema returned below."),
                types.Part(
                    function_response=types.FunctionResponse(id="schema-1", name="schema", response=raw_tool_payload)
                ),
            ],
        ),
    ]
    functions = [{"name": "list_docs", "description": "List matching documents"}]

    result = provider.generate_content(
        contents=history,
        system_instruction="Use Workspace.",
        function_declarations=functions,
        sampling=providers.SamplingParams(temperature=0, top_p=0.5),
    )

    assert sdk.call_args == (
        call(vertexai=True, api_key="fake-gemini-key")
        if vertex
        else call(api_key="fake-gemini-key", http_options=types.HttpOptions(api_version="v1beta"))
    )
    sent = generate.call_args.kwargs
    assert sent["model"] == "fake-model"
    config = sent["config"]
    assert (config.temperature, config.top_p) == (0, 0.5)
    assert config.tools[0].function_declarations[0].name == "list_docs"
    assert config.tool_config.function_calling_config.mode == "VALIDATED"
    assert sent["contents"][0] == history[0]
    assert sent["contents"][1].parts[0] == history[1].parts[0]
    tool_result = sent["contents"][1].parts[1].function_response
    assert (tool_result.id, tool_result.name) == ("schema-1", "schema")
    assert tool_result.response == ({"fields": [{"_ref": "document"}]} if vertex else raw_tool_payload)
    assert history[1].parts[1].function_response.response == {"fields": [{"$ref": "document"}]}
    assert result.text == "I found the schema."
    assert result.function_calls == [providers.LLMFunctionCallRequest("call-1", "list_docs", {"query": "café"})]
    assert result.model_content is response.candidates[0].content
    assert result.model_content.parts[1].thought_signature == signature


@pytest.mark.parametrize("transport", ["gemini", "openai"])
@pytest.mark.parametrize("repair_works", [True, False])
def test_structured_output_retries_once_with_validation_context(sdk, completion_http, transport, repair_works):
    invalid = '{"wrong_field": "not an answer"}'
    repaired = '{"answer": "The calendar is free."}' if repair_works else "still not JSON"
    requests, replies = completion_http
    generate = sdk.return_value.models.generate_content
    if transport == "gemini":
        generate.side_effect = [gemini_response(types.Part(text=output)) for output in (invalid, repaired)]
        provider = providers.GeminiProvider(api_key="fake-key", model="fake-model")
    else:
        replies.extend(completion({"content": output}) for output in (invalid, repaired))
        provider = providers.OpenAICompatibleProvider(
            name="Test",
            api_key="fake-key",
            model="fake-model",
            base_url="https://provider.example.test/v1",
        )

    kwargs = {
        "schema": Decision,
        "system_instruction": "Read the calendar.",
        "contents": [types.Content(role="user", parts=[types.Part(text="Am I free?")])],
        "sampling": providers.SamplingParams(temperature=0, top_p=0.6),
    }
    if repair_works:
        assert provider.generate_structured(**kwargs) == Decision(answer="The calendar is free.")
    else:
        with pytest.raises(providers.PlannerStructuredOutputError, match="failed validation after repair"):
            provider.generate_structured(**kwargs)

    if transport == "gemini":
        first, second = [invocation.kwargs["config"] for invocation in generate.call_args_list]
        assert first.system_instruction == "Read the calendar."
        assert first.response_mime_type == "application/json"
        assert (second.temperature, second.top_p) == (0, 0.6)
        second_prompt = second.system_instruction
    else:
        first, second = [json.loads(request.content) for request in requests]
        assert first["response_format"] == second["response_format"] == {"type": "json_object"}
        assert second["messages"][-1] == {"role": "user", "content": "Am I free?"}
        assert (second["temperature"], second["top_p"]) == (0, 0.6)
        second_prompt = second["messages"][0]["content"]
    assert "Read the calendar." in second_prompt
    assert invalid in second_prompt
    assert "Field required" in second_prompt and '"answer"' in second_prompt


def test_openai_compatible_round_trips_tool_history_and_multipart_text(completion_http):
    requests, replies = completion_http
    replies.append(
        completion(
            {
                "content": [
                    {"type": "text", "text": "Found it."},
                    {"type": "image_url"},
                    {"type": "text", "text": "Opening it now."},
                ],
                "tool_calls": [
                    None,
                    {"function": {"name": "open_doc", "arguments": '{"id":"café"}'}},
                    {"id": "broken", "function": {"name": "open_doc", "arguments": "{invalid"}},
                    {"id": "array", "function": {"name": "open_doc", "arguments": "[]"}},
                ],
            }
        )
    )
    provider = providers.OpenAICompatibleProvider(
        name="Test",
        api_key="fake-key",
        model="fake-model",
        base_url="https://provider.example.test/v1/",
    )
    history = [
        types.Content(
            role="model",
            parts=[
                types.Part(function_call=types.FunctionCall(id="lookup-1", name="find_doc", args={"topic": "café"})),
            ],
        ),
        types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(id="lookup-1", name="find_doc", response={"id": "café"})
                ),
            ],
        ),
    ]

    result = provider.generate_content(
        contents=history,
        system_instruction="Look up the doc.",
        function_declarations=[{"name": "open_doc"}],
        sampling=providers.SamplingParams(top_p=0.7),
    )

    [request] = requests
    assert str(request.url) == "https://provider.example.test/v1/chat/completions"
    payload = json.loads(request.content)
    system, assistant, tool = payload["messages"]
    assert system == {"role": "system", "content": "Look up the doc."}
    assert assistant["role"] == "assistant" and assistant["content"] is None
    assert assistant["tool_calls"] == [
        {
            "id": "lookup-1",
            "type": "function",
            "function": {"name": "find_doc", "arguments": '{"topic": "café"}'},
        }
    ]
    assert tool == {"role": "tool", "tool_call_id": "lookup-1", "content": '{"id": "café"}'}
    assert payload["tools"] == [{"type": "function", "function": {"name": "open_doc"}}]
    assert payload["tool_choice"] == "auto" and payload["top_p"] == 0.7
    assert result.text == "Found it.\n\nOpening it now."
    assert result.function_calls == [
        providers.LLMFunctionCallRequest("call-2", "open_doc", {"id": "café"}),
        providers.LLMFunctionCallRequest("broken", "open_doc", {}),
        providers.LLMFunctionCallRequest("array", "open_doc", {}),
    ]


@pytest.fixture
def provider_settings(monkeypatch):
    settings = SimpleNamespace(
        vertex_api_key="",
        gemini_api_key="",
        openrouter_api_key="",
        groq_api_key="",
        gemini_model="gemini-test",
        gemini_models="",
        gemini_model_limits='{"gemini-test":{"rpm":5,"tpm":250000,"rpd":20}}',
        openrouter_model="fake-openrouter",
        groq_model="fake-groq",
        frontend_base_url="https://frontend.example.test",
        app_base_url="https://app.example.test",
        app_name="Workspace Test",
    )
    monkeypatch.setattr(providers, "get_settings", lambda: settings)
    providers.get_llm_provider.cache_clear()
    yield settings
    providers.get_llm_provider.cache_clear()


@pytest.mark.parametrize("groq_needed", [False, True])
def test_configured_providers_fall_back_in_order_and_stop_on_success(
    sdk, completion_http, provider_settings, groq_needed
):
    provider_settings.vertex_api_key = "fake-vertex"
    provider_settings.gemini_api_key = "fake-gemini"
    provider_settings.openrouter_api_key = "fake-openrouter"
    provider_settings.groq_api_key = "fake-groq"
    requests, replies = completion_http
    if groq_needed:
        replies.append(httpx.Response(200, json={"choices": []}))
    replies.append(completion({"content": "I found your event."}))
    trace = []

    def fail_vertex(**kwargs):
        trace.append(("vertex", kwargs["model"], kwargs["config"].temperature))
        raise httpx.ReadTimeout("vertex timed out")

    def fail_gemini(**kwargs):
        trace.append(("gemini", kwargs["model"], kwargs["config"].temperature))
        raise httpx.ConnectError("gemini unavailable")

    sdk.side_effect = [
        SimpleNamespace(models=SimpleNamespace(generate_content=fail_vertex)),
        SimpleNamespace(models=SimpleNamespace(generate_content=fail_gemini)),
    ]

    result = providers.get_llm_provider().generate_content(
        contents=[],
        system_instruction="Find the event.",
        function_declarations=[],
        sampling=providers.SamplingParams(temperature=0),
    )

    assert result.text == "I found your event."
    assert trace == [("vertex", "gemini-test", 0), ("gemini", "gemini-test", 0)]
    expected_hosts = ["openrouter.ai", "api.groq.com"] if groq_needed else ["openrouter.ai"]
    assert [request.url.host for request in requests] == expected_hosts
    assert requests[0].headers["HTTP-Referer"] == "https://frontend.example.test"
    assert requests[0].headers["X-Title"] == "Workspace Test"
    assert json.loads(requests[-1].content)["temperature"] == 0


def test_chain_exhaustion_surfaces_final_provider_error(sdk, completion_http):
    sdk.return_value.models.generate_content.side_effect = httpx.ReadTimeout("vertex timed out")
    _, replies = completion_http
    replies.append(httpx.Response(403, json={"error": "model access denied"}))
    chain = providers.ProviderChain(
        [
            providers.GeminiProvider(api_key="fake-key", model="fake-model"),
            providers.OpenAICompatibleProvider(
                name="Test",
                api_key="fake-key",
                model="fake-model",
                base_url="https://provider.example.test/v1",
            ),
        ]
    )

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        chain.generate_content(contents=[], system_instruction="", function_declarations=[])

    assert exc_info.value.response.status_code == 403


def test_no_credentials_disables_provider_without_initializing_an_sdk(sdk, provider_settings):
    assert providers.get_llm_provider() is None
    sdk.assert_not_called()


@pytest.mark.parametrize(
    ("model_output", "parsed"),
    [("  ", None), ('```JSON\n{"id":"evt"}\n```', {"id": "evt"}), ("plain answer", {"raw": "plain answer"})],
)
def test_parse_json_payload_preserves_plain_text_and_unwraps_fenced_json(model_output, parsed):
    assert providers.parse_json_payload(model_output) == parsed
