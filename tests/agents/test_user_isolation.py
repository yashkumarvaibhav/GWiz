"""Cross-user isolation contract tests for the Phase 7 planner.

M4.4. Verifies the invariant I5 (per-user scope) is preserved by the
planner code path. The planner reads and writes memory, preferences,
planner_runs, confirmations, and graph checkpoints — all of these must
key on the authenticated user_id, with no cross-user leakage.

The corresponding cleanup work for AGENT_DEFAULT_USER is documentation-
level only (docstrings in core/memory.py and core/preferences.py): the
planner code path never imported or referenced the synthetic user. The
adapter remains in place strictly for the gated legacy /agent/* routes
behind WORKSPACE_AGENT_LEGACY_ENABLED.
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

import backend.agents.planner as planner_module
import backend.agents.planner_graph as planner_graph_module
from backend.agents.saver import _reset_for_tests as reset_saver
from backend.agents.saver import setup_saver
from backend.config.config import get_settings
from backend.persistence.db import (
    connect,
    get_or_create_confirmation_for_planner_step,
    initialize_database,
    list_memory_entries,
    upsert_memory_entry,
)
from backend.persistence.planner_runs import (
    create_planner_run,
    get_planner_run,
    list_runs_for_session,
)


@pytest.fixture
def temp_db_and_saver(monkeypatch: pytest.MonkeyPatch):
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "isolation.db"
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


def _seed_user(user_id: str, session_id: str, message_id: str) -> None:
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
            (message_id, session_id, "user", "hi", now),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# planner_runs isolation
# ---------------------------------------------------------------------------


def test_user_a_planner_runs_not_visible_to_user_b(temp_db_and_saver) -> None:
    _seed_user("user_a", "sess_a", "msg_a")
    _seed_user("user_b", "sess_b", "msg_b")

    create_planner_run(
        run_id="msg_a", user_id="user_a",
        chat_session_id="sess_a", user_message_id="msg_a",
    )
    create_planner_run(
        run_id="msg_b", user_id="user_b",
        chat_session_id="sess_b", user_message_id="msg_b",
    )

    a_runs = list_runs_for_session("sess_a")
    b_runs = list_runs_for_session("sess_b")
    assert len(a_runs) == 1
    assert len(b_runs) == 1
    assert a_runs[0]["user_id"] == "user_a"
    assert b_runs[0]["user_id"] == "user_b"

    # Cross-session listing must not bleed: user_a's session id should
    # only return user_a's runs.
    assert all(run["user_id"] == "user_a" for run in a_runs)
    assert all(run["user_id"] == "user_b" for run in b_runs)


# ---------------------------------------------------------------------------
# Memory isolation
# ---------------------------------------------------------------------------


def test_memory_writes_scoped_per_user(temp_db_and_saver) -> None:
    """The planner uses backend.persistence.db.upsert_memory_entry with
    the authenticated user_id (via handle_chat_turn → remember_fact).
    Writes from user_a's planner turn must NOT appear in user_b's memory."""
    _seed_user("user_a", "sess_a", "msg_a")
    _seed_user("user_b", "sess_b", "msg_b")

    # Simulate planner-driven writes for each user
    upsert_memory_entry(user_id="user_a", key="advisor", value="prof.mehta",
                        pinned=False, source="llm")
    upsert_memory_entry(user_id="user_b", key="advisor", value="prof.sharma",
                        pinned=False, source="llm")

    a_entries = list_memory_entries("user_a")
    b_entries = list_memory_entries("user_b")
    assert len(a_entries) == 1
    assert a_entries[0]["value"] == "prof.mehta"
    assert len(b_entries) == 1
    assert b_entries[0]["value"] == "prof.sharma"
    # user_b sees ONLY their own
    assert all(e["value"] != "prof.mehta" for e in b_entries)


def test_memory_isolation_invariant_under_same_key_collision(temp_db_and_saver) -> None:
    """Same key across two users → independent rows, not shared."""
    _seed_user("user_a", "sess_a", "msg_a")
    _seed_user("user_b", "sess_b", "msg_b")
    upsert_memory_entry(user_id="user_a", key="shared_key", value="A_value",
                        pinned=True, source="llm")
    upsert_memory_entry(user_id="user_b", key="shared_key", value="B_value",
                        pinned=True, source="llm")

    a = list_memory_entries("user_a")
    b = list_memory_entries("user_b")
    assert len(a) == 1 and a[0]["value"] == "A_value"
    assert len(b) == 1 and b[0]["value"] == "B_value"


# ---------------------------------------------------------------------------
# Planner-created confirmations isolation
# ---------------------------------------------------------------------------


def test_planner_confirmations_scoped_per_user(temp_db_and_saver) -> None:
    """A confirmation created by user_a's planner must carry user_a's
    user_id; the FK + the metadata both record it."""
    _seed_user("user_a", "sess_a", "msg_a")
    _seed_user("user_b", "sess_b", "msg_b")

    from backend.persistence.db import compute_confirmation_nonce
    nonce_a = compute_confirmation_nonce(
        planner_run_id="msg_a", step_id="s1", preview={"to": "x@y.com"},
    )
    nonce_b = compute_confirmation_nonce(
        planner_run_id="msg_b", step_id="s1", preview={"to": "x@y.com"},
    )

    conf_a = get_or_create_confirmation_for_planner_step(
        nonce=nonce_a, planner_run_id="msg_a",
        thread_id="sess_a:msg_a", step_id="s1",
        chat_session_id="sess_a", user_id="user_a",
        argv=["gmail", "send"], preview={"to": "x@y.com"},
        risk_class="mutation", created_from_node="execute_step",
    )
    conf_b = get_or_create_confirmation_for_planner_step(
        nonce=nonce_b, planner_run_id="msg_b",
        thread_id="sess_b:msg_b", step_id="s1",
        chat_session_id="sess_b", user_id="user_b",
        argv=["gmail", "send"], preview={"to": "x@y.com"},
        risk_class="mutation", created_from_node="execute_step",
    )

    # The nonces differ because the planner_run_id is part of the hash
    # (PHASE-07.18) — even with identical preview+step_id, user A and
    # user B get distinct rows.
    assert conf_a["id"] != conf_b["id"]
    assert nonce_a != nonce_b
    assert conf_a["user_id"] == "user_a"
    assert conf_b["user_id"] == "user_b"


# ---------------------------------------------------------------------------
# Planner does NOT touch the legacy AGENT_DEFAULT_USER
# ---------------------------------------------------------------------------


def test_planner_code_does_not_import_agent_default_user_symbol() -> None:
    """Static invariant: backend.agents.* must not import the synthetic
    AGENT_DEFAULT_USER constant or the partner adapters. If a future
    refactor accidentally pulls them in, this test fails loudly.
    PHASE-07.12.2."""
    from pathlib import Path

    agents_dir = Path(__file__).resolve().parent.parent.parent / "backend" / "agents"
    assert agents_dir.is_dir(), f"backend/agents not found at {agents_dir}"

    leaked: list[tuple[str, str]] = []
    for py_file in agents_dir.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for needle in (
            "AGENT_DEFAULT_USER",
            "from backend.core.memory import",
            "from backend.core.preferences import",
            "SharedMemoryStore",
            "PreferencesStore",
        ):
            if needle in text:
                leaked.append((py_file.name, needle))

    assert not leaked, (
        "Planner code path leaked references to legacy partner adapters / "
        f"synthetic user: {leaked}. The planner must use real user_id "
        "(invariant I5)."
    )


def test_legacy_adapters_still_marked_legacy_only() -> None:
    """Documentation invariant: core/memory.py and core/preferences.py
    docstrings must explicitly mark themselves as LEGACY for the gated
    /agent/* path only. If future cleanup deletes the legacy docstring
    section, this test catches it so we update the test in tandem."""
    from pathlib import Path

    backend = Path(__file__).resolve().parent.parent.parent / "backend"
    memory_src = (backend / "core" / "memory.py").read_text(encoding="utf-8")
    prefs_src = (backend / "core" / "preferences.py").read_text(encoding="utf-8")

    for label, src in [("memory.py", memory_src), ("preferences.py", prefs_src)]:
        assert "LEGACY" in src, f"{label} docstring lost its LEGACY marker"
        assert "WORKSPACE_AGENT_LEGACY_ENABLED" in src, (
            f"{label} docstring lost its WORKSPACE_AGENT_LEGACY_ENABLED reference"
        )
        assert "agent-default" in src or "AGENT_DEFAULT_USER" in src, (
            f"{label} docstring lost its synthetic-user explanation"
        )
