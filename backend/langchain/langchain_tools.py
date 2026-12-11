from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from typing import Any
from collections.abc import Callable

from backend.services.email_parser import parse_email
from backend.models.agent_models import ParsedIntent


ToolHandler = Callable[[dict[str, Any]], dict[str, Any]]


def _serialize(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if is_dataclass(value):
        return {key: _serialize(val) for key, val in asdict(value).items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(val) for key, val in value.items()}
    return value


def _parsed_intent(context: dict[str, Any]) -> ParsedIntent:
    parsed = context.get("parsed_intent")
    if isinstance(parsed, ParsedIntent):
        return parsed
    return parse_email(str(context.get("email_text", "")))


def parse_email_tool(context: dict[str, Any]) -> dict[str, Any]:
    parsed = _parsed_intent(context)
    return {
        "status": "ok",
        "summary": f"Detected intent {parsed.intent_type} with confidence {parsed.confidence}.",
        "data": _serialize(parsed),
    }


def inspect_availability_tool(context: dict[str, Any]) -> dict[str, Any]:
    blocks = list(context.get("availability_blocks", []))
    participants = sorted({getattr(block, "participant", "unknown") for block in blocks})
    return {
        "status": "ok",
        "summary": f"Loaded {len(blocks)} availability blocks across {len(participants)} participants.",
        "data": {
            "participants": participants,
            "block_count": len(blocks),
        },
    }


def load_preferences_tool(context: dict[str, Any]) -> dict[str, Any]:
    preferences = context.get("preferences")
    return {
        "status": "ok",
        "summary": "Loaded user scheduling preferences for planning.",
        "data": _serialize(preferences),
    }


def find_common_slots_tool(context: dict[str, Any]) -> dict[str, Any]:
    suggestions = list(context.get("suggestions", []))
    if not suggestions:
        return {
            "status": "ok",
            "summary": "No meeting suggestions were generated from the current request.",
            "data": {"suggestion_count": 0},
        }

    top = suggestions[0]
    return {
        "status": "ok",
        "summary": f"Prepared {len(suggestions)} meeting option(s); top slot starts at {top.start.isoformat()}.",
        "data": {
            "suggestion_count": len(suggestions),
            "top_suggestion": _serialize(top),
        },
    }


def prepare_reminder_tool(context: dict[str, Any]) -> dict[str, Any]:
    suggestions = list(context.get("suggestions", []))
    if not suggestions:
        return {
            "status": "ok",
            "summary": "No reminder candidate is available yet.",
            "data": {"suggestion_count": 0},
        }

    reminder = suggestions[0]
    return {
        "status": "ok",
        "summary": f"Prepared reminder candidate for {reminder.reminder_at}.",
        "data": _serialize(reminder),
    }


def summarize_document_tool(context: dict[str, Any]) -> dict[str, Any]:
    suggestions = list(context.get("suggestions", []))
    if not suggestions:
        return {
            "status": "ok",
            "summary": "No document summary is available yet.",
            "data": {"suggestion_count": 0},
        }

    summary = suggestions[0]
    
    # Check if we have a real DocumentSummarySuggestion object, or just a dictionary from general_query fallback
    key_points_len = len(summary.key_points) if hasattr(summary, 'key_points') else 0
    return {
        "status": "ok",
        "summary": f"Prepared document summary with {key_points_len} key point(s).",
        "data": _serialize(summary),
    }


def draft_reply_tool(context: dict[str, Any]) -> dict[str, Any]:
    reply_draft = context.get("reply_draft")
    if reply_draft is None:
        return {
            "status": "ok",
            "summary": "No reply draft was generated for this workflow.",
            "data": None,
        }
    return {
        "status": "ok",
        "summary": "Generated an editable reply draft for user review.",
        "data": _serialize(reply_draft),
    }


def list_documents_tool(context: dict[str, Any]) -> dict[str, Any]:
    from backend.services.docs_service_live import DocsService
    docs_service = DocsService()
    docs = docs_service.list_documents()
    return {
        "status": "ok",
        "summary": f"Fetched {len(docs)} Google Docs.",
        "data": docs,
    }


LANGCHAIN_TOOL_REGISTRY: dict[str, ToolHandler] = {
    "parse_email": parse_email_tool,
    "inspect_availability": inspect_availability_tool,
    "load_preferences": load_preferences_tool,
    "find_common_slots": find_common_slots_tool,
    "prepare_reminder": prepare_reminder_tool,
    "summarize_document": summarize_document_tool,
    "draft_reply": draft_reply_tool,
    "list_documents": list_documents_tool,
    "retrieve_google_docs_list": list_documents_tool,
    "retrieve_google_docs": list_documents_tool,  # Alias for orchestration
}
