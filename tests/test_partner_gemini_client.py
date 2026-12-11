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


def test_legacy_gemini_transport_shares_the_sdk_quota(monkeypatch):
    from io import BytesIO
    from unittest.mock import Mock

    import pytest

    from backend.config.config import get_settings
    from backend.llm import gemini_partner
    from backend.llm.gemini_pool import configured_gemini_quota

    model = "gemini-3.6-flash"
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_model", model)
    monkeypatch.setattr(settings, "gemini_models", "")
    monkeypatch.setattr(settings, "gemini_model_limits", '{"gemini-3.6-flash":{"rpm":2,"tpm":1000,"rpd":1}}')
    send = Mock(return_value=BytesIO(b'{"usageMetadata":{"promptTokenCount":15,"totalTokenCount":33}}'))
    monkeypatch.setattr(gemini_partner.request, "urlopen", send)
    request_body = {"generationConfig": {"temperature": 0}, "contents": [{"parts": [{"text": "Example"}]}]}

    gemini_partner._default_transport(request_body, "fake-key", "")
    [usage] = configured_gemini_quota(settings).snapshot()["models"]
    assert usage["model"] == model
    assert usage["used"] == {"rpm": 1, "tpm": 15, "rpd": 1}
    assert usage["observed_total_tokens_last_minute"] == 33
    with pytest.raises(ValueError, match="no model with quota headroom"):
        gemini_partner._default_transport(request_body, "fake-key", "")
    send.assert_called_once()
