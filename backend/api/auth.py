from __future__ import annotations

import logging
import secrets
from typing import Literal
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel

from backend.api.access import digest

from backend.api.actions import invalidate_gmail_insights
from backend.api.panels import invalidate_gmail_cache
from backend.config.config import get_settings, normalize_google_scopes
from backend.persistence.accounts import delete_user_account
from backend.persistence.crypto import decrypt_token
from backend.persistence.db import BindingError, create_web_session, delete_web_session, upsert_user_with_tokens
from backend.dependencies import CurrentUser, get_current_user
from backend.services.google_oauth import (
    build_google_auth_url,
    exchange_code_for_tokens,
    fetch_google_userinfo,
    revoke_google_token,
)
from backend.models.schemas import AuthMeResponse, ScopeUpgradeRequest, ScopeUpgradeResponse, UserProfile
from backend.session import sign_session_id, unsign_session_id


router = APIRouter(prefix="/auth", tags=["auth"])
public_router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)


OAUTH_REDIRECT_URI_COOKIE_SUFFIX = "_redirect_uri"
OAUTH_RETURN_TO_COOKIE_SUFFIX = "_return_to"


def _ensure_google_oauth_settings() -> None:
    settings = get_settings()

    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured",
        )


def _redirect_to_frontend(path: str = "/") -> str:
    settings = get_settings()
    return f"{settings.frontend_base_url.rstrip('/')}" + path


def _oauth_redirect_cookie_name() -> str:
    settings = get_settings()
    return f"{settings.oauth_state_cookie_name}{OAUTH_REDIRECT_URI_COOKIE_SUFFIX}"


def _oauth_return_to_cookie_name() -> str:
    settings = get_settings()
    return f"{settings.oauth_state_cookie_name}{OAUTH_RETURN_TO_COOKIE_SUFFIX}"


def _origin_of(url: str) -> str:
    parsed = urlsplit(url.strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}".lower()
    return ""


def _configured_origins() -> set[str]:
    """Origins this deployment serves: the app, the frontend and the CORS list."""
    settings = get_settings()
    origins = {_origin_of(settings.app_base_url), _origin_of(settings.frontend_base_url)}
    origins.update(_origin_of(origin) for origin in settings.cors_origin_list)
    origins.discard("")
    return origins


def _oauth_callback_url(request: Request) -> str:
    # Origin/Referer are client-controlled, so they only pick between configured
    # origins (e.g. the Vite dev proxy vs the backend); otherwise use APP_BASE_URL.
    settings = get_settings()
    callback_origin = _frontend_origin_from_request(request) or _origin_of(settings.app_base_url)
    return f"{callback_origin}/auth/google/callback"


def _frontend_origin_from_request(request: Request) -> str:
    candidate = _origin_of(request.headers.get("origin") or request.headers.get("referer") or "")
    return candidate if candidate in _configured_origins() else ""


def _redirect_to_frontend_for_request(request: Request, path: str = "/") -> str:
    return_to = request.cookies.get(_oauth_return_to_cookie_name())
    if return_to and _origin_of(return_to) in _configured_origins():
        return f"{return_to.rstrip('/')}" + path
    frontend_origin = _frontend_origin_from_request(request)
    if frontend_origin:
        return f"{frontend_origin.rstrip('/')}" + path
    return _redirect_to_frontend(path)


def _set_oauth_flow_cookies(response: Response, *, state: str, redirect_uri: str, return_to: str, max_age: int) -> None:
    settings = get_settings()
    cookie_kwargs = {
        "httponly": True,
        "secure": settings.is_secure_cookie,
        "samesite": "lax",
        "max_age": max_age,
    }
    response.set_cookie(settings.oauth_state_cookie_name, state, **cookie_kwargs)
    response.set_cookie(_oauth_redirect_cookie_name(), redirect_uri, **cookie_kwargs)
    response.set_cookie(_oauth_return_to_cookie_name(), return_to, **cookie_kwargs)


def _clear_oauth_flow_cookies(response: Response) -> None:
    settings = get_settings()
    for key in (settings.oauth_state_cookie_name, _oauth_redirect_cookie_name(), _oauth_return_to_cookie_name()):
        response.delete_cookie(key, secure=settings.invite_only, httponly=settings.invite_only)


def _state_signer():
    return URLSafeTimedSerializer(get_settings().app_session_secret, salt="google-connect")


def _state(user: CurrentUser | None, uri: str):
    nonce = secrets.token_urlsafe(32)
    if get_settings().invite_only and user:
        return _state_signer().dumps([digest(user.session_id), uri, nonce])
    return nonce


@public_router.get("/config")
def auth_config() -> dict[str, bool]:
    """Expose non-sensitive auth mode flags needed before sign-in."""
    return {"invite_only": get_settings().invite_only}


@public_router.head("/google/login", include_in_schema=False)
def google_login_available() -> Response:
    """Check readiness without starting an OAuth flow or setting state cookies."""
    _ensure_google_oauth_settings()
    return Response()


@public_router.get("/google/login")
async def google_login(request: Request) -> RedirectResponse:
    user = None
    if get_settings().invite_only:
        try:
            user = get_current_user(request)
        except HTTPException:
            return RedirectResponse(_redirect_to_frontend("/?signin=1"), 302)
    _ensure_google_oauth_settings()
    redirect_uri = _oauth_callback_url(request)
    state = _state(user, redirect_uri)
    auth_url = build_google_auth_url(state=state, redirect_uri=redirect_uri)
    response = RedirectResponse(auth_url, status_code=status.HTTP_302_FOUND)
    _set_oauth_flow_cookies(
        response,
        state=state,
        redirect_uri=redirect_uri,
        return_to=_frontend_origin_from_request(request) or _redirect_to_frontend(),
        max_age=600,
    )
    return response


