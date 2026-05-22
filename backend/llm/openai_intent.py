"""OpenAI Responses API based intent extractor.

Ported from partner's backend/openai/openai_intent.py. Import paths fixed:
- backend.env_loader     → backend.config.env_loader
- backend.models         → backend.models.agent_models
- backend.openai_responses → backend.llm.openai_responses
"""

from __future__ import annotations

import backend.config.env_loader  # noqa: F401

import json
import os
from dataclasses import asdict
from typing import Any
from urllib import error

from backend.models.agent_models import ParsedIntent
from backend.llm.openai_responses import (
    ResponseTransport,
    default_openai_transport,
    post_json_schema_response,
)


INTENT_SCHEMA = {
    "name": "workspace_intent",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "intent_type": {
                "type": "string",
                "enum": [
                    "schedule_meeting",
                    "set_deadline_reminder",
                    "summarize_document",
                    "list_documents",
                    "general_query",
                    "unknown",
                ],
            },
            "participants": {"type": "array", "items": {"type": "string"}},
            "requested_time": {"type": "string"},
            "deadline_date": {"type": "string"},
            "task_name": {"type": "string"},
            "confidence": {"type": "number"},
            "explanation": {"type": "string"},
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
        "additionalProperties": False,
    },
}


SYSTEM_PROMPT = """You extract structured workspace intent from an email or message.
Return JSON only through the schema.

Rules:
- Use schedule_meeting when the message is asking to arrange a meeting.
- Use set_deadline_reminder when the message contains a deadline or due date.
- Use summarize_document when the message asks to summarize a document or proposal.
- Use list_documents when the message asks to list, show, search, or find Google Docs, documents, or files (e.g., 'List my Google Docs', 'Show my documents', 'Find docs with title ...').
- Use general_query when the user is asking a conversational question, summarization request for an email, or needs general information from the message.
- Use unknown when the message is completely uninterpretable.
- Return participants as names when present, otherwise [].
- Return requested_time as a natural-language time phrase or "" if absent.
- Return deadline_date as the extracted date phrase (resolve to an absolute date if possible using the current context) or "" if absent.
- Return task_name as a short task label or "" if absent.
- Keep confidence between 0 and 1.
- explanation should be a short sentence describing why the intent was chosen."""


class OpenAIIntentExtractor:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        transport: ResponseTransport | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model or os.getenv("OPENAI_INTENT_MODEL") or "gpt-4o-mini"
        self._transport = transport or default_openai_transport

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def extract(self, text: str) -> ParsedIntent | None:
        if not self.is_configured():
            return None

        from datetime import datetime

        current_date = datetime.now().strftime("%A, %B %d, %Y at %I:%M %p")
        context_prompt = f"{SYSTEM_PROMPT}\n\nThe current date and time is: {current_date}"

        try:
            parsed = post_json_schema_response(
                api_key=self.api_key or "",
                model=self.model,
                system_prompt=context_prompt,
                user_content=text,
                schema_block={"name": INTENT_SCHEMA["name"], "schema": INTENT_SCHEMA["schema"]},
                transport=self._transport,
            )
        except (
            error.URLError,
            error.HTTPError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            json.JSONDecodeError,
        ):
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

    @staticmethod
    def describe_configuration() -> dict[str, Any]:
        return {
            "requires_api_key_env": "OPENAI_API_KEY",
            "optional_model_env": "OPENAI_INTENT_MODEL",
            "schema": INTENT_SCHEMA,
        }
