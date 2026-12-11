from __future__ import annotations

import backend.config.env_loader  # noqa: F401

import json
import os
from typing import Any
from collections.abc import Callable
from urllib import error, request

from backend.config.config import get_settings
from backend.llm.gemini_pool import MODELS_WITHOUT_SAMPLING, configured_gemini_quota, log_model_call
from backend.llm.gemini_quota import GeminiQuotaUnavailable, estimate_input_tokens
from backend.models.agent_models import ParsedIntent
from backend.llm.openai_intent import SYSTEM_PROMPT as INTENT_SYSTEM_PROMPT

GeminiTransport = Callable[[dict[str, Any], str, str], dict[str, Any]]

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"

PLAN_SYSTEM_PROMPT = """You are a workspace planning agent.
Read the email, infer the user's intent, choose the next action type,
and produce a tool plan that explains which assistant tools should run next.
Keep the user in control; never assume direct execution.

Action types:
- review_meeting_suggestions — scheduling / meetings
- review_reminder — deadlines and reminders
- review_document_summary — summarize a document
- clarify_request — unclear or unsupported

tool_plan must be a list of tool names such as:
parse_email, inspect_availability, find_common_slots, draft_reply"""


def gemini_api_key() -> str | None:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key or not str(key).strip():
        return None
    return str(key).strip()


def gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL


def _intent_response_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "intent_type": {
                "type": "STRING",
                "enum": ["schedule_meeting", "set_deadline_reminder", "summarize_document", "general_query", "unknown"],
            },
            "participants": {"type": "ARRAY", "items": {"type": "STRING"}},
            "requested_time": {"type": "STRING"},
            "deadline_date": {"type": "STRING"},
            "task_name": {"type": "STRING"},
            "confidence": {"type": "NUMBER"},
            "explanation": {"type": "STRING"},
        },
        "required": [
            "intent_type",
            "participants",
            "requested_time",
            "deadline_date",
            "task_name",
            "confidence",
            "explanation",
        ],
    }


def _plan_response_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "intent_type": {
                "type": "STRING",
                "enum": ["schedule_meeting", "set_deadline_reminder", "summarize_document", "unknown"],
            },
            "action_type": {
                "type": "STRING",
                "enum": [
                    "review_meeting_suggestions",
                    "review_reminder",
                    "review_document_summary",
                    "clarify_request",
                ],
            },
            "participants": {"type": "ARRAY", "items": {"type": "STRING"}},
            "requested_time": {"type": "STRING"},
            "deadline_date": {"type": "STRING"},
            "task_name": {"type": "STRING"},
            "confidence": {"type": "NUMBER"},
            "assistant_message": {"type": "STRING"},
            "explanation": {"type": "STRING"},
            "tool_plan": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": [
            "intent_type",
            "action_type",
            "participants",
            "requested_time",
            "deadline_date",
            "task_name",
            "confidence",
            "assistant_message",
            "explanation",
            "tool_plan",
        ],
    }


def _build_request_body(system_prompt: str, user_text: str, response_schema: dict[str, Any]) -> dict[str, Any]:
    return {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": response_schema,
        },
    }


