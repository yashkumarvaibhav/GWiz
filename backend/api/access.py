"""Public invite redemption, password authentication and setup."""

import hashlib
import secrets
import sqlite3
import time
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from argon2.low_level import Type
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, Field, SecretStr

from backend.config.config import get_settings
from backend.legal import TERMS_VERSION
from backend.persistence.db import connect, utc_now
from backend.persistence.ids import new_ulid
from backend.session import sign_session_id, unsign_session_id

COOKIE = "gwiz_invite"
TTL = 1800
HASHER = PasswordHasher(type=Type.ID, memory_cost=19456, time_cost=2, parallelism=1)
DUMMY = HASHER.hash(secrets.token_urlsafe())
# Bound aggregate memory even when concurrent requests come from many IPs.
slots = BoundedSemaphore(3)
COMMON = frozenset(
    """
1234567890 12345678901 123456789012 0123456789 0987654321 1111111111 0000000000
qwertyuiop qwerty1234 qwerty12345 qwertyuiop123 abcdefghij abc1234567 abc123456789
password12 password123 password1234 password12345 password123456 password123!
password1! password!1 p@ssw0rd123 p@ssword123 passw0rd123 iloveyou123
letmein123 welcome123 welcome1234 administrator changeme123 1q2w3e4r5t
""".split()
)


def enabled():
    if not get_settings().invite_only:
        raise HTTPException(404, "Not Found")


router = APIRouter(dependencies=[Depends(enabled)])


class Identity(BaseModel):
    user_id: str = Field(pattern=r"^[A-Za-z0-9._-]{3,32}$")


class Credentials(Identity):
    password: SecretStr = Field(max_length=128)


class ResetCheck(BaseModel):
    token: SecretStr = Field(max_length=128)


class Signup(Credentials):
    accept_terms: bool = Field(False, strict=True)


class Reset(BaseModel):
    token: SecretStr = Field(max_length=128)
    password: SecretStr = Field(max_length=128)
    user_id: str | None = Field(None, pattern=r"^[A-Za-z0-9._-]{3,32}$")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(secret: SecretStr) -> str:
    value = secret.get_secret_value()
    if not 10 <= len(value) <= 128 or value.casefold() in COMMON:
        raise HTTPException(422, "Choose a less common password of 10 to 128 characters.")
    with slots:
        return HASHER.hash(value)


def throttle(request: Request, action: str, limit: int = 20):
    now = int(time.time())
    bucket = action + digest(request.client.host if request.client else "unknown")
    with connect() as db:
        db.execute("DELETE FROM auth_attempts WHERE expires_at<=?", (now,))
        count = db.execute(
            """INSERT INTO auth_attempts VALUES (?,1,?)
            ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1 RETURNING attempts""",
            (bucket, now + 60),
        ).fetchone()[0]
    if count > limit:
        raise HTTPException(429, "Too many requests")


def signer():
    return URLSafeTimedSerializer(get_settings().app_session_secret, salt="gwiz-invite")


def status(row):
    if row["revoked"]:
        return "revoked"
    if row["uses"] >= row["max_uses"]:
        return "used"
    return "expired" if row["expires_at"] <= time.time() else "open"


INVITES = """SELECT id, inviter, label, note, created_at, expires_at, max_uses, revoked,
    (SELECT count(*) FROM invite_uses WHERE invite_id=invites.id) AS uses FROM invites"""


def valid_invite(db, request):
    try:
        invite_id = signer().loads(request.cookies.get(COOKIE, ""), max_age=TTL)
    except BadSignature:
        invite_id = None
    row = db.execute(INVITES + " WHERE id=?", (invite_id,)).fetchone()
    if not row or status(row) != "open":
        raise HTTPException(403, "GWiz is invite-only")
    return row


@router.get("/invite/{token}")
def redeem(token: str):
    with connect() as db:
        row = db.execute(INVITES + " WHERE token_hash=?", (digest(token),)).fetchone()
    flag = status(row) if row and not row["revoked"] else "invalid"
    response = RedirectResponse(
        get_settings().frontend_base_url.rstrip("/") + "/?invite=" + flag,
        303,
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
    )
    if flag == "open":
        response.set_cookie(COOKIE, signer().dumps(row["id"]), max_age=TTL, secure=True, httponly=True, samesite="lax")
    else:
        response.delete_cookie(COOKIE, secure=True, httponly=True)
    return response


@router.get("/auth/invite")
def banner(request: Request):
    with connect() as db:
        row = valid_invite(db, request)
        return {k: row[k] for k in ("inviter", "note", "expires_at", "max_uses")}


@router.post("/auth/availability")
def availability(payload: Identity, request: Request):
    throttle(request, "availability", 30)
    with connect() as db:
        valid_invite(db, request)
        return {"available": db.execute("SELECT 1 FROM users WHERE user_id=?", (payload.user_id,)).fetchone() is None}


def rotate(db, request, response, account):
    cookie = get_settings().session_cookie_name
    old = unsign_session_id(request.cookies.get(cookie, ""))
    db.execute("DELETE FROM web_sessions WHERE id=?", (old,))
    sid = secrets.token_urlsafe(32)
    now = utc_now()
    db.execute(
        """INSERT INTO web_sessions(id,user_id,created_at,last_seen_at,session_version)
        SELECT ?,id,?,?,session_version FROM users WHERE id=?""",
        (sid, now, now, account),
    )
    response.set_cookie(cookie, sign_session_id(sid), secure=True, httponly=True, samesite="lax", max_age=14 * 86400)


