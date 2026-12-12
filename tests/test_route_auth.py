from __future__ import annotations

from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.routing import Route

from backend import main
from backend.api import system
from backend.config.config import get_settings
from backend.persistence.db import create_web_session, upsert_user_with_tokens
from backend.session import sign_session_id

# Keep this list independent of how the application registers its routers.
PUBLIC_ROUTES = {
    ("GET", "/invite/{token}"),
    ("GET", "/auth/invite"),
    ("POST", "/auth/availability"),
    ("POST", "/auth/signup"),
    ("POST", "/auth/signin"),
    ("POST", "/auth/reset/check"),
    ("POST", "/auth/reset"),
    ("GET", "/auth/config"),
    ("GET", "/health"),
    ("HEAD", "/health"),
    ("GET", "/auth/google/login"),
    ("HEAD", "/auth/google/login"),
    ("GET", "/auth/google/callback"),
    ("POST", "/auth/logout"),
    ("GET", "/privacy"), ("HEAD", "/privacy"),
    ("GET", "/terms"), ("HEAD", "/terms"),
    ("GET", "/legal.css"),
    ("GET", "/legal.js"),
    ("GET", "/"),
    ("GET", "/{full_path:path}"),
}


def _assert_nonpublic_routes_require_session(app: FastAPI, public_routes: set[tuple[str, str]]) -> None:
    client = TestClient(app, follow_redirects=False, raise_server_exceptions=False)
    public = set()
    failures = []
    # FastAPI resolves nested includes with prefixes and inherited dependencies.
    # Use its route contexts so hidden endpoints and non-OpenAPI methods are included.
    for route in iter_route_contexts(app.routes):
        assert isinstance(route.original_route, Route) and route.path and route.methods, (
            f"Add an auth check for route {route!r}"
        )
        # Give typed path converters concrete values for the unauthenticated requests.
        values = {"IntegerConvertor": 1, "FloatConvertor": 1.0, "UUIDConvertor": UUID(int=1)}
        params = {name: values.get(type(conv).__name__, "route-auth-test") for name, conv in route.param_convertors.items()}
        path = str(route.url_path_for(route.name, **params))
        for method in sorted(route.methods):
            key = method, route.path
            if key in public_routes:
                public.add(key)
                continue
            response = client.request(method, path)
            if response.status_code != 401 or (method != "HEAD" and response.json()["detail"] != "Not authenticated"):
                failures.append(f"{method} {route.path} returned {response.status_code}")
    assert public == public_routes
    assert not failures, "\n".join(failures)


def test_every_registered_nonpublic_route_requires_a_session(monkeypatch) -> None:
    # Exercise the protected path even for routes normally disabled by the legacy flag.
    monkeypatch.setattr(get_settings(), "workspace_agent_legacy_enabled", True)
    _assert_nonpublic_routes_require_session(main.app, PUBLIC_ROUTES)


def test_route_auth_walk_catches_an_unprotected_nested_route() -> None:
    app = FastAPI(openapi_url=None)
    outer = APIRouter(prefix="/outer")
    inner = APIRouter(prefix="/inner")

    @inner.get("/unchecked/{item_id:int}", include_in_schema=False)
    def unprotected_route(item_id: int):
        return {"item_id": item_id}

    outer.include_router(inner)
    app.include_router(outer)

    with pytest.raises(AssertionError, match=r"GET /outer/inner/unchecked/\{item_id:int\} returned 200"):
        _assert_nonpublic_routes_require_session(app, set())


def test_public_routes_work_and_spa_does_not_serve_private_api_paths(monkeypatch, tmp_path) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "ci-client.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "google_client_secret", "ci-placeholder")
    monkeypatch.setattr(main, "frontend_dist", tmp_path)
    (tmp_path / "index.html").write_text("public SPA")
    (tmp_path / "asset.txt").write_text("public asset")
    client = TestClient(main.app, follow_redirects=False)
    for path in ("/health", "/privacy", "/terms", "/legal.css"):
        assert client.get(path).status_code == 200
    assert client.get("/auth/google/login").status_code == 302
    assert client.get("/auth/google/callback").status_code == 400
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/").text == "public SPA"
    assert client.get("/asset.txt").text == "public asset"
    assert client.get("/chat/example").text == "public SPA"
    assert client.get("/system/status").status_code == 401
    assert client.get("/evaluation/not-a-route").status_code == 404
    assert main.spa_fallback("../outside-static").status_code == 404


def test_vite_assets_return_a_file_or_404_and_chat_links_get_the_spa(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "frontend_dist", tmp_path)
    (tmp_path / "index.html").write_text("<html>SPA shell</html>")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index-abcd.js").write_text("export {};")
    client = TestClient(main.app)

    asset = client.get("/assets/index-abcd.js")
    assert asset.status_code == 200
    assert asset.text == "export {};"
    assert asset.headers["content-type"].split(";")[0] in ("text/javascript", "application/javascript")

    missing = client.get("/assets/index-old.js")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Not Found"}

    chat = client.get("/chat/x")
    assert chat.status_code == 200
    assert chat.text == "<html>SPA shell</html>"


def test_health_is_public_liveness_and_requires_a_session_for_diagnostics(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "gws_bin_path", "/fake/configured/gws")
    monkeypatch.setattr(settings, "workspace_demo_mode", True)
    resolve_gws = Mock(return_value="/fake/resolved/gws")
    gws_version = Mock(return_value="gws fixture")
    monkeypatch.setattr(system, "resolve_gws_binary", resolve_gws)
    monkeypatch.setattr(system, "gws_version", gws_version)

    client = TestClient(main.app)
    public = client.get("/health")
    assert public.status_code == 200
    assert public.json() == {"status": "ok"}
    head = client.head("/health")
    assert head.status_code == 200
    assert head.content == b""
    assert client.get("/system/health").status_code == 401
    resolve_gws.assert_not_called()
    gws_version.assert_not_called()

    user_id = upsert_user_with_tokens(
        profile={"sub": "diagnostics-user", "email": "diagnostics@example.test"},
        refresh_token="fixture-refresh",
        access_token="fixture-access",
        expires_in=3600,
        scopes=["openid"],
    )
    client.cookies.set(settings.session_cookie_name, sign_session_id(create_web_session(user_id)))
    signed_in = client.get("/system/health")
    assert signed_in.status_code == 200
    details = signed_in.json()
    assert details["database_path"] == str(settings.database_path)
    assert details["demo_mode"] is True
    assert details["gws"] == {
        "available": True,
        "configured_path": "/fake/configured/gws",
        "resolved_path": "/fake/resolved/gws",
        "version": "gws fixture",
    }
    assert client.get("/health").json() == {"status": "ok"}
    resolve_gws.assert_called_once()
    gws_version.assert_called_once()


@pytest.mark.parametrize(("configured", "expected"), [(True, 200), (False, 503)])
def test_google_login_readiness_does_not_redirect_or_create_state(monkeypatch, configured, expected):
    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "fixture-client")
    monkeypatch.setattr(settings, "google_client_secret", "fixture-configured" if configured else "")
    response = TestClient(main.app, follow_redirects=False).head("/auth/google/login")
    assert response.status_code == expected
    assert response.content == b""
    assert "location" not in response.headers
    assert "set-cookie" not in response.headers
