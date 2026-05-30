"""End-to-end regression tests for R1 — the verification-intent gate.

HALLUCINATION_MITIGATION_PLAN.md §5 R1, §14 PR-1 #6. These tests exercise
`_handle_llm_turn` with a scripted fake LLM provider so the gate's three
behaviours are pinned:

1. Verification intent + prior tool_grounded + no fresh read-only call →
   the gate injects a retry message and the loop continues for one bonus
   iteration (within VERIFICATION_RETRY_EXTRA budget).
2. The bonus iteration that produces a fresh read-only `gws_exec` call and
   then final text → the model's text is returned normally.
3. The bonus iteration also fails to produce a fresh read-only call →
   `R1_REFUSAL_TEXT` is returned with metadata.verification_intent_refusal.

A scripted FakeProvider replaces `get_llm_provider` so the tape is just a
list of `LLMResponse` instances returned in order. This is simpler than the
full RecordedProvider machinery for a focused gate test and matches the
style of `tests/agents/test_decompose_classify.py`.
"""

from __future__ import annotations

from typing import Any

from google.genai import types

from backend.chat_engine import (
    R1_REFUSAL_TEXT,
    R1_RETRY_PROMPT_TEXT,
    ToolExecution,
    _handle_llm_turn,
)
from backend.llm.providers import LLMFunctionCallRequest, LLMResponse


class _FakeProvider:
    """Returns the scripted responses in order, one per generate_content call."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.call_count = 0

    def generate_content(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str,
        function_declarations: list[dict[str, Any]],
        sampling: Any = None,
    ) -> LLMResponse:
        if self.call_count >= len(self._responses):
            raise AssertionError(
                f"FakeProvider exhausted after {self.call_count} calls; "
                f"the test should have scripted enough responses."
            )
        resp = self._responses[self.call_count]
        self.call_count += 1
        return resp

    def generate_structured(self, **_kwargs: Any) -> Any:  # pragma: no cover
        raise NotImplementedError("FakeProvider does not implement structured output")


def _final_text(text: str) -> LLMResponse:
    return LLMResponse(text=text, function_calls=[])


def _gws_exec_call(argv: list[str], call_id: str = "fc1") -> LLMResponse:
    return LLMResponse(
        text="",
        function_calls=[
            LLMFunctionCallRequest(id=call_id, name="gws_exec", args={"argv": argv})
        ],
    )


def _patch_provider_and_tools(monkeypatch, responses: list[LLMResponse], gws_exec_return=None) -> _FakeProvider:
    fake = _FakeProvider(responses)
    import backend.chat_engine as ce

    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake)

    # Stub gws_exec so the tests don't need a real CLI binary or network.
    def _fake_gws_exec(argv: list[str], user_id: str, context=None) -> ToolExecution:
        result = gws_exec_return if gws_exec_return is not None else {"ok": True}
        return ToolExecution(
            tool="gws_exec",
            argv=argv,
            result_json=result,
            exit_code=0,
            duration_ms=1,
        )

    monkeypatch.setattr(ce, "gws_exec", _fake_gws_exec)
    return fake


# -- Gate happy path: no verification intent, no gate fires --------------------


def test_gate_dormant_when_no_verification_intent(monkeypatch):
    """Plain user message, no recheck/verify wording. The gate must not fire
    even if the prior assistant turn was tool_grounded."""
    responses = [_final_text("Here are your marks: PA01 30/31.")]
    fake = _patch_provider_and_tools(monkeypatch, responses)

    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "first table", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "show me again please"},  # no verification phrase
    ]
    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=history,
    )
    assert "PA01" in result.assistant_content
    assert result.metadata is None or not result.metadata.get("verification_intent_refusal")
    assert fake.call_count == 1  # no retry triggered


# -- Gate dormant: verification intent but no prior tool_grounded -------------


def test_gate_dormant_when_prior_not_tool_grounded(monkeypatch):
    """Verification phrase present but prior assistant turn was casual chat
    (no tool_grounded flag). Gate must not fire — there's no source to verify."""
    responses = [_final_text("Sure.")]
    fake = _patch_provider_and_tools(monkeypatch, responses)

    history = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello", "metadata_json": '{}'},  # not grounded
        {"role": "user", "content": "recheck"},
    ]
    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=history,
    )
    assert result.assistant_content == "Sure."
    assert fake.call_count == 1


# -- Gate fires and retry succeeds --------------------------------------------


def test_gate_fires_and_retry_calls_tool_then_succeeds(monkeypatch):
    """Verification intent + prior tool_grounded + first LLM pass produces
    final text with no tool call → gate injects retry; second pass calls
    gws_exec with a read-only argv; third pass writes grounded final text."""
    responses = [
        _final_text("PA01 is 30."),  # 1: gate detects no tool call → retry
        _gws_exec_call(["classroom", "courses", "list"], call_id="fc-recall"),  # 2: tool call
        _final_text("PA01 is 30 (verified)."),  # 3: grounded final text
    ]
    fake = _patch_provider_and_tools(monkeypatch, responses)

    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "PA01 30/31", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "recheck"},
    ]
    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=history,
    )
    assert "verified" in result.assistant_content
    assert any(tc.tool == "gws_exec" for tc in result.tool_calls)
    # 3 LLM calls: initial + retry-after-gate + grounded-final
    assert fake.call_count == 3


# -- Gate fires and retry also fails → refusal --------------------------------


