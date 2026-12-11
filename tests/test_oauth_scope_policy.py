from __future__ import annotations

import re
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from backend.api import auth
from backend import chat_engine
from backend.chat_engine import _current_access_token
from backend.config.config import SIGN_IN_SCOPES, get_settings
from backend.main import app
from backend.observability import langsmith_helpers
from backend.persistence.db import connect, create_web_session, get_user_token_state, upsert_user_with_tokens
from backend.session import sign_session_id

REMOVED_SCOPE = "https://www.googleapis.com/auth/script.projects"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
GOOGLE_EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
PROFILE = {"sub": "scope-test", "email": "scope@example.com"}
EXACT_GOOGLE_SCOPE_RESPONSE = (
    "email profile https://www.googleapis.com/auth/userinfo.profile https://www.googleapis.com/auth/userinfo.email "
    "openid https://www.googleapis.com/auth/drive https://www.googleapis.com/auth/chat.memberships.readonly "
    "https://www.googleapis.com/auth/chat.messages.readonly https://www.googleapis.com/auth/chat.messages.create "
    "https://www.googleapis.com/auth/chat.spaces.readonly https://www.googleapis.com/auth/contacts.other.readonly "
    "https://www.googleapis.com/auth/contacts https://www.googleapis.com/auth/calendar.calendarlist.readonly "
    "https://www.googleapis.com/auth/calendar.events.freebusy https://www.googleapis.com/auth/calendar.events "
    "https://www.googleapis.com/auth/gmail.modify https://www.googleapis.com/auth/directory.readonly "
    "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly "
    "https://www.googleapis.com/auth/classroom.announcements.readonly "
    "https://www.googleapis.com/auth/classroom.student-submissions.students.readonly "
    "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly "
    "https://www.googleapis.com/auth/classroom.profile.emails https://www.googleapis.com/auth/classroom.profile.photos "
    "https://www.googleapis.com/auth/classroom.rosters.readonly https://www.googleapis.com/auth/classroom.courses.readonly "
    "https://www.googleapis.com/auth/tasks"
)


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_SCOPES", REMOVED_SCOPE)
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "ci-client.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "google_client_secret", "ci-placeholder")
    return settings


def _login(client: TestClient):
    response = client.get("/auth/google/login", params={"scope": REMOVED_SCOPE})
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["include_granted_scopes"] == ["false"]
    return query


def _old_account():
    return upsert_user_with_tokens(
        profile=PROFILE, refresh_token="legacy-refresh", access_token="legacy-access",
        expires_in=3600, scopes=["openid", GMAIL_SCOPE, REMOVED_SCOPE],
    )


def test_login_scopes_match_privacy_policy_even_with_stale_override(settings) -> None:
    query = _login(TestClient(app, follow_redirects=False))
    scopes = query["scope"][0].split()
    privacy = Path(__file__).resolve().parents[1] / "backend/legal/privacy.html"
    scope_list = privacy.read_text().split('<ul id="google-oauth-scopes">', 1)[1].split("</ul>", 1)[0]
    documented = re.findall(r"<code>([^<]+)</code>", scope_list)
    assert sorted(scopes) == sorted(documented) == sorted(settings.base_scopes)
    assert len(scopes) == len(set(scopes)) == 24
    assert REMOVED_SCOPE not in scopes


def test_scope_upgrade_cannot_reintroduce_removed_scopes(settings) -> None:
    user_id = _old_account()
    cookies = {settings.session_cookie_name: sign_session_id(create_web_session(user_id))}
    client = TestClient(app, cookies=cookies)
    response = client.post("/auth/scope_upgrade", json={"scopes": [REMOVED_SCOPE, GMAIL_SCOPE]})
    assert response.status_code == 200
    query = parse_qs(urlsplit(response.json()["auth_url"]).query)
    assert query["include_granted_scopes"] == ["false"]
    assert set(query["scope"][0].split()) == {*SIGN_IN_SCOPES, GMAIL_SCOPE}


def test_first_sign_in_accepts_the_exact_google_scope_response(settings, monkeypatch) -> None:
    async def exchange(*_args, **_kwargs):
        return {
            "access_token": "fixture-access",
            "refresh_token": "fixture-refresh",
            "expires_in": 3600,
            "scope": EXACT_GOOGLE_SCOPE_RESPONSE,
        }

    async def profile(_token):
        return PROFILE

    monkeypatch.setattr(auth, "exchange_code_for_tokens", exchange)
    monkeypatch.setattr(auth, "fetch_google_userinfo", profile)
    with connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0

    client = TestClient(app, follow_redirects=False)
    state = _login(client)["state"][0]
    callback = client.get("/auth/google/callback", params={"state": state, "code": "fixture-code"})
    assert callback.status_code == 302
    assert urlsplit(callback.headers["location"]).query == "login=success"

    me = client.get("/auth/me")
    assert me.status_code == 200
    payload = me.json()
    canonical = sorted(settings.base_scopes)
    assert payload["scopes"] == canonical
    assert get_user_token_state(payload["user"]["id"])["scopes_csv"].split(",") == canonical


