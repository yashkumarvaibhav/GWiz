from __future__ import annotations

from uuid import UUID

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.routing import Route

from backend import main
from backend.config.config import get_settings

# Keep this list independent of how the application registers its routers.
PUBLIC_ROUTES = {
    ("GET", "/health"),
    ("GET", "/auth/google/login"),
    ("GET", "/auth/google/callback"),
    ("POST", "/auth/logout"),
    ("GET", "/privacy"), ("HEAD", "/privacy"),
    ("GET", "/terms"), ("HEAD", "/terms"),
    ("GET", "/legal.css"),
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
