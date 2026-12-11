"""OAuth callback and post-login redirects only use configured origins."""
from __future__ import annotations

import pytest
from starlette.requests import Request

from backend.api import auth
from backend.config.config import get_settings


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "app_base_url", "https://trygwiz.live", raising=True)
    monkeypatch.setattr(s, "frontend_base_url", "https://trygwiz.live", raising=True)
    monkeypatch.setattr(s, "cors_origins", "https://trygwiz.live,http://localhost:5173", raising=True)
    yield s
    get_settings.cache_clear()


def _request(headers: dict[str, str] | None = None, cookies: dict[str, str] | None = None) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    if cookies:
        raw.append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()))
    scope = {
        "type": "http",
        "method": "GET",
        "scheme": "http",
        "server": ("127.0.0.1", 8002),
        "path": "/auth/google/login",
        "query_string": b"",
        "headers": raw,
    }
    return Request(scope)


def test_callback_defaults_to_app_base_url(settings) -> None:
    assert auth._oauth_callback_url(_request()) == "https://trygwiz.live/auth/google/callback"


def test_callback_ignores_untrusted_referer_and_forwarded_host(settings) -> None:
    request = _request({"referer": "https://evil.example/page", "x-forwarded-host": "evil.example"})
    assert auth._oauth_callback_url(request) == "https://trygwiz.live/auth/google/callback"


def test_callback_uses_configured_dev_proxy_origin(settings) -> None:
    request = _request({"origin": "http://localhost:5173"})
    assert auth._oauth_callback_url(request) == "http://localhost:5173/auth/google/callback"


def test_post_login_redirect_ignores_tampered_return_to_cookie(settings) -> None:
    cookie = {auth._oauth_return_to_cookie_name(): "https://evil.example"}
    request = _request({"referer": "https://evil.example/"}, cookie)
    assert auth._redirect_to_frontend_for_request(request, "/?login=success") == "https://trygwiz.live/?login=success"


def test_post_login_redirect_keeps_trusted_return_to_cookie(settings) -> None:
    cookie = {auth._oauth_return_to_cookie_name(): "http://localhost:5173"}
    assert auth._redirect_to_frontend_for_request(_request(cookies=cookie), "/") == "http://localhost:5173/"
