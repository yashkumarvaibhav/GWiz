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


class GeminiProvider:
    def __init__(self, *, api_key: str, model: str) -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model

    def generate_content(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str,
        function_declarations: list[dict[str, Any]],
    ) -> LLMResponse:
        config_kwargs: dict[str, Any] = {
            "system_instruction": system_instruction,
            "max_output_tokens": 1024,
        }
        if function_declarations:
            config_kwargs["tools"] = [types.Tool(function_declarations=function_declarations)]
            config_kwargs["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="VALIDATED")
            )

        config = types.GenerateContentConfig(**config_kwargs)
        raw_response = self._client.models.generate_content(
            model=self._model,
            contents=contents,
            config=config,
        )

        parts = _response_parts(raw_response)
        function_calls = [
            LLMFunctionCallRequest(
                id=str(function_call.id or f"call-{index}"),
                name=str(function_call.name or ""),
                args=function_call.args if isinstance(function_call.args, dict) else {},
            )
            for index, function_call in enumerate(_response_function_calls(parts), start=1)
        ]
        return LLMResponse(text=_response_text(parts), function_calls=function_calls)


def _contents_to_openai_messages(system_instruction: str, contents: Sequence[types.Content]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_instruction}]

    for content in contents:
        role = "assistant" if str(getattr(content, "role", "user") or "user") == "model" else "user"
        text_fragments: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        tool_messages: list[dict[str, Any]] = []

        for index, part in enumerate(getattr(content, "parts", []) or [], start=1):
            text_value = getattr(part, "text", None)
            if text_value:
                text_fragments.append(str(text_value))
                continue

            function_call = getattr(part, "function_call", None)
            if function_call is not None:
                tool_calls.append(
                    {
                        "id": str(function_call.id or f"call-{index}"),
                        "type": "function",
                        "function": {
                            "name": str(function_call.name or ""),
                            "arguments": json.dumps(function_call.args or {}, ensure_ascii=False),
                        },
                    }
                )
                continue

            function_response = getattr(part, "function_response", None)
            if function_response is not None:
                tool_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(function_response.id or f"tool-{index}"),
                        "content": json.dumps(function_response.response or {}, ensure_ascii=False),
                    }
                )

        if tool_calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": "\n\n".join(text_fragments) if text_fragments else None,
                    "tool_calls": tool_calls,
                }
            )
        elif text_fragments:
            messages.append({"role": role, "content": "\n\n".join(text_fragments)})

        messages.extend(tool_messages)

    return messages


def _openai_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        fragments = [
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return "\n\n".join(fragment for fragment in fragments if fragment)

    return ""


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        name: str,
        api_key: str,
        model: str,
        base_url: str,
        extra_headers: Mapping[str, str] | None = None,
    ) -> None:
        self._name = name
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._extra_headers = dict(extra_headers or {})

    def generate_content(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str,
        function_declarations: list[dict[str, Any]],
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": _contents_to_openai_messages(system_instruction, contents),
            "max_tokens": 1024,
        }
        if function_declarations:
            payload["tools"] = [{"type": "function", "function": declaration} for declaration in function_declarations]
            payload["tool_choice"] = "auto"

        response = httpx.post(
            f"{self._base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                **self._extra_headers,
            },
            json=payload,
            timeout=45.0,
        )
        response.raise_for_status()

        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"{self._name} returned no choices.")

        message = choices[0].get("message") or {}
        tool_calls_payload = message.get("tool_calls") or []
        function_calls: list[LLMFunctionCallRequest] = []
        for index, tool_call in enumerate(tool_calls_payload, start=1):
            if not isinstance(tool_call, dict):
                continue
            function_payload = tool_call.get("function") or {}
            raw_arguments = function_payload.get("arguments") or "{}"
            try:
                parsed_arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
            except json.JSONDecodeError:
                parsed_arguments = {}
            function_calls.append(
                LLMFunctionCallRequest(
                    id=str(tool_call.get("id") or f"call-{index}"),
                    name=str(function_payload.get("name") or ""),
                    args=parsed_arguments if isinstance(parsed_arguments, dict) else {},
                )
            )

        return LLMResponse(text=_openai_message_text(message.get("content")), function_calls=function_calls)


