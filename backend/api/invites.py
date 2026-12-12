"""Invite and account administration."""

import secrets
import time
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from backend.api.access import INVITES, digest, enabled, issue_reset, status
from backend.config.config import get_settings
from backend.dependencies import CurrentUser, get_current_user, require_operator
from backend.persistence.db import connect
from backend.persistence.ids import new_ulid
from backend.services.usage import IST, today, usage

router = APIRouter(dependencies=[Depends(enabled)])
admin = APIRouter(prefix="/operator", dependencies=[Depends(require_operator)])


@router.get("/auth/usage")
def meter(user: CurrentUser = Depends(get_current_user)):
    return usage(user.id)


class Invite(BaseModel):
    label: str = Field(min_length=1, max_length=160)
    note: str = Field("", max_length=280)
    days: Literal[3, 7, 14] = 7
    max_uses: int = Field(1, ge=1, le=20, strict=True)


@admin.post("/invites", status_code=201)
def create(payload: Invite, response: Response, user: CurrentUser = Depends(get_current_user)):
    if not payload.label.strip():
        raise HTTPException(422, "Enter an invite label")
    inviter = (user.name or "Yash").split()[0] if (user.name or "").strip() else "Yash"
    key = new_ulid("inv")
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    expiry = now + 86400 * payload.days
    with connect() as db:
        db.execute(
            """INSERT INTO invites(id,token_hash,inviter,label,note,created_at,expires_at,max_uses)
            VALUES(?,?,?,?,?,?,?,?)""",
            (key, digest(token), inviter, payload.label, payload.note, now, expiry, payload.max_uses),
        )
    link = get_settings().frontend_base_url.rstrip("/") + "/invite/" + token
    date = datetime.fromtimestamp(expiry, IST).strftime("%a, %b %d")
    allowance = "works once" if payload.max_uses == 1 else f"allows {payload.max_uses} accounts"
    email = (
        f"Hi,\n\nHere’s your invite to try GWiz, the Google Workspace assistant I mentioned: {link}\n\n"
        "Sign up with a user ID and password, then connect a Google account (a spare one is fine). "
        "Google will say the app isn’t verified yet because it’s in preview. Click Advanced, then Go to trygwiz.live. "
        f"The link {allowance} and expires on {date}.\n\n{inviter}"
    )
    response.headers["Cache-Control"] = "no-store"
    return {"id": key, "link": link, "email_text": email, "expires_at": expiry}


@admin.get("/invites")
def invites():
    with connect() as db:
        return [dict(row, status=status(row)) for row in db.execute(INVITES + " ORDER BY created_at DESC")]


@admin.post("/invites/{key}/revoke")
def revoke(key: str):
    with connect() as db:
        if not db.execute("UPDATE invites SET revoked=1 WHERE id=?", (key,)).rowcount:
            raise HTTPException(404, "Invite not found")
    return {"status": "revoked"}


@admin.get("/stats")
def stats():
    with connect() as db:
        return {
            "google_accounts": db.execute("SELECT total FROM connection_total").fetchone()[0],
            "ai_today": db.execute(
                "SELECT coalesce(sum(requests),0) FROM daily_ai_usage WHERE day=?", (today().isoformat(),)
            ).fetchone()[0],
            "open_invites": sum(status(r) == "open" for r in db.execute(INVITES)),
        }


@admin.get("/people")
def people():
    settings = get_settings()
    with connect() as db:
        result = []
        for row in db.execute(
            """SELECT u.id,u.user_id,u.email,u.disabled,i.label,coalesce(requests,0) AS used
            FROM users u LEFT JOIN invites i ON i.id=u.invite_id
            LEFT JOIN daily_ai_usage ON account_id=u.id AND day=?""",
            (today().isoformat(),),
        ):
            if row["email"].casefold() in settings.operator_email_set:
                continue
            email = row["email"]
            state = "limit_reached" if row["used"] >= settings.invited_daily_ai_limit else "active"
            result.append(
                {
                    "id": row["id"],
                    "user_id": row["user_id"],
                    "invite_label": row["label"],
                    "email": email[:1] + "•••@" + email.partition("@")[2] if email else None,
                    "ai_today": row["used"],
                    "status": "disabled" if row["disabled"] else state,
                }
            )
        for row in db.execute("SELECT subject_key,label,deleted_at FROM tombstones LEFT JOIN invites ON invite_id=id"):
            result.append(
                {
                    "id": row["subject_key"],
                    "invite_label": row["label"],
                    "deleted_at": row["deleted_at"],
                    "status": "deleted_blocked",
                    "email": None,
                    "user_id": None,
                    "ai_today": None,
                }
            )
        return result


@admin.post("/people/{account}/{action}")
def manage(account: str, action: Literal["disable", "enable", "reset"], response: Response):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT email FROM users WHERE id=?", (account,)).fetchone()
        if not row:
            raise HTTPException(404, "Account not found")
        if row["email"].casefold() in get_settings().operator_email_set:
            raise HTTPException(403, "Cannot manage an operator")
        if action == "reset":
            response.headers["Cache-Control"] = "no-store"
            return {"link": issue_reset(db, account)}
        db.execute(
            "UPDATE users SET disabled=?,session_version=session_version+1 WHERE id=?", (action == "disable", account)
        )
        db.execute("DELETE FROM web_sessions WHERE user_id=?", (account,))
        return {"disabled": action == "disable"}


@admin.delete("/tombstones/{key}")
def allow(key: str):
    with connect() as db:
        if not db.execute("DELETE FROM tombstones WHERE subject_key=?", (key,)).rowcount:
            raise HTTPException(404, "Block not found")
    return {"allowed": True}


router.include_router(admin)
