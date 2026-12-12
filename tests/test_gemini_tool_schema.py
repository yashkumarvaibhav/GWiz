import json
import socket

import httpx
import pytest
from google.genai import types

from backend import chat_engine as chat
from backend.llm import providers
from backend.llm.gemini_quota import GeminiLimits, GeminiQuota


def check_schema(schema):
    # Limit the wire format to the JSON Schema vocabulary used by GWiz.
    assert schema.keys() <= {"type", "description", "properties", "required", "items", "additionalProperties"}
    for child in schema.get("properties", {}).values():
        check_schema(child)
    for key in ("items", "additionalProperties"):
        if key in schema:
            check_schema(schema[key])


@pytest.mark.parametrize("factory", [chat._function_declarations, chat._calendar_agent_function_declarations])
def test_developer_api_tool_payload(monkeypatch, factory):
    def block_network(*args, **kwargs):
        pytest.fail("SDK tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", block_network)
    monkeypatch.setattr(socket, "getaddrinfo", block_network)
    requests = []

    def capture(request):
        requests.append(request)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    client = providers.genai.Client

    def offline_client(**kwargs):
        kwargs["http_options"].httpx_client = http
        return client(**kwargs)

    monkeypatch.setattr(providers.genai, "Client", offline_client)
    with httpx.Client(transport=httpx.MockTransport(capture)) as http:
        quota = GeminiQuota({"gemini-2.5-flash": GeminiLimits(rpm=5, tpm=250000, rpd=20)})
        provider = providers.GeminiProvider(api_key="fake", model="gemini-2.5-flash", quota=quota)
        provider.generate_content(
            contents=[types.Content(role="user", parts=[types.Part(text="hi")])],
            system_instruction="Answer",
            function_declarations=factory(),
        )

    (request,) = requests
    assert request.url.path == "/v1beta/models/gemini-2.5-flash:generateContent"
    (tool,) = json.loads(request.content)["tools"]
    assert tool.keys() == {"functionDeclarations"}
    for sent, original in zip(tool["functionDeclarations"], factory(), strict=True):
        assert sent.keys() == {"name", "description", "parameters_json_schema"}
        assert sent["name"] == original["name"]
        assert sent["parameters_json_schema"] == original["parameters"]
        check_schema(sent["parameters_json_schema"])