class ProviderChain:
    def __init__(self, providers: Sequence[LLMProvider]) -> None:
        self._providers = list(providers)

    def generate_content(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str,
        function_declarations: list[dict[str, Any]],
    ) -> LLMResponse:
        last_error: Exception | None = None
        for provider in self._providers:
            try:
                return provider.generate_content(
                    contents=contents,
                    system_instruction=system_instruction,
                    function_declarations=function_declarations,
                )
            except Exception as exc:
                last_error = exc

        if last_error is not None:
            raise last_error
        raise RuntimeError("No LLM providers are configured.")


@lru_cache(maxsize=1)
def get_llm_provider() -> LLMProvider | None:
    settings = get_settings()
    providers: list[LLMProvider] = []

    if settings.gemini_api_key:
        providers.append(GeminiProvider(api_key=settings.gemini_api_key, model=settings.gemini_model))

    if settings.openrouter_api_key:
        providers.append(
            OpenAICompatibleProvider(
                name="OpenRouter",
                api_key=settings.openrouter_api_key,
                model=settings.openrouter_model,
                base_url="https://openrouter.ai/api/v1",
                extra_headers={
                    "HTTP-Referer": settings.frontend_base_url or settings.app_base_url,
                    "X-Title": settings.app_name,
                },
            )
        )

    if settings.groq_api_key:
        providers.append(
            OpenAICompatibleProvider(
                name="Groq",
                api_key=settings.groq_api_key,
                model=settings.groq_model,
                base_url="https://api.groq.com/openai/v1",
            )
        )

    if not providers:
        return None

    return ProviderChain(providers) if len(providers) > 1 else providers[0]


def _parse_json_payload(raw_text: str) -> object | None:
    cleaned = raw_text.strip()
    if not cleaned:
        return None

    fence_match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return {"raw": cleaned}


