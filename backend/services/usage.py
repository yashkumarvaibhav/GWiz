"""Daily request accounting. One debit per user operation, before model work."""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from backend.config.config import get_settings
from backend.legal import TERMS_VERSION
from backend.persistence.db import connect

IST = timezone(timedelta(hours=5, minutes=30))


def today():
    return datetime.now(IST).date()


def usage(account: str, *, charge=False, require_budget=False):
    settings = get_settings()
    if not settings.invite_only:
        return {"remaining": None}
    with connect() as db:
        if charge:
            db.execute("BEGIN IMMEDIATE")
        day = today()
        row = db.execute(
            """SELECT email, disabled, user_id, google_sub, terms_accepted_at, terms_version,
                      coalesce(requests,0) AS used
            FROM users LEFT JOIN daily_ai_usage ON account_id=id AND day=? WHERE id=?""",
            (day.isoformat(), account),
        ).fetchone()
        if not row or row["disabled"]:
            raise HTTPException(403, "Your access has ended")
        limit = None if row["email"].casefold() in settings.operator_email_set else settings.invited_daily_ai_limit
        reset = datetime.combine(day + timedelta(days=1), datetime.min.time(), IST).isoformat()
        used = row["used"]
        if limit is not None and used >= limit and (charge or require_budget):
            raise HTTPException(429, {"code": "daily_limit_reached", "reset_at": reset})
        if charge:
            db.execute(
                """INSERT INTO daily_ai_usage VALUES(?,?,1)
                ON CONFLICT(account_id,day) DO UPDATE SET requests=requests+1""",
                (account, day.isoformat()),
            )
            used += 1
        return {
            "used": used,
            "limit": limit,
            "remaining": max(0, limit - used) if limit else None,
            "reset_at": reset,
            "user_id": row["user_id"],
            "terms_current": row["terms_accepted_at"] is not None and row["terms_version"] == TERMS_VERSION,
            "connected": bool(row["google_sub"]),
        }
