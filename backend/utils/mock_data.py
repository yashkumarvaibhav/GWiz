from __future__ import annotations

from datetime import date, datetime, time, timedelta

from backend.models.agent_models import AvailabilityBlock, CommandResult, WorkspaceEmail


def sample_availability() -> list[AvailabilityBlock]:
    today = date.today()
    base_date = today if today.weekday() < 5 else today + timedelta(days=(7 - today.weekday()))
    next_date = base_date + timedelta(days=1 if base_date.weekday() < 4 else 3)

    def block(participant: str, day: date, start_hour: int, start_minute: int, end_hour: int, end_minute: int) -> AvailabilityBlock:
        return AvailabilityBlock(
            participant,
            datetime.combine(day, time(start_hour, start_minute)),
            datetime.combine(day, time(end_hour, end_minute)),
        )

    return [
        block("Rahul", base_date, 11, 0, 13, 0),
        block("Neha", base_date, 10, 30, 12, 30),
        block("You", base_date, 11, 0, 18, 0),
        block("Rahul", next_date, 9, 0, 10, 30),
        block("Neha", next_date, 9, 30, 11, 0),
        block("You", next_date, 9, 0, 18, 0),
    ]


def sample_inbox() -> list[WorkspaceEmail]:
    return [
        WorkspaceEmail(
            email_id="email-001",
            sender="rahul@example.com",
            subject="Need to schedule a project sync",
            body="Please schedule a meeting with Rahul and Neha next week so we can review the project plan.",
            thread_id="thread-sample-1",
            snippet="Please schedule a meeting with Rahul and Neha next week so we can review the project plan.",
            internal_date="1710500000000",
            label_ids=["INBOX", "UNREAD"],
        ),
        WorkspaceEmail(
            email_id="email-002",
            sender="course-staff@example.com",
            subject="Assignment update",
            body="The assignment deadline is March 20, 2026. Please make sure to submit by midnight.",
            thread_id="thread-sample-2",
            snippet="The assignment deadline is March 20, 2026. Please make sure to submit by midnight.",
            internal_date="1710586400000",
            label_ids=["INBOX"],
        ),
        WorkspaceEmail(
            email_id="email-003",
            sender="advisor@example.com",
            subject="Can you summarize the thesis proposal",
            body="Please summarize the thesis proposal before tomorrow's discussion.",
            thread_id="thread-sample-3",
            snippet="Please summarize the thesis proposal before tomorrow's discussion.",
            internal_date="1710672800000",
            label_ids=["INBOX", "UNREAD", "IMPORTANT"],
        ),
    ]


def mock_cli_result(action: str, params: dict[str, str]) -> CommandResult:
    if action == "gmail-send-message":
        payload = {
            "status": "sent",
            "to": params.get("to", ""),
            "subject": params.get("subject", "Workspace assistant reply"),
            "thread_id": params.get("thread_id", ""),
        }
        return CommandResult(
            success=True,
            command=["mock", action],
            stdout="",
            stderr="",
            execution_layer="mock",
            parsed_payload=payload,
        )

    if action == "calendar-create-event":
        payload = {
            "status": "created",
            "title": params.get("title", "Meeting"),
            "start": params.get("start"),
            "end": params.get("end"),
        }
        return CommandResult(
            success=True,
            command=["mock", action],
            stdout="",
            stderr="",
            execution_layer="mock",
            parsed_payload=payload,
        )

    if action == "calendar-create-reminder":
        payload = {
            "status": "created",
            "title": params.get("title", "Reminder"),
            "reminder_at": params.get("reminder_at"),
        }
        return CommandResult(
            success=True,
            command=["mock", action],
            stdout="",
            stderr="",
            execution_layer="mock",
            parsed_payload=payload,
        )

    if action == "docs-get-document":
        payload = {
            "document_id": params.get("document_id", "mock-doc"),
            "title": "Mock document",
            "content": "This is a mock Google Doc used for local summarization and integration testing.",
        }
        return CommandResult(
            success=True,
            command=["mock", action],
            stdout="",
            stderr="",
            execution_layer="mock",
            parsed_payload=payload,
        )

    return CommandResult(
        success=False,
        command=["mock", action],
        stdout="",
        stderr="Unsupported mock action",
        execution_layer="mock",
        error_category="unsupported_action",
    )
