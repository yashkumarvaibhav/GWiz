from __future__ import annotations

from fastapi import APIRouter

from backend.config.config import get_settings
from backend.services.gws import gws_version, is_gws_available, resolve_gws_binary
from backend.models.schemas import GwsStatus, HealthResponse, SetupStatus


router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    oauth_configured = bool(settings.google_client_id and settings.google_client_secret)
    session_secret_configured = (
        bool(settings.app_session_secret.strip())
        and settings.app_session_secret != "change-this-session-secret"  # noqa: S105  Checks for the default placeholder.
    )

    return HealthResponse(
        status="ok",
        app=settings.app_name,
        database_path=str(settings.database_path),
        gws=GwsStatus(
            configured_path=settings.gws_bin_path,
            resolved_path=resolve_gws_binary(),
            available=is_gws_available(),
            version=gws_version(),
        ),
        setup=SetupStatus(
            oauth_configured=oauth_configured,
            session_secret_configured=session_secret_configured,
            explicit_token_key_configured=bool(settings.app_token_key),
        ),
        demo_mode=settings.workspace_demo_mode,
    )
