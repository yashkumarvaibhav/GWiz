"""Project-local Gemini Developer API request and token accounting."""

from __future__ import annotations

import json
import math
import re
import sqlite3
import time
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import UTC, datetime, time as midnight, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, PositiveInt

from backend.persistence.db import connect

PACIFIC = ZoneInfo("America/Los_Angeles")
RATE_LIMIT_SOURCE = "https://ai.google.dev/gemini-api/docs/rate-limits"
QUOTA_DASHBOARD = "https://aistudio.google.com/rate-limit"


class GeminiLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    rpm: PositiveInt
    tpm: PositiveInt
    rpd: PositiveInt


class GeminiQuotaUnavailable(Exception):
    """No local capacity or Google reported a rate limit."""


def estimate_input_tokens(payload: Any) -> int:
    # A byte per token plus framing headroom is deliberately conservative for
    # text, tool payloads and schemas. Actual prompt tokens replace this estimate
    # when Google reports them. No countTokens API call is needed.
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()) + 128


def _pacific_window(at: float) -> tuple[float, float]:
    today = datetime.fromtimestamp(at, PACIFIC).date()
    return (
        datetime.combine(today, midnight.min, PACIFIC).timestamp(),
        datetime.combine(today + timedelta(days=1), midnight.min, PACIFIC).timestamp(),
    )


def _seconds(value: object) -> float | None:
    if not isinstance(value, (str, int, float)):
        return None
    try:
        parsed = float(str(value).strip().removesuffix("s"))
    except (ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) and parsed >= 0 else None


def _retry_after(value: str, now: float) -> float | None:
    delay = _seconds(value)
    if delay is not None or not value:
        return delay
    try:
        return max(0, parsedate_to_datetime(value).timestamp() - now)
    except (ValueError, OverflowError):
        return None


def _server_limit(error: Mapping[str, Any], retry_after: str, now: float) -> tuple[float, bool]:
    delays = [_retry_after(retry_after, now)]
    # QuotaFailure quotaId/metric, ErrorInfo metadata and the fallback message
    # carry identifiers like GenerateRequestsPerDayPerProjectPerModel-FreeTier.
    # Do not search RetryInfo for the daily marker.
    daily_fields = [str(error.get("message") or "")]
    details = error.get("details")
    if isinstance(details, list):
        for detail in details:
            if not isinstance(detail, dict):
                continue
            if str(detail.get("@type", "")).endswith(".RetryInfo"):
                delays.append(_seconds(detail.get("retryDelay")))
            else:
                daily_fields.append(json.dumps(detail))
    daily = any(re.search(r"per[\s_-]*day|\bdaily\b|\brpd\b", field, re.I) for field in daily_fields)
    return max((delay for delay in delays if delay is not None), default=0 if daily else 60), daily


