"""
End-to-end style checks against live Google or OpenAI endpoints.

Set RUN_LIVE_INTEGRATION=1 and the relevant credentials to enable these tests.
"""

import os
import unittest


def _live_enabled() -> bool:
    return os.getenv("RUN_LIVE_INTEGRATION", "").strip().lower() in {"1", "true", "yes", "on"}


@unittest.skipUnless(_live_enabled(), "RUN_LIVE_INTEGRATION is not enabled")
class LiveWorkspaceIntegrationTests(unittest.TestCase):
    def test_raw_gmail_list_requires_token(self) -> None:
        if not os.getenv("GOOGLE_WORKSPACE_ACCESS_TOKEN"):
            self.skipTest("GOOGLE_WORKSPACE_ACCESS_TOKEN not set")
            
        from backend.raw_api_fallback import RawWorkspaceAPIClient

        client = RawWorkspaceAPIClient(access_token=os.getenv("GOOGLE_WORKSPACE_ACCESS_TOKEN"))
        result = client.handle("gmail-list-messages", {"query": "in:inbox", "limit": "3"})

        self.assertTrue(result.success, msg=result.stderr)
        self.assertIsInstance(result.parsed_payload, list)

    def test_openai_intent_live_smoke(self) -> None:
        from backend.openai_intent import OpenAIIntentExtractor

        extractor = OpenAIIntentExtractor()
        if not extractor.is_configured():
            self.skipTest("OPENAI_API_KEY not set")

        parsed = extractor.extract("Please schedule a meeting with Alex and Sam next Tuesday.")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.intent_type, "schedule_meeting")


if __name__ == "__main__":
    unittest.main()