@router.post("/auth/signup", status_code=201)
def signup(payload: Signup, request: Request, response: Response):
    throttle(request, "signup")
    if not payload.accept_terms:
        raise HTTPException(422, {"code": "terms_required"})
    with connect() as db:
        valid_invite(db, request)
        encoded = password_hash(payload.password)
        db.execute("BEGIN IMMEDIATE")
        invite = valid_invite(db, request)
        account = new_ulid("usr")
        now = utc_now()
        try:
            db.execute(
                """INSERT INTO users(id,user_id,password_hash,invite_id,created_at,terms_accepted_at,terms_version)
                VALUES(?,?,?,?,?,?,?)""",
                (account, payload.user_id.lower(), encoded, invite["id"], now, now, TERMS_VERSION),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "User ID unavailable") from None
        db.execute("INSERT INTO invite_uses VALUES(?,?,?)", (invite["id"], account, int(time.time())))
        rotate(db, request, response, account)
    response.delete_cookie(COOKIE, secure=True, httponly=True)
    return {"user_id": payload.user_id.lower(), "connected": False}


@router.post("/auth/signin")
def signin(payload: Credentials, request: Request, response: Response):
    throttle(request, "signin")
    name = payload.user_id.lower()
    bucket = "login" + digest(name)
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE user_id=?", (name,)).fetchone()
        encoded = row["password_hash"] if row else DUMMY
        value = payload.password.get_secret_value()
        with slots:
            try:
                valid = HASHER.verify(encoded, value)
            except VerifyMismatchError:
                valid = False
            upgraded = HASHER.hash(value) if valid and HASHER.check_needs_rehash(encoded) else None
        db.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        attempt = db.execute("SELECT * FROM auth_attempts WHERE bucket=? AND expires_at>?", (bucket, now)).fetchone()
        failures = attempt["attempts"] if attempt else 0
        if failures >= 5:
            raise HTTPException(429, {"code": "locked", "retry_at": attempt["expires_at"]})
        if (
            valid
            and row
            and db.execute(
                "SELECT 1 FROM users WHERE id=? AND password_hash=? AND session_version=?",
                (row["id"], encoded, row["session_version"]),
            ).fetchone()
        ):
            db.execute("DELETE FROM auth_attempts WHERE bucket=?", (bucket,))
            if upgraded:
                db.execute("UPDATE users SET password_hash=? WHERE id=?", (upgraded, row["id"]))
            rotate(db, request, response, row["id"])
            return {"user_id": name, "connected": bool(row["google_sub"]), "disabled": bool(row["disabled"])}
        db.execute("INSERT OR REPLACE INTO auth_attempts VALUES(?,?,?)", (bucket, failures + 1, now + 900))
    if failures == 4:
        raise HTTPException(429, {"code": "locked", "retry_at": now + 900})
    raise HTTPException(401, {"code": "invalid_credentials", "tries_left": 4 - failures})


def issue_reset(db, account):
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT OR REPLACE INTO password_resets VALUES(?,?,?)", (digest(token), account, int(time.time()) + 86400)
    )
    return get_settings().frontend_base_url.rstrip("/") + "/#reset=" + token


@router.post("/auth/reset/check")
def reset_check(payload: ResetCheck, request: Request):
    throttle(request, "reset_check", 30)
    key = digest(payload.token.get_secret_value())
    with connect() as db:
        row = db.execute(
            """SELECT u.user_id FROM users u JOIN password_resets r ON r.account_id=u.id
            WHERE r.token_hash=? AND r.expires_at>?""",
            (key, time.time()),
        ).fetchone()
        if not row:
            raise HTTPException(400, "Invalid or expired link")
        return {"needs_user_id": row["user_id"] is None}


@router.post("/auth/reset")
def reset(payload: Reset, request: Request):
    throttle(request, "reset")
    key = digest(payload.token.get_secret_value())
    with connect() as db:
        if not db.execute("SELECT 1 FROM password_resets WHERE token_hash=?", (key,)).fetchone():
            raise HTTPException(400, "Invalid or expired link")
        encoded = password_hash(payload.password)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT id,user_id FROM users JOIN password_resets ON account_id=id
            WHERE token_hash=? AND expires_at>?""",
            (key, time.time()),
        ).fetchone()
        if not row:
            raise HTTPException(400, "Invalid or expired link")
        name = row["user_id"] or (payload.user_id or "").lower()
        if not name:
            raise HTTPException(422, "Choose a user ID")
        try:
            db.execute(
                "UPDATE users SET user_id=?,password_hash=?,session_version=session_version+1 WHERE id=?",
                (name, encoded, row["id"]),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "User ID unavailable") from None
        db.execute("DELETE FROM web_sessions WHERE user_id=?", (row["id"],))
        db.execute("DELETE FROM password_resets WHERE token_hash=?", (key,))
        db.execute("DELETE FROM auth_attempts WHERE bucket=?", ("login" + digest(name),))
    return {"user_id": name}