def _clean_text(value: str | None) -> str:
    if not value:
        return ""

    cleaned = html.unescape(value)
    cleaned = re.sub(r"[\u200b-\u200f\ufeff\u034f]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _shorten_for_prompt(value: str, limit: int = 180) -> str:
    cleaned = _clean_text(value)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _format_view_context(raw_context: Any) -> str:
    if not raw_context:
        return ""

    try:
        parsed = json.loads(str(raw_context)) if not isinstance(raw_context, dict) else raw_context
    except json.JSONDecodeError:
        return ""

    if not isinstance(parsed, dict):
        return ""

    lines: list[str] = []
    active_service = _clean_text(str(parsed.get("active_service") or ""))
    if active_service:
        lines.append(f"Active service: {active_service}")

    selection = parsed.get("selection") or []
    if isinstance(selection, list) and selection:
        lines.append("Current selection:")
        for index, item in enumerate(selection[:6], start=1):
            if not isinstance(item, dict):
                continue

            kind = _clean_text(str(item.get("kind") or "item"))
            parts: list[str] = []
            for key in ("subject", "title", "sender", "from", "date", "start", "end", "location"):
                value = _shorten_for_prompt(str(item.get(key) or ""), limit=120)
                if value:
                    parts.append(f"{key}={value}")

            if item.get("message_count") is not None:
                parts.append(f"messages={item.get('message_count')}")

            if item.get("attendee_count") is not None:
                parts.append(f"attendees={item.get('attendee_count')}")

            snippet = _shorten_for_prompt(str(item.get("snippet") or ""), limit=180)
            if snippet:
                parts.append(f"snippet={snippet}")

            messages = item.get("messages") or []
            if isinstance(messages, list) and messages:
                excerpts: list[str] = []
                for message in messages[:3]:
                    if not isinstance(message, dict):
                        continue
                    sender = _shorten_for_prompt(str(message.get("sender") or message.get("from") or ""), limit=60)
                    body = _shorten_for_prompt(str(message.get("body") or message.get("snippet") or ""), limit=140)
                    if sender or body:
                        excerpts.append(f"{sender}: {body}".strip(": "))
                if excerpts:
                    parts.append("message_excerpt=" + " | ".join(excerpts))

            lines.append(f"{index}. {kind}: " + ("; ".join(parts) if parts else "selected"))

    return "\n".join(lines)


def _parse_view_context(raw_context: Any) -> dict[str, Any] | None:
    if not raw_context:
        return None

    try:
        parsed = json.loads(str(raw_context)) if not isinstance(raw_context, dict) else raw_context
    except json.JSONDecodeError:
        return None

    return parsed if isinstance(parsed, dict) else None


def _latest_view_context(conversation_history: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    for message in reversed(conversation_history):
        if str(_row_value(message, "role") or "") != "user":
            continue
        parsed = _parse_view_context(_row_value(message, "view_context_json"))
        if parsed is not None:
            return parsed
    return None


def _selected_thread_summary_prompt(user_message: str) -> bool:
    normalized = user_message.lower().strip()
    return normalized in {
        "summarize this selected thread",
        "summarize this thread",
        "summarize selected thread",
    }


def _fallback_selected_thread_summary(thread: Mapping[str, Any]) -> str:
    subject = _clean_text(str(thread.get("subject") or "selected thread"))
    participants = thread.get("participants") or []
    messages = thread.get("messages") or []
    snippets: list[str] = []
    for message in messages[:3]:
        if not isinstance(message, Mapping):
            continue
        sender = _clean_text(str(message.get("sender") or message.get("from") or "")) or "Unknown sender"
        snippet = _shorten_for_prompt(str(message.get("body") or message.get("snippet") or ""), limit=180)
        if snippet:
            snippets.append(f"- {sender}: {snippet}")

    parts = [
        f'Selected thread: "{subject}".',
        f'Message count: {int(thread.get("message_count") or len(messages) or 0)}.',
    ]
    if isinstance(participants, list) and participants:
        parts.append("Participants: " + ", ".join(_clean_text(str(item)) for item in participants if _clean_text(str(item))) + ".")
    if snippets:
        parts.append("Key excerpts:\n" + "\n".join(snippets))
    return "\n\n".join(parts)


def _handle_selected_thread_summary(
    *,
    user_message: str,
    conversation_history: Sequence[Mapping[str, Any]],
) -> TurnResult | None:
    if not _selected_thread_summary_prompt(user_message):
        return None

    view_context = _latest_view_context(conversation_history)
    if not view_context:
        return TurnResult(
            assistant_content="Select a Gmail thread in the reading pane first, then ask me to summarize it.",
            tool_calls=[],
        )

    selection = view_context.get("selection") or []
    if not isinstance(selection, list):
        selection = []

    selected_thread = next(
        (
            item
            for item in selection
            if isinstance(item, dict) and str(item.get("kind") or "") == "gmail.thread"
        ),
        None,
    )
    if selected_thread is None:
        return TurnResult(
            assistant_content="Select a Gmail thread in the reading pane first, then ask me to summarize it.",
            tool_calls=[],
        )

    provider = get_llm_provider()
    if provider is not None:
        prompt = (
            "Summarize the selected Gmail thread using only the provided context.\n"
            "Do not ask for IDs, do not request more data, and do not invent facts.\n"
            "Focus on the topic, the participants, and the latest status.\n\n"
            f"Thread context:\n{json.dumps(selected_thread, ensure_ascii=False)}"
        )
        try:
            response = provider.generate_content(
                contents=[types.Content(role="user", parts=[types.Part(text=prompt)])],
                system_instruction="Return a concise plain-text summary of the selected Gmail thread.",
                function_declarations=[],
            )
            summary = _clean_text(response.text)
            if summary:
                return TurnResult(assistant_content=summary, tool_calls=[])
        except Exception:
            pass

    return TurnResult(
        assistant_content=_fallback_selected_thread_summary(selected_thread),
        tool_calls=[],
    )

def _selected_calendar_event_prompt(user_message: str) -> bool:
    normalized = user_message.lower().strip()
    if normalized in {
        "summarize this selected event",
        "summarize selected event",
        "summarize this event",
        "what is this event about",
        "who is attending this event",
        "who's attending this event",
        "when is this event",
        "when is this meeting",
    }:
        return True

    return (
        any(marker in normalized for marker in ["selected event", "this event", "selected meeting", "this meeting"])
        and any(keyword in normalized for keyword in ["summarize", "summary", "who", "what", "when", "attend"])
    )


def _parse_calendar_datetime(value: str | None) -> datetime | None:
    if not value:
        return None

    normalized = value.strip()
    if not normalized:
        return None

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", normalized):
        normalized = f"{normalized}T00:00:00+00:00"
    elif normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"

    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def _format_calendar_clock(value: datetime) -> str:
    return value.strftime("%I:%M %p").lstrip("0")


def _format_calendar_event_window(start: str | None, end: str | None, is_all_day: bool) -> str:
    start_value = _parse_calendar_datetime(start)
    if start_value is None:
        return "Unknown time"

    if is_all_day:
        end_value = _parse_calendar_datetime(end)
        if end_value is not None:
            end_value -= timedelta(days=1)
        if end_value is None or start_value.date() == end_value.date():
            return f"{start_value.strftime('%a, %b %d')} (all day)"
        return f"{start_value.strftime('%b %d')} to {end_value.strftime('%b %d')} (all day)"

    end_value = _parse_calendar_datetime(end)
    start_label = f"{start_value.strftime('%a, %b %d')} at {_format_calendar_clock(start_value)}"
    if end_value is None:
        return start_label

    if start_value.date() == end_value.date():
        return f"{start_label} to {_format_calendar_clock(end_value)}"

    return f"{start_label} to {end_value.strftime('%a, %b %d')} at {_format_calendar_clock(end_value)}"


def _fallback_selected_calendar_event_summary(event: Mapping[str, Any]) -> str:
    title = _clean_text(str(event.get("title") or "selected event"))
    when = _format_calendar_event_window(
        str(event.get("start") or ""),
        str(event.get("end") or ""),
        bool(event.get("is_all_day")),
    )
    location = _clean_text(str(event.get("location") or ""))
    description = _shorten_for_prompt(str(event.get("description") or ""), limit=280)
    attendees = event.get("attendees") or []
    attendee_summaries: list[str] = []
    if isinstance(attendees, list):
        for attendee in attendees[:6]:
            if not isinstance(attendee, Mapping):
                continue
            label = _clean_text(str(attendee.get("name") or attendee.get("email") or "attendee"))
            status = _clean_text(str(attendee.get("response_status") or ""))
            attendee_summaries.append(f"{label} ({status})" if status else label)

    parts = [f'Selected event: "{title}".', f"When: {when}."]
    if location:
        parts.append(f"Where: {location}.")
    if attendee_summaries:
        parts.append("Attendees: " + ", ".join(attendee_summaries) + ".")
    elif event.get("attendee_count"):
        parts.append(f"Attendees: {event.get('attendee_count')}.")
    if description:
        parts.append(f"Description: {description}")
    if event.get("hangout_link"):
        parts.append("A meeting link is attached to this event.")
    if event.get("recurrence"):
        parts.append("This event is part of a recurring series.")
    return "\n\n".join(parts)


def _handle_selected_calendar_event_summary(
    *,
    user_message: str,
    conversation_history: Sequence[Mapping[str, Any]],
) -> TurnResult | None:
    if not _selected_calendar_event_prompt(user_message):
        return None

    view_context = _latest_view_context(conversation_history)
    if not view_context:
        return TurnResult(
            assistant_content="Select a Calendar event in the service pane first, then ask me about that event.",
            tool_calls=[],
        )

    selection = view_context.get("selection") or []
    if not isinstance(selection, list):
        selection = []

    selected_event = next(
        (
            item
            for item in selection
            if isinstance(item, dict) and str(item.get("kind") or "") == "calendar.event"
        ),
        None,
    )
    if selected_event is None:
        return TurnResult(
            assistant_content="Select a Calendar event in the service pane first, then ask me about that event.",
            tool_calls=[],
        )

    return TurnResult(
        assistant_content=_fallback_selected_calendar_event_summary(selected_event),
        tool_calls=[],
    )


def _header_map(message: dict) -> dict[str, str]:
    payload = message.get("payload") or {}
    headers = payload.get("headers") or []
    mapped: dict[str, str] = {}
    for header in headers:
        name = header.get("name")
        value = header.get("value")
        if name and value:
            mapped[str(name).lower()] = str(value)
    return mapped


def _read_only_argv(argv: list[str]) -> bool:
    verb = _argv_operation(argv)
    return verb in READ_ONLY_VERBS if verb is not None else False


def _argv_operation(argv: Sequence[str]) -> str | None:
    known_verbs = READ_ONLY_VERBS | MUTATION_VERBS | DESTRUCTIVE_VERBS
    for token in argv:
        if token.startswith("-"):
            break

        normalized = token.lower().lstrip("+")
        if normalized in known_verbs:
            return normalized

        for fragment in re.findall(r"[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+", token.lstrip("+")):
            fragment_normalized = fragment.lower()
            if fragment_normalized in known_verbs:
                return fragment_normalized

    return None


def _argv_risk_class(argv: list[str]) -> str:
    verb = _argv_operation(argv)
    if verb is None:
        return "mutation"

    if verb in READ_ONLY_VERBS:
        return "read_only"
    if verb in DESTRUCTIVE_VERBS:
        return "destructive"
    if verb in MUTATION_VERBS:
        return "mutation"
    return "mutation"


def _current_access_token(user_id: str) -> str:
    row = get_user_token_state(user_id)
    if row is None:
        raise ValueError("No Google access token is available for this user. Sign in again and retry.")

    if row["access_token"] and not _token_expires_soon(row):
        return str(row["access_token"])

    return _refresh_access_token(user_id, row)


def _parse_expiry(value: Any) -> datetime | None:
    if not value:
        return None

    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)

    return parsed.astimezone(UTC)


def _row_value(row: Mapping[str, Any], key: str) -> Any:
    try:
        return row[key]
    except Exception:
        return None


def _token_expires_soon(row: Mapping[str, Any]) -> bool:
    expires_at = _parse_expiry(_row_value(row, "access_token_expires_at"))
    if expires_at is None:
        return True

    return expires_at <= datetime.now(UTC) + timedelta(seconds=60)


def _refresh_access_token(user_id: str, row: Mapping[str, Any]) -> str:
    refresh_token_enc = _row_value(row, "refresh_token_enc")
    if not refresh_token_enc:
        raise ValueError("No Google refresh token is available for this user. Sign in again and retry.")

    refresh_token = decrypt_refresh_token(bytes(refresh_token_enc))
    refreshed = refresh_google_access_token(refresh_token)
    access_token = refreshed.get("access_token")
    if not access_token:
        raise ValueError("Google did not return a refreshed access token.")

    scopes = refreshed.get("scope")
    scope_list = str(scopes).split() if scopes else None
    update_user_access_token(
        user_id=user_id,
        access_token=str(access_token),
        expires_in=refreshed.get("expires_in"),
        scopes=scope_list,
    )
    return str(access_token)


def _is_auth_error(result_json: object | None, stderr: str) -> bool:
    if isinstance(result_json, dict):
        error = result_json.get("error")
        if isinstance(error, dict) and error.get("code") == 401:
            return True

    lower_stderr = stderr.lower()
    return "autherror" in lower_stderr or "invalid authentication credentials" in lower_stderr


def _function_declarations() -> list[dict[str, Any]]:
    return [
        {
            "name": "gws_help",
            "description": "Look up CLI help for a dotted gws path such as gmail.users.threads.list before constructing unfamiliar commands.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "The dotted gws command path, for example gmail.users.messages.get.",
                    }
                },
                "required": ["path"],
            },
        },
        {
            "name": "gws_schema",
            "description": "Fetch the JSON schema for a Google Workspace API method when you need request or response shape details.",
            "parameters": {
                "type": "object",
                "properties": {
                    "method": {
                        "type": "string",
                        "description": "A dotted Google Workspace API method like gmail.users.messages.send or gmail.users.threads.get.",
                    }
                },
                "required": ["method"],
            },
        },
        {
            "name": "gws_exec",
            "description": "Run a gws CLI command as argv. Read-only verbs execute immediately. Mutating or destructive verbs must be held for confirmation before they run.",
            "parameters": {
                "type": "object",
                "properties": {
                    "argv": {
                        "type": "array",
                        "description": "The exact gws argv tokens without the binary name, for example ['gmail', 'users', 'threads', 'list', '--params', '{\"userId\":\"me\"}'].",
                        "items": {"type": "string"},
                    }
                },
                "required": ["argv"],
            },
        },
    ]


