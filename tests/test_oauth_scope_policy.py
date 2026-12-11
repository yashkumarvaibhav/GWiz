from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from backend.api import auth
from backend.chat_engine import _current_access_token
from backend.config.config import SIGN_IN_SCOPES, get_settings
from backend.main import app
from backend.persistence.db import create_web_session, upsert_user_with_tokens
from backend.session import sign_session_id

REMOVED_SCOPE = "https://www.googleapis.com/auth/script.projects"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
GOOGLE_EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
PROFILE = {"sub": "scope-test", "email": "scope@example.com"}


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
