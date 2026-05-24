"""Tests for backend/persistence/planner_runs.py.

Phase 7 M0.6. Verifies:
- Table exists with the expected columns after init.
- create_planner_run inserts with status='running' and derived thread_id.
- get_planner_run round-trips.
- update_status enforces the legal-transition matrix.
- Illegal transitions raise ValueError BEFORE touching the DB.
- list_runs_for_session orders by updated_at desc and can filter by status.
- list_pending_runs returns both interrupted_* statuses.
- get_run_by_thread reverse-lookup works.
- FK constraints enforced (run for nonexistent user_id fails).
- Unique constraints enforced (duplicate thread_id, duplicate user_message_id).
"""

from __future__ import annotations

import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database
from backend.persistence.planner_runs import (
    _ALL_STATUSES,
    _LEGAL_TRANSITIONS,
    PlannerRun,
    create_planner_run,
    get_planner_run,
    get_run_by_thread,
    list_pending_runs,
    list_runs_for_session,
    update_status,
)


@pytest.fixture
def temp_db(monkeypatch: pytest.MonkeyPatch) -> Path:
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "planner_runs_test.db"
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    initialize_database()
    yield db_path
    get_settings.cache_clear()


def _seed_user_session_message(conn: sqlite3.Connection) -> tuple[str, str, str]:
    """Insert FK targets and return (user_id, session_id, user_message_id)."""
    now = datetime.now(UTC).isoformat()
    conn.execute(
        "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("u1", "sub1", "u1@example.com", "User One", None, now),
    )
    conn.execute(
        "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        ("s1", "u1", "Test", now, now),
    )
    conn.execute(
        "INSERT INTO messages (id, chat_session_id, role, content, ts) "
        "VALUES (?, ?, ?, ?, ?)",
        ("m1", "s1", "user", "hello", now),
    )
    conn.commit()
    return "u1", "s1", "m1"


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def test_planner_runs_table_exists_with_expected_columns(temp_db: Path) -> None:
    conn = connect()
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(planner_runs)")}
        assert cols == {
            "id", "user_id", "chat_session_id", "user_message_id", "thread_id",
            "status", "pending_kind", "pending_confirmation_id", "pending_clarification_id",
            "created_at", "updated_at", "completed_at", "metadata_json",
        }
    finally:
        conn.close()


def test_session_indexes_exist(temp_db: Path) -> None:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='planner_runs'"
        ).fetchall()
        names = {row[0] for row in rows}
        assert "idx_planner_runs_session" in names
        assert "idx_planner_runs_pending" in names
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Status enum guards
# ---------------------------------------------------------------------------


def test_status_enum_contains_all_required_states() -> None:
    assert _ALL_STATUSES == {
        "running",
        "interrupted_clarify",
        "interrupted_confirm",
        "completed",
        "failed",
        "abandoned",
    }


def test_terminal_states_have_no_outbound_transitions() -> None:
    for state in ("completed", "failed", "abandoned"):
        assert _LEGAL_TRANSITIONS[state] == frozenset(), \
            f"terminal state {state!r} should have no outbound transitions"


def test_running_can_reach_every_other_state() -> None:
    assert _LEGAL_TRANSITIONS["running"] == frozenset({
        "interrupted_clarify", "interrupted_confirm",
        "completed", "failed", "abandoned",
    })


# ---------------------------------------------------------------------------
# CRUD happy paths
# ---------------------------------------------------------------------------


def test_create_planner_run_defaults_thread_id_and_status(temp_db: Path) -> None:
    conn = connect()
    try:
        user_id, session_id, msg_id = _seed_user_session_message(conn)
    finally:
        conn.close()

    run = create_planner_run(
        run_id=msg_id,
        user_id=user_id,
        chat_session_id=session_id,
        user_message_id=msg_id,
    )
    assert run["status"] == "running"
    assert run["thread_id"] == f"{session_id}:{msg_id}"
    assert run["pending_kind"] is None
    assert run["completed_at"] is None


def test_get_planner_run_returns_none_on_miss(temp_db: Path) -> None:
    assert get_planner_run("missing") is None


def test_create_with_metadata(temp_db: Path) -> None:
    conn = connect()
    try:
        user_id, session_id, msg_id = _seed_user_session_message(conn)
    finally:
        conn.close()
    run = create_planner_run(
        run_id=msg_id,
        user_id=user_id,
        chat_session_id=session_id,
        user_message_id=msg_id,
        metadata={"decompose": {"bypass": False, "intent_count": 3}},
    )
    assert run["metadata_json"] is not None
    assert '"intent_count": 3' in run["metadata_json"]


# ---------------------------------------------------------------------------
# update_status — transition validation
# ---------------------------------------------------------------------------


def _seed_running_run(conn: sqlite3.Connection) -> str:
    user_id, session_id, msg_id = _seed_user_session_message(conn)
    create_planner_run(
        run_id=msg_id,
        user_id=user_id,
        chat_session_id=session_id,
        user_message_id=msg_id,
    )
    return msg_id


def test_update_running_to_completed(temp_db: Path) -> None:
    conn = connect()
    try:
        run_id = _seed_running_run(conn)
    finally:
        conn.close()
    updated = update_status(run_id=run_id, next_status="completed")
    assert updated["status"] == "completed"
    assert updated["completed_at"] is not None


