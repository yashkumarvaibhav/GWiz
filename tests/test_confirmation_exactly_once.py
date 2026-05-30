"""Fix-2 test: confirmation approve/edit/cancel must be exactly-once
under concurrent requests.

Codex blocker #2. The bug was: two concurrent /approve calls both pass
the "status == 'pending'" check before either updates the row, so both
execute the real mutation (duplicate email send, duplicate calendar
invite, etc.).

The fix: claim_pending_confirmation() does an atomic UPDATE conditional
on current status. Only the request whose UPDATE affected 1 row may
proceed; the other gets HTTP 409.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.config.config import get_settings
from backend.persistence.db import (
    claim_pending_confirmation,
    connect,
    initialize_database,
)


@pytest.fixture
def temp_db(monkeypatch: pytest.MonkeyPatch) -> Path:
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "fix2.db"
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "database_path", db_path, raising=True)
    initialize_database()
    yield db_path
    get_settings.cache_clear()


def _seed_pending_conf(
    conf_id: str = "conf_test",
    *,
    argv: list[str] | None = None,
    preview: dict | None = None,
) -> None:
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
            """
            INSERT INTO confirmations (id, chat_session_id, user_id, argv_json,
                preview_json, risk_class, status, created_at)
            VALUES (?, 's1', 'u1', ?, ?, 'mutation', 'pending', ?)
            """,
            (
                conf_id,
                json.dumps(argv if argv is not None else []),
                json.dumps(preview if preview is not None else {}),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _get_status(conf_id: str) -> str:
    conn = connect()
    try:
        row = conn.execute(
            "SELECT status FROM confirmations WHERE id = ?", (conf_id,)
        ).fetchone()
    finally:
        conn.close()
    return row["status"] if row else ""


# ---------------------------------------------------------------------------
# Unit: single claim succeeds, second claim returns False
# ---------------------------------------------------------------------------


def test_first_claim_succeeds(temp_db: Path) -> None:
    _seed_pending_conf()
    assert claim_pending_confirmation("conf_test") is True
    assert _get_status("conf_test") == "approving"


def test_second_claim_returns_false(temp_db: Path) -> None:
    _seed_pending_conf()
    assert claim_pending_confirmation("conf_test") is True
    # Second call must not win — status is no longer pending
    assert claim_pending_confirmation("conf_test") is False
    # Status unchanged from first claim
    assert _get_status("conf_test") == "approving"


def test_claim_with_cancel_intermediate_status(temp_db: Path) -> None:
    _seed_pending_conf()
    assert claim_pending_confirmation("conf_test", intermediate_status="denying") is True
    assert _get_status("conf_test") == "denying"


def test_claim_on_missing_confirmation_returns_false(temp_db: Path) -> None:
    _seed_pending_conf()
    assert claim_pending_confirmation("conf_does_not_exist") is False


# ---------------------------------------------------------------------------
# Concurrency: 10 threads race to claim the same conf — exactly 1 wins
# ---------------------------------------------------------------------------


def test_concurrent_claims_exactly_one_wins(temp_db: Path) -> None:
    _seed_pending_conf()
    wins: list[bool] = []
    lock = threading.Lock()
    barrier = threading.Barrier(10)

    def attempt() -> None:
        # All threads sync at the barrier so they all hit the UPDATE
        # at roughly the same instant.
        barrier.wait(timeout=5)
        result = claim_pending_confirmation("conf_test")
        with lock:
            wins.append(result)

    threads = [threading.Thread(target=attempt) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    # Exactly one True in the wins list
    assert wins.count(True) == 1, (
        f"expected exactly 1 winning claim under concurrent access, got "
        f"{wins.count(True)} (out of {len(wins)} attempts). Wins: {wins}"
    )
    # The other 9 must be False — no exceptions, no silent passes
    assert wins.count(False) == 9


# ---------------------------------------------------------------------------
# Integration: the HTTP endpoint returns 409 to the loser
# ---------------------------------------------------------------------------


def test_http_approve_returns_409_on_second_concurrent_request(
    temp_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The approve endpoint must surface 409 to a request that races and
    loses the CAS, instead of silently re-executing the mutation."""
    from fastapi.testclient import TestClient
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app

    _seed_pending_conf("conf_race")

    # First "claim" via the helper directly (simulating an in-flight
    # approve that's already executed the CAS but not yet finalized).
    assert claim_pending_confirmation("conf_race") is True

    def _user() -> CurrentUser:
        return CurrentUser(session_id="ws", id="u1", email="u1@x.x", scopes=[])

    app.dependency_overrides[get_current_user] = _user
    try:
        client = TestClient(app)
        # The endpoint's _require_pending_confirmation will see status
        # == 'approving' (not 'pending') and raise 409 there first.
        # Either way, the contract is: a second approve attempt CANNOT
        # cause the mutation to fire again.
        resp = client.post("/confirmations/conf_race/approve")
        assert resp.status_code == 409, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_http_approve_validation_failure_restores_pending(temp_db: Path) -> None:
    from fastapi.testclient import TestClient
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app

    _seed_pending_conf(
        "conf_invalid_approve",
        preview={
            "kind": "gmail.send",
            "to": ["not-an-email"],
            "grounded_recipients": ["not-an-email"],
            "subject": "x",
            "body": "hi",
        },
    )

    def _user() -> CurrentUser:
        return CurrentUser(session_id="ws", id="u1", email="u1@x.x", scopes=[])

    app.dependency_overrides[get_current_user] = _user
    try:
        client = TestClient(app)
        resp = client.post("/confirmations/conf_invalid_approve/approve")
        assert resp.status_code == 400, resp.text
        assert _get_status("conf_invalid_approve") == "pending"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_http_edit_validation_failure_restores_pending(temp_db: Path) -> None:
    from fastapi.testclient import TestClient
    from backend.dependencies import CurrentUser, get_current_user
    from backend.main import app

    _seed_pending_conf(
        "conf_invalid_edit",
        preview={
            "kind": "gmail.send",
            "to": [],
            "grounded_recipients": [],
            "subject": "x",
            "body": "hi",
        },
    )

    def _user() -> CurrentUser:
        return CurrentUser(session_id="ws", id="u1", email="u1@x.x", scopes=[])

    app.dependency_overrides[get_current_user] = _user
    try:
        client = TestClient(app)
        resp = client.post("/confirmations/conf_invalid_edit/edit", json={"to": ["anjali"]})
        assert resp.status_code == 400, resp.text
        assert _get_status("conf_invalid_edit") == "pending"
    finally:
        app.dependency_overrides.pop(get_current_user, None)
