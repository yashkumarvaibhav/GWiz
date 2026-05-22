import unittest

from backend.services.email_parser import parse_email


class ParserTests(unittest.TestCase):
    def test_parse_meeting_request_extracts_participants_and_time(self) -> None:
        parsed = parse_email("Please schedule a meeting with Rahul and Neha next week.")

        self.assertEqual(parsed.intent_type, "schedule_meeting")
        self.assertEqual(parsed.participants, ["Rahul", "Neha"])
        self.assertEqual(parsed.requested_time, "next week")

    def test_parse_generic_meeting_request_without_named_participants(self) -> None:
        parsed = parse_email("Hey. Long time no see. Can we meet this week?")

        self.assertEqual(parsed.intent_type, "schedule_meeting")
        self.assertEqual(parsed.participants, [])
        self.assertEqual(parsed.requested_time, "this week")

    def test_parse_deadline_request_extracts_date(self) -> None:
        parsed = parse_email("The assignment deadline is March 20, 2026. Please remind me.")

        self.assertEqual(parsed.intent_type, "set_deadline_reminder")
        self.assertIn(parsed.deadline_date, ["March 20, 2026", "2026-03-20", "2026-03-20T00:00:00"])

    def test_parse_google_doc_link_as_summary_request(self) -> None:
        parsed = parse_email(
            "Please summarize https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890/edit"
        )

        self.assertEqual(parsed.intent_type, "summarize_document")
        if parsed.task_name:
            self.assertIn("docs.google.com/document/d/", parsed.task_name)


if __name__ == "__main__":
    unittest.main()
