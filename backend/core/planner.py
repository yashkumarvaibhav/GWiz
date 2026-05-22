from __future__ import annotations

from datetime import datetime

from backend.services.docs_service import summarize_document
from backend.models.agent_models import (
    AvailabilityBlock,
    DocumentSummarySuggestion,
    ParsedIntent,
    ReminderSuggestion,
    SchedulingSuggestion,
    UserPreferences,
)
from backend.core.scheduler import find_common_slots


def plan_from_intent(
    parsed_intent: ParsedIntent,
    availability_blocks: list[AvailabilityBlock] | None = None,
    preferences: UserPreferences | None = None,
    source_message: str | None = None,
) -> dict[str, object]:
    preferences = preferences or UserPreferences()
    if parsed_intent.intent_type == "schedule_meeting":
        participants = parsed_intent.participants or ["You"]
        suggestions: list[SchedulingSuggestion] = find_common_slots(
            availability_blocks or [],
            participants=participants,
            duration_minutes=preferences.preferred_meeting_duration,
            preferred_hour_start=preferences.preferred_hour_start,
            preferred_hour_end=preferences.preferred_hour_end,
            requested_time=parsed_intent.requested_time,
        )
        return {
            "intent": parsed_intent,
            "action_type": "review_meeting_suggestions",
            "suggestions": suggestions,
        }

    if parsed_intent.intent_type == "set_deadline_reminder":
        reminder_time = parsed_intent.deadline_date or datetime.utcnow().strftime("%B %d, %Y")
        reminder = ReminderSuggestion(
            title=f"Reminder: {parsed_intent.task_name or 'task'}",
            reminder_at=reminder_time,
            reasons=["Derived directly from deadline language in the email."],
        )
        return {
            "intent": parsed_intent,
            "action_type": "review_reminder",
            "suggestions": [reminder],
        }


    if parsed_intent.intent_type == "summarize_document":
        summary: DocumentSummarySuggestion = summarize_document(
            parsed_intent.task_name or "Document",
            source_message=source_message,
        )
        return {
            "intent": parsed_intent,
            "action_type": "review_document_summary",
            "suggestions": [summary],
        }

    if parsed_intent.intent_type == "list_documents":
        # Import here to avoid circular import
        from backend.services.docs_service_live import DocsService
        docs_service = DocsService()
        docs = docs_service.list_documents(query=parsed_intent.task_name or "")
        return {
            "intent": parsed_intent,
            "action_type": "review_document_list",
            "suggestions": docs,
        }

    return {
        "intent": parsed_intent,
        "action_type": "clarify_request",
        "suggestions": [],
    }
