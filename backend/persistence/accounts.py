from __future__ import annotations

import sqlite3
from contextlib import closing

from backend.agents.saver import saver_lock
from backend.config.config import get_settings
from backend.persistence.invites import subject_key
from backend.persistence.db import connect, utc_now
from backend.services.uploads_store import remove_account_upload_files


def _delete_research_rows(
    connection: sqlite3.Connection, user: sqlite3.Row, tables: set[str]
) -> None:
    # Legacy research rows use a mix of user IDs, email addresses, session IDs
    # and task IDs. Collect the account's known keys before removing their sources.
    identity = {"user": user["id"], "email": user["email"], "sub": user["google_sub"]}
    connection.execute("CREATE TEMP TABLE account_record_keys (key TEXT PRIMARY KEY) WITHOUT ROWID")
    connection.execute(
        """
        INSERT INTO account_record_keys
        SELECT id FROM web_sessions WHERE user_id = :user
        UNION SELECT id FROM chat_sessions WHERE user_id = :user
        UNION SELECT 'manual:' || id FROM chat_sessions WHERE user_id = :user
        UNION SELECT id FROM messages
            WHERE chat_session_id IN (SELECT id FROM chat_sessions WHERE user_id = :user)
        UNION SELECT id FROM confirmations WHERE user_id = :user
        UNION SELECT 'confirmation:' || id FROM confirmations WHERE user_id = :user
        UNION SELECT id FROM planner_runs WHERE user_id = :user
        UNION SELECT thread_id FROM planner_runs WHERE user_id = :user
        UNION SELECT id FROM action_items WHERE user_id = :user
        """,
        identity,
    )
    if "nasa_tlx_ratings" in tables:
        # "manual" is shared by ratings submitted before a chat is selected.
        # A task-only record is attributable only when its key is specific.
        connection.execute(
            """
            INSERT OR IGNORE INTO account_record_keys
            SELECT task_id FROM nasa_tlx_ratings
            WHERE user_id IN (:user, :email, :sub) AND task_id NOT IN ('', 'manual')
              AND coalesce(session_id, '') NOT GLOB 'ws_*'
              AND task_id NOT IN (
                  SELECT task_id FROM nasa_tlx_ratings
                  WHERE coalesce(user_id, '') <> '' AND user_id NOT IN (:user, :email, :sub)
              )
            """,
            identity,
        )
        connection.execute(
            """
            DELETE FROM nasa_tlx_ratings
            WHERE user_id IN (:user, :email, :sub)
               OR (coalesce(user_id, '') = '' AND (
                       session_id IN account_record_keys OR task_id IN account_record_keys
                   ))
            """,
            identity,
        )
    if "evaluation_feedback" in tables:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(evaluation_feedback)")}
        if "user_id" in columns:
            connection.execute(
                """
                DELETE FROM evaluation_feedback
                WHERE user_id = :user OR (coalesce(user_id, '') = '' AND task_id IN account_record_keys)
                """,
                identity,
            )
        else:
            connection.execute("DELETE FROM evaluation_feedback WHERE task_id IN account_record_keys")
    if "telemetry_events" in tables:
        connection.execute(
            """
            DELETE FROM telemetry_events
            WHERE CASE WHEN json_valid(details_json) THEN (
                json_extract(details_json, '$.user_id') IN (:user, :email, :sub)
                OR json_extract(details_json, '$.user_email') = :email
                OR json_extract(details_json, '$.session_id') IN account_record_keys
                OR json_extract(details_json, '$.chat_session_id') IN account_record_keys
                OR json_extract(details_json, '$.thread_id') IN account_record_keys
                OR json_extract(details_json, '$.task_id') IN account_record_keys
            ) END
            """,
            identity,
        )


def delete_user_account(user_id: str) -> sqlite3.Row | None:
    """Erase account data and return the removed token state for revocation."""
    # The saver uses a separate connection with no FKs to the account. Take
    # its lock first and remove checkpoints in the same write transaction.
    with saver_lock(), closing(connect()) as connection, connection:
        connection.execute("PRAGMA secure_delete = ON")
        connection.execute("BEGIN IMMEDIATE")
        user = connection.execute("SELECT id, email, google_sub, invite_id FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            return None

        if get_settings().invite_only and user["google_sub"]:
            connection.execute("INSERT OR REPLACE INTO tombstones VALUES(?,?,?)",
                               (subject_key(user["google_sub"]), user["invite_id"], utc_now()))
        tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if tables.intersection(("telemetry_events", "evaluation_feedback", "nasa_tlx_ratings")):
            _delete_research_rows(connection, user, tables)

        owner = {"user": user_id}
        # Include threads still indexed in planner_runs and orphan checkpoints
        # with the standard "<chat id>:<message id>" thread ID.
        for table in ("checkpoints", "writes", "checkpoint_writes"):
            if table in tables:
                connection.execute(
                    f"DELETE FROM {table} "  # noqa: S608  Fixed table names. All values are bound.
                    "WHERE thread_id IN (SELECT thread_id FROM planner_runs WHERE user_id = :user) "
                    "OR substr(thread_id, 1, instr(thread_id, ':') - 1) "
                    "IN (SELECT id FROM chat_sessions WHERE user_id = :user)",
                    owner,
                )

        tokens = connection.execute(
            "SELECT refresh_token_enc, access_token FROM user_tokens WHERE user_id = :user", owner
        ).fetchone()
        uploads = connection.execute("SELECT stored_path FROM uploads WHERE user_id = :user", owner).fetchall()
        connection.execute(
            "DELETE FROM tool_calls WHERE message_id IN (SELECT m.id FROM messages m "
            "JOIN chat_sessions s ON s.id = m.chat_session_id WHERE s.user_id = :user)",
            owner,
        )
        connection.execute(
            "DELETE FROM executions WHERE confirmation_id IN (SELECT id FROM confirmations WHERE user_id = :user)",
            owner,
        )
        connection.execute("DELETE FROM planner_runs WHERE user_id = :user", owner)
        connection.execute("DELETE FROM confirmations WHERE user_id = :user", owner)
        connection.execute(
            "DELETE FROM messages WHERE chat_session_id IN (SELECT id FROM chat_sessions WHERE user_id = :user)",
            owner,
        )
        for table in (
            "chat_sessions", "web_sessions", "uploads", "shared_memory", "user_preferences",
            "action_items", "action_scans", "user_tokens",
        ):
            connection.execute(
                f"DELETE FROM {table} WHERE user_id = :user", owner  # noqa: S608  Fixed table names.
            )
        connection.execute("DELETE FROM users WHERE id = :user", owner)
        # Keep the DB transaction open so a file-removal failure leaves
        # the account and its file references available for a retry.
        remove_account_upload_files(user_id, (upload["stored_path"] for upload in uploads))
        return tokens
