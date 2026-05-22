"""OpenAI Responses-API based document summariser.

Ported from partner's backend/openai/openai_summarize.py. Import paths fixed:
- backend.models           → backend.models.agent_models
- backend.openai_responses → backend.llm.openai_responses
"""

from __future__ import annotations

import json
import os
from urllib import error

from backend.models.agent_models import DocumentSummarySuggestion
from backend.llm.openai_responses import ResponseTransport, post_json_schema_response

SUMMARY_SCHEMA = {
    "name": "document_summary",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "summary": {"type": "string"},
            "key_points": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["title", "summary", "key_points"],
        "additionalProperties": False,
    },
}

SUMMARY_SYSTEM_PROMPT = """You summarize workspace documents for a busy user.
Return JSON only through the schema.

Rules:
- title: a short human-readable title for the summary card.
- summary: 2-4 sentences capturing the main purpose and outcome.
- key_points: 3-6 bullet-level strings, each one concise.
- Stay faithful to the provided text; do not invent facts not supported by the source."""


class OpenAIDocumentSummarizer:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        transport: ResponseTransport | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model or os.getenv("OPENAI_INTENT_MODEL") or "gpt-4o-mini"
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def summarize(
        self,
        *,
        document_label: str,
        source_message: str | None,
        document_text: str | None,
    ) -> DocumentSummarySuggestion | None:
        if not self.is_configured():
            return None

        parts = [
            f"Document label or filename: {document_label or 'Untitled'}",
            "",
            "User request (email or instruction):",
            source_message or "(not provided)",
            "",
            "Document body to summarize:",
            (document_text or "(no body provided — infer only from the label and request, and say so briefly)"),
        ]
        user_block = "\n".join(parts)

        try:
            parsed = post_json_schema_response(
                api_key=self.api_key or "",
                model=self.model,
                system_prompt=SUMMARY_SYSTEM_PROMPT,
                user_content=user_block,
                schema_block={"name": SUMMARY_SCHEMA["name"], "schema": SUMMARY_SCHEMA["schema"]},
                transport=self._transport,
            )
        except (
            error.URLError,
            error.HTTPError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            json.JSONDecodeError,
        ):
            return None

        key_points = list(parsed.get("key_points", []))
        return DocumentSummarySuggestion(
            title=str(parsed.get("title") or document_label or "Document summary").strip(),
            summary=str(parsed.get("summary") or "").strip(),
            key_points=[str(p).strip() for p in key_points if str(p).strip()],
        )
