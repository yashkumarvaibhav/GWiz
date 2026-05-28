"""Payload-shape tests for OpenAICompatibleProvider.generate_content.

Regression guard for the `tool_choice` placement (Copilot review,
round 5). PR-3 #21 (SamplingParams) accidentally re-indented
`payload["tool_choice"] = "auto"` under the new `if sampling is not
None:` block, so on a normal turn (sampling=None) the field was never
sent — breaking function-calling on OpenRouter/Groq, which in turn
breaks every hallucination guard that depends on tool calls.

These tests mock httpx.post to capture the outgoing JSON body.
"""

from __future__ import annotations

from typing import Any

import backend.llm.providers as providers_module
from backend.llm.providers import OpenAICompatibleProvider, SamplingParams


class _FakeResponse:
    def __init__(self) -> None:
        # A minimal valid chat-completions response: one tool call.
        self._data = {
            "choices": [
                {"message": {"content": "", "tool_calls": [
                    {"id": "c1", "function": {"name": "gws_exec", "arguments": "{}"}}
                ]}}
            ]
        }

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._data


def _capture_payload(monkeypatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake_post(url, headers=None, json=None, timeout=None):  # noqa: A002
        captured["payload"] = json
        return _FakeResponse()

    monkeypatch.setattr(providers_module.httpx, "post", _fake_post)
    return captured


def _provider() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        name="OpenRouter", api_key="k", model="m", base_url="https://x/api/v1",
    )


_DECLS = [{"name": "gws_exec", "description": "d", "parameters": {"type": "object", "properties": {}}}]


def test_tool_choice_sent_when_tools_present_and_no_sampling(monkeypatch):
    """The critical regression: a normal turn (sampling=None) with tools
    MUST send tool_choice=auto so the provider actually calls tools."""
    captured = _capture_payload(monkeypatch)
    _provider().generate_content(
        contents=[], system_instruction="sys", function_declarations=_DECLS, sampling=None,
    )
    payload = captured["payload"]
    assert "tools" in payload
    assert payload["tool_choice"] == "auto"


def test_tool_choice_sent_when_tools_present_and_sampling_set(monkeypatch):
    captured = _capture_payload(monkeypatch)
    _provider().generate_content(
        contents=[], system_instruction="sys", function_declarations=_DECLS,
        sampling=SamplingParams(temperature=0.0),
    )
    payload = captured["payload"]
    assert payload["tool_choice"] == "auto"
    assert payload["temperature"] == 0.0


def test_tool_choice_absent_when_no_tools(monkeypatch):
    """No function declarations → no tools, and tool_choice must NOT be
    sent (some providers reject tool_choice without tools)."""
    captured = _capture_payload(monkeypatch)
    _provider().generate_content(
        contents=[], system_instruction="sys", function_declarations=[],
        sampling=SamplingParams(temperature=0.0),
    )
    payload = captured["payload"]
    assert "tools" not in payload
    assert "tool_choice" not in payload