def _parse_candidate_json(response_json: dict[str, Any]) -> dict[str, Any]:
    if response_json.get("promptFeedback", {}).get("blockReason"):
        raise ValueError("blocked by prompt feedback")
    candidates = response_json.get("candidates") or []
    if not candidates:
        raise ValueError("no candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    if not parts:
        raise ValueError("no parts")
    text = parts[0].get("text", "")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty model text")
    return json.loads(text)


def _default_transport(body: dict[str, Any], api_key: str, model: str) -> dict[str, Any]:
    # Legacy endpoints are opt-in. Share quota with the normal SDK callers
    # so the same Google project cannot bypass admission through these routes.
    quota = configured_gemini_quota(get_settings(), model=model or None)
    for candidate in quota.limits:
        wire_body = body
        if candidate in MODELS_WITHOUT_SAMPLING:
            generation = {key: value for key, value in body["generationConfig"].items() if key != "temperature"}
            wire_body = {**body, "generationConfig": generation}
        try:
            reservation = quota.reserve(candidate, estimate_input_tokens(wire_body))
        except GeminiQuotaUnavailable:
            continue

        req = request.Request(  # noqa: S310  Fixed HTTPS Gemini endpoint and validated model IDs.
            url=f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent",
            data=json.dumps(wire_body).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        )
        outcome = "error"
        try:
            with request.urlopen(req, timeout=60) as response:  # noqa: S310  Fixed HTTPS Gemini endpoint.
                result = json.load(response)
                outcome = "response"
        except error.HTTPError as exc:
            try:
                payload = json.load(exc)
            except ValueError:
                payload = {}
            detail = payload.get("error") if isinstance(payload, dict) else None
            detail = detail if isinstance(detail, dict) else {}
            if exc.code != 429 and detail.get("status") != "RESOURCE_EXHAUSTED":
                raise
            outcome = "limited"
            quota.apply_rate_limit(candidate, detail, exc.headers.get("Retry-After", "") if exc.headers else "")
            continue
        finally:
            log_model_call("Gemini", candidate, outcome)

        usage = result.get("usageMetadata") or {}
        quota.record_usage(
            reservation, input_tokens=usage.get("promptTokenCount"), total_tokens=usage.get("totalTokenCount"),
        )
        return result

    raise ValueError("Gemini API has no model with quota headroom")


class GeminiIntentExtractor:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        transport: GeminiTransport | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else gemini_api_key()
        self.model = model if model is not None else (gemini_model() if transport else "")
        self._transport = transport or _default_transport

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def extract(self, text: str) -> ParsedIntent | None:
        if not self.is_configured():
            return None
            
        from datetime import datetime
        current_date_str = datetime.now().strftime("%A, %B %d, %Y")
        system_prompt_with_date = f"{INTENT_SYSTEM_PROMPT}\n\nCurrent date/time context: {current_date_str}"
        
        body = _build_request_body(system_prompt_with_date, text, _intent_response_schema())
        try:
            response_json = self._transport(body, self.api_key or "", self.model)
            parsed = _parse_candidate_json(response_json)
        except (error.URLError, error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError, KeyError):
            return None

        return ParsedIntent(
            intent_type=parsed.get("intent_type", "unknown"),
            participants=list(parsed.get("participants", [])),
            requested_time=parsed.get("requested_time") or None,
            deadline_date=parsed.get("deadline_date") or None,
            task_name=parsed.get("task_name") or None,
            confidence=float(parsed.get("confidence", 0.0)),
            explanation=parsed.get("explanation", ""),
        )


def _normalize_plan_dict(data: dict[str, Any]) -> dict[str, Any] | None:
    required = [
        "intent_type",
        "action_type",
        "participants",
        "requested_time",
        "deadline_date",
        "task_name",
        "confidence",
        "assistant_message",
        "explanation",
        "tool_plan",
    ]
    for key in required:
        if key not in data:
            return None
    if not isinstance(data.get("tool_plan"), list):
        return None
    return data


def gemini_plan_email(
    email_text: str,
    availability_context: str,
    api_key: str | None = None,
    model: str | None = None,
    transport: GeminiTransport | None = None,
) -> dict[str, Any] | None:
    key = api_key if api_key is not None else gemini_api_key()
    if not key:
        return None
    m = model if model is not None else (gemini_model() if transport else "")
    tr = transport or _default_transport
    user_message = (
        f"Email text:\n{email_text}\n\n"
        f"Availability context:\n{availability_context}\n\n"
        "Return a structured plan as JSON matching the schema."
    )
    body = _build_request_body(PLAN_SYSTEM_PROMPT, user_message, _plan_response_schema())
    try:
        response_json = tr(body, key, m)
        parsed = _parse_candidate_json(response_json)
    except (error.URLError, error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError, KeyError):
        return None
    if not isinstance(parsed, dict):
        return None
    return _normalize_plan_dict(parsed)
