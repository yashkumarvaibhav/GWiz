import unittest
from datetime import datetime

from backend.models.agent_models import ReminderSuggestion, SchedulingSuggestion
from backend.core.reply_generator import draft_reply_for_action


class ReplyGeneratorTests(unittest.TestCase):
    def test_meeting_reply_draft_uses_top_suggestion(self) -> None:
        suggestion = SchedulingSuggestion(
            start=datetime(2026, 3, 16, 11, 0),
            end=datetime(2026, 3, 16, 11, 30),
            participants=["Rahul", "Neha"],
            score=1.5,
        )

        draft = draft_reply_for_action("review_meeting_suggestions", [suggestion])

        self.assertIsNotNone(draft)
        assert draft is not None
        self.assertIn("Meeting scheduling", draft.subject)
        self.assertIn("March", draft.body)

    def test_reminder_reply_draft_uses_reminder_suggestion(self) -> None:
        suggestion = ReminderSuggestion(title="Reminder: assignment", reminder_at="March 20, 2026")

        draft = draft_reply_for_action("review_reminder", [suggestion])

        self.assertIsNotNone(draft)
        assert draft is not None
        self.assertIn("deadline", draft.body.lower())


if __name__ == "__main__":
    unittest.main()
