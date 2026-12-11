from __future__ import annotations

from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import actions, panels
from backend.config.config import get_settings
from backend.core.evaluation import EvaluationFeedback, EvaluationStore, NasaTlxRating
from backend.core.telemetry import TelemetryLogger
from backend.main import app
from backend.models.schemas import GmailInsightResponse
from backend.persistence.db import (
    append_message,
    connect,
    create_chat_session,
    create_confirmation,
    create_execution,
    create_tool_call,
    create_web_session,
    upsert_memory_entry,
    upsert_user_with_tokens,
    utc_now,
)
from backend.persistence.planner_runs import create_planner_run, update_status
from backend.services import google_oauth
from backend.services.uploads_store import mark_consumed, stage_upload
from backend.session import sign_session_id

DELETE_URL = "/auth/account/delete"
ACCOUNT_TABLES = {
    "users", "user_tokens", "web_sessions", "chat_sessions", "messages", "tool_calls",
    "confirmations", "executions", "uploads", "shared_memory", "user_preferences",
    "action_items", "action_scans", "planner_runs", "checkpoints", "writes", "checkpoint_writes",
    "telemetry_events", "evaluation_feedback", "nasa_tlx_ratings",
}


def _seed_user(label: str) -> tuple[str, str, list[Path]]:
    email = f"{label}@example.com"
    user = upsert_user_with_tokens(
        profile={"sub": label, "email": email, "name": label},
        refresh_token=f"refresh-{label}", access_token=f"access-{label}", expires_in=3600, scopes=["openid"],
    )
    session = create_web_session(user)
    other_session = create_web_session(user)
    chat = create_chat_session(user)["id"]
    message = append_message(chat_session_id=chat, role="user", content="workspace request")["id"]
    create_tool_call(message_id=message, tool="gws", argv=["gmail"], result_json={"body": label},
                     exit_code=0, duration_ms=2)
    confirmation = create_confirmation(
        chat_session_id=chat, user_id=user, argv=["calendar"], preview={"title": label}, risk_class="write",
    )["id"]
    create_execution(confirmation_id=confirmation, exit_code=0, stdout_json={}, stderr=None, duration_ms=3)
    run = create_planner_run(run_id=message, user_id=user, chat_session_id=chat, user_message_id=message)
    update_status(run_id=message, next_status="interrupted_confirm", pending_kind="confirmation",
                  pending_confirmation_id=confirmation)
    upsert_memory_entry(user_id=user, key="name", value=label)

    uploads = [stage_upload(user, f"{i}.txt", "text/plain", label.encode()) for i in range(2)]
    mark_consumed(user, uploads[0]["id"], "drive")
    with closing(connect()) as connection, connection:
        connection.execute("INSERT INTO user_preferences (user_id, updated_at) VALUES (?, ?)", (user, utc_now()))
        connection.execute("INSERT INTO action_scans (user_id, source) VALUES (?, 'gmail')", (user,))
        connection.execute(
            "INSERT INTO action_items (id, user_id, source, source_key, kind, status, title, created_at, updated_at) "
            "VALUES (?, ?, 'gmail', 'key', 'action_needed', 'pending', ?, ?, ?)",
            (f"item-{label}", user, label, utc_now(), utc_now()),
        )
        for thread in (run["thread_id"], f"{chat}:orphan-message"):
            connection.execute(
                "INSERT INTO checkpoints VALUES (?, '', 'cp1', NULL, 'msgpack', X'01', X'02')", (thread,)
            )
            connection.execute(
                "INSERT INTO writes (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, value) "
                "VALUES (?, '', 'cp1', 'task1', 0, 'state', 'msgpack', X'01')", (thread,)
            )
        connection.execute("CREATE TABLE IF NOT EXISTS checkpoint_writes AS SELECT * FROM writes WHERE 0")
        connection.execute(
            "INSERT INTO checkpoint_writes SELECT * FROM writes "
            "WHERE thread_id IN (?, ?)", (run["thread_id"], f"{chat}:orphan-message"),
        )
        files = [
            Path(row["stored_path"])
            for row in connection.execute("SELECT stored_path FROM uploads WHERE user_id = ?", (user,))
        ]

    task_id = f"confirmation:{confirmation}"
    evaluation = EvaluationStore()
    evaluation.add_feedback(EvaluationFeedback(task_id, 1, 2, 3, 4, 5, 6, notes=label))
    evaluation.add_feedback(EvaluationFeedback(f"study-{label}", 1, 2, 3, 4, 5, 6, notes=label))
    for task, owner, session_id in (
        (task_id, "", chat), (f"study-{label}", email, ""), ("manual", email, ""), ("", user, other_session),
    ):
        evaluation.add_nasa_tlx(NasaTlxRating(task, 1, 2, 3, 4, 5, 6, 7, user_id=owner, session_id=session_id))
    telemetry = TelemetryLogger()
    telemetry.log("task_completed", task_id=task_id)
    telemetry.log("review_action", task_id=f"study-{label}")
    telemetry.log("account_event", user_id=user)
    telemetry.log("account_event", user_email=email)
    telemetry.log("session_event", session_id=other_session)
    telemetry.log("chat_event", chat_session_id=chat)
    telemetry.log("planner_event", thread_id=run["thread_id"])
    return session, other_session, files


def _snapshot() -> dict[str, list[tuple]]:
    with closing(connect()) as connection:
        tables = {
            row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        # Gemini quota rows are project-wide counters with no account data.
        } - {"sqlite_sequence", "help_cache", "gemini_quota_requests", "gemini_quota_cooldowns"}
        assert tables == ACCOUNT_TABLES
        return {table: [tuple(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in tables}


def _client(session: str | None = None, *, raise_server_exceptions: bool = True) -> TestClient:
    cookies = {get_settings().session_cookie_name: sign_session_id(session)} if session else {}
    return TestClient(app, cookies=cookies, raise_server_exceptions=raise_server_exceptions)


def _fake_revoke(monkeypatch, status: int) -> list[httpx.Request]:
    requests = []
    client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status)

    monkeypatch.setattr(google_oauth.httpx, "Client",
                        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))
    return requests


