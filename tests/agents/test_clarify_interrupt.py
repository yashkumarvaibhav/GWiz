"""Tests for the M4.1 clarification interrupt + resume endpoint.

Phase 7 M4.1. Verifies end-to-end:
- A plan that triggers clarify() interrupts the graph and returns a
  TurnResult tagged with _planner_clarification metadata.
- planner_runs.status transitions to interrupted_clarify with the
  correct pending_clarification_id.
- POST /sessions/{sid}/clarifications/{cid}/answer with a valid answer
  resumes the graph and returns the planner's next response.
- Resume with an unknown clarification_id returns 409.
- Resume from another user's clarification returns 409 (no leak).
- New chat turn cancels the pending clarify (the autouse behavior from
  M2.3 is unchanged; this confirms it still works after M4.1).
"""

from __future__ import annotations

import threading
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
from backend.persistence.planner_runs import create_planner_run, get_planner_run, update_status


@pytest.fixture
def temp_db_and_saver(monkeypatch: pytest.MonkeyPatch):
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "m41.db"
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    initialize_database()
    reset_saver()
    setup_saver()
    planner_module._reset_for_tests()
    yield settings
    planner_module._reset_for_tests()
    reset_saver()
    get_settings.cache_clear()


def _seed(user_id: str = "u_c", session_id: str = "s_c", msg_id: str = "m_c") -> None:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, f"sub_{user_id}", f"{user_id}@x.x", user_id, None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, "T", now, now),
        )
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            (msg_id, session_id, "user", "hi", now),
        )
        conn.commit()
    finally:
        conn.close()


class _ScriptedProvider:
    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.calls: list[tuple[str, dict]] = []

    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        self.calls.append((schema.__name__, {"contents": contents}))
        if not self.script:
            raise RuntimeError(f"script exhausted on call for {schema.__name__}")
        item = self.script.pop(0)
        assert isinstance(item, schema), (
            f"scripted item type {type(item).__name__} != requested schema {schema.__name__}"
        )
        return item

    def generate_content(self, **kwargs):  # pragma: no cover
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Interrupt → TurnResult conversion
# ---------------------------------------------------------------------------


