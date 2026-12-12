from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field
from fastapi import Depends, HTTPException, Request, status

from backend.config.config import get_settings, normalize_google_scopes
from backend.persistence.db import get_session_user
from backend.session import unsign_session_id


class CurrentUser(BaseModel):
    session_id: str
    id: str
    email: str
    name: str | None = None
    picture_url: str | None = None
    scopes: list[str] = Field(default_factory=list)


def get_current_user(request: Request) -> CurrentUser:
    settings = get_settings()
    signed_session = request.cookies.get(settings.session_cookie_name)
    if not signed_session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    session_id = unsign_session_id(signed_session)
    if not session_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session")

    row = get_session_user(session_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")

    if settings.invite_only:
        if row["login_version"] != row["session_version"] or (
            datetime.now(UTC) - datetime.fromisoformat(row["login_time"]) >= timedelta(days=14)
        ):
            raise HTTPException(401, "Session expired")
        if row["disabled"] and request.scope["path"] != "/auth/account/delete":
            raise HTTPException(403, "Your access has ended")

    scopes_csv = row["scopes_csv"] or ""
    return CurrentUser(
        session_id=str(row["session_id"]),
        id=str(row["user_id"]),
        email=str(row["email"]),
        name=row["name"],
        picture_url=row["picture_url"],
        scopes=sorted(normalize_google_scopes(scopes_csv.split(","))),
    )


def require_operator(user: CurrentUser = Depends(get_current_user)) -> None:
    if user.email.casefold() not in get_settings().operator_email_set:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Operator access required")


def require_legacy_agent_enabled() -> None:
    if not get_settings().workspace_agent_legacy_enabled:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This legacy endpoint is disabled. Set WORKSPACE_AGENT_LEGACY_ENABLED=true to enable it.",
        )