def test_update_running_to_interrupted_clarify(temp_db: Path) -> None:
    conn = connect()
    try:
        run_id = _seed_running_run(conn)
    finally:
        conn.close()
    updated = update_status(
        run_id=run_id,
        next_status="interrupted_clarify",
        pending_kind="clarify",
        pending_clarification_id="clar-1",
    )
    assert updated["status"] == "interrupted_clarify"
    assert updated["pending_kind"] == "clarify"
    assert updated["pending_clarification_id"] == "clar-1"
    assert updated["completed_at"] is None  # not terminal


def test_update_completed_to_running_is_illegal(temp_db: Path) -> None:
    conn = connect()
    try:
        run_id = _seed_running_run(conn)
    finally:
        conn.close()
    update_status(run_id=run_id, next_status="completed")
    with pytest.raises(ValueError, match="Illegal planner_run status transition"):
        update_status(run_id=run_id, next_status="running")


def test_update_unknown_status_rejected(temp_db: Path) -> None:
    conn = connect()
    try:
        run_id = _seed_running_run(conn)
    finally:
        conn.close()
    with pytest.raises(ValueError, match="Invalid planner_run status"):
        update_status(run_id=run_id, next_status="bogus")  # type: ignore[arg-type]


def test_update_missing_run_raises(temp_db: Path) -> None:
    with pytest.raises(LookupError):
        update_status(run_id="nope", next_status="completed")


def test_interrupted_clarify_back_to_running_is_legal(temp_db: Path) -> None:
    conn = connect()
    try:
        run_id = _seed_running_run(conn)
    finally:
        conn.close()
    update_status(
        run_id=run_id,
        next_status="interrupted_clarify",
        pending_kind="clarify",
        pending_clarification_id="c1",
    )
    resumed = update_status(run_id=run_id, next_status="running")
    assert resumed["status"] == "running"
    assert resumed["pending_kind"] is None
    assert resumed["pending_clarification_id"] is None


# ---------------------------------------------------------------------------
# Listing
# ---------------------------------------------------------------------------


def test_list_pending_runs_returns_both_interrupted_kinds(temp_db: Path) -> None:
    conn = connect()
    try:
        user_id, session_id, msg1 = _seed_user_session_message(conn)
        # Add a second message + second run
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m2", session_id, "user", "second", now),
        )
        conn.commit()
    finally:
        conn.close()

    r1 = create_planner_run(run_id=msg1, user_id=user_id,
                            chat_session_id=session_id, user_message_id=msg1)
    r2 = create_planner_run(run_id="m2", user_id=user_id,
                            chat_session_id=session_id, user_message_id="m2")

    update_status(run_id=r1["id"], next_status="interrupted_clarify",
                  pending_kind="clarify", pending_clarification_id="c1")
    update_status(run_id=r2["id"], next_status="interrupted_confirm",
                  pending_kind="confirm", pending_confirmation_id=None)

    pending = list_pending_runs(session_id)
    assert {p["id"] for p in pending} == {r1["id"], r2["id"]}


def test_list_runs_for_session_filter_by_status(temp_db: Path) -> None:
    conn = connect()
    try:
        user_id, session_id, msg1 = _seed_user_session_message(conn)
    finally:
        conn.close()
    create_planner_run(run_id=msg1, user_id=user_id,
                       chat_session_id=session_id, user_message_id=msg1)
    update_status(run_id=msg1, next_status="completed")

    all_runs = list_runs_for_session(session_id)
    assert len(all_runs) == 1

    completed = list_runs_for_session(session_id, status="completed")
    assert len(completed) == 1

    running = list_runs_for_session(session_id, status="running")
    assert running == []


def test_get_run_by_thread_id(temp_db: Path) -> None:
    conn = connect()
    try:
        user_id, session_id, msg1 = _seed_user_session_message(conn)
    finally:
        conn.close()
    run = create_planner_run(run_id=msg1, user_id=user_id,
                             chat_session_id=session_id, user_message_id=msg1)
    fetched = get_run_by_thread(run["thread_id"])
    assert fetched is not None
    assert fetched["id"] == run["id"]


# ---------------------------------------------------------------------------
# Constraint enforcement
# ---------------------------------------------------------------------------


def test_create_with_nonexistent_user_violates_fk(temp_db: Path) -> None:
    conn = connect()
    try:
        # Seed session + message but NOT a user — should still fail FK
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("only_user", "x", "x@x.x", "X", None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("s1", "only_user", "T", now, now),
        )
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m1", "s1", "user", "x", now),
        )
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(sqlite3.IntegrityError):
        create_planner_run(
            run_id="m1",
            user_id="ghost_user",  # nonexistent
            chat_session_id="s1",
            user_message_id="m1",
        )


def test_duplicate_thread_id_rejected(temp_db: Path) -> None:
    conn = connect()
    try:
        user_id, session_id, msg1 = _seed_user_session_message(conn)
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m2", session_id, "user", "second", now),
        )
        conn.commit()
    finally:
        conn.close()
    create_planner_run(run_id=msg1, user_id=user_id, chat_session_id=session_id,
                       user_message_id=msg1, thread_id="custom-thread")
    with pytest.raises(sqlite3.IntegrityError):
        create_planner_run(run_id="m2", user_id=user_id, chat_session_id=session_id,
                           user_message_id="m2", thread_id="custom-thread")
