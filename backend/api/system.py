"""/system/status — aggregate health + capability report.

Ported from partner's backend/main.py @app.get("/system/status") handler.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from backend.config.config import DEFAULT_SESSION_SECRET, get_settings
from backend.config.system_status import system_status
from backend.models.schemas import GwsStatus, HealthResponse, SetupStatus
from backend.services.gws import gws_version, resolve_gws_binary


router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status")
def get_system_status() -> dict[str, Any]:
    return system_status()


@router.get("/health", response_model=HealthResponse)
def get_system_health() -> HealthResponse:
    settings = get_settings()
    resolved_gws = resolve_gws_binary()
    oauth_configured = bool(settings.google_client_id and settings.google_client_secret)
    session_secret_configured = (
        bool(settings.app_session_secret.strip())
        and settings.app_session_secret != DEFAULT_SESSION_SECRET
    )

    return HealthResponse(
        status="ok",
        app=settings.app_name,
        database_path=str(settings.database_path),
        gws=GwsStatus(
            configured_path=settings.gws_bin_path,
            resolved_path=resolved_gws,
            available=resolved_gws is not None,
            version=gws_version(),
        ),
        setup=SetupStatus(
            oauth_configured=oauth_configured,
            session_secret_configured=session_secret_configured,
            explicit_token_key_configured=bool(settings.app_token_key),
        ),
        demo_mode=settings.workspace_demo_mode,
    )