def _build_system_instruction(user_email: str, granted_scopes: Sequence[str]) -> str:
    scopes_csv = ", ".join(granted_scopes) if granted_scopes else "unknown"
    return (
        "You are a Google Workspace assistant operating through the gws CLI.\n"
        f"Authenticated user: {user_email}\n"
        f"Granted scopes: {scopes_csv}\n\n"
        "gws argv format:\n"
        "- Every gws_exec call must be a real CLI command of the form: <service> <resource> [sub-resource ...] <verb> [--params <JSON>].\n"
        "- Recognized read-only verbs include: list, get, search, query, aggregate, download, describe.\n"
        "- IDs, query strings, and parameters belong inside the JSON value passed after --params. Never put raw IDs or words as positional argv tokens.\n"
        "- NEVER invent verbs (e.g. 'finalGrade', 'returnedGrades', 'students me') or placeholder IDs ('courseId', 'f1i2fi3i4'). Resolve real IDs first via list/get.\n"
        "- When unsure of the exact shape, ALWAYS call gws_schema (e.g. classroom.courses.courseWork.studentSubmissions.list) or gws_help BEFORE gws_exec.\n\n"
        "Canonical examples:\n"
        "- List my Classroom courses: gws_exec argv = ['classroom','courses','list','--params','{\"pageSize\":50}']\n"
        "- List coursework for one course: ['classroom','courses','courseWork','list','--params','{\"courseId\":\"<id>\",\"pageSize\":100}']\n"
        "- Read MY submissions (with grades) across all coursework in a course: ['classroom','courses','courseWork','studentSubmissions','list','--params','{\"courseId\":\"<id>\",\"courseWorkId\":\"-\",\"userId\":\"me\",\"pageSize\":200}']\n"
        "- Search org directory for a person: ['people','people','searchDirectoryPeople','--params','{\"query\":\"<name>\",\"readMask\":\"names,emailAddresses,organizations\",\"sources\":[\"DIRECTORY_SOURCE_TYPE_DOMAIN_PROFILE\",\"DIRECTORY_SOURCE_TYPE_DOMAIN_CONTACT\"]}']\n"
        "- Grade lookup for one course usually needs 3 calls: courses.list (find course id by name) -> courseWork.list (get titles + maxPoints) -> studentSubmissions.list (get assignedGrade per submission). Join in your reply.\n\n"
        "Rules:\n"
        "- You only have access to gws_help, gws_schema, and gws_exec.\n"
        "- Read-only gws_exec calls run immediately. Mutating or destructive ones are held for user confirmation before execution.\n"
        "- User turns may include panel selection context. Treat references like this, these, selected thread, or selected message as referring to that context.\n"
        "- Never invent CLI flags, methods, or tool results.\n"
        "- When a user asks to compose, send, label, archive, or trash, you may prepare a gws_exec mutation argv for confirmation.\n"
        "- For Calendar meeting invites, resolve attendees and verify the attendee's free/busy calendar before preparing an event insert.\n"
        "- If a Calendar attendee is ambiguous, ask the user to choose or provide an email address.\n"
        "- Keep responses concise and grounded in the tool results.\n"
        "- If a tool fails or the requested item cannot be found, say so plainly."
    )