class GeminiQuota:
    def __init__(self, limits: Mapping[str, GeminiLimits], *, clock: Callable[[], float] = time.time) -> None:
        self.limits = dict(limits)
        self._clock = clock

    def reserve(self, model: str, input_tokens: int) -> int:
        limit = self.limits.get(model)
        if limit is None:
            raise GeminiQuotaUnavailable("Gemini model has no configured quota")
        with closing(connect()) as db, db:
            # Check limits and reserve before releasing the write lock. The
            # remote call runs outside the transaction, including on retries.
            db.execute("BEGIN IMMEDIATE")
            now = self._clock()
            day_start, _ = _pacific_window(now)
            rpm, tpm, rpd, _ = self._usage(db, model, now, day_start)
            retry_at, daily_until = self._cooldown(db, model)
            if (
                now < max(retry_at, daily_until)
                or rpm >= limit.rpm
                or tpm + input_tokens > limit.tpm
                or rpd >= limit.rpd
            ):
                raise GeminiQuotaUnavailable("Gemini model has no quota headroom")
            # Keep events through both windows even when the minute straddles midnight.
            db.execute("DELETE FROM gemini_quota_requests WHERE started_at < ?", (min(day_start, now - 60),))
            cursor = db.execute(
                "INSERT INTO gemini_quota_requests (model, started_at, input_tokens) VALUES (?, ?, ?)",
                (model, now, input_tokens),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def record_usage(self, reservation: int, *, input_tokens: int | None, total_tokens: int | None) -> None:
        input_tokens = input_tokens if type(input_tokens) is int and input_tokens >= 0 else None
        total_tokens = total_tokens if type(total_tokens) is int and total_tokens >= 0 else None
        if input_tokens is None and total_tokens is None:
            return
        with closing(connect()) as db, db:
            db.execute(
                """UPDATE gemini_quota_requests
                   SET input_tokens = COALESCE(?, input_tokens), total_tokens = ?
                   WHERE id = ?""",
                (input_tokens, total_tokens, reservation),
            )

    def apply_rate_limit(self, model: str, error: Mapping[str, Any], retry_after: str = "") -> None:
        now = self._clock()
        delay, daily = _server_limit(error, retry_after, now)
        _, reset = _pacific_window(now)
        with closing(connect()) as db, db:
            db.execute(
                """INSERT INTO gemini_quota_cooldowns (model, retry_at, daily_exhausted_until)
                   VALUES (?, ?, ?)
                   ON CONFLICT(model) DO UPDATE SET
                      retry_at = MAX(retry_at, excluded.retry_at),
                      daily_exhausted_until = MAX(daily_exhausted_until, excluded.daily_exhausted_until)""",
                (model, now + delay, reset if daily else 0),
            )

    @staticmethod
    def _usage(db: sqlite3.Connection, model: str, now: float, day_start: float) -> tuple[int, int, int, int]:
        minute_start = now - 60
        row = db.execute(
            """SELECT COUNT(*) FILTER (WHERE started_at > :minute) AS rpm,
                      COALESCE(SUM(input_tokens) FILTER (WHERE started_at > :minute), 0) AS tpm,
                      COUNT(*) FILTER (WHERE started_at >= :day) AS rpd,
                      COALESCE(SUM(total_tokens) FILTER (WHERE started_at > :minute), 0) AS total
               FROM gemini_quota_requests
               WHERE model = :model AND started_at >= :oldest""",
            {"minute": minute_start, "day": day_start, "model": model, "oldest": min(minute_start, day_start)},
        ).fetchone()
        return row["rpm"], row["tpm"], row["rpd"], row["total"]

    @staticmethod
    def _cooldown(db: sqlite3.Connection, model: str) -> tuple[float, float]:
        row = db.execute(
            "SELECT retry_at, daily_exhausted_until FROM gemini_quota_cooldowns WHERE model = ?", (model,)
        ).fetchone()
        return (row["retry_at"], row["daily_exhausted_until"]) if row else (0, 0)

    def snapshot(self) -> dict[str, Any]:
        now = self._clock()
        day_start, reset = _pacific_window(now)
        models = []
        with closing(connect()) as db:
            db.execute("BEGIN")
            for model, limit in self.limits.items():
                rpm, tpm, rpd, total = self._usage(db, model, now, day_start)
                retry_at, daily_until = self._cooldown(db, model)
                cooling_until = max(retry_at, daily_until)
                models.append(
                    {
                        "model": model,
                        "limits": limit.model_dump(),
                        "used": {"rpm": rpm, "tpm": tpm, "rpd": rpd},
                        "remaining": {
                            "rpm": max(0, limit.rpm - rpm),
                            "tpm": max(0, limit.tpm - tpm),
                            "rpd": max(0, limit.rpd - rpd) if now >= daily_until else 0,
                        },
                        "observed_total_tokens_last_minute": total,
                        "cooldown_seconds": max(0, math.ceil(cooling_until - now)),
                    }
                )
        return {"daily_reset_at": datetime.fromtimestamp(reset, UTC).isoformat(), "models": models}
