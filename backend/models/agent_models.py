"""Dataclasses for the partner-ported agent / planner / evaluation features.

Renamed from partner's `backend/models/models.py` to `agent_models.py` so it
does not clash with our existing `backend/models/schemas.py` (Pydantic request/
response models for the chat companion).

These are *plain dataclasses* used by partner's AgentController and friends —
not Pydantic models.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal


ExecutionLayer = Literal["mock", "cli", "api"]


@dataclass(slots=True)
class ParsedIntent:
    intent_type: Literal[
        "schedule_meeting",
        "set_deadline_reminder",
        "summarize_document",
        "list_documents",
        "general_query",
        "unknown",
    ]
    participants: list[str] = field(default_factory=list)
    requested_time: str | None = None
    deadline_date: str | None = None
    task_name: str | None = None
    confidence: float = 0.0
    explanation: str = ""


@dataclass(slots=True)
class AvailabilityBlock:
    participant: str
    start: datetime
    end: datetime
    error_reason: str = ""


@dataclass(slots=True)
class SchedulingSuggestion:
    start: datetime
    end: datetime
    participants: list[str]
    score: float
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ReminderSuggestion:
    title: str
    reminder_at: str
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class DocumentSummarySuggestion:
    title: str
    summary: str
    key_points: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ReplyDraftSuggestion:
    subject: str
    body: str
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CommandResult:
    success: bool
    command: list[str]
    stdout: str
    stderr: str
    execution_layer: ExecutionLayer
    parsed_payload: Any | None = None
    error_category: str | None = None


@dataclass(slots=True)
class TelemetryEvent:
    name: str
    timestamp: datetime
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class WorkspaceEmail:
    email_id: str
    sender: str
    subject: str
    body: str
    unread: bool = True
    thread_id: str = ""
    snippet: str = ""
    internal_date: str = ""
    label_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MemoryRecord:
    key: str
    value: dict[str, Any]
    updated_at: datetime


@dataclass(slots=True)
class UserPreferences:
    preferred_hour_start: int = 9
    preferred_hour_end: int = 17
    preferred_meeting_duration: int = 30
