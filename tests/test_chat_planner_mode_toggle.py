"""End-to-end tests for the CHAT_PLANNER_MODE toggle.

Phase 7 M2.4. Verifies:
- Default chat_planner_mode is 'off' — handle_chat_turn is called,
  planner.process_turn is NOT called, no planner_runs row created.
- With chat_planner_mode='on' — planner.process_turn IS called, a
  planner_runs row exists for the user_message_id, the row ends in
  'completed' status with reason=bypassed (M2's always-bypass).
- Per-session RLock is acquired BEFORE persistence (Codex nit 2):
  while one request holds the lock, a second request to the same
  session blocks until the first completes.
- Different sessions don't block each other.

The two TurnResult contracts are identical (both pure returns), so
existing /sessions/{sid}/messages tests in test_chat_m6.py continue
to pass under both modes — the user-visible behavior is the same
during M2 (planner always bypasses).
"""

from __future__ import annotations

from contextlib import contextmanager
import tempfile
import threading
import time
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.agents import planner as planner_module
from backend.agents.saver import _reset_for_tests as reset_saver
from backend.agents.saver import setup_saver
from backend.chat_engine import TurnResult
from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database
from backend.persistence.planner_runs import (
    create_planner_run,
    get_planner_run,
    list_runs_for_session,
    update_status,
)


@pytest.fixture
def temp_db_and_saver(monkeypatch: pytest.MonkeyPatch):
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "toggle_test.db"
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    initialize_database()
    reset_saver()
    setup_saver()
    planner_module._reset_for_tests()
    # Default planner provider to None for these tests — otherwise the M3.3
    # decompose_classify node would hit a real Gemini API call when
    # GEMINI_API_KEY is configured in .env. The None-provider safe default
    # always returns bypass=True, which is what these tests expect.
    import backend.agents.planner_graph as planner_graph_module
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: None)
    yield settings
    planner_module._reset_for_tests()
    reset_saver()
    get_settings.cache_clear()


@pytest.fixture
def authed_session(temp_db_and_saver, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, str, str]:
    """Set up a logged-in user with one chat session and return
    (client, user_id, session_id)."""
    # Seed user + session directly in the DB
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("u_test", "sub", "u_test@x.x", "U", None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("sess_test", "u_test", "Test", now, now),
        )
        conn.commit()
    finally:
        conn.close()

    # Bypass auth dependency by overriding get_current_user
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app

    def fake_current_user() -> CurrentUser:
        return CurrentUser(session_id="web_sess_test", id="u_test", email="u_test@x.x", scopes=[])

    app.dependency_overrides[get_current_user] = fake_current_user
    client = TestClient(app)
    yield client, "u_test", "sess_test"
    app.dependency_overrides.pop(get_current_user, None)


def _stub_simple_loop(monkeypatch: pytest.MonkeyPatch, content: str = "stubbed"):
    """Patch BOTH the simple-loop import and the one inside planner.py.
    Tracks which path was used."""
    call_log = {"simple_loop_calls": 0, "planner_internal_calls": 0}

    def stub_handle_chat_turn(**kwargs):
        # Distinguish based on call origin: planner.process_turn delegates
        # to handle_chat_turn for bypass+fallback. We can't easily tell
        # the two apart without inspecting the stack, so just count.
        call_log["simple_loop_calls"] += 1
        return TurnResult(assistant_content=content, tool_calls=[])

    import backend.api.sessions as sessions_module
    monkeypatch.setattr(sessions_module, "handle_chat_turn", stub_handle_chat_turn)
    monkeypatch.setattr(planner_module, "handle_chat_turn", stub_handle_chat_turn)
    return call_log


def _seed_pending_clarification(
    *,
    session_id: str,
    user_id: str,
    run_id: str,
    clarification_id: str,
    pending_metadata: dict,
) -> None:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, session_id, "user", "original ambiguous request", now),
        )
        conn.commit()
    finally:
        conn.close()

    create_planner_run(
        run_id=run_id,
        user_id=user_id,
        chat_session_id=session_id,
        user_message_id=run_id,
    )
    update_status(
        run_id=run_id,
        next_status="interrupted_clarify",
        pending_kind="clarify",
        pending_clarification_id=clarification_id,
        metadata={"pending_clarification": pending_metadata},
    )


