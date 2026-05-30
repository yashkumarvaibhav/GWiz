"""Fix-1 test: planner-created confirmations must be surfaced in
PostMessageResponse.pending_confirmation so the frontend opens the
confirmation drawer without a manual refetch.

Codex blocker #1.
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.agents.planner as planner_module
import backend.agents.planner_graph as planner_graph_module
import backend.chat_engine as chat_engine_module
from backend.agents.planner_graph import (
    DecomposeIntent,
    DecomposeOutput,
    PlanOutput,
    PlanStepOutput,
)
from backend.agents.saver import _reset_for_tests as reset_saver
from backend.agents.saver import setup_saver
from backend.chat_engine import TurnResult
from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database


@pytest.fixture
def temp_db_and_saver(monkeypatch: pytest.MonkeyPatch):
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "fix1.db"
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "database_path", db_path, raising=True)
    monkeypatch.setattr(s, "chat_planner_mode", "on", raising=True)
    initialize_database()
    reset_saver()
    setup_saver()
    planner_module._reset_for_tests()
    yield s
    planner_module._reset_for_tests()
    reset_saver()
    get_settings.cache_clear()


def _seed_user_session() -> tuple[str, str]:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("u_fx", "sub_fx", "u_fx@x.x", "U", None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("sess_fx", "u_fx", "T", now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return "u_fx", "sess_fx"


class _Scripted:
    def __init__(self, script):
        self.script = list(script)
    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        item = self.script.pop(0)
        assert isinstance(item, schema)
        return item
    def generate_content(self, **kwargs):
        raise NotImplementedError


def test_planner_confirmation_appears_in_post_message_response(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, session_id = _seed_user_session()

    provider = _Scripted([
        DecomposeOutput(
            bypass=False, confidence=0.9, reason="needs mutation",
            intent_inventory=[DecomposeIntent(intent_id="i1",
                intent_type="send_email", confidence=0.9, description="send")],
        ),
        PlanOutput(steps=[PlanStepOutput(step_id="s1",
            description="send the email",
            sub_prompt="send the email to vaibhav25006@iiitd.ac.in")]),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    # Stub the sub-turn to produce a pending_confirmation as a real
    # gws_exec would.
    def fake_sub_turn(**kwargs):
        return TurnResult(
            assistant_content="prepared the email",
            tool_calls=[],
            pending_confirmation={
                "argv": ["gmail", "users", "messages", "send",
                         "--to", "vaibhav25006@iiitd.ac.in"],
                "preview": {"kind": "gmail.send", "to": "vaibhav25006@iiitd.ac.in",
                            "subject": "Test", "body": "Hi"},
                "risk_class": "mutation",
            },
        )
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", fake_sub_turn)

    # Fake auth
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app
    def _user() -> CurrentUser:
        return CurrentUser(session_id="ws", id=user_id, email="u_fx@x.x", scopes=[])
    app.dependency_overrides[get_current_user] = _user
    try:
        client = TestClient(app)
        response = client.post(
            f"/sessions/{session_id}/messages",
            json={"text": "email vaibhav about the demo"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        # THE FIX: pending_confirmation must NOT be null. Frontend opens
        # the confirmation drawer from this field.
        assert body["pending_confirmation"] is not None, (
            "planner-created confirmation must surface in PostMessageResponse "
            "so the frontend opens the confirmation drawer (Codex #1)"
        )
        # The surfaced confirmation should be the planner's row, with
        # the mutation argv we sent.
        assert "vaibhav25006@iiitd.ac.in" in str(body["pending_confirmation"]["argv"])
        assert body["pending_confirmation"]["risk_class"] == "mutation"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_simple_loop_confirmation_path_unchanged(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The non-planner path that builds a confirmation via
    turn_result.pending_confirmation must still work unchanged."""
    user_id, session_id = _seed_user_session()
    s = get_settings()
    monkeypatch.setattr(s, "chat_planner_mode", "off", raising=True)

    import backend.api.sessions as sessions_module
    def stub(**kwargs):
        return TurnResult(
            assistant_content="prepared",
            tool_calls=[],
            pending_confirmation={
                "argv": ["calendar", "events", "insert"],
                "preview": {"kind": "calendar.event_invite", "title": "X"},
                "risk_class": "mutation",
            },
        )
    monkeypatch.setattr(sessions_module, "handle_chat_turn", stub)

    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app
    def _user() -> CurrentUser:
        return CurrentUser(session_id="ws", id=user_id, email="u_fx@x.x", scopes=[])
    app.dependency_overrides[get_current_user] = _user
    try:
        client = TestClient(app)
        response = client.post(
            f"/sessions/{session_id}/messages",
            json={"text": "schedule a meeting"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["pending_confirmation"] is not None
        assert "calendar" in str(body["pending_confirmation"]["argv"])
    finally:
        app.dependency_overrides.pop(get_current_user, None)