@pytest.mark.parametrize("revoke_status", [200, 503])
def test_deletion_erases_every_owned_row_and_file_even_when_revocation_fails(
    temp_db_and_saver, monkeypatch, revoke_status,
) -> None:
    _seed_user("keep")
    TelemetryLogger().log("unowned_research", task_id="manual")
    EvaluationStore().add_feedback(EvaluationFeedback("manual", 1, 2, 3, 4, 5, 6))
    keep = _snapshot()
    assert all(keep.values())

    session, other_session, files = _seed_user("remove")
    before = _snapshot()
    for table in ACCOUNT_TABLES:
        assert len(before[table]) > len(keep[table]), table

    with closing(connect()) as connection, connection:
        connection.execute("INSERT INTO help_cache VALUES ('static help', 'shared', ?)", (utc_now(),))
    requests = _fake_revoke(monkeypatch, revoke_status)
    client = _client(session)
    response = client.post(DELETE_URL, json={"confirmation": "DELETE"})

    assert response.status_code == 204
    cookie = response.headers.get_list("set-cookie")[0]
    assert cookie.startswith(f'{get_settings().session_cookie_name}=""')
    assert "Max-Age=0" in cookie
    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert str(requests[0].url) == "https://oauth2.googleapis.com/revoke"
    assert parse_qs(requests[0].content.decode()) == {"token": ["refresh-remove"]}
    assert _snapshot() == keep
    assert not any(path.exists() for path in files)
    with closing(connect()) as connection:
        assert all(Path(path).read_bytes() == b"keep" for (path,) in connection.execute("SELECT stored_path FROM uploads"))
        assert connection.execute("SELECT body FROM help_cache").fetchone()[0] == "shared"
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
    assert _client(session).get("/auth/me").status_code == 401
    assert _client(other_session).get("/auth/me").status_code == 401


def test_deletion_requires_authentication_and_exact_confirmation(temp_db_and_saver, monkeypatch) -> None:
    session, _, files = _seed_user("keep")
    requests = _fake_revoke(monkeypatch, 200)

    assert _client().post(DELETE_URL, json={"confirmation": "DELETE"}).status_code == 401
    client = _client(session)
    assert client.post(DELETE_URL).status_code == 422
    for value in ("delete", True, " DELETE "):
        assert client.post(DELETE_URL, json={"confirmation": value}).status_code == 422
    assert not requests
    assert client.get("/auth/me").status_code == 200
    assert all(path.is_file() for path in files)


def test_upload_removal_failure_rolls_back_rows_and_allows_retry(temp_db_and_saver, monkeypatch) -> None:
    session, _, files = _seed_user("retry")
    requests = _fake_revoke(monkeypatch, 200)
    client = _client(session, raise_server_exceptions=False)
    unlink = Path.unlink

    def fail_on_second_file(path, *args, **kwargs):
        if path == files[1]:
            raise PermissionError("Upload is temporarily inaccessible")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as failure:
        failure.setattr(Path, "unlink", fail_on_second_file)
        assert client.post(DELETE_URL, json={"confirmation": "DELETE"}).status_code == 500
    assert not requests
    assert client.get("/auth/me").status_code == 200
    assert _snapshot()["uploads"]

    assert client.post(DELETE_URL, json={"confirmation": "DELETE"}).status_code == 204
    assert len(requests) == 1
    assert not any(path.exists() for path in files)
    assert not any(_snapshot().values())


def test_deletion_removes_cached_content_and_unindexed_upload_bytes(temp_db_and_saver, monkeypatch) -> None:
    keep_session, _, keep_files = _seed_user("keep")
    remove_session, _, remove_files = _seed_user("remove")
    keep_client = _client(keep_session)
    remove_client = _client(remove_session)
    keep_id = keep_client.get("/auth/me").json()["user"]["id"]
    remove_id = remove_client.get("/auth/me").json()["user"]["id"]
    orphan = remove_files[0].parent / "orphan"
    orphan.write_bytes(b"unindexed data")

    keep_key = ("gmail_attachment", keep_id, "message", "attachment")
    remove_key = ("gmail_attachment", remove_id, "message", "attachment")
    monkeypatch.setattr(panels, "_panel_cache", {})
    panels._panel_cache_put(keep_key, b"keep")
    panels._panel_cache_put(remove_key, b"remove")
    assert panels._panel_cache_get(remove_key) == b"remove"
    insight = (1, GmailInsightResponse(summary="summary", suggestion="suggestion"))
    monkeypatch.setattr(actions, "_INSIGHT_CACHE", {(keep_id, "thread"): insight, (remove_id, "thread"): insight})
    _fake_revoke(monkeypatch, 200)

    response = remove_client.post(DELETE_URL, json={"confirmation": "DELETE"})
    assert response.status_code == 204
    assert response.headers["Clear-Site-Data"] == '"cache"'
    assert panels._panel_cache_get(remove_key) is None
    assert panels._panel_cache_get(keep_key) == b"keep"
    assert actions._INSIGHT_CACHE == {(keep_id, "thread"): insight}
    assert not orphan.parent.exists()
    assert all(path.is_file() for path in keep_files)

    # Work started before deletion can no longer repopulate the panel cache.
    panels._panel_cache_put(remove_key, b"late result")
    assert panels._panel_cache_get(remove_key) is None
