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


