"""Partner-side CalendarService — CLI-driven calendar wrapper.

Ported from partner's backend/services/calendar_service.py. Renamed to
calendar_partner.py to avoid clashing with our chat-engine calendar helpers.

Adapted: `langsmith` import wrapped in try/except + no-op `traceable` fallback
so langsmith is genuinely optional. Imports fixed per the triage doc.
"""

from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone

try:
    from langsmith import traceable
except ImportError:  # pragma: no cover — langsmith is optional
    def traceable(*args, **kwargs):
        def decorator(fn):
            return fn
        return decorator if not (args and callable(args[0])) else args[0]

from backend.models.agent_models import AvailabilityBlock, CommandResult
from backend.services.base import WorkspaceServiceBase


class CalendarService(WorkspaceServiceBase):
    def create_event(self, title: str, start: str, end: str, invitees: list[str] | None = None) -> CommandResult:
        print(f"[DEBUG] create_event called with title={title}, start={start}, end={end}, invitees={invitees}")
        normalized_start, normalized_end, time_zone = self._normalize_event_window(start, end)
        attendees = [email for email in (invitees or []) if email]
        return self.workspace_wrapper.create_event(
            title=title,
            start=normalized_start,
            end=normalized_end,
            time_zone=time_zone,
            attendees=attendees,
            send_updates="all" if attendees else "",
        )

    def create_reminder(self, title: str, reminder_at: str) -> CommandResult:
        print(f"[DEBUG] create_reminder called with title={title}, reminder_at={reminder_at}")
        return self.workspace_wrapper.create_reminder(title=title, reminder_at=reminder_at)

    @traceable(name="calendar_list_events")
    def list_events(
        self,
        calendar: str = "primary",
        limit: int = 10,
        time_min: str = "",
        time_max: str = "",
    ) -> CommandResult:
        print(f"[DEBUG] list_events called with calendar={calendar}, limit={limit}, time_min={time_min}, time_max={time_max}")
        result = self.workspace_wrapper.list_events(
            calendar=calendar,
            limit=limit,
            time_min=time_min,
            time_max=time_max,
        )
        print(f"[DEBUG] list_events result: success={result.success}, error_category={result.error_category}, stdout={result.stdout}, stderr={result.stderr}")
        return result

    def list_availability(
        self,
        participant: str = "You",
        days_ahead: int = 7,
        preferred_hour_start: int = 9,
        preferred_hour_end: int = 17,
        calendar: str = "primary",
    ) -> tuple[list[AvailabilityBlock] | None, str, str]:
        today = date.today()
        local_tz = datetime.now().astimezone().tzinfo
        window_start = datetime.combine(today, time(0, 0), tzinfo=local_tz)
        window_end = datetime.combine(today + timedelta(days=max(days_ahead, 1)), time(23, 59, 59), tzinfo=local_tz)
        use_langsmith = os.getenv("LANGSMITH_TRACE", "0") in ("1", "true", "True")
        if use_langsmith:
            from langsmith import traceable
            trace_decorator = traceable(name="calendar_list_availability")
            return trace_decorator(self._list_availability_impl)(
                participant, days_ahead, preferred_hour_start, preferred_hour_end, calendar
            )
        else:
            return self._list_availability_impl(
                participant, days_ahead, preferred_hour_start, preferred_hour_end, calendar
            )

    def _list_availability_impl(
        self,
        participant: str = "You",
        days_ahead: int = 7,
        preferred_hour_start: int = 9,
        preferred_hour_end: int = 17,
        calendar: str = "primary",
    ) -> tuple[list[AvailabilityBlock] | None, str, str]:
        print(f"[DEBUG] Availability: participant={participant}, days={days_ahead}, hours={preferred_hour_start}-{preferred_hour_end}, calendar={calendar}")
        today = date.today()
        local_tz = datetime.now().astimezone().tzinfo
        window_start = datetime.combine(today, time(0, 0), tzinfo=local_tz)
        window_end = datetime.combine(today + timedelta(days=max(days_ahead, 1)), time(23, 59, 59), tzinfo=local_tz)
        result = self.list_events(
            calendar=calendar,
            limit=100,
            time_min=window_start.isoformat(),
            time_max=window_end.isoformat(),
        )
        if result.success and isinstance(result.parsed_payload, list):
            print(f"[DEBUG] Calendar events fetched: {len(result.parsed_payload)} for {calendar} ({window_start.date()} to {window_end.date()})")
        else:
            print(f"[ERROR] Calendar fetch failed for {calendar}: {result.error_category or ''} {result.stderr.strip() if result.stderr else ''}")
        error_reason = ""
        if not result.success or not isinstance(result.parsed_payload, list):
            # Try to extract a clear error message
            if result.error_category or result.stderr or result.stdout:
                error_reason = f"API error: {result.error_category or ''} {result.stderr or ''} {result.stdout or ''}".strip()
                # Try to detect common errors
                if 'not found' in error_reason.lower():
                    error_reason = f"Invalid email address or calendar: {calendar} (Not Found)"
            return None, result.execution_layer, error_reason

        busy_windows: list[tuple[datetime, datetime]] = []
        # Only print block count, not full block details
        # print(f"[DEBUG] _list_availability_impl parsed_payload: {result.parsed_payload}")
        for item in result.parsed_payload:
            if not isinstance(item, dict):
                continue
            if item.get("transparency") == "transparent":
                continue
            start = self._parse_event_datetime(item.get("start"))
            end = self._parse_event_datetime(item.get("end"))
            if start is None or end is None or end <= start:
                continue
            busy_windows.append((start, end))

        busy_windows.sort(key=lambda pair: pair[0])
        availability: list[AvailabilityBlock] = []
        current_day = today
        last_day = today + timedelta(days=max(days_ahead - 1, 0))
        while current_day <= last_day:
            if current_day.weekday() < 5:
                # Wide availability window allows LLM to override constraints via requested_time
                day_start = datetime.combine(current_day, time(0, 0))
                day_end = datetime.combine(current_day, time(23, 59, 59))
                cursor = day_start
                day_busy = [
                    (max(start, day_start), min(end, day_end))
                    for start, end in busy_windows
                    if end > day_start and start < day_end
                ]
                for start, end in day_busy:
                    if start > cursor:
                        availability.append(AvailabilityBlock(participant, cursor, start))
                    cursor = max(cursor, end)
                if cursor < day_end:
                    availability.append(AvailabilityBlock(participant, cursor, day_end))
            current_day += timedelta(days=1)

        print(f"[DEBUG] Availability blocks: {len(availability)} for {participant}")
        if error_reason:
            print(f"[ERROR] Availability error for {participant}: {error_reason}")
        # print(f"[DEBUG] _list_availability_impl returning {len(availability)} blocks, execution_layer={result.execution_layer}, error_reason={error_reason}")
        return availability, result.execution_layer, error_reason

    @staticmethod
    def _parse_event_datetime(value: str | None) -> datetime | None:
        if not value:
            return None
        text = str(value).strip()
        if not text:
            return None
        if len(text) == 10:
            return datetime.fromisoformat(f"{text}T00:00:00")
        normalized = text.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            return parsed.astimezone().replace(tzinfo=None)
        return parsed

    @staticmethod
    def _normalize_event_window(start: str, end: str) -> tuple[str, str, str]:
        local_tz = datetime.now().astimezone().tzinfo or timezone.utc
        start_dt = CalendarService._parse_input_datetime(start, local_tz)
        end_dt = CalendarService._parse_input_datetime(end, local_tz)
        time_zone = CalendarService._resolve_timezone_name(local_tz)

        if time_zone == "UTC":
            start_dt = start_dt.astimezone(timezone.utc)
            end_dt = end_dt.astimezone(timezone.utc)

        return start_dt.isoformat(), end_dt.isoformat(), time_zone

    @staticmethod
    def _parse_input_datetime(value: str, fallback_tz: timezone | datetime.tzinfo) -> datetime:
        text = str(value or "").strip()
        if not text:
            raise ValueError("Missing datetime value for calendar event.")
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=fallback_tz)
        return parsed

    @staticmethod
    def _resolve_timezone_name(local_tz: timezone | datetime.tzinfo) -> str:
        configured = os.getenv("GOOGLE_CALENDAR_TIMEZONE", "").strip() or os.getenv("WORKSPACE_TIMEZONE", "").strip()
        if configured:
            return configured

        zone_key = getattr(local_tz, "key", "") or getattr(local_tz, "zone", "")
        if zone_key:
            return str(zone_key)

        tz_name = datetime.now(local_tz).tzname() or ""
        if tz_name.upper() in {"UTC", "GMT"}:
            return "UTC"

        return "UTC"