# ---------------------------------------------------------------------------
# Default-off: planner not invoked
# ---------------------------------------------------------------------------


def test_default_mode_uses_simple_loop_not_planner(
    authed_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, user_id, session_id = authed_session
    # Force off — the test should not depend on what the developer's
    # local .env happens to have CHAT_PLANNER_MODE set to.
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "off", raising=True)
    call_log = _stub_simple_loop(monkeypatch, content="simple-loop-was-here")

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"text": "hello"},
    )
    assert response.status_code == 200
    assert response.json()["assistant_message"]["content"] == "simple-loop-was-here"
    assert call_log["simple_loop_calls"] == 1

    # No planner_run row created
    runs = list_runs_for_session(session_id)
    assert runs == []


def test_assistant_preview_trace_metadata_is_hard_capped(
    authed_session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, user_id, session_id = authed_session
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "off", raising=True)
    monkeypatch.setenv("TRACE_CONTENT", "full")

    import backend.api.sessions as sessions_module

    long_response = "A" * 1200
    monkeypatch.setattr(
        sessions_module,
        "handle_chat_turn",
        lambda **kwargs: TurnResult(assistant_content=long_response, tool_calls=[]),
    )

    captured_metadata: dict = {}

    class FakeSpan:
        def __init__(self) -> None:
            self.metadata: dict = {}

    @contextmanager
    def fake_turn_span(**kwargs):
        span = FakeSpan()
        yield span
        captured_metadata.update(span.metadata)

    monkeypatch.setattr(sessions_module, "turn_span", fake_turn_span)

    response = client.post(f"/sessions/{session_id}/messages", json={"text": "hello"})

    assert response.status_code == 200, response.text
    assert captured_metadata["assistant_preview"] == "A" * 800


# ---------------------------------------------------------------------------
# Planner-on: process_turn invoked, run row created
# ---------------------------------------------------------------------------


def test_planner_mode_on_creates_planner_run(
    authed_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, user_id, session_id = authed_session
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "on", raising=True)
    call_log = _stub_simple_loop(monkeypatch, content="from-bypass-via-planner")

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"text": "trivial prompt"},
    )
    assert response.status_code == 200
    assert response.json()["assistant_message"]["content"] == "from-bypass-via-planner"

    runs = list_runs_for_session(session_id)
    assert len(runs) == 1
    run = runs[0]
    # M2.2 always bypasses → run is completed with reason=bypassed
    assert run["status"] == "completed"
    assert run["metadata_json"] and "bypassed" in run["metadata_json"]

    # handle_chat_turn was called once (by planner's bypass path).
    # The api-sessions handle_chat_turn import was patched to the same
    # stub, so the counter rises by 1 regardless of which import was used.
    assert call_log["simple_loop_calls"] == 1


def test_planner_mode_on_thread_id_format(
    authed_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, user_id, session_id = authed_session
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "on", raising=True)
    _stub_simple_loop(monkeypatch)

    response = client.post(f"/sessions/{session_id}/messages", json={"text": "x"})
    user_msg_id = response.json()["user_message"]["id"]

    run = get_planner_run(user_msg_id)
    assert run is not None
    assert run["thread_id"] == f"{session_id}:{user_msg_id}"


