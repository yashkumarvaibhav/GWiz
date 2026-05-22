from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import HTTPException, Request, status

from backend.config.config import get_settings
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

    scopes_csv = row["scopes_csv"] or ""
    scopes = [scope for scope in scopes_csv.split(",") if scope]
    return CurrentUser(
        session_id=str(row["session_id"]),
        id=str(row["user_id"]),
        email=str(row["email"]),
        name=row["name"],
        picture_url=row["picture_url"],
        scopes=scopes,
    )
