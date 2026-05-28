"""Fix-8 + Bug 2 tests:

Bug 2: clarification answer must be persisted as a user message in the
transcript so the chat history records what the user picked (the
ClarificationCard disappears after submit; without persistence the
question-answer pair would vanish from the visible history).

Codex #8: planner-originated confirmations must not double-write
assistant messages. Previously: one resolution message + one planner
follow-up both persisted but only the follow-up returned, so on
session reload the user saw both stacked.
"""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.agents.planner as planner_module
import backend.agents.planner_graph as planner_graph_module
import backend.chat_engine as chat_engine_module
from backend.agents.planner_graph import (
    DecomposeAmbiguity,
    DecomposeIntent,
    DecomposeOutput,
    PlanOutput,
    PlanStepOutput,
    SynthesizeOutput,
)
from backend.agents.saver import _reset_for_tests as reset_saver
from backend.agents.saver import setup_saver
from backend.chat_engine import TurnResult
from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database


@pytest.fixture
def temp_db_and_saver(monkeypatch: pytest.MonkeyPatch):
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "fix89.db"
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


def _seed() -> tuple[str, str]:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("u9", "sub_u9", "u9@x.x", "U", None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("s9", "u9", "T", now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return "u9", "s9"


class _Scripted:
    def __init__(self, script):
        self.script = list(script)
    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        item = self.script.pop(0)
        assert isinstance(item, schema)
        return item
    def generate_content(self, **kwargs):
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Bug 2: clarification answer persistence
# ---------------------------------------------------------------------------


def test_clarification_answer_persisted_as_user_message(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, session_id = _seed()

    provider = _Scripted([
        DecomposeOutput(
            bypass=False, confidence=0.9, reason="needs which",
            intent_inventory=[DecomposeIntent(intent_id="i1",
                intent_type="ans", confidence=0.9, description="x")],
            ambiguities=[DecomposeAmbiguity(ambiguity_id="a1", summary="Which Priya?")],
        ),
        PlanOutput(steps=[PlanStepOutput(step_id="s1",
            description="x", sub_prompt="x")]),
        SynthesizeOutput(response_prose="Found it for you."),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path",
                        lambda **kw: TurnResult(assistant_content="step", tool_calls=[]))

    # Seed a user_message for process_turn
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m9", "s9", "user", "ambiguous request", now),
        )
        conn.commit()
    finally:
        conn.close()

    # First turn: planner interrupts on clarify
    interrupted = planner_module.process_turn(
        user_id=user_id, user_email="u9@x.x", granted_scopes=[],
        session_id=session_id, user_message_id="m9",
        prompt="ambiguous request", conversation_history=[],
    )
    clarification_id = interrupted.metadata["_planner_clarification"]["clarification_id"]

    # Submit answer via HTTP
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app
    def _user() -> CurrentUser:
        return CurrentUser(session_id="ws", id=user_id, email="u9@x.x", scopes=[])
    app.dependency_overrides[get_current_user] = _user
    try:
        client = TestClient(app)
        response = client.post(
            f"/sessions/{session_id}/clarifications/{clarification_id}/answer",
            json={"free_text": "Vaibhav Tripathi", "selected_option_ids": []},
        )
        assert response.status_code == 200, response.text
        body = response.json()

        # Bug 2 fix: user_message must be present in the response
        assert "user_message" in body
        assert body["user_message"]["role"] == "user"
        assert "Vaibhav Tripathi" in body["user_message"]["content"]
        # And persisted to the DB
        conn = connect()
        try:
            user_msgs_after = conn.execute(
                "SELECT content, metadata_json FROM messages "
                "WHERE chat_session_id = ? AND role = 'user' ORDER BY ts",
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
        # Original message + clarification answer = 2 user messages
        assert len(user_msgs_after) == 2
        clar_msg = user_msgs_after[1]
        assert "Vaibhav Tripathi" in clar_msg["content"]
        meta = json.loads(clar_msg["metadata_json"])
        assert meta["_clarification_answer_for"] == clarification_id
        assert meta["free_text"] == "Vaibhav Tripathi"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_clarification_answer_format_combines_option_and_text(
    temp_db_and_saver,
) -> None:
    """Direct test of the answer-formatter helper."""
    from backend.api.clarifications import (
        ClarificationAnswer,
        _format_answer_for_transcript,
    )
    assert _format_answer_for_transcript(
        ClarificationAnswer(selected_option_ids=["a", "b"], free_text=None)
    ) == "a, b"
    assert _format_answer_for_transcript(
        ClarificationAnswer(selected_option_ids=[], free_text="hello world")
    ) == "hello world"
    assert _format_answer_for_transcript(
        ClarificationAnswer(selected_option_ids=["other"], free_text="my custom")
    ) == "other — my custom"
    assert _format_answer_for_transcript(
        ClarificationAnswer(selected_option_ids=[], free_text=None)
    ) == "(no answer)"


def test_clarification_answer_format_uses_option_labels(
    temp_db_and_saver,
) -> None:
    """Card selections should show the human label in the transcript,
    not only the opaque option id/email."""
    from backend.api.clarifications import (
        ClarificationAnswer,
        _format_answer_for_transcript,
    )

    run = {
        "metadata_json": json.dumps({
            "pending_clarification": {
                "options": [
                    {
                        "id": "vaibhav25006@iiitd.ac.in",
                        "label": "Vaibhav Tripathi",
                        "secondary": "vaibhav25006@iiitd.ac.in",
                    }
                ]
            }
        })
    }

    assert _format_answer_for_transcript(
        ClarificationAnswer(
            selected_option_ids=["vaibhav25006@iiitd.ac.in"],
            free_text=None,
        ),
        run,
    ) == "Vaibhav Tripathi (vaibhav25006@iiitd.ac.in)"


# ---------------------------------------------------------------------------
# Codex #8: planner-originated confirmation message dedupe
# ---------------------------------------------------------------------------


def test_planner_confirmation_does_not_persist_duplicate_resolution_message(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex #8: when a planner-originated confirmation is approved, the
    system should write ONE assistant message (the planner's synthesis),
    not two (resolution + synthesis stacked)."""
    from backend.persistence.db import (
        compute_confirmation_nonce,
        get_or_create_confirmation_for_planner_step,
    )
    user_id, session_id = _seed()
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m_planner", session_id, "user", "send something", now),
        )
        conn.commit()
    finally:
        conn.close()

    # Seed a planner_run + a planner-originated confirmation row
    from backend.persistence.planner_runs import (
        create_planner_run, update_status,
    )
    create_planner_run(
        run_id="m_planner", user_id=user_id,
        chat_session_id=session_id, user_message_id="m_planner",
    )
    update_status(run_id="m_planner", next_status="interrupted_confirm",
                  pending_kind="confirm", pending_confirmation_id=None)
    nonce = compute_confirmation_nonce(
        planner_run_id="m_planner", step_id="s1", preview={"to": "x@y.com"},
    )
    conf = get_or_create_confirmation_for_planner_step(
        nonce=nonce, planner_run_id="m_planner",
        thread_id=f"{session_id}:m_planner", step_id="s1",
        chat_session_id=session_id, user_id=user_id,
        argv=["gmail", "users", "messages", "send"],
        preview={"kind": "gmail.send", "to": "x@y.com", "body": "hi"},
        risk_class="mutation", created_from_node="execute_step",
    )

    # Stub resume_with_confirmation_decision to return a known TurnResult
    monkeypatch.setattr(
        planner_module,
        "resume_with_confirmation_decision",
        lambda **kw: TurnResult(
            assistant_content="I sent the email. Done.",
            tool_calls=[],
            metadata={"_planner_used": True, "_planner_resumed": True},
        ),
    )

    # Stub execute_confirmed_mutation so the test doesn't hit gws
    from backend.chat_engine import ToolExecution
    import backend.api.confirmations as confirmations_module
    monkeypatch.setattr(
        confirmations_module,
        "execute_confirmed_mutation",
        lambda argv, user_id: ToolExecution(
            tool="gws_exec", argv=argv, result_json={"messageId": "abc"},
            exit_code=0, duration_ms=10,
        ),
    )
    # build_confirmation_argv expects a kind it knows; gmail.send is one
    monkeypatch.setattr(
        confirmations_module,
        "build_confirmation_argv",
        lambda preview, user_id: ["gmail", "users", "messages", "send"],
    )

    # Approve via HTTP
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app
    def _user() -> CurrentUser:
        return CurrentUser(session_id="ws", id=user_id, email="u9@x.x", scopes=[])
    app.dependency_overrides[get_current_user] = _user
    try:
        client = TestClient(app)
        response = client.post(f"/confirmations/{conf['id']}/approve")
        assert response.status_code == 200, response.text

        # Codex #8: count assistant messages written. Should be EXACTLY
        # ONE (the planner synthesis), not two (resolution + synthesis).
        conn = connect()
        try:
            assistant_msgs = conn.execute(
                "SELECT content FROM messages "
                "WHERE chat_session_id = ? AND role = 'assistant' ORDER BY ts",
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
        contents = [m["content"] for m in assistant_msgs]
        # Codex #8 + Bug 2 follow-up: exactly TWO assistant messages
        # are now expected:
        # 1. The planner's synthesis ("I sent the email. Done.")
        # 2. The action receipt with the structured details
        # The OLD bug was THREE: synthesis + resolution + (no receipt then).
        # The current contract is ZERO duplicates (no canned 'sent the email
        # to X with subject Y' resolution) PLUS the new receipt.
        assert len(assistant_msgs) == 2, (
            f"expected planner synthesis + action receipt; got {len(assistant_msgs)}: {contents}"
        )
        # First message is the planner's synthesis (NOT the canned resolution)
        assert "I sent the email. Done." in contents[0]
        # Second message is the action receipt with structured details
        assert "Sent email" in contents[1]
        # Recipient surfaced in the receipt body
        assert "x@y.com" in contents[1]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
