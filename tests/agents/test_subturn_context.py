"""Fix-4 test: planner sub-turns must carry user_email, granted_scopes,
and conversation_history through to _run_existing_turn_path.

Codex #4 + my Bug 1. Before fix, execute_step passed empty values for
all three, so the downstream calendar/Gmail tools lost authenticated-
user identity, scope checks, and transcript context. Multi-turn
references ("email him" after picking "Vaibhav Tripathi") silently
lost the antecedent.
"""

from __future__ import annotations

from typing import Any

import pytest

import backend.agents.planner_graph as planner_graph_module
import backend.chat_engine as chat_engine_module
from backend.agents.planner_graph import (
    PlanStep,
    _format_history_excerpt,
    execute_step,
)
from backend.chat_engine import TurnResult


def test_execute_step_forwards_user_email_and_scopes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def stub(**kwargs):
        captured.update(kwargs)
        return TurnResult(assistant_content="x", tool_calls=[])

    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", stub)

    state = {
        "user_id": "u1",
        "user_email": "u1@iiitd.ac.in",
        "granted_scopes": ["scope.a", "scope.b"],
        "session_id": "s1",
        "user_message_id": "m1",
        "prompt": "original",
        "plan": [PlanStep(step_id="s1", description="d", sub_prompt="sub")],
        "current_step_index": 0,
        "step_results": [],
        "conversation_history": [
            {"role": "user", "content": "earlier user msg"},
            {"role": "assistant", "content": "earlier assistant reply"},
        ],
    }
    execute_step(state)  # type: ignore[arg-type]

    assert captured["user_email"] == "u1@iiitd.ac.in"
    assert captured["granted_scopes"] == ["scope.a", "scope.b"]
    assert len(captured["conversation_history"]) == 2
    assert captured["conversation_history"][0]["content"] == "earlier user msg"


def test_execute_step_safe_defaults_when_state_lacks_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even with the new state fields absent (legacy state shape), the
    sub-turn call must not crash."""
    captured: dict[str, Any] = {}

    def stub(**kwargs):
        captured.update(kwargs)
        return TurnResult(assistant_content="x", tool_calls=[])

    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", stub)

    state = {
        "user_id": "u1",
        "session_id": "s1",
        "user_message_id": "m1",
        "prompt": "x",
        "plan": [PlanStep(step_id="s1", description="", sub_prompt="sub")],
        "current_step_index": 0,
        "step_results": [],
    }
    execute_step(state)  # type: ignore[arg-type]

    assert captured["user_email"] == ""
    assert captured["granted_scopes"] == []
    assert captured["conversation_history"] == []


def test_history_excerpt_truncates_and_filters() -> None:
    """The formatter must drop empty messages and tail at max_turns."""
    history = [
        {"role": "user", "content": "1"},
        {"role": "assistant", "content": ""},  # filtered out
        {"role": "user", "content": "2"},
        {"role": "user", "content": "3"},
        {"role": "assistant", "content": "4"},
        {"role": "user", "content": "5"},
        {"role": "assistant", "content": "6"},
        {"role": "user", "content": "7"},
    ]
    excerpt = _format_history_excerpt(history, max_turns=3)
    # Only the last 3 non-empty messages
    assert "5" in excerpt
    assert "6" in excerpt
    assert "7" in excerpt
    # Earlier ones should NOT appear
    assert "[user] 1" not in excerpt
    assert "[user] 2" not in excerpt


def test_history_excerpt_truncates_long_single_message() -> None:
    long_msg = "x" * 5000
    history = [{"role": "user", "content": long_msg}]
    excerpt = _format_history_excerpt(history)
    assert "[truncated]" in excerpt
    assert len(excerpt) < 1100  # 800 chars + role tag + truncation marker


def test_history_excerpt_empty_for_empty_history() -> None:
    assert _format_history_excerpt([]) == ""
    assert _format_history_excerpt([{"role": "system", "content": "x"}]) == ""


def test_planner_state_carries_history_through_process_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end-ish: process_turn must seed PlannerState with the
    conversation_history it was given, so downstream nodes (especially
    decompose) can resolve pronoun references."""
    import backend.agents.planner as planner_module
    import tempfile
    from datetime import UTC, datetime
    from pathlib import Path
    from backend.config.config import get_settings
    from backend.persistence.db import connect, initialize_database
    from backend.agents.saver import _reset_for_tests, setup_saver
    from backend.agents.planner_graph import BypassDecision

    # Set up DB + saver FIRST so _get_graph() can read the checkpointer
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "ctx.db"
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "database_path", db_path, raising=True)
    initialize_database()
    _reset_for_tests()
    setup_saver()
    planner_module._reset_for_tests()

    captured_state: dict[str, Any] = {}

    def fake_invoke(state, config=None):
        captured_state.update(state)
        return {
            "bypass_decision": BypassDecision(bypass=True, confidence=1.0, reason="test"),
        }

    graph = planner_module._get_graph()
    monkeypatch.setattr(graph, "invoke", fake_invoke)
    monkeypatch.setattr(planner_module, "handle_chat_turn",
                        lambda **kw: TurnResult(assistant_content="ok", tool_calls=[]))

    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("u1", "sub", "u1@x.x", "U", None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("s1", "u1", "T", now, now),
        )
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m1", "s1", "user", "ctx", now),
        )
        conn.commit()
    finally:
        conn.close()

    history = [
        {"role": "user", "content": "earlier 1"},
        {"role": "assistant", "content": "earlier 2"},
    ]

    planner_module.process_turn(
        user_id="u1",
        user_email="real@example.com",
        granted_scopes=["a", "b"],
        session_id="s1",
        user_message_id="m1",
        prompt="resolved by context",
        conversation_history=history,
    )

    assert captured_state["user_email"] == "real@example.com"
    assert captured_state["granted_scopes"] == ["a", "b"]
    assert len(captured_state["conversation_history"]) == 2
