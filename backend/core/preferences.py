"""Adapter for partner's PreferencesStore against our DB-backed preferences.

Partner's `PreferencesStore` exposed `get(profile_id) -> UserPreferences` (dataclass)
and `put(profile_id, prefs) -> UserPreferences`. Our preferences live in
`backend/persistence/db.py` and have additional fields (default_timezone,
response_style) plus a per-user_id scope.

This adapter:
- Keeps `profile_id` in the legacy API and writes to the shared synthetic user.
- Returns the partner dataclass `UserPreferences` shape (3 ints) when partner
  callers ask for it.
- Preserves the extra fields in the DB by reading the current row, mutating
  only what partner gave us, and writing back.

PHASE 7 STATUS (M0.7, DECISIONS_LOG PHASE-07.12.2, PHASE-07.21):
This PreferencesStore adapter is LEGACY — used only by the four
AgentController-backed /agent/* routes when those routes are explicitly
enabled via WORKSPACE_AGENT_LEGACY_ENABLED=true. It maps every caller
to the same synthetic AGENT_DEFAULT_USER, which violates the per-user
scope invariant (I5) and would break the planner's accuracy guarantees
if used in the planner path. The Phase 7 LangGraph planner reads and
writes preferences scoped to the authenticated user_id, NOT through
this adapter.
"""

from __future__ import annotations

from typing import Any

from backend.core.memory import AGENT_DEFAULT_USER, ensure_legacy_agent_user
from backend.models.agent_models import UserPreferences
from backend.persistence.db import get_user_preferences, upsert_user_preferences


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
        if existing is None:
            ensure_legacy_agent_user()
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
