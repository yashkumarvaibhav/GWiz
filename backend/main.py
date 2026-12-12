from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Request, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

from backend.config.config import DEFAULT_SESSION_SECRET, get_settings
from backend.persistence.crypto import decode_token_key
from backend.persistence.db import initialize_database
from backend.agents.saver import setup_saver, teardown_saver
from backend.api.invites import router as invite_router
from backend.api.access import router as access_router
from backend.api.auth import _configured_origins, public_router as public_auth_router, router as auth_router
from backend.api.clarifications import router as clarifications_router
from backend.api.confirmations import router as confirmations_router
from backend.api.health import router as health_router
from backend.api.panels import router as panels_router
from backend.api.memory import router as memory_router
from backend.api.preferences import router as preferences_router
from backend.api.sessions import router as sessions_router
from backend.api.system import router as system_router
from backend.api.telemetry import router as telemetry_router
from backend.api.evaluation import router as evaluation_router
from backend.api.agent import router as agent_router
from backend.api.parse_plan import router as parse_plan_router
from backend.api.inbox import router as inbox_router
from backend.api.uploads import router as uploads_router
from backend.api.actions import router as actions_router
from backend.dependencies import get_current_user, require_legacy_agent_enabled
from backend.services.uploads_store import purge_expired_uploads
from backend.services.google_oauth import WorkspaceReconnectRequired


settings = get_settings()
frontend_dist = Path(__file__).resolve().parent / "static"
legal_dir = Path(__file__).resolve().parent / "legal"
reserved_prefixes = {
    "auth", "confirmations", "health", "panels", "preferences", "memory",
    "sessions", "system", "telemetry", "evaluation", "agent",
    "parse", "plan", "documents", "inbox", "uploads", "actions", "docs", "redoc", "openapi.json",
}


class _PathOnlyAccessLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn's h11 and httptools access records both pass
        # (client, method, request target, HTTP version, status).
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            client, method, target, version, status_code = args
            path = target.partition("?")[0]
            if path.startswith("/invite/"):
                path = "/invite/[redacted]"
            record.args = (client, method, path, version, status_code)
        return True


logging.getLogger("uvicorn.access").addFilter(_PathOnlyAccessLog())


def _validate_production_config() -> None:
    settings = get_settings()
    if settings.invite_only:
        if len(settings.tombstone_pepper.strip()) < 32 or settings.tombstone_pepper == settings.app_session_secret:
            raise RuntimeError("Set a separate persistent TOMBSTONE_PEPPER of at least 32 characters")
        if settings.app_session_secret.strip() in ("", DEFAULT_SESSION_SECRET):
            raise RuntimeError("Set APP_SESSION_SECRET for invite access")
    if settings.app_env != "production":
        return

    if not settings.app_token_key:
        raise RuntimeError("APP_TOKEN_KEY is required in production")
    try:
        decode_token_key(settings.app_token_key, strict=True)
    except ValueError:
        raise RuntimeError("APP_TOKEN_KEY must be valid base64 and decode to 32 bytes in production") from None

    if settings.app_session_secret.strip() in ("", DEFAULT_SESSION_SECRET):
        raise RuntimeError("APP_SESSION_SECRET must be set to a non-default value in production")
    if not settings.google_client_id.strip():
        raise RuntimeError("GOOGLE_CLIENT_ID is required in production")
    if not settings.google_client_secret.strip():
        raise RuntimeError("GOOGLE_CLIENT_SECRET is required in production")


@asynccontextmanager
async def lifespan(_: FastAPI):
    _validate_production_config()
    initialize_database()
    purge_expired_uploads()
    # Phase 7 M2.1: open the LangGraph SqliteSaver against the same DB.
    # Idempotent; safe even when the planner is never invoked (the
    # checkpoint tables sit unused until M3 lands real planning).
    setup_saver()
    try:
        yield
    finally:
        teardown_saver()


app = FastAPI(title=settings.app_name, lifespan=lifespan, openapi_url=None)


@app.exception_handler(WorkspaceReconnectRequired)
async def workspace_reconnect_error(_: Request, exc: WorkspaceReconnectRequired) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"code": exc.code, "detail": str(exc)},
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # The default response echoes invalid input, including passwords and reset tokens.
    if get_settings().invite_only and request.scope["path"].startswith("/auth/"):
        return JSONResponse({"detail": "Invalid account details"}, 422)
    return await request_validation_exception_handler(request, exc)


class InviteGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and get_settings().invite_only:
            request = Request(scope)
            origins = request.headers.getlist("origin")
            # Some existing Gmail reads can trigger AI work. Same-origin GETs
            # normally omit Origin, so also accept browser fetch metadata there.
            ai_read = request.method == "GET" and scope["path"].startswith(
                ("/actions/gmail-insight/", "/actions/for-thread/")
            )
            check_origin = request.method not in {"GET", "HEAD", "OPTIONS"} or (
                ai_read and (origins or request.headers.get("sec-fetch-site") != "same-origin")
            )
            if check_origin and (
                len(origins) != 1 or origins[0].lower() not in _configured_origins()
            ):
                return await JSONResponse({"detail": "Invalid origin"}, 403)(scope, receive, send)
        return await self.app(scope, receive, send)


app.add_middleware(InviteGuard)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(public_auth_router)
app.include_router(access_router)

api_router = APIRouter(dependencies=[Depends(get_current_user)])
for router in (
    invite_router, auth_router, confirmations_router, panels_router, memory_router, preferences_router,
    sessions_router, clarifications_router, system_router, telemetry_router, evaluation_router,
    inbox_router, uploads_router, actions_router,
):
    api_router.include_router(router)

legacy_router = APIRouter(dependencies=[Depends(require_legacy_agent_enabled), Depends(get_current_user)])
legacy_router.include_router(agent_router)
legacy_router.include_router(parse_plan_router)
app.include_router(legacy_router)


@api_router.get("/openapi.json", include_in_schema=False)
def openapi_schema():
    return app.openapi()


@api_router.get("/docs", include_in_schema=False)
def swagger_ui():
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title=f"{app.title} - Swagger UI",
        oauth2_redirect_url="/docs/oauth2-redirect",
    )


@api_router.get("/docs/oauth2-redirect", include_in_schema=False)
def swagger_oauth2_redirect():
    return get_swagger_ui_oauth2_redirect_html()


@api_router.get("/redoc", include_in_schema=False)
def redoc():
    return get_redoc_html(openapi_url="/openapi.json", title=f"{app.title} - ReDoc")


app.include_router(api_router)


@app.get("/", response_model=None)
def root():
    if frontend_dist.exists():
        return FileResponse(frontend_dist / "index.html")

    return JSONResponse(
        {
            "name": settings.app_name,
            "frontend": settings.frontend_base_url,
            "status": "backend-ready",
        }
    )


@app.api_route("/privacy", methods=["GET", "HEAD"], include_in_schema=False)
def privacy_policy() -> FileResponse:
    return FileResponse(legal_dir / "privacy.html")


@app.api_route("/terms", methods=["GET", "HEAD"], include_in_schema=False)
def terms_of_service() -> FileResponse:
    return FileResponse(legal_dir / "terms.html")


@app.get("/legal.css", include_in_schema=False)
def legal_styles() -> Response:
    # Reuse the bundled Fontsource faces, including their hashed URLs and unicode ranges.
    faces = [
        rule
        for sheet in (frontend_dist / "assets").glob("*.css")
        for rule in re.findall(r"@font-face\s*\{[^}]+\}", sheet.read_text())
        if "bricolage-grotesque-" in rule or "dm-sans-" in rule
    ]
    return Response("\n".join([*faces, (legal_dir / "legal.css").read_text()]), media_type="text/css")


@app.get("/legal.js", include_in_schema=False)
def legal_script() -> FileResponse:
    return FileResponse(legal_dir / "legal.js")


@app.get("/{full_path:path}", response_model=None)
def spa_fallback(full_path: str):
    top_level = full_path.split("/", 1)[0]

    if top_level in reserved_prefixes:
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    if not frontend_dist.exists():
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    requested_path = (frontend_dist / full_path).resolve()
    if not requested_path.is_relative_to(frontend_dist.resolve()):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    if requested_path.exists() and requested_path.is_file():
        return FileResponse(requested_path)

    if top_level == "assets":
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    return FileResponse(frontend_dist / "index.html")
