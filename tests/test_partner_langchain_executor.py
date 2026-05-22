import unittest
from datetime import datetime

from backend.langchain.langchain_executor import LangChainToolExecutor
from backend.models.agent_models import AvailabilityBlock, ParsedIntent, SchedulingSuggestion, UserPreferences


class LangChainExecutorTests(unittest.TestCase):
    def test_executor_runs_registered_tools_in_order(self) -> None:
        executor = LangChainToolExecutor()
        context = {
            "email_text": "Please schedule a meeting with Rahul and Neha tomorrow.",
            "parsed_intent": ParsedIntent(
                intent_type="schedule_meeting",
                participants=["Rahul", "Neha"],
                requested_time="tomorrow",
                confidence=0.9,
                explanation="Scheduling request.",
            ),
            "availability_blocks": [
                AvailabilityBlock(
                    participant="Rahul",
                    start=datetime(2026, 3, 16, 11, 0),
                    end=datetime(2026, 3, 16, 12, 0),
                )
            ],
            "preferences": UserPreferences(),
            "suggestions": [
                SchedulingSuggestion(
                    start=datetime(2026, 3, 16, 11, 0),
                    end=datetime(2026, 3, 16, 11, 30),
                    participants=["Rahul", "Neha"],
                    score=1.5,
                    reasons=["Overlap found."],
                )
            ],
            "reply_draft": None,
        }

        trace = executor.execute(
            ["parse_email", "inspect_availability", "find_common_slots", "draft_reply"],
            context,
        )

        self.assertEqual([step["tool"] for step in trace], ["parse_email", "inspect_availability", "find_common_slots", "draft_reply"])
        self.assertEqual(trace[0]["status"], "ok")
        self.assertIn("schedule_meeting", trace[0]["summary"])
        self.assertIn("top slot starts", trace[2]["summary"])

    def test_executor_marks_unknown_tools_as_skipped(self) -> None:
        executor = LangChainToolExecutor()
        trace = executor.execute(["nonexistent_tool"], {})

        self.assertEqual(trace[0]["tool"], "nonexistent_tool")
        self.assertEqual(trace[0]["status"], "skipped")


if __name__ == "__main__":
    unittest.main()