@public_router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    cookie_state = request.cookies.get(settings.oauth_state_cookie_name)
    redirect_uri = request.cookies.get(_oauth_redirect_cookie_name()) or _oauth_callback_url(request)

    if error:
        logger.warning("Google OAuth returned an error")
        if settings.invite_only:
            error = "access_denied"
        response = RedirectResponse(_redirect_to_frontend_for_request(request, f"/?auth_error={error}"), status_code=status.HTTP_302_FOUND)
        _clear_oauth_flow_cookies(response)
        return response

    matches = bool(state and cookie_state and secrets.compare_digest(state.encode(), cookie_state.encode()))
    if not code or not matches:
        logger.warning(
            "OAuth state check failed: code=%s state=%s state_cookie=%s match=%s",
            bool(code),
            bool(state),
            bool(cookie_state),
            matches,
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="OAuth state validation failed")

    login = None
    if settings.invite_only:
        login = get_current_user(request)
        try:
            binding = _state_signer().loads(state, max_age=600)
        except BadSignature:
            binding = None
        if not binding or binding[:2] != [digest(login.session_id), redirect_uri]:
            raise HTTPException(400, "OAuth state validation failed")

    try:
        token_payload = await exchange_code_for_tokens(code, redirect_uri=redirect_uri)
        access_token = token_payload["access_token"]
        profile = await fetch_google_userinfo(access_token)
    except httpx.HTTPError as exc:
        logger.warning("Google OAuth code exchange or profile lookup failed")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Google OAuth exchange failed") from exc

    granted_scopes = normalize_google_scopes(token_payload.get("scope", "").split()) or set(settings.base_scopes)
    try:
        if not granted_scopes <= set(settings.base_scopes):
            raise ValueError("Google returned permissions outside the GWiz scope list.")
        user_id = upsert_user_with_tokens(
            profile=profile,
            refresh_token=token_payload.get("refresh_token"),
            access_token=access_token,
            expires_in=token_payload.get("expires_in"),
            scopes=sorted(granted_scopes),
            **({"login_session": login.session_id} if login else {}),
        )
    except BindingError as exc:
        response = RedirectResponse(_redirect_to_frontend_for_request(request, f"/?auth_error={exc}"), 302)
        _clear_oauth_flow_cookies(response)
        return response
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Remove GWiz access in your Google Account, then reconnect to grant the current permissions.",
        ) from exc
    session_id = login.session_id if login else create_web_session(user_id)

    response = RedirectResponse(_redirect_to_frontend_for_request(request, "/?login=success"), status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        settings.session_cookie_name,
        sign_session_id(session_id),
        httponly=True,
        secure=settings.is_secure_cookie,
        samesite="lax",
        max_age=60 * 60 * 24 * 14,
    )
    _clear_oauth_flow_cookies(response)
    return response


@router.get("/me", response_model=AuthMeResponse)
def auth_me(current_user: CurrentUser = Depends(get_current_user)) -> AuthMeResponse:
    settings = get_settings()
    return AuthMeResponse(
        user=UserProfile(
            id=current_user.id,
            email=current_user.email,
            name=current_user.name,
            picture_url=current_user.picture_url,
        ),
        scopes=current_user.scopes,
        recommended_scopes=settings.base_scopes,
        invite_only=settings.invite_only,
        is_operator=bool(current_user.email and current_user.email.casefold() in settings.operator_email_set),
    )


@router.post("/scope_upgrade", response_model=ScopeUpgradeResponse)
def scope_upgrade(
    request: Request,
    payload: ScopeUpgradeRequest,
    response: Response,
    current_user: CurrentUser = Depends(get_current_user),
) -> ScopeUpgradeResponse:
    _ensure_google_oauth_settings()
    requested_scopes = current_user.scopes + payload.scopes
    redirect_uri = _oauth_callback_url(request)
    state = _state(current_user, redirect_uri)
    auth_url = build_google_auth_url(state=state, requested_scopes=requested_scopes, redirect_uri=redirect_uri)
    _set_oauth_flow_cookies(
        response,
        state=state,
        redirect_uri=redirect_uri,
        return_to=_frontend_origin_from_request(request) or _redirect_to_frontend(),
        max_age=600,
    )
    return ScopeUpgradeResponse(auth_url=auth_url)


@public_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request) -> Response:
    settings = get_settings()
    signed_session = request.cookies.get(settings.session_cookie_name)

    if signed_session:
        session_id = unsign_session_id(signed_session)
        if session_id:
            delete_web_session(session_id)

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(settings.session_cookie_name, secure=settings.invite_only, httponly=settings.invite_only)
    return response


class DeleteAccountRequest(BaseModel):
    confirmation: Literal["DELETE"]


@router.post("/account/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    payload: DeleteAccountRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    tokens = delete_user_account(current_user.id)
    invalidate_gmail_cache(current_user.id, include_attachments=True)
    invalidate_gmail_insights(current_user.id)
    if tokens is not None:
        try:
            try:
                token = decrypt_token(tokens["refresh_token_enc"])
            except (InvalidTag, ValueError):
                # A damaged refresh token should not prevent revocation
                # using an available access token.
                if not tokens["access_token"]:
                    raise
                token = decrypt_token(tokens["access_token"])
            revoke_google_token(token)
        except (httpx.HTTPError, InvalidTag, ValueError):
            logger.warning("Google OAuth revocation failed after local account deletion")

    settings = get_settings()
    response = Response(status_code=status.HTTP_204_NO_CONTENT, headers={"Clear-Site-Data": '"cache"'})
    response.delete_cookie(
        settings.session_cookie_name, httponly=True, secure=settings.is_secure_cookie, samesite="lax"
    )
    _clear_oauth_flow_cookies(response)
    return response
