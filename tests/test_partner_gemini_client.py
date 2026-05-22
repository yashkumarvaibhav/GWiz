import unittest

from backend.llm.gemini_partner import GeminiIntentExtractor, gemini_plan_email


class GeminiClientTests(unittest.TestCase):
    def test_intent_extract_parses_candidate_json(self) -> None:
        def transport(body: dict, api_key: str, model: str) -> dict:
            self.assertIn("generationConfig", body)
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"intent_type":"schedule_meeting",'
                                        '"participants":["Rahul"],'
                                        '"requested_time":"tomorrow",'
                                        '"deadline_date":"",'
                                        '"task_name":"",'
                                        '"confidence":0.9,'
                                        '"explanation":"Meeting request."}'
                                    )
                                }
                            ]
                        }
                    }
                ]
            }

        extractor = GeminiIntentExtractor(api_key="fake", model="gemini-test", transport=transport)
        parsed = extractor.extract("Schedule with Rahul tomorrow.")

        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.intent_type, "schedule_meeting")
        self.assertEqual(parsed.participants, ["Rahul"])
        self.assertEqual(parsed.requested_time, "tomorrow")

    def test_intent_returns_none_when_unconfigured(self) -> None:
        extractor = GeminiIntentExtractor(api_key="")
        self.assertIsNone(extractor.extract("Hello"))

    def test_plan_email_normalizes_dict(self) -> None:
        def transport(body: dict, api_key: str, model: str) -> dict:
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"intent_type":"schedule_meeting",'
                                        '"action_type":"review_meeting_suggestions",'
                                        '"participants":["A"],'
                                        '"requested_time":"",'
                                        '"deadline_date":"",'
                                        '"task_name":"",'
                                        '"confidence":0.8,'
                                        '"assistant_message":"Planned.",'
                                        '"explanation":"ok",'
                                        '"tool_plan":["parse_email","draft_reply"]}'
                                    )
                                }
                            ]
                        }
                    }
                ]
            }

        plan = gemini_plan_email(
            "Meet with A",
            "Mon 9-5 free",
            api_key="k",
            model="m",
            transport=transport,
        )
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan["tool_plan"], ["parse_email", "draft_reply"])
        self.assertEqual(plan["action_type"], "review_meeting_suggestions")


if __name__ == "__main__":
    unittest.main()