def test_chat_input_resume_validates_and_persists_clarification_answer(
    authed_session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Typing into the main chat box can answer a free-text clarification,
    but it must use the same server-side validation and transcript metadata
    as the dedicated clarification endpoint."""
    client, user_id, session_id = authed_session
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "on", raising=True)
    _seed_pending_clarification(
        session_id=session_id,
        user_id=user_id,
        run_id="msg_pending_free",
        clarification_id="clar_free",
        pending_metadata={
            "clarification_id": "clar_free",
            "kind": "free_text",
            "option_ids": [],
            "free_text_allowed": True,
            "validation": {},
        },
    )

    captured: dict = {}

    def fake_resume(**kwargs):
        captured.update(kwargs)
        return TurnResult(assistant_content="resumed via chat answer", tool_calls=[])

    monkeypatch.setattr(planner_module, "resume_with_clarification_answer", fake_resume)
    monkeypatch.setattr(
        planner_module,
        "process_turn",
        lambda **kwargs: pytest.fail("fresh planner turn should not run for a valid answer"),
    )

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"text": "Vaibhav Tripathi"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["assistant_message"]["content"] == "resumed via chat answer"
    assert captured["planner_run_id"] == "msg_pending_free"
    assert captured["answer"]["free_text"] == "Vaibhav Tripathi"

    metadata = json.loads(body["user_message"]["metadata_json"])
    assert metadata["_clarification_answer_for"] == "clar_free"
    assert metadata["free_text"] == "Vaibhav Tripathi"


def test_chat_input_does_not_bypass_option_only_clarification_validation(
    authed_session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If chat text is not a valid answer for the pending clarification,
    it must be handled as a fresh turn instead of bypassing the option
    allowlist/danger rules."""
    client, user_id, session_id = authed_session
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "on", raising=True)
    _seed_pending_clarification(
        session_id=session_id,
        user_id=user_id,
        run_id="msg_pending_choice",
        clarification_id="clar_choice",
        pending_metadata={
            "clarification_id": "clar_choice",
            "kind": "single_choice",
            "option_ids": ["known-option"],
            "free_text_allowed": False,
            "validation": {},
        },
    )

    monkeypatch.setattr(
        planner_module,
        "resume_with_clarification_answer",
        lambda **kwargs: pytest.fail("invalid chat text must not resume the pending clarification"),
    )

    captured: dict = {}

    def fake_process_turn(**kwargs):
        captured.update(kwargs)
        return TurnResult(assistant_content="fresh turn", tool_calls=[])

    monkeypatch.setattr(planner_module, "process_turn", fake_process_turn)

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"text": "some unlisted answer"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["content"] == "fresh turn"
    assert captured["prompt"] == "some unlisted answer"


# ---------------------------------------------------------------------------
# Per-session lock semantics
# ---------------------------------------------------------------------------


def test_session_lock_wrapper_is_weakrefable_and_reentrant() -> None:
    """The session lock cache stores weak values, so the cached object must
    support weak references while still behaving like an RLock context manager."""
    import weakref

    from backend.api.session_locks import get_session_lock

    first = get_session_lock("weakref-contract")
    second = get_session_lock("weakref-contract")

    assert weakref.ref(first)() is first
    assert first is second
    with first:
        with second:
            pass


