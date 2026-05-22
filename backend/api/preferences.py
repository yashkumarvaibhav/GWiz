from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.persistence.db import get_user_preferences, upsert_user_preferences
from backend.dependencies import CurrentUser, get_current_user
from backend.models.schemas import UpdatePreferencesRequest, UserPreferences


router = APIRouter(prefix="/preferences", tags=["preferences"])


def _row_to_preferences(row) -> UserPreferences:
    return UserPreferences(
        preferred_meeting_duration_minutes=int(row["preferred_meeting_duration_minutes"]),
        preferred_hour_start=int(row["preferred_hour_start"]),
        preferred_hour_end=int(row["preferred_hour_end"]),
        default_timezone=str(row["default_timezone"]),
        response_style=str(row["response_style"]),
        updated_at=str(row["updated_at"]),
    )


@router.get("", response_model=UserPreferences)
def read_preferences(current_user: CurrentUser = Depends(get_current_user)) -> UserPreferences:
    """Return the user's saved preferences, or the schema defaults if they
    haven't touched Settings yet. Always succeeds for an authenticated user."""
    row = get_user_preferences(current_user.id)
    if row is None:
        return UserPreferences()
    return _row_to_preferences(row)


@router.put("", response_model=UserPreferences)
def update_preferences(
    payload: UpdatePreferencesRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> UserPreferences:
    row = upsert_user_preferences(
        user_id=current_user.id,
        preferred_meeting_duration_minutes=payload.preferred_meeting_duration_minutes,
        preferred_hour_start=payload.preferred_hour_start,
        preferred_hour_end=payload.preferred_hour_end,
        default_timezone=payload.default_timezone,
        response_style=payload.response_style,
    )
    return _row_to_preferences(row)
