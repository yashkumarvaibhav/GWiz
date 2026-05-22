import unittest

from backend.llm.openai_intent import OpenAIIntentExtractor


class OpenAIIntentExtractorTests(unittest.TestCase):
    def test_extract_uses_output_text_json(self) -> None:
        def transport(payload: dict, api_key: str) -> dict:
            return {
                "output_text": (
                    '{"intent_type":"schedule_meeting","participants":["Rahul","Neha"],'
                    '"requested_time":"next week","deadline_date":"","task_name":"",'
                    '"confidence":0.91,"explanation":"Scheduling intent detected."}'
                )
            }

        extractor = OpenAIIntentExtractor(api_key="test-key", transport=transport)
        parsed = extractor.extract("Please schedule a meeting with Rahul and Neha next week.")

        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.intent_type, "schedule_meeting")
        self.assertEqual(parsed.participants, ["Rahul", "Neha"])
        self.assertEqual(parsed.requested_time, "next week")
        self.assertAlmostEqual(parsed.confidence, 0.91)

    def test_extract_uses_message_content_text_when_output_text_missing(self) -> None:
        def transport(payload: dict, api_key: str) -> dict:
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": (
                                    '{"intent_type":"set_deadline_reminder","participants":[],'
                                    '"requested_time":"","deadline_date":"March 20, 2026",'
                                    '"task_name":"assignment","confidence":0.88,'
                                    '"explanation":"Deadline detected."}'
                                ),
                            }
                        ],
                    }
                ]
            }

        extractor = OpenAIIntentExtractor(api_key="test-key", transport=transport)
        parsed = extractor.extract("The assignment deadline is March 20, 2026.")

        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.intent_type, "set_deadline_reminder")
        self.assertEqual(parsed.deadline_date, "March 20, 2026")
        self.assertEqual(parsed.task_name, "assignment")

    def test_extract_returns_none_when_unconfigured(self) -> None:
        import os
        old_env = os.environ.pop("OPENAI_API_KEY", None)
        try:
            extractor = OpenAIIntentExtractor(api_key="")
            self.assertIsNone(extractor.extract("Please schedule a meeting next week."))
        finally:
            if old_env is not None:
                os.environ["OPENAI_API_KEY"] = old_env


if __name__ == "__main__":
    unittest.main()