def _history_to_contents(conversation_history: Sequence[Mapping[str, Any]]) -> list[types.Content]:
    contents: list[types.Content] = []
    for message in conversation_history[-MAX_LLM_HISTORY_MESSAGES:]:
        role = "model" if str(message["role"]) == "assistant" else "user"
        text = str(message["content"]).strip()
        if role == "user":
            view_context = _format_view_context(_row_value(message, "view_context_json"))
            if view_context:
                text = f"{text}\n\nSelection context:\n{view_context}"
        if not text:
            continue
        contents.append(types.Content(role=role, parts=[types.Part(text=text)]))
    return contents


def _candidate_content(response: Any) -> types.Content | None:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return None
    return getattr(candidates[0], "content", None)


def _response_parts(response: Any) -> list[types.Part]:
    content = _candidate_content(response)
    if content is None or not getattr(content, "parts", None):
        return []
    return list(content.parts)


def _response_text(parts: Sequence[types.Part]) -> str:
    fragments = [_clean_text(part.text) for part in parts if getattr(part, "text", None)]
    return "\n\n".join(fragment for fragment in fragments if fragment)


def _response_function_calls(parts: Sequence[types.Part]) -> list[types.FunctionCall]:
    return [part.function_call for part in parts if getattr(part, "function_call", None)]


