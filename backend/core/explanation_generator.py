from __future__ import annotations

from datetime import datetime

from backend.models.agent_models import (
    DocumentSummarySuggestion,
    ParsedIntent,
    ReminderSuggestion,
    SchedulingSuggestion,
)


def _format_datetime(value: datetime) -> str:
    return value.strftime("%B %d at %I:%M %p")


def explain_intent(parsed_intent: ParsedIntent) -> str:
    if parsed_intent.intent_type == "schedule_meeting":
        participants = ", ".join(parsed_intent.participants) if parsed_intent.participants else "your availability"
        requested_time = parsed_intent.requested_time or "the requested time window"
        return (
            f"I interpreted this as a meeting request involving {participants}. "
            f"I used {requested_time} as the planning window and generated ranked meeting options."
        )

    if parsed_intent.intent_type == "set_deadline_reminder":
        deadline = parsed_intent.deadline_date or "the detected deadline"
        task = parsed_intent.task_name or "the task"
        return (
            f"I interpreted this as a deadline reminder request for {task}. "
            f"I extracted {deadline} and prepared a reminder suggestion for review."
        )

    if parsed_intent.intent_type == "summarize_document":
        task = parsed_intent.task_name or "the requested document"
        return (
            f"I interpreted this as a document summarization request for {task}. "
            "I prepared a concise summary and key points for review."
        )

    if parsed_intent.intent_type == "general_query":
        return "I interpreted this as a general question and analyzed the email context to answer you directly."

    return "I could not confidently map this message to a supported action, so clarification is needed."


def explain_suggestion(action_type: str, suggestions: list[object]) -> str:
    if action_type == "general_query":
        return ""
        
    if action_type == "review_meeting_suggestions":
        suggestion = suggestions[0] if suggestions else None
        if isinstance(suggestion, SchedulingSuggestion):
            reason_text = " ".join(suggestion.reasons)
            if len(suggestion.participants) <= 1:
                return (
                    f"I found {len(suggestions)} available time option(s) on your calendar. "
                    f"The top option starts { _format_datetime(suggestion.start) } and ends { _format_datetime(suggestion.end) }. "
                    f"{reason_text}"
                )
            return (
                f"I found {len(suggestions)} meeting option(s). "
                f"The top option starts { _format_datetime(suggestion.start) } and ends { _format_datetime(suggestion.end) }. "
                f"{reason_text}"
            )
        return "I detected a meeting request, but I do not yet have enough structured availability data."

    if action_type == "review_reminder":
        suggestion = suggestions[0] if suggestions else None
        if isinstance(suggestion, ReminderSuggestion):
            reason_text = " ".join(suggestion.reasons)
            return (
                f"I prepared a reminder called '{suggestion.title}' for {suggestion.reminder_at}. "
                f"{reason_text}"
            )
        return "I detected a deadline, but I need confirmation before I can create the reminder."

    if action_type == "review_document_summary":
        suggestion = suggestions[0] if suggestions else None
        if isinstance(suggestion, DocumentSummarySuggestion):
            bullets = " ".join(suggestion.key_points[:2])
            return (
                f"I summarized '{suggestion.title}' and surfaced the highest-signal takeaways. "
                f"{bullets}"
            )
        return "I detected a summarization request, but I need the target document content."

    return "I need clarification before taking the next step."
