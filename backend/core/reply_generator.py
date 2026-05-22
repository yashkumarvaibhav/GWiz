from __future__ import annotations

from backend.models.agent_models import ReminderSuggestion, ReplyDraftSuggestion, SchedulingSuggestion


def draft_reply_for_action(
    action_type: str,
    suggestions: list[object],
    recipient_email: str = "",
) -> ReplyDraftSuggestion | None:
    if action_type == "review_meeting_suggestions":
        suggestion = suggestions[0] if suggestions else None
        if isinstance(suggestion, SchedulingSuggestion):
            subject = "Re: Meeting scheduling"
            body = (
                "I found a suitable slot for everyone. "
                f"How about {suggestion.start.strftime('%B %d at %I:%M %p')}?"
            )
            if len(suggestion.participants) <= 1:
                subject = "Re: Meeting this week"
                body = (
                    "I found a time on my calendar that works. "
                    f"Would {suggestion.start.strftime('%B %d at %I:%M %p')} work for you?"
                )
            return ReplyDraftSuggestion(
                subject=subject,
                body=body,
                reasons=[
                    "Drafted from the top-ranked meeting suggestion.",
                    f"Prepared to reply to {recipient_email}." if recipient_email else "Prepared as a send-ready draft.",
                    "Keeps the user in control before any message is sent.",
                ],
            )

    if action_type == "review_reminder":
        suggestion = suggestions[0] if suggestions else None
        if isinstance(suggestion, ReminderSuggestion):
            return ReplyDraftSuggestion(
                subject="Re: Deadline reminder noted",
                body=f"I captured the deadline and prepared a reminder for {suggestion.reminder_at}.",
                reasons=[
                    f"Prepared to reply to {recipient_email}." if recipient_email else "Prepared as a send-ready draft.",
                    "Drafted from the extracted deadline information.",
                ],
            )

    return None
