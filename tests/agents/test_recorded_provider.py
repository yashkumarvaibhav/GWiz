"""Tests for tests/agents/recorded_provider.py.

Phase 7 M0.4. Verifies the tape harness: record→replay round-trip,
tape miss raises clearly, function calls survive serialization, and
the example tapes ship in a usable shape.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from google.genai import types
from pydantic import BaseModel

from backend.llm.providers import (
    LLMFunctionCallRequest,
    LLMResponse,
)
from tests.agents.recorded_provider import (
    RecordedProvider,
    TapeMissError,
    _hash_request,
    _normalize_request,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _StubProvider:
    """Returns a pre-canned LLMResponse; counts calls."""

    def __init__(self, response: LLMResponse) -> None:
        self.response = response
        self.call_count = 0

    def generate_content(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str,
        function_declarations: list[dict],
    ) -> LLMResponse:
        self.call_count += 1
        return self.response


def _text_content(role: str, text: str) -> types.Content:
    return types.Content(role=role, parts=[types.Part(text=text)])


class _StructuredDemo(BaseModel):
    answer: str


# ---------------------------------------------------------------------------
# Record → Replay roundtrip
# ---------------------------------------------------------------------------


def test_record_then_replay_text_response(tmp_path: Path) -> None:
    tape = tmp_path / "tape.json"
    stub = _StubProvider(LLMResponse(text="hello back"))
    recorder = RecordedProvider(tape, mode="record", wrapped=stub)

    contents = [_text_content("user", "hi")]
    out1 = recorder.generate_content(
        contents=contents,
        system_instruction="be brief",
        function_declarations=[],
    )
    assert out1.text == "hello back"
    assert stub.call_count == 1

    # Now replay from a fresh harness pointing at the same tape.
    replayer = RecordedProvider(tape, mode="replay")
    out2 = replayer.generate_content(
        contents=contents,
        system_instruction="be brief",
        function_declarations=[],
    )
    assert out2.text == "hello back"
    assert out2.function_calls == []
    # The stub was not called this time — pure replay.
    assert stub.call_count == 1


def test_record_then_replay_function_call_response(tmp_path: Path) -> None:
    tape = tmp_path / "tape.json"
    stub = _StubProvider(
        LLMResponse(
            text="",
            function_calls=[
                LLMFunctionCallRequest(
                    id="call_a",
                    name="gws_exec",
                    args={"argv": ["gmail", "users", "messages", "list"]},
                )
            ],
        )
    )
    recorder = RecordedProvider(tape, mode="record", wrapped=stub)
    out = recorder.generate_content(
        contents=[_text_content("user", "list emails")],
        system_instruction="be a workspace agent",
        function_declarations=[{"name": "gws_exec", "parameters": {}}],
    )
    assert len(out.function_calls) == 1
    assert out.function_calls[0].name == "gws_exec"
    assert out.function_calls[0].args == {"argv": ["gmail", "users", "messages", "list"]}

    replayer = RecordedProvider(tape, mode="replay")
    out2 = replayer.generate_content(
        contents=[_text_content("user", "list emails")],
        system_instruction="be a workspace agent",
        function_declarations=[{"name": "gws_exec", "parameters": {}}],
    )
    assert len(out2.function_calls) == 1
    assert out2.function_calls[0].name == "gws_exec"
    assert out2.function_calls[0].args == {"argv": ["gmail", "users", "messages", "list"]}


# ---------------------------------------------------------------------------
# Tape miss behavior
# ---------------------------------------------------------------------------


def test_replay_raises_on_tape_miss(tmp_path: Path) -> None:
    tape = tmp_path / "empty.json"
    tape.write_text("[]")
    replayer = RecordedProvider(tape, mode="replay")
    with pytest.raises(TapeMissError) as exc_info:
        replayer.generate_content(
            contents=[_text_content("user", "anything")],
            system_instruction="x",
            function_declarations=[],
        )
    assert "No recorded response" in str(exc_info.value)
    assert "empty.json" in str(exc_info.value)


def test_record_mode_requires_wrapped_provider(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="requires a wrapped provider"):
        RecordedProvider(tmp_path / "x.json", mode="record")


# ---------------------------------------------------------------------------
# Hash stability — same input always hashes to same value
# ---------------------------------------------------------------------------


def test_hash_is_stable_across_runs() -> None:
    a = _normalize_request(
        contents=[_text_content("user", "hello")],
        system_instruction="be brief",
        function_declarations=[],
    )
    b = _normalize_request(
        contents=[_text_content("user", "hello")],
        system_instruction="be brief",
        function_declarations=[],
    )
    assert _hash_request(a) == _hash_request(b)


def test_hash_differs_when_prompt_differs() -> None:
    a = _normalize_request(
        contents=[_text_content("user", "hello")],
        system_instruction="x",
        function_declarations=[],
    )
    b = _normalize_request(
        contents=[_text_content("user", "world")],
        system_instruction="x",
        function_declarations=[],
    )
    assert _hash_request(a) != _hash_request(b)


# ---------------------------------------------------------------------------
# Example fixtures are valid JSON in the expected shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fixture_name",
    ["example_text_only.json", "example_with_function_call.json"],
)
def test_example_tape_fixtures_are_well_formed(fixture_name: str) -> None:
    fixture_path = Path(__file__).parent / "tapes" / fixture_name
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    assert len(data) >= 1
    entry = data[0]
    assert "request" in entry
    assert "response" in entry
    assert "system_instruction" in entry["request"]
    assert "contents" in entry["request"]
    assert "function_declarations" in entry["request"]
    assert "text" in entry["response"]
    assert "function_calls" in entry["response"]


def test_example_text_tape_replays_without_manual_hash_fixup() -> None:
    fixture_path = Path(__file__).parent / "tapes" / "example_text_only.json"
    replayer = RecordedProvider(fixture_path, mode="replay")

    out = replayer.generate_content(
        contents=[_text_content("user", "What time is it in Tokyo?")],
        system_instruction="You are a helpful assistant.",
        function_declarations=[],
    )

    assert "Tokyo" in out.text
    assert out.function_calls == []


def test_example_function_call_tape_replays_without_manual_hash_fixup() -> None:
    fixture_path = Path(__file__).parent / "tapes" / "example_with_function_call.json"
    replayer = RecordedProvider(fixture_path, mode="replay")

    out = replayer.generate_content(
        contents=[_text_content("user", "Show my unread emails.")],
        system_instruction="You can call gws_exec to run Google Workspace commands.",
        function_declarations=[
            {
                "name": "gws_exec",
                "description": "Execute a gws CLI command.",
                "parameters": {
                    "type": "object",
                    "properties": {"argv": {"type": "array", "items": {"type": "string"}}},
                    "required": ["argv"],
                },
            }
        ],
    )

    assert len(out.function_calls) == 1
    assert out.function_calls[0].name == "gws_exec"


def test_legacy_structured_tape_replays_without_kind_or_hash(tmp_path: Path) -> None:
    tape = tmp_path / "structured_legacy.json"
    tape.write_text(
        json.dumps([
            {
                "request_hash": "PLACEHOLDER_WILL_BE_RECOMPUTED_AT_TEST_TIME",
                "request": {
                    "schema_name": "_StructuredDemo",
                    "system_instruction": "Return structured data.",
                    "contents": [{"role": "user", "parts": [{"text": "ping"}]}],
                },
                "response": {"kind": "structured", "payload": {"answer": "pong"}},
                "recorded_at": "2026-05-24T10:00:00+00:00",
            }
        ])
    )

    replayer = RecordedProvider(tape, mode="replay")
    out = replayer.generate_structured(
        schema=_StructuredDemo,
        system_instruction="Return structured data.",
        contents=[_text_content("user", "ping")],
    )

    assert out.answer == "pong"


# ---------------------------------------------------------------------------
# Append-only behavior
# ---------------------------------------------------------------------------


def test_recording_same_request_twice_does_not_duplicate(tmp_path: Path) -> None:
    tape = tmp_path / "tape.json"
    stub = _StubProvider(LLMResponse(text="ok"))
    recorder = RecordedProvider(tape, mode="record", wrapped=stub)
    contents = [_text_content("user", "ping")]

    for _ in range(3):
        recorder.generate_content(
            contents=contents,
            system_instruction="",
            function_declarations=[],
        )

    data = json.loads(tape.read_text(encoding="utf-8"))
    assert len(data) == 1  # the second + third calls hit the dedup guard