def test_post_message_lookup_waits_for_session_lock(
    authed_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session existence check must be inside the same lock as transcript
    writes, otherwise DELETE can race between lookup and append_message."""
    client, user_id, session_id = authed_session
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "off", raising=True)

    import backend.api.sessions as sessions_module
    from backend.api.session_locks import get_session_lock

    original_get_chat_session = sessions_module.get_chat_session
    lookup_started = threading.Event()

    def spy_get_chat_session(*args, **kwargs):
        lookup_started.set()
        return original_get_chat_session(*args, **kwargs)

    monkeypatch.setattr(sessions_module, "get_chat_session", spy_get_chat_session)
    monkeypatch.setattr(
        sessions_module,
        "handle_chat_turn",
        lambda **kwargs: TurnResult(assistant_content="ok", tool_calls=[]),
    )

    request_started = threading.Event()
    result: dict[str, int] = {}

    def post_one() -> None:
        request_started.set()
        response = client.post(f"/sessions/{session_id}/messages", json={"text": "x"})
        result["status_code"] = response.status_code

    lock = get_session_lock(session_id)
    with lock:
        thread = threading.Thread(target=post_one)
        thread.start()
        assert request_started.wait(timeout=1.0)
        assert not lookup_started.wait(timeout=0.1)

    thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert lookup_started.is_set()
    assert result["status_code"] == 200


def test_delete_session_waits_for_session_lock(authed_session) -> None:
    """Session deletion shares the transcript mutation lock so it cannot race
    with message append/resume endpoints."""
    client, user_id, session_id = authed_session

    from backend.api.session_locks import get_session_lock

    request_started = threading.Event()
    result: dict[str, int] = {}

    def delete_one() -> None:
        request_started.set()
        response = client.delete(f"/sessions/{session_id}")
        result["status_code"] = response.status_code

    lock = get_session_lock(session_id)
    with lock:
        thread = threading.Thread(target=delete_one)
        thread.start()
        assert request_started.wait(timeout=1.0)
        time.sleep(0.1)
        assert "status_code" not in result

    thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert result["status_code"] == 204


def test_per_session_lock_serializes_concurrent_posts_same_session(
    authed_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two concurrent POSTs to the same session must serialize. We model
    this by patching handle_chat_turn with a slow stub; if the lock works,
    the second request waits for the first to finish."""
    client, user_id, session_id = authed_session
    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "off", raising=True)

    start_times: list[float] = []
    end_times: list[float] = []
    barrier = threading.Lock()

    def slow_handle_chat_turn(**kwargs):
        with barrier:
            start_times.append(time.monotonic())
        # Hold for 100ms so the second request must wait
        time.sleep(0.1)
        with barrier:
            end_times.append(time.monotonic())
        return TurnResult(assistant_content="slow", tool_calls=[])

    import backend.api.sessions as sessions_module
    monkeypatch.setattr(sessions_module, "handle_chat_turn", slow_handle_chat_turn)

    results: list = []

    def post_one():
        r = client.post(f"/sessions/{session_id}/messages", json={"text": "x"})
        results.append(r.status_code)

    t1 = threading.Thread(target=post_one)
    t2 = threading.Thread(target=post_one)
    t1.start()
    t2.start()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    assert results == [200, 200]
    # Strict serialization: second start must be >= first end.
    assert len(start_times) == 2 and len(end_times) == 2
    # Sort to handle whichever thread arrived first
    starts_sorted = sorted(start_times)
    ends_sorted = sorted(end_times)
    assert starts_sorted[1] >= ends_sorted[0] - 0.005, (
        f"second request started at {starts_sorted[1]} before first ended at {ends_sorted[0]} "
        "— per-session lock did not serialize them"
    )


def test_different_sessions_do_not_block_each_other(
    authed_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two POSTs to DIFFERENT sessions should run in parallel."""
    client, user_id, session_id = authed_session
    # Add a second session for the same user
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("sess_test_b", "u_test", "B", now, now),
        )
        conn.commit()
    finally:
        conn.close()

    settings = get_settings()
    monkeypatch.setattr(settings, "chat_planner_mode", "off", raising=True)

    start_times: dict[str, float] = {}
    end_times: dict[str, float] = {}

    def slow_handle_chat_turn(**kwargs):
        sid = kwargs.get("user_message", "")
        start_times[sid] = time.monotonic()
        time.sleep(0.1)
        end_times[sid] = time.monotonic()
        return TurnResult(assistant_content="slow", tool_calls=[])

    import backend.api.sessions as sessions_module
    monkeypatch.setattr(sessions_module, "handle_chat_turn", slow_handle_chat_turn)

    results: list = []

    def post_to(sid: str, marker: str):
        r = client.post(f"/sessions/{sid}/messages", json={"text": marker})
        results.append((sid, r.status_code))

    t1 = threading.Thread(target=post_to, args=(session_id, "session_a"))
    t2 = threading.Thread(target=post_to, args=("sess_test_b", "session_b"))
    t1.start()
    t2.start()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    # Both completed
    assert len(results) == 2

    # Sessions ran in parallel: total wall time < sum of individual.
    assert "session_a" in start_times and "session_b" in start_times
    assert "session_a" in end_times and "session_b" in end_times
    a_started, b_started = start_times["session_a"], start_times["session_b"]
    # Time between the two starts < the sleep duration → parallel
    parallel_gap = abs(a_started - b_started)
    assert parallel_gap < 0.05, (
        f"Different sessions blocked each other: gap between starts was {parallel_gap}s"
    )