def _truncate_text(value: str, limit: int = MAX_TOOL_RESULT_CHARS) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 15].rstrip() + " ...[truncated]"


def _tool_payload_for_model(tool_call: ToolExecution) -> dict[str, Any]:
    result_payload = tool_call.result_json
    if result_payload is not None:
        serialized = json.dumps(result_payload, ensure_ascii=False)
        if len(serialized) > MAX_TOOL_RESULT_CHARS:
            result_payload = {
                "truncated": True,
                "preview": _truncate_text(serialized),
                "original_length": len(serialized),
            }

    return {
        "tool": tool_call.tool,
        "argv": tool_call.argv,
        "exit_code": tool_call.exit_code,
        "duration_ms": tool_call.duration_ms,
        "result": result_payload,
    }


def _tool_requests_confirmation(tool_call: ToolExecution) -> bool:
    if not isinstance(tool_call.result_json, dict):
        return False
    return tool_call.result_json.get("type") == "confirmation_request"


def _tool_error(tool: str, argv: list[str], message: str) -> ToolExecution:
    return ToolExecution(
        tool=tool,
        argv=argv,
        result_json={"error": message},
        exit_code=2,
        duration_ms=0,
    )


def _dispatch_tool(function_call: types.FunctionCall | LLMFunctionCallRequest, user_id: str) -> ToolExecution:
    tool_name = function_call.name or "unknown_tool"
    raw_args = function_call.args or {}
    if not isinstance(raw_args, dict):
        return _tool_error(tool_name, [], "Tool arguments must be an object.")

    try:
        if tool_name == "gws_help":
            path = _clean_text(str(raw_args.get("path", "")))
            if not path:
                return _tool_error(tool_name, [], "Missing required argument: path.")
            return gws_help(path)

        if tool_name == "gws_schema":
            method = _clean_text(str(raw_args.get("method", "")))
            if not method:
                return _tool_error(tool_name, [], "Missing required argument: method.")
            return gws_schema(method)

        if tool_name == "gws_exec":
            argv = raw_args.get("argv")
            if not isinstance(argv, list) or not all(isinstance(item, str) for item in argv):
                return _tool_error(tool_name, [], "The argv argument must be a list of strings.")
            return gws_exec(list(argv), user_id)
    except Exception as exc:
        argv = raw_args.get("argv") if isinstance(raw_args.get("argv"), list) else []
        argv_list = [str(item) for item in argv] if argv else []
        return _tool_error(tool_name, argv_list, _clean_text(str(exc)) or "Tool execution failed.")

    return _tool_error(tool_name, [], "Unknown tool requested.")