def test_gate_fires_and_retry_also_emits_text_without_tool_call(monkeypatch):
    """Verification intent + prior tool_grounded + BOTH the initial pass and
    the retry pass emit final text without calling a read-only tool. R1's
    fixed refusal must be returned, with metadata flag set for telemetry."""
    responses = [
        _final_text("PA01 is 30."),       # 1: gate detects no tool call → retry
        _final_text("PA01 is still 30."), # 2: retry pass also no tool call → refusal
    ]
    fake = _patch_provider_and_tools(monkeypatch, responses)

    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "PA01 30/31", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "are you sure"},
    ]
    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=history,
    )
    assert result.assistant_content == R1_REFUSAL_TEXT
    assert result.metadata is not None
    assert result.metadata.get("verification_intent_refusal") is True
    # 2 LLM calls: initial + the single retry attempt
    assert fake.call_count == 2


# -- Gate retry injects the R1 prompt text into contents ----------------------


def test_gate_retry_injects_synthetic_user_prompt(monkeypatch):
    """The retry must append the R1_RETRY_PROMPT_TEXT as a user-role
    message so the next generate_content call sees the instruction."""
    responses = [
        _final_text("PA01 is 30."),
        _gws_exec_call(["classroom", "courses", "list"]),
        _final_text("PA01 is 30 (verified)."),
    ]
    fake = _patch_provider_and_tools(monkeypatch, responses)

    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "first", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "double check please"},
    ]
    # Capture the contents argument on each call by wrapping the fake.
    seen_contents: list[list[types.Content]] = []
    original = fake.generate_content

    def _capture(*, contents, system_instruction, function_declarations, sampling=None):
        seen_contents.append(list(contents))
        return original(
            contents=contents,
            system_instruction=system_instruction,
            function_declarations=function_declarations,
            sampling=sampling,
        )

    fake.generate_content = _capture  # type: ignore[assignment]

    _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=history,
    )

    # The SECOND call should see the R1 retry prompt text appended.
    assert len(seen_contents) >= 2
    second_call_contents = seen_contents[1]
    retry_payload = next(
        (
            part.text
            for content in second_call_contents
            for part in (content.parts or [])
            if getattr(part, "text", None) and R1_RETRY_PROMPT_TEXT in part.text
        ),
        None,
    )
    assert retry_payload is not None, (
        "Expected R1_RETRY_PROMPT_TEXT to be appended as a user-role part "
        "before the second generate_content call."
    )


# -- Feature flag off: gate is bypassed ---------------------------------------


def test_gate_does_not_accept_panel_snapshot_alone_as_fresh_verification(monkeypatch):
    """Review fix Round 3 Blocker A: a pre-attached panel_snapshot
    (synthesised from view_context BEFORE the LLM runs) MUST NOT
    satisfy R1's "did the model freshly verify?" check.

    Reproduction of Codex's bypass:
    - prior assistant was tool_grounded=true
    - user says "recheck" with a fresh panel_snapshot in view_context
    - model returns prose-only ("Still 999.") with NO tool call
    - before the fix: compute_tool_grounded was True (snapshot counts),
      gate did not fire, "Still 999." was returned to the user
    - after the fix: gate fires, retry also produces no fresh call,
      R1_REFUSAL_TEXT is returned with verification_intent_refusal=True
    """
    import json
    from datetime import UTC, datetime

    from backend.chat_engine import R1_REFUSAL_TEXT, _handle_llm_turn
    from backend.llm.providers import LLMResponse

    responses = [
        LLMResponse(text="Still 999.", function_calls=[]),  # first pass — no tool call
        LLMResponse(text="Still 999.", function_calls=[]),  # gate retry — still no tool call
    ]
    fake = _patch_provider_and_tools(monkeypatch, responses)

    vc = {
        "panel_snapshot": {
            "service": "classroom",
            "fetched_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "payload": {"x": 1},
        }
    }
    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "table", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "recheck", "view_context_json": json.dumps(vc)},
    ]
    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=history,
    )
    # Gate fires AND fallback engages. The fabricated "Still 999." must
    # NOT reach the user.
    assert result.assistant_content == R1_REFUSAL_TEXT
    assert result.metadata is not None
    assert result.metadata.get("verification_intent_refusal") is True
    # Gate consumed both the initial pass and the bonus iteration.
    assert fake.call_count == 2
    # The synthetic panel_snapshot still rides in tool_calls (so the
    # NEXT turn's tool_grounded computation still sees it — only the
    # R1 gate excludes it).
    snap_calls = [tc for tc in result.tool_calls if tc.tool == "panel_snapshot"]
    assert len(snap_calls) == 1


def test_gate_off_via_settings(monkeypatch):
    """When VERIFICATION_INTENT_GATE='off', the gate must not engage —
    used during soak comparisons."""
    responses = [_final_text("PA01 is 30.")]
    fake = _patch_provider_and_tools(monkeypatch, responses)

    # Disable the gate by patching the attribute on the existing settings
    # instance. NOTE: do NOT call get_settings.cache_clear() here — that
    # would discard the autouse _hermetic_db fixture's database_path
    # monkeypatch and the turn would hit an uninitialised DB in CI.
    from backend.config.config import get_settings
    settings = get_settings()
    monkeypatch.setattr(settings, "verification_intent_gate", "off", raising=True)

    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "first", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "recheck"},
    ]
    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=history,
    )
    # No retry triggered; the first (ungrounded) response is returned as-is.
    assert result.assistant_content == "PA01 is 30."
    assert fake.call_count == 1
