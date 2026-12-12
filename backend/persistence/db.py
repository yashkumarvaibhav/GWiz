from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from backend.config.config import get_settings, normalize_google_scopes
from backend.persistence.crypto import encrypt_token
from backend.persistence.ids import new_ulid
from backend.persistence.invites import migrate, subject_key


def _delete_checkpoint_rows_for_thread(connection: sqlite3.Connection, thread_id: str) -> None:
    """Delete LangGraph checkpoint rows across supported sqlite schemas."""
    connection.execute("DELETE FROM checkpoints WHERE thread_id = ?", (thread_id,))
    for table in ("writes", "checkpoint_writes"):
        try:
            connection.execute(
                f"DELETE FROM {table} WHERE thread_id = ?",  # noqa: S608  Fixed table names. All values are bound.
                (thread_id,),
            )
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS gemini_quota_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model TEXT NOT NULL,
    started_at REAL NOT NULL,
    input_tokens INTEGER NOT NULL,
    total_tokens INTEGER
);
CREATE INDEX IF NOT EXISTS gemini_quota_requests_by_model
    ON gemini_quota_requests (model, started_at);
CREATE INDEX IF NOT EXISTS gemini_quota_requests_by_time
    ON gemini_quota_requests (started_at);

CREATE TABLE IF NOT EXISTS gemini_quota_cooldowns (
    model TEXT PRIMARY KEY,
    retry_at REAL NOT NULL,
    daily_exhausted_until REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    google_sub TEXT UNIQUE NOT NULL,
    email TEXT NOT NULL,
    name TEXT,
    picture_url TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_tokens (
    user_id TEXT PRIMARY KEY REFERENCES users(id),
    refresh_token_enc BLOB NOT NULL,
    access_token BLOB,
    access_token_expires_at TEXT,
    scopes_csv TEXT NOT NULL,
    key_version INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS web_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id),
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    title TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    chat_session_id TEXT NOT NULL REFERENCES chat_sessions(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    view_context_json TEXT,
    metadata_json TEXT,
    ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tool_calls (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL REFERENCES messages(id),
    tool TEXT NOT NULL,
    argv_json TEXT NOT NULL,
    result_json TEXT,
    result_full_path TEXT,
    exit_code INTEGER,
    duration_ms INTEGER,
    metadata_json TEXT,
    ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS confirmations (
    id TEXT PRIMARY KEY,
    chat_session_id TEXT NOT NULL REFERENCES chat_sessions(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    argv_json TEXT NOT NULL,
    preview_json TEXT NOT NULL,
    risk_class TEXT NOT NULL,
    status TEXT NOT NULL,
    edited_argv_json TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS executions (
    id TEXT PRIMARY KEY,
    confirmation_id TEXT NOT NULL REFERENCES confirmations(id),
    exit_code INTEGER NOT NULL,
    stdout_json TEXT,
    stderr TEXT,
    duration_ms INTEGER,
    ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS help_cache (
    key TEXT PRIMARY KEY,
    body TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY REFERENCES users(id),
    preferred_meeting_duration_minutes INTEGER NOT NULL DEFAULT 30,
    preferred_hour_start INTEGER NOT NULL DEFAULT 9,
    preferred_hour_end INTEGER NOT NULL DEFAULT 18,
    default_timezone TEXT NOT NULL DEFAULT 'UTC',
    response_style TEXT NOT NULL DEFAULT 'balanced',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shared_memory (
    user_id TEXT NOT NULL REFERENCES users(id),
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'user',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);

-- Phase 7 (M0.6): planner_runs — app-level index for active LangGraph
-- planner runs. See PHASE_7_PLAN_V3.md §B.1. CRUD lives in
-- backend/persistence/planner_runs.py.
CREATE TABLE IF NOT EXISTS planner_runs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    chat_session_id TEXT NOT NULL REFERENCES chat_sessions(id),
    user_message_id TEXT NOT NULL UNIQUE REFERENCES messages(id),
    thread_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    pending_kind TEXT,
    pending_confirmation_id TEXT REFERENCES confirmations(id),
    pending_clarification_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    metadata_json TEXT
);

-- Staged uploads for agent-mediated file hand-off. Rows persist as an audit
-- trail; the bytes on disk are deleted as soon as the hand-off succeeds and
-- at latest after 24 h (see backend/services/uploads_store.py). Direct panel
-- uploads never touch this table.
CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'staged',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    consumed_into TEXT
);

CREATE INDEX IF NOT EXISTS idx_uploads_user ON uploads(user_id, status, expires_at);

-- Rolling 24 h quota counts every row a user created in the window.
CREATE INDEX IF NOT EXISTS idx_uploads_user_created ON uploads(user_id, created_at);

CREATE INDEX IF NOT EXISTS idx_web_sessions_user_id ON web_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_id ON chat_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_messages_chat_session_id ON messages(chat_session_id);
CREATE INDEX IF NOT EXISTS idx_confirmations_session_id ON confirmations(chat_session_id);
CREATE INDEX IF NOT EXISTS idx_shared_memory_user ON shared_memory(user_id, pinned DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_planner_runs_session ON planner_runs(chat_session_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_planner_runs_pending
    ON planner_runs(chat_session_id, status)
    WHERE status IN ('interrupted_clarify', 'interrupted_confirm');

-- Actions tab (feat/actions-tab): proactive "what needs you" obligations
-- distilled from Gmail (later: Calendar/Classroom/…). One row per distinct
-- ask, keyed by a kind-independent content fingerprint so two asks in one
-- thread/message are tracked independently. CRUD lives in
-- backend/persistence/action_items.py. See the actions plan §2-§5.
CREATE TABLE IF NOT EXISTS action_items (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    source TEXT NOT NULL,                  -- 'gmail' (future: calendar, classroom, …)
    source_key TEXT NOT NULL,              -- "thread_id:anchor_message_id:fingerprint" | "bulk_digest:YYYY-MM-DD"
    thread_id TEXT,
    anchor_message_id TEXT,
    fingerprint TEXT,
    kind TEXT NOT NULL,                    -- announcement|reply_needed|action_needed|bulk_digest (mutable)
    status TEXT NOT NULL,                  -- pending|completed
    completion_reason TEXT,                -- read|tackled|sent|dismissed
    title TEXT NOT NULL,
    summary TEXT,
    urgency TEXT,                          -- high|normal|low
    context_json TEXT,
    ai_draft TEXT,
    draft_json TEXT,                       -- editable structured draft (ActionDraft)
    chat_json TEXT,                        -- per-item refine transcript [{role,content,ts}]
    -- at-most-once execution (never double-send; reconcile to recover outcome)
    exec_status TEXT NOT NULL DEFAULT 'idle',   -- idle|executing|sent|failed|unknown
    idempotency_key TEXT,
    exec_lease_expires_at TEXT,            -- set on idle→executing; past it while executing ⇒ unknown
    outgoing_message_id TEXT,              -- deterministic RFC Message-ID stamped before send
    sent_message_id TEXT,
    exec_error TEXT,
    executed_at TEXT,
    source_last_ts TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(user_id, source, source_key)
);

CREATE TABLE IF NOT EXISTS action_scans (
    user_id TEXT NOT NULL REFERENCES users(id),
    source TEXT NOT NULL,                  -- keyed per source for independent scans
    processed_through TEXT,                -- watermark (internalDate); NULL → first run = now-5d
    status TEXT NOT NULL DEFAULT 'idle',   -- idle|running|error
    lease_expires_at TEXT,                 -- atomic lease; stale-recoverable
    started_at TEXT,
    finished_at TEXT,
    last_error TEXT,
    found_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, source)
);

CREATE INDEX IF NOT EXISTS idx_action_items_user_status
    ON action_items(user_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_action_items_thread
    ON action_items(user_id, thread_id);
"""


# Per-user caps for shared memory. Values past these limits trigger eviction
# of the oldest unpinned entry on the next upsert.
MEMORY_MAX_ENTRIES_PER_USER = 100
MEMORY_MAX_KEY_CHARS = 256
MEMORY_MAX_VALUE_CHARS = 4096


def get_or_create_confirmation_for_planner_step(
    *,
    nonce: str,
    planner_run_id: str,
    thread_id: str,
    step_id: str,
    chat_session_id: str,
    user_id: str,
    argv: list[str],
    preview: dict[str, Any],
    risk_class: str,
    created_from_node: str,
) -> dict[str, Any]:
    """Idempotent helper for planner nodes that create confirmations.

    Phase 7 M3.4. DECISIONS_LOG PHASE-07.18. The sparse partial unique index
    on confirmations.planner_confirmation_nonce enforces uniqueness at the
    DB level: a second call with the same nonce returns the EXISTING row
    instead of creating a duplicate. This is the load-bearing safety
    property for LangGraph node replay — when a graph resumes from an
    interrupt, the interrupted node restarts from the beginning, so any
    confirmation creation before interrupt() runs again. Without this
    helper a replay would create a duplicate row, potentially leading to
    a duplicate mutation if the user approves the wrong one.
    """
    payload_metadata = {
        "planner_run_id": planner_run_id,
        "planner_thread_id": thread_id,
        "step_id": step_id,
        "created_from_node": created_from_node,
    }
    with connect() as connection:
        # Check first — by the nonce — to avoid unnecessary INSERT failures
        # in the common replay path.
        existing = connection.execute(
            "SELECT * FROM confirmations WHERE planner_confirmation_nonce = ?",
            (nonce,),
        ).fetchone()
        if existing is not None:
            return dict(existing)

        confirmation_id = new_ulid("conf_")
        try:
            connection.execute(
                """
                INSERT INTO confirmations (
                    id, chat_session_id, user_id, argv_json, preview_json,
                    risk_class, status, created_at,
                    metadata_json, planner_confirmation_nonce
                )
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
                """,
                (
                    confirmation_id, chat_session_id, user_id,
                    json.dumps(argv, ensure_ascii=False),
                    json.dumps(preview, ensure_ascii=False),
                    risk_class,
                    utc_now(),
                    json.dumps(payload_metadata, ensure_ascii=False),
                    nonce,
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError:
            # Expected only when a concurrent replay inserted the same nonce
            # first. Preserve unrelated integrity failures, such as FK errors.
            fetched = connection.execute(
                "SELECT * FROM confirmations WHERE planner_confirmation_nonce = ?",
                (nonce,),
            ).fetchone()
            if fetched is None:
                raise
            return dict(fetched)
        fetched = connection.execute(
            "SELECT * FROM confirmations WHERE planner_confirmation_nonce = ?",
            (nonce,),
        ).fetchone()
    if fetched is None:
        raise RuntimeError("Confirmation insert succeeded but row could not be fetched by nonce")
    return dict(fetched)


def compute_confirmation_nonce(
    *,
    planner_run_id: str,
    step_id: str,
    preview: dict[str, Any],
) -> str:
    """Stable hash for idempotent confirmation creation.

    Same (run_id, step_id, preview) → same nonce → same row, even across
    LangGraph node replays.
    """
    import hashlib
    preview_canonical = json.dumps(preview, sort_keys=True, ensure_ascii=True)
    h = hashlib.sha256()
    h.update(planner_run_id.encode("utf-8"))
    h.update(b"\x00")
    h.update(step_id.encode("utf-8"))
    h.update(b"\x00")
    h.update(preview_canonical.encode("utf-8"))
    return h.hexdigest()


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def connect() -> sqlite3.Connection:
    settings = get_settings()
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(settings.database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database() -> None:
    with connect() as connection:
        connection.executescript(SCHEMA_SQL)
        if get_settings().invite_only:
            migrate(connection)
        existing_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(messages)").fetchall()
        }
        if "metadata_json" not in existing_columns:
            connection.execute("ALTER TABLE messages ADD COLUMN metadata_json TEXT")
        tool_call_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(tool_calls)").fetchall()
        }
        if "metadata_json" not in tool_call_columns:
            connection.execute("ALTER TABLE tool_calls ADD COLUMN metadata_json TEXT")
        # Phase 7 M0.5: planner-aware confirmations
        # (DECISIONS_LOG PHASE-07.13, PHASE-07.18). Adds two columns plus
        # a sparse partial unique index so the planner can create
        # confirmations idempotently while existing non-planner rows are
        # unaffected (NULL nonce allowed; NULL nonces don't collide).
        confirmation_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(confirmations)").fetchall()
        }
        if "metadata_json" not in confirmation_columns:
            connection.execute("ALTER TABLE confirmations ADD COLUMN metadata_json TEXT")
        if "planner_confirmation_nonce" not in confirmation_columns:
            connection.execute(
                "ALTER TABLE confirmations ADD COLUMN planner_confirmation_nonce TEXT"
            )
        # Partial unique index — SQLite supports the WHERE clause natively.
        # The DB enforces no-duplicate-nonce at write time; planner replay
        # paths rely on INTEGRITY ERROR-vs-existing-row resolution.
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_confirmations_planner_nonce
                ON confirmations(planner_confirmation_nonce)
                WHERE planner_confirmation_nonce IS NOT NULL
            """
        )
        # Older SQLite schemas used TEXT affinity. SQLite still preserves
        # the type of a BLOB written to that column.
        for row in connection.execute(
            "SELECT user_id, access_token FROM user_tokens WHERE typeof(access_token) = 'text'"
        ).fetchall():
            connection.execute(
                "UPDATE user_tokens SET access_token = ? WHERE user_id = ?",
                (encrypt_token(row["access_token"]), row["user_id"]),
            )
        connection.commit()


class BindingError(Exception):
    pass


def _bind_google(db, session_id, profile):
    # Recheck the originating login under the write lock after the network
    # round trip. A reset, logout, disable or concurrent bind wins cleanly.
    db.execute("BEGIN IMMEDIATE")
    account = db.execute("""SELECT u.id, google_sub FROM users u JOIN web_sessions s ON s.user_id=u.id
        WHERE s.id=? AND s.session_version=u.session_version AND NOT u.disabled""",(session_id,)).fetchone()
    if not account:
        raise BindingError("session_expired")
    sub = profile.get("sub")
    if not isinstance(sub, str) or not sub or profile.get("email_verified") is False:
        raise BindingError("invalid_google_account")
    if profile.get("email", "").casefold() in get_settings().operator_email_set and profile.get("email_verified") is not True:
        raise BindingError("invalid_google_account")
    if account["google_sub"]:
        if account["google_sub"] != sub:
            raise BindingError("wrong_google_account")
        return
    if db.execute("SELECT 1 FROM users WHERE google_sub=?", (sub,)).fetchone() or db.execute(
        "SELECT 1 FROM tombstones WHERE subject_key=?", (subject_key(sub),)
    ).fetchone():
        raise BindingError("google_account_used")
    db.execute("UPDATE users SET google_sub=? WHERE id=?", (sub,account["id"]))
    db.execute("UPDATE connection_total SET total=total+1")


def upsert_user_with_tokens(
    *,
    profile: dict[str, Any],
    refresh_token: str | None,
    access_token: str,
    expires_in: int | None,
    scopes: list[str],
    login_session: str | None = None,
) -> str:
    canonical_scopes = normalize_google_scopes(scopes)
    now = utc_now()
    expires_at = (
        datetime.now(UTC) + timedelta(seconds=expires_in or 3600)
    ).isoformat()

    with connect() as connection:
        if get_settings().invite_only:
            _bind_google(connection, login_session, profile)
        existing_user = connection.execute(
            "SELECT id FROM users WHERE google_sub = ?",
            (profile["sub"],),
        ).fetchone()

        if existing_user:
            user_id = str(existing_user["id"])
            connection.execute(
                """
                UPDATE users
                SET email = ?, name = ?, picture_url = ?
                WHERE id = ?
                """,
                (
                    profile.get("email", ""),
                    profile.get("name"),
                    profile.get("picture"),
                    user_id,
                ),
            )
        else:
            user_id = new_ulid("usr")
            connection.execute(
                """
                INSERT INTO users (id, google_sub, email, name, picture_url, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    profile["sub"],
                    profile.get("email", ""),
                    profile.get("name"),
                    profile.get("picture"),
                    now,
                ),
            )

        existing_tokens = connection.execute(
            "SELECT refresh_token_enc, scopes_csv FROM user_tokens WHERE user_id = ?",
            (user_id,),
        ).fetchone()

        if refresh_token:
            refresh_token_blob = encrypt_token(refresh_token)
        elif existing_tokens:
            if not normalize_google_scopes(existing_tokens["scopes_csv"].split(",")) <= canonical_scopes:
                raise ValueError("Google must issue a fresh refresh token for the narrowed permissions.")
            refresh_token_blob = existing_tokens["refresh_token_enc"]
        else:
            raise ValueError("Google did not return a refresh token")

        connection.execute(
            """
            INSERT INTO user_tokens (
                user_id,
                refresh_token_enc,
                access_token,
                access_token_expires_at,
                scopes_csv,
                key_version,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                refresh_token_enc = excluded.refresh_token_enc,
                access_token = excluded.access_token,
                access_token_expires_at = excluded.access_token_expires_at,
                scopes_csv = excluded.scopes_csv,
                key_version = excluded.key_version,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                refresh_token_blob,
                encrypt_token(access_token),
                expires_at,
                ",".join(sorted(canonical_scopes)),
                1,
                now,
            ),
        )
        connection.commit()

    return user_id


def create_web_session(user_id: str) -> str:
    session_id = new_ulid("ws")
    now = utc_now()
    with connect() as connection:
        connection.execute(
            "INSERT INTO web_sessions (id, user_id, created_at, last_seen_at) VALUES (?, ?, ?, ?)",
            (session_id, user_id, now, now),
        )
        connection.commit()
    return session_id


def get_session_user(session_id: str, *, allow_disabled: bool = False) -> sqlite3.Row | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT
                ws.id AS session_id,
                u.id AS user_id,
                u.email,
                u.name,
                u.picture_url,
                ut.scopes_csv
            FROM web_sessions ws
            JOIN users u ON u.id = ws.user_id
            LEFT JOIN user_tokens ut ON ut.user_id = u.id
            WHERE ws.id = ?
            """,
            (session_id,),
        ).fetchone()
        if row and get_settings().invite_only:
            login = connection.execute(
                """SELECT u.disabled, u.session_version, s.session_version AS login_version, s.created_at
                   FROM web_sessions s JOIN users u ON u.id=s.user_id WHERE s.id=?""",
                (session_id,),
            ).fetchone()
            if not login or login["login_version"] != login["session_version"] or (
                datetime.now(UTC) - datetime.fromisoformat(login["created_at"]) >= timedelta(days=14)
            ):
                return None
            if login["disabled"] and not allow_disabled:
                return None
        if row:
            connection.execute(
                "UPDATE web_sessions SET last_seen_at = ? WHERE id = ?",
                (utc_now(), session_id),
            )
            connection.commit()
        return row


def get_user_identity(user_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT id, email, name FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    return row


def delete_web_session(session_id: str) -> None:
    with connect() as connection:
        connection.execute("DELETE FROM web_sessions WHERE id = ?", (session_id,))
        connection.commit()


def create_chat_session(user_id: str, title: str | None = None) -> sqlite3.Row:
    session_id = new_ulid("chat")
    now = utc_now()

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, user_id, title, now, now),
        )
        connection.commit()
        row = connection.execute(
            "SELECT id, title, created_at, updated_at FROM chat_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Chat session was not created")

    return row


def list_chat_sessions(user_id: str, *, limit: int = 20, offset: int = 0) -> list[sqlite3.Row]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT id, title, created_at, updated_at
            FROM chat_sessions
            WHERE user_id = ?
            ORDER BY updated_at DESC, created_at DESC
            LIMIT ? OFFSET ?
            """,
            (user_id, limit, offset),
        ).fetchall()

    return list(rows)


def get_chat_session(user_id: str, chat_session_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, title, created_at, updated_at
            FROM chat_sessions
            WHERE id = ? AND user_id = ?
            """,
            (chat_session_id, user_id),
        ).fetchone()

    return row


def update_chat_session_title(user_id: str, chat_session_id: str, title: str) -> sqlite3.Row | None:
    now = utc_now()

    with connect() as connection:
        connection.execute(
            """
            UPDATE chat_sessions
            SET title = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (title, now, chat_session_id, user_id),
        )
        connection.commit()
        row = connection.execute(
            "SELECT id, title, created_at, updated_at FROM chat_sessions WHERE id = ? AND user_id = ?",
            (chat_session_id, user_id),
        ).fetchone()

    return row


def delete_chat_session(user_id: str, chat_session_id: str) -> bool:
    """Delete a chat session and all dependent rows.

    Phase 7 Codex #3 fix: planner_runs FKs to messages.id. Must collect
    the thread_ids and DELETE planner_runs BEFORE the messages they
    reference. After the DB rows are gone, also drop the LangGraph
    checkpoint state for the same thread_ids (otherwise the SqliteSaver
    keeps orphaned checkpoint rows forever).
    """
    # Collect planner thread_ids before deletion so we can clean up the
    # LangGraph checkpoint tables outside the main transaction.
    planner_thread_ids: list[str] = []
    with connect() as connection:
        row = connection.execute(
            "SELECT id FROM chat_sessions WHERE id = ? AND user_id = ?",
            (chat_session_id, user_id),
        ).fetchone()
        if row is None:
            return False

        planner_thread_ids = [
            r["thread_id"]
            for r in connection.execute(
                "SELECT thread_id FROM planner_runs WHERE chat_session_id = ?",
                (chat_session_id,),
            ).fetchall()
        ]

        connection.execute(
            "DELETE FROM tool_calls WHERE message_id IN (SELECT id FROM messages WHERE chat_session_id = ?)",
            (chat_session_id,),
        )
        connection.execute(
            "DELETE FROM executions WHERE confirmation_id IN (SELECT id FROM confirmations WHERE chat_session_id = ?)",
            (chat_session_id,),
        )
        # Codex #3: planner_runs FK to messages(id) — must delete planner
        # rows BEFORE the messages they reference.
        connection.execute("DELETE FROM planner_runs WHERE chat_session_id = ?", (chat_session_id,))
        connection.execute("DELETE FROM confirmations WHERE chat_session_id = ?", (chat_session_id,))
        connection.execute("DELETE FROM messages WHERE chat_session_id = ?", (chat_session_id,))
        connection.execute("DELETE FROM chat_sessions WHERE id = ? AND user_id = ?", (chat_session_id, user_id))
        connection.commit()

    # Best-effort cleanup of LangGraph checkpoint state for those threads.
    # Failures here don't fail the session deletion — the user-visible
    # data is already gone.
    if planner_thread_ids:
        try:
            from backend.agents.saver import get_checkpointer, saver_lock
            saver = get_checkpointer()
            with saver_lock():
                for thread_id in planner_thread_ids:
                    try:
                        saver.delete_thread(thread_id)
                    except Exception:
                        # Older langgraph versions may not have delete_thread;
                        # fall back to direct DELETE on the checkpoint tables.
                        with connect() as inner:
                            _delete_checkpoint_rows_for_thread(inner, thread_id)
                            inner.commit()
        except (RuntimeError, ImportError):
            # SqliteSaver not initialized (e.g., this is being called from
            # a test that doesn't run setup_saver). Skip cleanup; the
            # checkpoint rows will be cleaned by a later sweep or by
            # initializing the saver against a fresh DB.
            pass

    return True


def append_message(
    *,
    chat_session_id: str,
    role: str,
    content: str,
    view_context_json: str | None = None,
    metadata_json: str | None = None,
) -> sqlite3.Row:
    message_id = new_ulid("msg")
    now = utc_now()

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO messages (id, chat_session_id, role, content, view_context_json, metadata_json, ts)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (message_id, chat_session_id, role, content, view_context_json, metadata_json, now),
        )
        connection.execute(
            "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
            (now, chat_session_id),
        )
        connection.commit()
        row = connection.execute(
            "SELECT id, role, content, view_context_json, metadata_json, ts FROM messages WHERE id = ?",
            (message_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Message was not created")

    return row


def list_messages(chat_session_id: str) -> list[sqlite3.Row]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT id, role, content, view_context_json, metadata_json, ts
            FROM messages
            WHERE chat_session_id = ?
            ORDER BY ts ASC
            """,
            (chat_session_id,),
        ).fetchall()

    return list(rows)


def create_tool_call(
    *,
    message_id: str,
    tool: str,
    argv: list[str],
    result_json: object | None,
    exit_code: int,
    duration_ms: int,
    result_full_path: str | None = None,
    metadata: dict[str, object] | None = None,
    id: str | None = None,
) -> sqlite3.Row:
    # HALLUCINATION_MITIGATION_PLAN.md §11, §14 PR-2 #7: accept the in-memory
    # ToolExecution.id so the LLM-visible provenance id (the value
    # present_table cites at validation time) is the same string that gets
    # persisted. Callers that don't pass `id` get the legacy ULID,
    # preserving back-compat for non-chat callers.
    tool_call_id = id if id else new_ulid("tool")
    now = utc_now()

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO tool_calls (
                id,
                message_id,
                tool,
                argv_json,
                result_json,
                result_full_path,
                exit_code,
                duration_ms,
                metadata_json,
                ts
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tool_call_id,
                message_id,
                tool,
                json.dumps(argv),
                json.dumps(result_json) if result_json is not None else None,
                result_full_path,
                exit_code,
                duration_ms,
                json.dumps(metadata) if metadata else None,
                now,
            ),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT id, message_id, tool, argv_json, result_json, exit_code, duration_ms, metadata_json, ts
            FROM tool_calls
            WHERE id = ?
            """,
            (tool_call_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Tool call was not created")

    return row


def list_tool_calls(chat_session_id: str) -> list[sqlite3.Row]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT tc.id, tc.message_id, tc.tool, tc.argv_json, tc.result_json, tc.exit_code, tc.duration_ms, tc.metadata_json, tc.ts
            FROM tool_calls tc
            JOIN messages m ON m.id = tc.message_id
            WHERE m.chat_session_id = ?
            ORDER BY tc.ts ASC
            """,
            (chat_session_id,),
        ).fetchall()

    return list(rows)


def get_user_token_state(user_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT user_id, refresh_token_enc, access_token, access_token_expires_at, scopes_csv, updated_at
            FROM user_tokens
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

    return row


def update_user_access_token(
    *,
    user_id: str,
    access_token: str,
    expires_in: int | None,
    scopes: list[str] | None = None,
) -> None:
    now = utc_now()
    expires_at = (datetime.now(UTC) + timedelta(seconds=expires_in or 3600)).isoformat()
    encrypted = encrypt_token(access_token)

    with connect() as connection:
        if scopes is None:
            cursor = connection.execute(
                """
                UPDATE user_tokens
                SET access_token = ?, access_token_expires_at = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (encrypted, expires_at, now, user_id),
            )
        else:
            cursor = connection.execute(
                """
                UPDATE user_tokens
                SET access_token = ?, access_token_expires_at = ?, scopes_csv = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (encrypted, expires_at, ",".join(sorted(normalize_google_scopes(scopes))), now, user_id),
            )

        if cursor.rowcount != 1:
            raise ValueError("User token state could not be updated")

        connection.commit()


def create_confirmation(
    *,
    chat_session_id: str,
    user_id: str,
    argv: list[str],
    preview: dict[str, Any],
    risk_class: str,
) -> sqlite3.Row:
    confirmation_id = new_ulid("conf")
    now = utc_now()

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO confirmations (
                id,
                chat_session_id,
                user_id,
                argv_json,
                preview_json,
                risk_class,
                status,
                edited_argv_json,
                created_at,
                resolved_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                confirmation_id,
                chat_session_id,
                user_id,
                json.dumps(argv),
                json.dumps(preview),
                risk_class,
                "pending",
                None,
                now,
                None,
            ),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at, metadata_json, planner_confirmation_nonce
            FROM confirmations
            WHERE id = ?
            """,
            (confirmation_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Confirmation was not created")

    return row


def get_confirmation(user_id: str, confirmation_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at, metadata_json, planner_confirmation_nonce
            FROM confirmations
            WHERE id = ? AND user_id = ?
            """,
            (confirmation_id, user_id),
        ).fetchone()

    return row


def get_pending_confirmation(user_id: str, chat_session_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at, metadata_json, planner_confirmation_nonce
            FROM confirmations
            WHERE user_id = ? AND chat_session_id = ? AND status = 'pending'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (user_id, chat_session_id),
        ).fetchone()

    return row


def update_confirmation(
    *,
    confirmation_id: str,
    status: str,
    edited_argv: list[str] | None = None,
) -> sqlite3.Row:
    resolved_at = utc_now() if status != "pending" else None

    with connect() as connection:
        connection.execute(
            """
            UPDATE confirmations
            SET status = ?, edited_argv_json = ?, resolved_at = ?
            WHERE id = ?
            """,
            (
                status,
                json.dumps(edited_argv) if edited_argv is not None else None,
                resolved_at,
                confirmation_id,
            ),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at, metadata_json, planner_confirmation_nonce
            FROM confirmations
            WHERE id = ?
            """,
            (confirmation_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Confirmation was not updated")

    return row


def claim_pending_confirmation(
    confirmation_id: str,
    *,
    intermediate_status: str = "approving",
) -> bool:
    """Atomically transition a confirmation from 'pending' to an intermediate.

    Compare-and-swap. Returns True iff THIS call won the race; the caller
    is now authorized to execute the mutation (or denial) and must move
    the row to its final status afterwards. Returns False if another
    concurrent request already moved the row out of 'pending'.

    Phase 7 fix for Codex #2: prevents duplicate Gmail sends, duplicate
    Calendar invites, duplicate deletes when two requests arrive
    concurrently (browser double-click, tab refresh + button click,
    etc.). Use intermediate_status='approving' for approve+edit and
    'denying' for cancel.
    """
    with connect() as connection:
        cursor = connection.execute(
            """
            UPDATE confirmations
               SET status = ?
             WHERE id = ?
               AND status = 'pending'
            """,
            (intermediate_status, confirmation_id),
        )
        connection.commit()
        return cursor.rowcount == 1


def create_execution(
    *,
    confirmation_id: str,
    exit_code: int,
    stdout_json: object | None,
    stderr: str | None,
    duration_ms: int,
) -> sqlite3.Row:
    execution_id = new_ulid("exec")
    now = utc_now()

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO executions (id, confirmation_id, exit_code, stdout_json, stderr, duration_ms, ts)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                execution_id,
                confirmation_id,
                exit_code,
                json.dumps(stdout_json) if stdout_json is not None else None,
                stderr,
                duration_ms,
                now,
            ),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT id, confirmation_id, exit_code, stdout_json, stderr, duration_ms, ts
            FROM executions
            WHERE id = ?
            """,
            (execution_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Execution was not created")

    return row


# ---------------------------------------------------------------------------
# User preferences (Phase 6) — typed, user-set state injected into the system
# prompt at every turn. Defaults come from the schema CREATE TABLE so reading
# always returns a usable record even before the user has touched Settings.
# ---------------------------------------------------------------------------


def get_user_preferences(user_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            """
            SELECT user_id,
                   preferred_meeting_duration_minutes,
                   preferred_hour_start,
                   preferred_hour_end,
                   default_timezone,
                   response_style,
                   updated_at
            FROM user_preferences
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()


def upsert_user_preferences(
    *,
    user_id: str,
    preferred_meeting_duration_minutes: int,
    preferred_hour_start: int,
    preferred_hour_end: int,
    default_timezone: str,
    response_style: str,
) -> sqlite3.Row:
    now = utc_now()
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO user_preferences (
                user_id,
                preferred_meeting_duration_minutes,
                preferred_hour_start,
                preferred_hour_end,
                default_timezone,
                response_style,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                preferred_meeting_duration_minutes = excluded.preferred_meeting_duration_minutes,
                preferred_hour_start = excluded.preferred_hour_start,
                preferred_hour_end = excluded.preferred_hour_end,
                default_timezone = excluded.default_timezone,
                response_style = excluded.response_style,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                preferred_meeting_duration_minutes,
                preferred_hour_start,
                preferred_hour_end,
                default_timezone,
                response_style,
                now,
            ),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT user_id,
                   preferred_meeting_duration_minutes,
                   preferred_hour_start,
                   preferred_hour_end,
                   default_timezone,
                   response_style,
                   updated_at
            FROM user_preferences
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

    if row is None:
        raise ValueError("User preferences upsert did not return a row")
    return row


# ---------------------------------------------------------------------------
# Shared memory (Phase 6) — free-form key/value the user OR the LLM (via the
# `remember` tool) can write. Per-user; never crosses user boundaries.
# ---------------------------------------------------------------------------


def list_memory_entries(user_id: str) -> list[sqlite3.Row]:
    with connect() as connection:
        return list(connection.execute(
            """
            SELECT user_id, key, value, pinned, source, updated_at
            FROM shared_memory
            WHERE user_id = ?
            ORDER BY pinned DESC, updated_at DESC
            """,
            (user_id,),
        ).fetchall())


def get_memory_entry(user_id: str, key: str) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            """
            SELECT user_id, key, value, pinned, source, updated_at
            FROM shared_memory
            WHERE user_id = ? AND key = ?
            """,
            (user_id, key),
        ).fetchone()


def count_memory_entries(user_id: str) -> int:
    with connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM shared_memory WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return int(row["n"]) if row else 0


def upsert_memory_entry(
    *,
    user_id: str,
    key: str,
    value: str,
    pinned: bool = False,
    source: str = "user",
) -> sqlite3.Row:
    """Insert or update a memory entry. If the user is over the cap and this
    is a new key, the oldest unpinned entry is evicted to make room.

    Validation lives here so both the HTTP route and the chat-engine tool
    enforce the same limits without duplicating logic.
    """
    if not key or not key.strip():
        raise ValueError("memory key cannot be empty")
    if len(key) > MEMORY_MAX_KEY_CHARS:
        raise ValueError(f"memory key exceeds {MEMORY_MAX_KEY_CHARS} characters")
    if len(value) > MEMORY_MAX_VALUE_CHARS:
        raise ValueError(f"memory value exceeds {MEMORY_MAX_VALUE_CHARS} characters")
    if source not in ("user", "llm"):
        raise ValueError(f"memory source must be 'user' or 'llm' (got {source!r})")

    now = utc_now()
    with connect() as connection:
        existing = connection.execute(
            "SELECT 1 FROM shared_memory WHERE user_id = ? AND key = ?",
            (user_id, key),
        ).fetchone()
        if existing is None:
            total = connection.execute(
                "SELECT COUNT(*) AS n FROM shared_memory WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if total and int(total["n"]) >= MEMORY_MAX_ENTRIES_PER_USER:
                # Evict oldest unpinned entry to make room. If everything is
                # pinned the user has explicitly chosen to keep all entries —
                # refuse the new write rather than break their pin contract.
                victim = connection.execute(
                    """
                    SELECT key FROM shared_memory
                    WHERE user_id = ? AND pinned = 0
                    ORDER BY updated_at ASC
                    LIMIT 1
                    """,
                    (user_id,),
                ).fetchone()
                if victim is None:
                    raise ValueError(
                        f"memory is full ({MEMORY_MAX_ENTRIES_PER_USER} entries) and all "
                        "entries are pinned — unpin or delete some before adding more"
                    )
                connection.execute(
                    "DELETE FROM shared_memory WHERE user_id = ? AND key = ?",
                    (user_id, victim["key"]),
                )

        connection.execute(
            """
            INSERT INTO shared_memory (user_id, key, value, pinned, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET
                value = excluded.value,
                pinned = excluded.pinned,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (user_id, key, value, 1 if pinned else 0, source, now),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT user_id, key, value, pinned, source, updated_at
            FROM shared_memory
            WHERE user_id = ? AND key = ?
            """,
            (user_id, key),
        ).fetchone()

    if row is None:
        raise ValueError("memory upsert did not return a row")
    return row


def delete_memory_entry(user_id: str, key: str) -> bool:
    with connect() as connection:
        cursor = connection.execute(
            "DELETE FROM shared_memory WHERE user_id = ? AND key = ?",
            (user_id, key),
        )
        connection.commit()
    return cursor.rowcount > 0