def _handle_llm_turn(
    *,
    user_id: str,
    user_email: str,
    granted_scopes: Sequence[str],
    conversation_history: Sequence[Mapping[str, Any]],
) -> TurnResult:
    provider = get_llm_provider()
    if provider is None:
        raise RuntimeError("No LLM provider is configured.")

    contents = _history_to_contents(conversation_history)
    tool_calls: list[ToolExecution] = []
    system_instruction = _build_system_instruction(user_email, granted_scopes)
    declarations = _function_declarations()

    for _ in range(MAX_LLM_TOOL_STEPS):
        response = provider.generate_content(
            contents=contents,
            system_instruction=system_instruction,
            function_declarations=declarations,
        )

        if not response.text and not response.function_calls:
            break

        if not response.function_calls:
            assistant_text = _clean_text(response.text)
            if assistant_text:
                return TurnResult(assistant_content=assistant_text, tool_calls=tool_calls)
            break

        contents.append(
            types.Content(
                role="model",
                parts=[
                    types.Part(
                        function_call=types.FunctionCall(
                            id=function_call.id,
                            name=function_call.name,
                            args=function_call.args,
                        )
                    )
                    for function_call in response.function_calls
                ],
            )
        )

        function_responses: list[types.Part] = []
        for function_call in response.function_calls:
            execution = _dispatch_tool(function_call, user_id)
            tool_calls.append(execution)
            if _tool_requests_confirmation(execution):
                confirmation_request = execution.result_json.get("confirmation") if isinstance(execution.result_json, dict) else None
                return TurnResult(
                    assistant_content="I prepared a change for review. Approve, edit and approve, or cancel it before anything is executed.",
                    tool_calls=tool_calls,
                    pending_confirmation=confirmation_request if isinstance(confirmation_request, dict) else None,
                )
            function_responses.append(
                types.Part(
                    function_response=types.FunctionResponse(
                        id=function_call.id,
                        name=function_call.name,
                        response={"result": _tool_payload_for_model(execution)},
                    )
                )
            )

        contents.append(types.Content(role="user", parts=function_responses))

    if tool_calls:
        return TurnResult(
            assistant_content=(
                "I hit the current tool-loop limit before finishing the answer cleanly. "
                "Please narrow the request and try again."
            ),
            tool_calls=tool_calls,
        )

    raise RuntimeError("The configured LLM providers returned no usable content.")


