import json
import unittest
from base64 import urlsafe_b64decode

from backend.services.raw_api_fallback import API_SPECS, RawWorkspaceAPIClient, WorkspaceFallbackRouter


class RawApiFallbackTests(unittest.TestCase):
    def test_api_client_reports_missing_token(self) -> None:
        client = RawWorkspaceAPIClient(access_token="")

        result = client.handle("calendar-create-event", {"title": "Sync"})

        self.assertFalse(result.success)
        self.assertEqual(result.execution_layer, "api")
        self.assertEqual(result.error_category, "missing_api_token")

    def test_fallback_router_uses_mock_when_api_unavailable(self) -> None:
        client = RawWorkspaceAPIClient(access_token="")
        router = WorkspaceFallbackRouter(api_client=client)

        result = router.handle(
            "calendar-create-event",
            {"title": "Sync", "start": "2026-03-16T11:00:00", "end": "2026-03-16T11:30:00"},
        )

        self.assertTrue(result.success)
        self.assertEqual(result.execution_layer, "mock")
        self.assertEqual(result.error_category, "missing_api_token")
        self.assertEqual(result.parsed_payload["title"], "Sync")

    def test_build_request_parts_encodes_gmail_message(self) -> None:
        url, payload = RawWorkspaceAPIClient._build_request_parts(
            API_SPECS["gmail-send-message"],
            "gmail-send-message",
            {
                "to": "rahul@example.com",
                "subject": "Re: Meeting scheduling",
                "body": "Here is a draft reply.",
                "thread_id": "thread-1",
            },
        )

        self.assertIn("/messages/send", url)
        self.assertIsNotNone(payload)
        payload_json = json.loads(payload.decode("utf-8"))
        raw = urlsafe_b64decode(payload_json["raw"].encode("utf-8")).decode("utf-8")
        self.assertIn("To: rahul@example.com", raw)
        self.assertIn("Subject: Re: Meeting scheduling", raw)
        self.assertEqual(payload_json["threadId"], "thread-1")

    def test_build_request_parts_adds_calendar_timezone_and_attendees(self) -> None:
        url, payload = RawWorkspaceAPIClient._build_request_parts(
            API_SPECS["calendar-create-event"],
            "calendar-create-event",
            {
                "title": "Project sync",
                "start": "2026-03-16T11:00:00+05:30",
                "end": "2026-03-16T11:30:00+05:30",
                "time_zone": "Asia/Kolkata",
                "attendees": "rahul@example.com,neha@example.com",
                "send_updates": "all",
            },
        )

        self.assertIn("sendUpdates=all", url)
        self.assertIsNotNone(payload)
        payload_json = json.loads(payload.decode("utf-8"))
        self.assertEqual(payload_json["start"]["timeZone"], "Asia/Kolkata")
        self.assertEqual(payload_json["end"]["timeZone"], "Asia/Kolkata")
        self.assertEqual(
            payload_json["attendees"],
            [{"email": "rahul@example.com"}, {"email": "neha@example.com"}],
        )


if __name__ == "__main__":
    unittest.main()
