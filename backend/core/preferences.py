"""Adapter for partner's PreferencesStore against our DB-backed preferences.

Partner's `PreferencesStore` exposed `get(profile_id) -> UserPreferences` (dataclass)
and `put(profile_id, prefs) -> UserPreferences`. Our preferences live in
`backend/persistence/db.py` and have additional fields (default_timezone,
response_style) plus a per-user_id scope.

This adapter:
- Maps `profile_id` → user_id (just passes through).
- Returns the partner dataclass `UserPreferences` shape (3 ints) when partner
  callers ask for it.
- Preserves the extra fields in the DB by reading the current row, mutating
  only what partner gave us, and writing back.
"""

from __future__ import annotations

from typing import Any

from backend.models.agent_models import UserPreferences
from backend.persistence.db import get_user_preferences, upsert_user_preferences


# Partner stored a single global profile; we mirror that with a synthetic user.
AGENT_DEFAULT_USER = "agent-default"


_DEFAULT_TIMEZONE = "Asia/Kolkata"
_DEFAULT_RESPONSE_STYLE = "concise"


def _row_to_dataclass(row: Any) -> UserPreferences:
    if row is None:
        return UserPreferences()
    return UserPreferences(
        preferred_hour_start=int(row["preferred_hour_start"]),
        preferred_hour_end=int(row["preferred_hour_end"]),
        preferred_meeting_duration=int(row["preferred_meeting_duration_minutes"]),
    )


class PreferencesStore:
    """Adapter exposing partner's API on top of our per-user DB store."""

    def __init__(self, db_path: str | None = None) -> None:
        self._user_id = AGENT_DEFAULT_USER

    def get(self, profile_id: str = "default") -> UserPreferences:
        row = get_user_preferences(self._user_id)
        return _row_to_dataclass(row)

    def put(self, profile_id: str, prefs: UserPreferences) -> UserPreferences:
        existing = get_user_preferences(self._user_id)
        timezone = existing["default_timezone"] if existing is not None else _DEFAULT_TIMEZONE
        response_style = existing["response_style"] if existing is not None else _DEFAULT_RESPONSE_STYLE
        upsert_user_preferences(
            user_id=self._user_id,
            preferred_meeting_duration_minutes=int(prefs.preferred_meeting_duration),
            preferred_hour_start=int(prefs.preferred_hour_start),
            preferred_hour_end=int(prefs.preferred_hour_end),
            default_timezone=timezone,
            response_style=response_style,
        )
        return prefs