@pytest.mark.parametrize("contacts_alias", ["https://www.google.com/m8/feeds", "https://www.google.com/m8/feeds/"])
def test_refresh_stores_canonical_scopes(settings, monkeypatch, contacts_alias) -> None:
    user_id = upsert_user_with_tokens(
        profile=PROFILE, refresh_token="fixture-refresh", access_token="expired-access",
        expires_in=-60, scopes=settings.base_scopes,
    )
    scope = EXACT_GOOGLE_SCOPE_RESPONSE.replace("https://www.googleapis.com/auth/contacts ", contacts_alias + " ")
    monkeypatch.setattr(chat_engine, "refresh_google_access_token", lambda _token: {
        "access_token": "new-access", "scope": scope, "expires_in": 3600,
    })
    assert _current_access_token(user_id) == "new-access"
    assert get_user_token_state(user_id)["scopes_csv"].split(",") == sorted(settings.base_scopes)


def test_auth_me_canonicalizes_scopes_from_an_existing_row(settings) -> None:
    user_id = upsert_user_with_tokens(
        profile=PROFILE, refresh_token="fixture-refresh", access_token="fixture-access",
        expires_in=3600, scopes=settings.base_scopes,
    )
    with connect() as connection:
        connection.execute(
            "UPDATE user_tokens SET scopes_csv = ? WHERE user_id = ?",
            (",".join(EXACT_GOOGLE_SCOPE_RESPONSE.split()), user_id),
        )
    cookies = {settings.session_cookie_name: sign_session_id(create_web_session(user_id))}
    me = TestClient(app, cookies=cookies).get("/auth/me")
    assert me.status_code == 200
    assert me.json()["scopes"] == sorted(settings.base_scopes)


def test_old_tokens_require_reconnect_and_narrowing_requires_a_fresh_refresh_token(settings, monkeypatch) -> None:
    user_id = _old_account()
    with pytest.raises(ValueError, match="Reconnect"):
        _current_access_token(user_id)

    async def profile(_token):
        return PROFILE

    monkeypatch.setattr(auth, "fetch_google_userinfo", profile)
    client = TestClient(app, follow_redirects=False)

    def authorize(scopes: str, refresh: str | None):
        async def exchange(*_args, **_kwargs):
            return {"access_token": "new-access", "expires_in": 3600, "scope": scopes, "refresh_token": refresh}

        monkeypatch.setattr(auth, "exchange_code_for_tokens", exchange)
        state = _login(client)["state"][0]
        return client.get("/auth/google/callback", params={"state": state, "code": "test-code"})

    assert authorize(f"openid {REMOVED_SCOPE}", "new-refresh").status_code == 409
    assert authorize(f"openid {GOOGLE_EMAIL_SCOPE} {GMAIL_SCOPE}", None).status_code == 409
    with pytest.raises(ValueError, match="Reconnect"):
        _current_access_token(user_id)
    assert authorize(f"openid {GOOGLE_EMAIL_SCOPE} {GMAIL_SCOPE}", "new-refresh").status_code == 302
    assert _current_access_token(user_id) == "new-access"
    assert client.get("/auth/me").json()["user"]["id"] == user_id


@pytest.mark.parametrize("tracing", [False, True])
def test_workspace_routes_return_the_reconnect_code_for_an_old_grant(settings, monkeypatch, tracing) -> None:
    user_id = _old_account()
    monkeypatch.setattr(langsmith_helpers, "is_tracing_enabled", lambda: tracing)
    monkeypatch.setattr(langsmith_helpers, "_langsmith_trace", lambda **_: nullcontext(SimpleNamespace(metadata={})))
    cookies = {settings.session_cookie_name: sign_session_id(create_web_session(user_id))}
    client = TestClient(app, cookies=cookies)
    for path in ("/panels/gmail/threads", "/panels/calendar/calendars"):
        response = client.get(path)
        assert response.status_code == 409
        assert response.json() == {
            "code": "workspace_reconnect_required",
            "detail": "Reconnect Google Workspace to grant the current GWiz permissions.",
        }


def test_workspace_route_returns_the_reconnect_code_when_refresh_returns_excess_scopes(settings, monkeypatch) -> None:
    user_id = upsert_user_with_tokens(
        profile=PROFILE, refresh_token="fixture-refresh", access_token="expired-access",
        expires_in=-60, scopes=["openid", GMAIL_SCOPE],
    )
    monkeypatch.setattr(chat_engine, "refresh_google_access_token", lambda _token: {
        "access_token": "excess-scope-access", "scope": f"openid {GMAIL_SCOPE} {REMOVED_SCOPE}", "expires_in": 3600,
    })
    cookies = {settings.session_cookie_name: sign_session_id(create_web_session(user_id))}
    response = TestClient(app, cookies=cookies).get("/panels/gmail/threads")
    assert response.status_code == 409
    assert response.json()["code"] == "workspace_reconnect_required"
