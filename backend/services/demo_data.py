"""Canned Workspace responses for demo mode.

Only loaded when WORKSPACE_DEMO_MODE=true. Coverage is intentionally narrow
(the three argvs most commonly screenshotted in demos): gmail threads list,
calendar events list, drive files list. Any argv without a canned response
falls through to the normal CLI/REST ladder even in demo mode — see
`execute_workspace_argv`.

Shapes mirror Google's actual REST API responses so the chat engine, LLM,
and panels all render the data the same way they would render live data.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any


def _today_at(hour: int, minute: int = 0) -> str:
    base = datetime.now(UTC).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return base.isoformat().replace("+00:00", "Z")


def _gmail_threads_list() -> dict[str, Any]:
    return {
        "threads": [
            {"id": "demo_t_001", "snippet": "[DEMO] Project sync notes from Priya — agenda for Friday's review covers retention metrics and the onboarding rewrite.", "historyId": "1001"},
            {"id": "demo_t_002", "snippet": "[DEMO] Re: Conference travel — flights are booked, hotel confirmation attached. Let me know if the seating preference came through.", "historyId": "1002"},
            {"id": "demo_t_003", "snippet": "[DEMO] FCS assignment 3 graded — please find the rubric and your individual feedback in the attached PDF.", "historyId": "1003"},
        ],
        "resultSizeEstimate": 3,
    }


def _calendar_events_list() -> dict[str, Any]:
    return {
        "kind": "calendar#events",
        "summary": "primary",
        "items": [
            {
                "id": "demo_evt_001",
                "summary": "[DEMO] Standup",
                "start": {"dateTime": _today_at(10, 0)},
                "end": {"dateTime": _today_at(10, 30)},
                "attendees": [{"email": "team@demo.workspace", "responseStatus": "accepted"}],
            },
            {
                "id": "demo_evt_002",
                "summary": "[DEMO] Office hours — FCS",
                "start": {"dateTime": _today_at(15, 0)},
                "end": {"dateTime": _today_at(16, 0)},
                "location": "A-204",
            },
        ],
    }


def _drive_files_list() -> dict[str, Any]:
    return {
        "kind": "drive#fileList",
        "files": [
            {"id": "demo_f_001", "name": "[DEMO] Research_Methods_Final.pdf", "mimeType": "application/pdf", "modifiedTime": _today_at(9, 0)},
            {"id": "demo_f_002", "name": "[DEMO] Project Plan.docx", "mimeType": "application/vnd.google-apps.document", "modifiedTime": _today_at(11, 0)},
            {"id": "demo_f_003", "name": "[DEMO] Q3 Budget.xlsx", "mimeType": "application/vnd.google-apps.spreadsheet", "modifiedTime": _today_at(12, 0)},
            {"id": "demo_f_004", "name": "[DEMO] Conference Slides.pptx", "mimeType": "application/vnd.google-apps.presentation", "modifiedTime": _today_at(14, 0)},
        ],
    }


# argv path tuple → factory. Factories are called fresh on each request so
# timestamps look "current" rather than frozen.
_RESPONSES: dict[tuple[str, ...], Any] = {
    ("gmail", "users", "threads", "list"): _gmail_threads_list,
    ("calendar", "events", "list"): _calendar_events_list,
    ("drive", "files", "list"): _drive_files_list,
}


def has_demo_response(path: tuple[str, ...]) -> bool:
    return path in _RESPONSES


def get_demo_response(path: tuple[str, ...]) -> Any | None:
    factory = _RESPONSES.get(path)
    return factory() if factory is not None else None
