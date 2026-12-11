from __future__ import annotations

from urllib.parse import urlencode

import httpx

from backend.config.config import SIGN_IN_SCOPES, get_settings, normalize_google_scopes


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105  Public Google OAuth endpoint URL.
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class WorkspaceReconnectRequired(ValueError):
    code = "workspace_reconnect_required"

    def __init__(self) -> None:
        super().__init__("Reconnect Google Workspace to grant the current GWiz permissions.")


def build_google_auth_url(
    *,
    state: str,
    requested_scopes: list[str] | None = None,
    redirect_uri: str | None = None,
) -> str:
    settings = get_settings()
    scopes = set(settings.base_scopes)
    if requested_scopes is not None:
        scopes.intersection_update(normalize_google_scopes(requested_scopes))
        scopes.update(SIGN_IN_SCOPES)
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": redirect_uri or settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(sorted(scopes)),
        "state": state,
        "access_type": "offline",
        "include_granted_scopes": "false",
        "prompt": "consent",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_tokens(code: str, *, redirect_uri: str | None = None) -> dict:
    settings = get_settings()
    payload = {
        "code": code,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "redirect_uri": redirect_uri or settings.google_redirect_uri,
        "grant_type": "authorization_code",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(GOOGLE_TOKEN_URL, data=payload)
        response.raise_for_status()
        return response.json()


def refresh_google_access_token(refresh_token: str) -> dict:
    settings = get_settings()
    payload = {
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    with httpx.Client(timeout=20.0) as client:
        response = client.post(GOOGLE_TOKEN_URL, data=payload)
        response.raise_for_status()
        return response.json()


async def fetch_google_userinfo(access_token: str) -> dict:
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(GOOGLE_USERINFO_URL, headers=headers)
        response.raise_for_status()
        return response.json()


def revoke_google_token(token: str) -> None:
    with httpx.Client(timeout=5.0) as client:
        response = client.post(GOOGLE_REVOKE_URL, data={"token": token})
        response.raise_for_status()
