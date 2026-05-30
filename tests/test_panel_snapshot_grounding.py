"""Tests for B4 — selection-aware panel-snapshot grounding.

HALLUCINATION_MITIGATION_PLAN.md §5 B4 + §14 PR-2 #18. When a chat
turn arrives with a fresh `view_context.panel_snapshot`, the chat engine
synthesises a ToolExecution from it so the LLM doesn't need to re-issue
the underlying read-only calls. The synthetic call is read-only by
construction, citeable from present_table, and gated by
PANEL_SNAPSHOT_MAX_AGE_SECONDS.

Codex amendment #8 binds the invariant to "freshness + same-turn-scope":
the snapshot must be on the CURRENT user message's view_context, and
its `fetched_at` must be within the configured window.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from backend.chat_engine import (
    ToolExecution,
    _extract_fresh_panel_snapshot,
    _handle_llm_turn,
    compute_tool_grounded,
)
from backend.llm.providers import LLMResponse


def _vc_with_snapshot(*, age_seconds: float, service: str = "classroom", payload=None) -> dict:
    if payload is None:
        payload = {"course": {"id": "c1", "name": "GRS"}, "coursework": []}
    return {
        "panel_snapshot": {
            "service": service,
            "fetched_at": (datetime.now(UTC) - timedelta(seconds=age_seconds)).isoformat().replace("+00:00", "Z"),
            "payload": payload,
        }
    }


def _hist(view_context: dict | None = None, text: str = "what's on the panel?") -> list[dict]:
    msg: dict = {"role": "user", "content": text}
    if view_context is not None:
        msg["view_context_json"] = json.dumps(view_context)
    return [msg]


# -- Extractor ----------------------------------------------------------------


def test_extracts_fresh_snapshot():
    history = _hist(_vc_with_snapshot(age_seconds=5))
    snap = _extract_fresh_panel_snapshot(history)
    assert snap is not None
    assert snap.tool == "panel_snapshot"
    assert snap.argv[0] == "classroom"
    assert snap.exit_code == 0
    assert snap.result_json == {"course": {"id": "c1", "name": "GRS"}, "coursework": []}
    assert snap.id  # default-factory uuid populated


def test_skips_stale_snapshot():
    history = _hist(_vc_with_snapshot(age_seconds=120))
    assert _extract_fresh_panel_snapshot(history) is None


def test_skips_when_no_view_context():
    history = [{"role": "user", "content": "no context"}]
    assert _extract_fresh_panel_snapshot(history) is None


def test_skips_when_view_context_has_no_snapshot():
    history = _hist({"active_service": "gmail", "selection": []})
    assert _extract_fresh_panel_snapshot(history) is None


def test_skips_when_malformed_timestamp():
    vc = {"panel_snapshot": {"service": "classroom", "fetched_at": "not-a-date", "payload": {}}}
    history = _hist(vc)
    assert _extract_fresh_panel_snapshot(history) is None


def test_skips_when_future_timestamp():
    """A future-dated fetched_at (clock skew) is not trusted — return None
    rather than fold the snapshot."""
    future = (datetime.now(UTC) + timedelta(seconds=60)).isoformat().replace("+00:00", "Z")
    vc = {"panel_snapshot": {"service": "classroom", "fetched_at": future, "payload": {"x": 1}}}
    history = _hist(vc)
    assert _extract_fresh_panel_snapshot(history) is None


def test_skips_when_last_message_is_not_user():
    """The snapshot is bound to the CURRENT user turn (same-turn scope).
    If the last message is the assistant (e.g. handle_chat_turn called in
    a weird state), do not consult its (or anything else's) view_context."""
    history = [
        {"role": "user", "content": "first", "view_context_json": json.dumps(_vc_with_snapshot(age_seconds=5))},
        {"role": "assistant", "content": "ok"},
    ]
    assert _extract_fresh_panel_snapshot(history) is None


def test_respects_configurable_max_age(monkeypatch):
    """PANEL_SNAPSHOT_MAX_AGE_SECONDS=60 → 45s snapshot accepted."""
    from backend.config.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setenv("PANEL_SNAPSHOT_MAX_AGE_SECONDS", "60")
    try:
        history = _hist(_vc_with_snapshot(age_seconds=45))
        snap = _extract_fresh_panel_snapshot(history)
        assert snap is not None
    finally:
        get_settings.cache_clear()


# -- tool_grounded recognises the synthetic ToolExecution ---------------------


def test_compute_tool_grounded_panel_snapshot():
    snap = ToolExecution(
        tool="panel_snapshot",
        argv=["classroom", "snapshot"],
        result_json={"x": 1},
        exit_code=0,
        duration_ms=0,
    )
    assert compute_tool_grounded([snap]) is True


# -- End-to-end through _handle_llm_turn --------------------------------------


class _FakeProvider:
    def __init__(self, responses):
        self._responses = list(responses)
        self.call_count = 0

    def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):
        if self.call_count >= len(self._responses):
            raise AssertionError(f"FakeProvider exhausted after {self.call_count} calls")
        r = self._responses[self.call_count]
        self.call_count += 1
        return r

    def generate_structured(self, **_):  # pragma: no cover
        raise NotImplementedError


def test_handle_llm_turn_attaches_snapshot_to_tool_calls(monkeypatch):
    """The synthetic snapshot appears in TurnResult.tool_calls, even if
    the model didn't issue any tool calls itself."""
    import backend.chat_engine as ce

    fake = _FakeProvider([LLMResponse(text="The course has 0 coursework items.", function_calls=[])])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake)

    history = _hist(_vc_with_snapshot(age_seconds=5))
    result = _handle_llm_turn(
        user_id="u1", user_email="u@x", granted_scopes=[],
        conversation_history=history,
    )
    snapshot_calls = [tc for tc in result.tool_calls if tc.tool == "panel_snapshot"]
    assert len(snapshot_calls) == 1
    assert snapshot_calls[0].result_json["course"]["id"] == "c1"
