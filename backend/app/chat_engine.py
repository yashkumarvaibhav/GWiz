from __future__ import annotations

import base64
import html
import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr
from functools import lru_cache
from typing import Any, Mapping, Protocol, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from google import genai
from google.genai import types

from app.config import get_settings
from app.crypto import decrypt_refresh_token
from app.db import get_user_identity, get_user_token_state, update_user_access_token
from app.gws import resolve_gws_binary, run_gws
from app.google_oauth import refresh_google_access_token


READ_ONLY_VERBS = {
    "aggregate",
    "describe",
    "download",
    "get",
    "list",
    "preview",
    "query",
    "search",
    "show",
    "stat",
    "watch",
}
MUTATION_VERBS = {
    "add",
    "append",
    "copy",
    "create",
    "disable",
    "draft",
    "enable",
    "insert",
    "label",
    "modify",
    "move",
    "patch",
    "post",
    "reply",
    "schedule",
    "send",
    "share",
    "update",
}
DESTRUCTIVE_VERBS = {
    "cancel",
    "delete",
    "destroy",
    "expunge",
    "purge",
    "remove",
    "revoke",
    "suspend",
    "trash",
}
MAX_LLM_HISTORY_MESSAGES = 12
MAX_LLM_TOOL_STEPS = 8
MAX_TOOL_RESULT_CHARS = 12000
FALLBACK_ONLY_PREFIX = "This M4 preview currently supports"
DEFAULT_CALENDAR_TIME_ZONE = "Asia/Kolkata"
TIME_TOKEN_PATTERN = r"\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?"
TIME_RANGE_PATTERN = re.compile(
    rf"(?P<start>{TIME_TOKEN_PATTERN})\s*(?:to|until|through|-)\s*(?P<end>{TIME_TOKEN_PATTERN})",
    flags=re.IGNORECASE,
)
TIME_POINT_PATTERN = re.compile(
    rf"\b(?:at|around)\s+(?P<time>{TIME_TOKEN_PATTERN})\b",
    flags=re.IGNORECASE,
)
ATTENDEE_PRONOUNS = {"him", "her", "them", "his", "hers", "their", "theirs"}


@dataclass
class ToolExecution:
    tool: str
    argv: list[str]
    result_json: object | None
    exit_code: int
    duration_ms: int


@dataclass
class TurnResult:
    assistant_content: str
    tool_calls: list[ToolExecution]
    pending_confirmation: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None


@dataclass
class LLMFunctionCallRequest:
    id: str
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str = ""
    function_calls: list[LLMFunctionCallRequest] = field(default_factory=list)


@dataclass(frozen=True)
class MeetingInviteIntent:
    recipient: str
    start_at: datetime
    end_at: datetime
    subject: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class CalendarAvailabilityIntent:
    recipient: str
    start_at: datetime | None
    end_at: datetime | None
    day_token: str


@dataclass
class CalendarInvitePreparation:
    confirmation: dict[str, Any] | None
    tool_calls: list[ToolExecution]
    assistant_content: str


class LLMProvider(Protocol):
    def generate_content(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str,
        function_declarations: list[dict[str, Any]],
    ) -> LLMResponse: ...