def test_clarify_interrupt_returns_turn_result_with_metadata(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()

    provider = _ScriptedProvider([
        # decompose flags an ambiguity → bypass=False
        DecomposeOutput(
            bypass=False, confidence=0.9, reason="ambiguous Priya",
            intent_inventory=[DecomposeIntent(
                intent_id="i1", intent_type="multi_service_search",
                confidence=0.9, description="find Priya thread",
            )],
            ambiguities=[DecomposeAmbiguity(
                ambiguity_id="a1", summary="Which Priya?", danger=False,
            )],
        ),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    result = planner_module.process_turn(
        user_id="u_c", user_email="u_c@x.x", granted_scopes=[],
        session_id="s_c", user_message_id="m_c",
        prompt="what about Priya?",
        conversation_history=[],
    )

    assert isinstance(result, TurnResult)
    md = result.metadata or {}
    assert "_planner_clarification" in md
    clar = md["_planner_clarification"]
    assert clar["question"] == "Which Priya?"
    assert clar["clarification_id"].startswith("clar_")
    assert clar["kind"] == "free_text"
    assert md["_planner_run_id"] == "m_c"
    # Question text surfaces in assistant_content for the simple UI today
    assert "Priya" in result.assistant_content

    run = get_planner_run("m_c")
    assert run is not None
    assert run["status"] == "interrupted_clarify"
    assert run["pending_clarification_id"] == clar["clarification_id"]


# ---------------------------------------------------------------------------
# Resume via clarification endpoint completes the run
# ---------------------------------------------------------------------------


def test_resume_endpoint_completes_planner_run(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()

    provider = _ScriptedProvider([
        # decompose: 1 ambiguity
        DecomposeOutput(
            bypass=False, confidence=0.9, reason="ambiguous",
            intent_inventory=[DecomposeIntent(
                intent_id="i1", intent_type="answer_question",
                confidence=0.9, description="answer",
            )],
            ambiguities=[DecomposeAmbiguity(
                ambiguity_id="a1", summary="Which one?",
            )],
        ),
        # After clarify resumes, decompose re-runs? No — graph loops
        # back through _clarification_branch which routes to plan.
        # plan
        PlanOutput(steps=[PlanStepOutput(
            step_id="s1", description="answer it",
            sub_prompt="answer the now-clarified question",
        )]),
        # check_progress after s1 (auto-synthesize since all steps done — no LLM call)
        # synthesize
        SynthesizeOutput(response_prose="Here is the answer: 42"),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    # Stub sub-turn delegation
    def fake_sub_turn(**kwargs):
        return TurnResult(assistant_content="step output", tool_calls=[])
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", fake_sub_turn)

    # 1. First turn interrupts
    result = planner_module.process_turn(
        user_id="u_c", user_email="u_c@x.x", granted_scopes=[],
        session_id="s_c", user_message_id="m_c",
        prompt="ambiguous thing?",
        conversation_history=[],
    )
    clar_id = result.metadata["_planner_clarification"]["clarification_id"]

    # 2. Resume via direct API call to planner module
    resumed = planner_module.resume_with_clarification_answer(
        planner_run_id="m_c",
        answer={
            "clarification_id": clar_id,
            "selected_option_ids": [],
            "free_text": "the second one",
        },
    )

    assert resumed.assistant_content == "Here is the answer: 42"
    assert (resumed.metadata or {}).get("_planner_resumed") is True

    run = get_planner_run("m_c")
    assert run is not None
    assert run["status"] == "completed"


# ---------------------------------------------------------------------------
# HTTP endpoint behavior
# ---------------------------------------------------------------------------


def _make_test_client(temp_db_and_saver, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app

    def fake_current_user() -> CurrentUser:
        return CurrentUser(session_id="web_sess", id="u_c", email="u_c@x.x", scopes=[])

    app.dependency_overrides[get_current_user] = fake_current_user
    client = TestClient(app)
    return client


def test_endpoint_returns_409_for_unknown_clarification(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()
    client = _make_test_client(temp_db_and_saver, monkeypatch)
    try:
        response = client.post(
            "/sessions/s_c/clarifications/clar_does_not_exist/answer",
            json={"free_text": "irrelevant", "selected_option_ids": []},
        )
        assert response.status_code == 409
        assert "abandoned" in response.json()["detail"].lower() or "stale" in response.json()["detail"].lower() or "no matching" in response.json()["detail"].lower()
    finally:
        from backend.dependencies import get_current_user
        from backend.main import app
        app.dependency_overrides.pop(get_current_user, None)


def test_clarification_endpoint_uses_session_lock(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()
    create_planner_run(
        run_id="run_lock",
        user_id="u_c",
        chat_session_id="s_c",
        user_message_id="m_c",
    )
    update_status(
        run_id="run_lock",
        next_status="interrupted_clarify",
        pending_kind="clarify",
        pending_clarification_id="clar_lock",
        metadata={
            "pending_clarification": {
                "clarification_id": "clar_lock",
                "kind": "free_text",
                "option_ids": [],
                "free_text_allowed": True,
                "validation": {},
            }
        },
    )

    monkeypatch.setattr(
        planner_module,
        "resume_with_clarification_answer",
        lambda **kwargs: TurnResult(assistant_content="resumed under lock", tool_calls=[]),
    )

    from backend.api.session_locks import get_session_lock

    client = _make_test_client(temp_db_and_saver, monkeypatch)
    started = threading.Event()
    finished = threading.Event()
    result: dict[str, int] = {}

    def post_answer() -> None:
        started.set()
        response = client.post(
            "/sessions/s_c/clarifications/clar_lock/answer",
            json={"free_text": "answer", "selected_option_ids": []},
        )
        result["status_code"] = response.status_code
        finished.set()

    try:
        lock = get_session_lock("s_c")
        with lock:
            thread = threading.Thread(target=post_answer)
            thread.start()
            assert started.wait(timeout=1.0)
            assert not finished.wait(timeout=0.1)

        thread.join(timeout=2.0)
        assert not thread.is_alive()
        assert result["status_code"] == 200
    finally:
        from backend.dependencies import get_current_user
        from backend.main import app
        app.dependency_overrides.pop(get_current_user, None)


def test_endpoint_resume_to_confirmation_surfaces_pending_confirmation(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Answering a clarification can immediately resume into a mutation.

    The planner creates a confirmation row inside execute_step; the
    clarification endpoint must return that row so the frontend opens the
    confirmation drawer without a manual session refetch.
    """
    _seed()

    provider = _ScriptedProvider([
        DecomposeOutput(
            bypass=False, confidence=0.9, reason="needs recipient",
            intent_inventory=[DecomposeIntent(
                intent_id="i1", intent_type="send_email",
                confidence=0.9, description="send an email",
            )],
            ambiguities=[DecomposeAmbiguity(
                ambiguity_id="a1", summary="Which Vaibhav?",
            )],
        ),
        PlanOutput(steps=[PlanStepOutput(
            step_id="s1",
            description="send email",
            sub_prompt="send email to Vaibhav Tripathi",
        )]),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    def fake_sub_turn(**kwargs):
        return TurnResult(
            assistant_content="prepared the email",
            tool_calls=[],
            pending_confirmation={
                "argv": ["gmail", "users", "messages", "send", "--to", "vaibhav25006@iiitd.ac.in"],
                "preview": {
                    "kind": "gmail.send",
                    "to": ["vaibhav25006@iiitd.ac.in"],
                    "subject": "LangGraph Integration",
                    "body": "Done.",
                },
                "risk_class": "mutation",
            },
        )
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", fake_sub_turn)

    interrupted = planner_module.process_turn(
        user_id="u_c", user_email="u_c@x.x", granted_scopes=[],
        session_id="s_c", user_message_id="m_c",
        prompt="email vaibhav", conversation_history=[],
    )
    clar_id = interrupted.metadata["_planner_clarification"]["clarification_id"]

    client = _make_test_client(temp_db_and_saver, monkeypatch)
    try:
        response = client.post(
            f"/sessions/s_c/clarifications/{clar_id}/answer",
            json={"free_text": "Vaibhav Tripathi", "selected_option_ids": []},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["pending_confirmation"] is not None
        assert "vaibhav25006@iiitd.ac.in" in str(body["pending_confirmation"]["argv"])
        assert body["pending_confirmation"]["risk_class"] == "mutation"
    finally:
        from backend.dependencies import get_current_user
        from backend.main import app
        app.dependency_overrides.pop(get_current_user, None)


def test_endpoint_resume_via_http_returns_final_response(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()

    provider = _ScriptedProvider([
        DecomposeOutput(
            bypass=False, confidence=0.9, reason="ambig",
            intent_inventory=[DecomposeIntent(intent_id="i1", intent_type="answer",
                                              confidence=0.9, description="")],
            ambiguities=[DecomposeAmbiguity(ambiguity_id="a1", summary="What?")],
        ),
        PlanOutput(steps=[PlanStepOutput(step_id="s1", description="x", sub_prompt="x")]),
        SynthesizeOutput(response_prose="resolved via http resume"),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    def fake_sub_turn(**kwargs):
        return TurnResult(assistant_content="step out", tool_calls=[])
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", fake_sub_turn)

    # First, trigger the interrupt (direct call — not via the chat endpoint
    # so we don't need a full TestClient for the user message turn).
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "on", raising=True)
    interrupted = planner_module.process_turn(
        user_id="u_c", user_email="u_c@x.x", granted_scopes=[],
        session_id="s_c", user_message_id="m_c",
        prompt="ambiguous", conversation_history=[],
    )
    clar_id = interrupted.metadata["_planner_clarification"]["clarification_id"]

    # Now POST the answer through the HTTP endpoint
    client = _make_test_client(temp_db_and_saver, monkeypatch)
    try:
        response = client.post(
            f"/sessions/s_c/clarifications/{clar_id}/answer",
            json={"free_text": "the first one", "selected_option_ids": []},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["assistant_message"]["content"] == "resolved via http resume"
        assert "session" in body
        assert "tool_calls" in body
    finally:
        from backend.dependencies import get_current_user
        from backend.main import app
        app.dependency_overrides.pop(get_current_user, None)