def gws_help(path: str) -> ToolExecution:
    binary = resolve_gws_binary()
    if not binary:
        raise FileNotFoundError("gws binary is not available")

    argv = path.replace(".", " ").split()
    started = time.perf_counter()
    completed = subprocess.run(
        [binary, *argv, "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    duration_ms = int((time.perf_counter() - started) * 1000)
    result_json = {"text": completed.stdout.strip() or completed.stderr.strip()}
    return ToolExecution(
        tool="gws_help",
        argv=argv,
        result_json=result_json,
        exit_code=completed.returncode,
        duration_ms=duration_ms,
    )


def gws_schema(method: str) -> ToolExecution:
    binary = resolve_gws_binary()
    if not binary:
        raise FileNotFoundError("gws binary is not available")

    started = time.perf_counter()
    completed = subprocess.run(
        [binary, "schema", method],
        check=False,
        capture_output=True,
        text=True,
    )
    duration_ms = int((time.perf_counter() - started) * 1000)
    result_json = _parse_json_payload(completed.stdout) or {"raw": completed.stderr.strip()}
    return ToolExecution(
        tool="gws_schema",
        argv=[method],
        result_json=result_json,
        exit_code=completed.returncode,
        duration_ms=duration_ms,
    )


def gws_exec(argv: list[str], user_id: str) -> ToolExecution:
    if not argv or _argv_operation(argv) is None:
        return _tool_error(
            "gws_exec",
            argv,
            "Invalid gws argv: no recognized verb. Real gws commands look like "
            "['classroom','courses','list'] or ['classroom','courses','courseWork','studentSubmissions','list','--params','{...}']. "
            "Call gws_help or gws_schema to discover the correct command shape before retrying.",
        )

    risk_class = _argv_risk_class(argv)
    if risk_class != "read_only":
        try:
            _validate_mutation_argv(argv)
        except ValueError as exc:
            return _tool_error("gws_exec", argv, str(exc))
        preview = _preview_for_argv(argv)
        return ToolExecution(
            tool="gws_exec",
            argv=argv,
            result_json={
                "type": "confirmation_request",
                "confirmation": {
                    "argv": argv,
                    "preview": preview,
                    "risk_class": risk_class,
                },
            },
            exit_code=0,
            duration_ms=0,
        )

    access_token = _current_access_token(user_id)
    started = time.perf_counter()
    completed = run_gws(argv, access_token)
    duration_ms = int((time.perf_counter() - started) * 1000)
    result_json = _parse_json_payload(completed.stdout)

    if completed.returncode != 0 and _is_auth_error(result_json, completed.stderr):
        refreshed_token = _current_access_token(user_id)
        retry_started = time.perf_counter()
        completed = run_gws(argv, refreshed_token)
        duration_ms += int((time.perf_counter() - retry_started) * 1000)
        result_json = _parse_json_payload(completed.stdout)

    if result_json is None:
        result_json = {"stderr": completed.stderr.strip()} if completed.stderr.strip() else None

    return ToolExecution(
        tool="gws_exec",
        argv=argv,
        result_json=result_json,
        exit_code=completed.returncode,
        duration_ms=duration_ms,
    )


