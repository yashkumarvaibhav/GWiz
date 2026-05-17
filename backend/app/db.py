from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import get_settings
from app.crypto import encrypt_refresh_token
from app.ids import new_ulid


SCHEMA_SQL = """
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
    access_token TEXT,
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

CREATE INDEX IF NOT EXISTS idx_web_sessions_user_id ON web_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_id ON chat_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_messages_chat_session_id ON messages(chat_session_id);
CREATE INDEX IF NOT EXISTS idx_confirmations_session_id ON confirmations(chat_session_id);
"""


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
        connection.commit()


def upsert_user_with_tokens(
    *,
    profile: dict[str, Any],
    refresh_token: str | None,
    access_token: str,
    expires_in: int | None,
    scopes: list[str],
) -> str:
    now = utc_now()
    expires_at = (
        datetime.now(UTC) + timedelta(seconds=expires_in or 3600)
    ).isoformat()

    with connect() as connection:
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
            "SELECT refresh_token_enc FROM user_tokens WHERE user_id = ?",
            (user_id,),
        ).fetchone()

        if refresh_token:
            refresh_token_blob = sqlite3.Binary(encrypt_refresh_token(refresh_token))
        elif existing_tokens:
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
                access_token,
                expires_at,
                ",".join(sorted(set(scopes))),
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


def get_session_user(session_id: str) -> sqlite3.Row | None:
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
    with connect() as connection:
        row = connection.execute(
            "SELECT id FROM chat_sessions WHERE id = ? AND user_id = ?",
            (chat_session_id, user_id),
        ).fetchone()
        if row is None:
            return False

        connection.execute(
            "DELETE FROM tool_calls WHERE message_id IN (SELECT id FROM messages WHERE chat_session_id = ?)",
            (chat_session_id,),
        )
        connection.execute(
            "DELETE FROM executions WHERE confirmation_id IN (SELECT id FROM confirmations WHERE chat_session_id = ?)",
            (chat_session_id,),
        )
        connection.execute("DELETE FROM confirmations WHERE chat_session_id = ?", (chat_session_id,))
        connection.execute("DELETE FROM messages WHERE chat_session_id = ?", (chat_session_id,))
        connection.execute("DELETE FROM chat_sessions WHERE id = ? AND user_id = ?", (chat_session_id, user_id))
        connection.commit()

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
) -> sqlite3.Row:
    tool_call_id = new_ulid("tool")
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

    with connect() as connection:
        if scopes is None:
            cursor = connection.execute(
                """
                UPDATE user_tokens
                SET access_token = ?, access_token_expires_at = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (access_token, expires_at, now, user_id),
            )
        else:
            cursor = connection.execute(
                """
                UPDATE user_tokens
                SET access_token = ?, access_token_expires_at = ?, scopes_csv = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (access_token, expires_at, ",".join(sorted(set(scopes))), now, user_id),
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
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at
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
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at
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
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at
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
            SELECT id, chat_session_id, argv_json, preview_json, risk_class, status, edited_argv_json, created_at, resolved_at
            FROM confirmations
            WHERE id = ?
            """,
            (confirmation_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Confirmation was not updated")

    return row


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
