"""Email intent parser — extracts a ParsedIntent from free text.

Ported from partner's backend/services/email_parser.py. Import paths fixed:
- backend.gemini_client    → backend.llm.gemini_partner (stub until 5g)
- backend.models.models    → backend.models.agent_models
- backend.openai_intent    → backend.llm.openai_intent

Strategy: try OpenAI first (if OPENAI_API_KEY set), then Gemini (stub until
5g), then fall back to regex heuristics. The regex path is always reachable
and supplies a non-empty ParsedIntent.
"""

from __future__ import annotations

import re

from backend.llm.gemini_partner import GeminiIntentExtractor
from backend.llm.openai_intent import OpenAIIntentExtractor
from backend.models.agent_models import ParsedIntent


PARTICIPANT_PATTERN = re.compile(r"\bwith\s+([A-Z][a-z]+(?:\s+and\s+[A-Z][a-z]+)*)")
DEADLINE_PATTERN = re.compile(
    r"\b(?:deadline|due|submit by|complete by)\s+(?:is\s+)?([A-Za-z]+\s+\d{1,2}(?:,\s*\d{4})?)",
    re.IGNORECASE,
)
TIME_PATTERN = re.compile(
    r"\b(next week|tomorrow|this week|monday|tuesday|wednesday|thursday|friday)\b",
    re.IGNORECASE,
)
DOCUMENT_PATTERN = re.compile(
    r"\b(?:summarize|summary of|summarise)\s+(?:the\s+)?([A-Za-z0-9\s_-]+?)(?:\.|$)",
    re.IGNORECASE,
)
DOC_URL_PATTERN = re.compile(r"https?://docs\.google\.com/document/d/[A-Za-z0-9_-]+", re.IGNORECASE)
DOC_ID_PATTERN = re.compile(r"\b[A-Za-z0-9_-]{20,}\b")
EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


def _preserve_document_reference(text: str, parsed: ParsedIntent) -> ParsedIntent:
    """Keep exact Google Doc references even when an LLM returns a short label."""
    if parsed.intent_type != "summarize_document":
        return parsed

    doc_url_match = DOC_URL_PATTERN.search(text)
    if doc_url_match and doc_url_match.group(0) not in (parsed.task_name or ""):
        parsed.task_name = doc_url_match.group(0).strip()
        return parsed

    doc_id_match = DOC_ID_PATTERN.search(text)
    if doc_id_match and doc_id_match.group(0) not in (parsed.task_name or ""):
        parsed.task_name = doc_id_match.group(0).strip()

    return parsed


def _extract_participants(text: str) -> list[str]:
    participants: list[str] = []

    # Primary: explicit email addresses
    emails = EMAIL_PATTERN.findall(text)
    if emails:
        participants.extend(emails)

    # Fallback: "with X and Y" name pattern
    match = PARTICIPANT_PATTERN.search(text)
    if match:
        raw = match.group(1)
        participants.extend([part.strip() for part in raw.split(" and ") if part.strip()])

    # Deduplicate, preserving order
    return list(dict.fromkeys(participants))


def parse_email(text: str) -> ParsedIntent:
    llm_result = OpenAIIntentExtractor().extract(text)
    if llm_result is not None:
        return _preserve_document_reference(text, llm_result)

    gemini_result = GeminiIntentExtractor().extract(text)
    if gemini_result is not None:
        return _preserve_document_reference(text, gemini_result)

    # Regex fallback (always reachable)
    lowered = text.lower()
    participants = _extract_participants(text)
    time_match = TIME_PATTERN.search(text)
    deadline_match = DEADLINE_PATTERN.search(text)

    if any(term in lowered for term in ["schedule", "meeting", "meet"]):
        requested_time = time_match.group(1) if time_match else None
        extracted_features = sum(bool(x) for x in [participants, requested_time])
        calculated_confidence = round(0.5 + (0.5 * (extracted_features / 2)), 2)

        return ParsedIntent(
            intent_type="schedule_meeting",
            participants=participants,
            requested_time=requested_time,
            confidence=calculated_confidence,
            explanation=(
                "Detected scheduling language and participant names from the email text."
                if participants
                else "Detected scheduling language, but no attendee names were explicitly mentioned."
            ),
        )

    if deadline_match:
        deadline_date = deadline_match.group(1)
        title_match = re.search(r"\b(?:assignment|project|report|submission)\b", lowered)
        task_name = title_match.group(0) if title_match else "deadline task"
        extracted_features = sum(bool(x) for x in [deadline_date, title_match])
        calculated_confidence = round(0.5 + (0.5 * (extracted_features / 2)), 2)

        return ParsedIntent(
            intent_type="set_deadline_reminder",
            deadline_date=deadline_date,
            task_name=task_name,
            confidence=calculated_confidence,
            explanation="Detected deadline language and extracted a reminder candidate.",
        )

    document_match = DOCUMENT_PATTERN.search(text)
    doc_url_match = DOC_URL_PATTERN.search(text)
    doc_id_match = DOC_ID_PATTERN.search(text)
    if any(term in lowered for term in ["summarize", "summary", "summarise", "document"]):
        task_name = ""
        feature_weight = 0.0

        if document_match:
            task_name = document_match.group(1).strip()
            feature_weight = 0.6
        elif doc_url_match:
            task_name = doc_url_match.group(0).strip()
            feature_weight = 1.0
        elif doc_id_match:
            task_name = doc_id_match.group(0).strip()
            feature_weight = 0.8

        calculated_confidence = round(0.5 + (0.5 * feature_weight), 2)

        if task_name:
            return ParsedIntent(
                intent_type="summarize_document",
                task_name=task_name,
                confidence=calculated_confidence,
                explanation="Detected a document summarization request.",
            )

    return ParsedIntent(
        intent_type="unknown",
        confidence=0.0,
        explanation="Could not confidently map the email to a supported workflow.",
    )
