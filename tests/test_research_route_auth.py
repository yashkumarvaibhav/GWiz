from __future__ import annotations

from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend.core import evaluation, telemetry
from backend.config.config import get_settings
from backend.dependencies import CurrentUser, get_current_user
from backend.main import app
from backend.persistence.accounts import delete_user_account
from backend.persistence.db import connect, create_web_session, delete_web_session, upsert_user_with_tokens
from backend.session import sign_session_id

READS = (
    "/evaluation/feedback", "/evaluation/summary", "/evaluation/session-metrics",
    "/evaluation/nasa-tlx", "/evaluation/nasa-tlx/summary",
    "/telemetry", "/telemetry/summary", "/telemetry/tasks",
)
FEEDBACK = {
    "task_id": "shared-task", "ease_of_use": 4, "trust": 5, "productivity_gain": 3,
    "mental_demand": 2, "effort": 2, "frustration": 1, "notes": "feedback",
}
RATING = {
    "task_id": "shared-task", "mental_demand": 40, "temporal_demand": 30,
    "performance": 85, "effort": 25, "frustration": 10, "notes": "rating",
}


@pytest.fixture
def stores(monkeypatch):
    ratings = evaluation.EvaluationStore()
    events = telemetry.TelemetryLogger()
    monkeypatch.setattr(evaluation, "_evaluation_store", ratings)
    monkeypatch.setattr(telemetry, "_telemetry", events)
    return ratings


def _signed_in(label: str):
    email = f"{label}@example.com"
    user_id = upsert_user_with_tokens(
        profile={"sub": label, "email": email}, refresh_token=f"fixture-{label}", access_token="fixture",
        expires_in=3600, scopes=["openid"],
    )
    session_id = create_web_session(user_id)
    user = CurrentUser(session_id=session_id, id=user_id, email=email)
    cookies = {get_settings().session_cookie_name: sign_session_id(session_id)}
    return TestClient(app, cookies=cookies), user


def test_research_reads_require_an_explicit_operator(stores, monkeypatch) -> None:
    operator, _ = _signed_in("operator")
    member, _ = _signed_in("member")
    guest = TestClient(app)
    assert get_settings().operator_email_set == set()
    for path in READS:
        assert operator.get(path).status_code == 403, path

    monkeypatch.setenv("OPERATOR_EMAILS", " somebody@example.com, OPERATOR@EXAMPLE.COM , ")
    get_settings.cache_clear()
    for path in READS:
        assert guest.get(path).status_code == 401, path
        assert member.get(path).status_code == 403, path
        assert operator.get(path).status_code == 200, path
    assert member.get("/system/status").status_code == 200
    for path in ("/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"):
        assert member.get(path).status_code == 200, path


def test_signed_in_research_writes_use_session_identity_and_follow_account_deletion(stores) -> None:
    remove, remove_user = _signed_in("remove")
    keep, keep_user = _signed_in("keep")
    identities = {"user_id": keep_user.id, "session_id": keep_user.session_id, "timestamp": "old-client-time"}
    for path, payload in (("/evaluation/feedback", FEEDBACK), ("/evaluation/nasa-tlx", RATING)):
        assert TestClient(app).post(path, json=payload).status_code == 401
        assert keep.post(path, json=payload).status_code == 200
        response = remove.post(path, json={**payload, **identities})
        assert response.status_code == 200
        result = response.json()
        assert result["user_id"] == remove_user.id
        assert result["session_id"] == remove_user.session_id
        if path.endswith("nasa-tlx"):
            assert datetime.fromisoformat(result["timestamp"]).tzinfo is not None

    assert {row.user_id for row in stores.list_feedback()} == {remove_user.id, keep_user.id}
    assert {row.user_id for row in stores.list_nasa_tlx()} == {remove_user.id, keep_user.id}
    delete_user_account(remove_user.id)
    assert [row.user_id for row in stores.list_feedback()] == [keep_user.id]
    assert [row.user_id for row in stores.list_nasa_tlx()] == [keep_user.id]


def test_in_flight_research_writes_cannot_outlive_session(stores, monkeypatch) -> None:
    client, user = _signed_in("signed-out")
    delete_web_session(user.session_id)
    # Simulate a request whose auth dependency resolved before the session ended.
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    assert client.post("/evaluation/feedback", json=FEEDBACK).status_code == 401
    assert client.post("/evaluation/nasa-tlx", json=RATING).status_code == 401
    assert not stores.list_feedback()
    assert not stores.list_nasa_tlx()


def test_feedback_migrates_older_stores_without_losing_data() -> None:
    with closing(connect()) as connection, connection:
        connection.execute(
            """
            CREATE TABLE evaluation_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, ease_of_use INTEGER NOT NULL,
                trust INTEGER NOT NULL, productivity_gain INTEGER NOT NULL, mental_demand INTEGER NOT NULL,
                effort INTEGER NOT NULL, frustration INTEGER NOT NULL, notes TEXT NOT NULL
            )
            """
        )
        connection.execute("INSERT INTO evaluation_feedback VALUES (1, 'old-task', 1, 2, 3, 4, 5, 6, 'old-note')")

    store = evaluation.EvaluationStore()
    old, = store.list_feedback()
    assert (old.task_id, old.notes, old.user_id, old.session_id) == ("old-task", "old-note", "", "")
    assert evaluation.EvaluationStore().list_feedback() == [old]
