import json
import os
import subprocess
import unittest

from backend.utils.api_wrapper import WorkspaceCLIWrapper
from backend.models.agent_models import CommandResult


class APIWrapperTests(unittest.TestCase):
    @staticmethod
    def _cli_name(command: list[str]) -> str:
        return os.path.basename(command[0]).lower()

    def test_cli_wrapper_uses_cli_on_valid_json(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"items": []}), stderr="")

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.run("calendar-list-events", {"calendar": "primary"})

        self.assertTrue(result.success)
        self.assertEqual(result.execution_layer, "cli")
        self.assertEqual(result.parsed_payload, [])

    def test_cli_wrapper_falls_back_on_parse_failure(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(command, 0, stdout="not-json", stderr="")

        def fallback(action: str, params: dict[str, str]) -> CommandResult:
            return CommandResult(
                success=True,
                command=["fallback"],
                stdout="",
                stderr="",
                execution_layer="api",
                parsed_payload={"source": "api"},
            )

        wrapper = WorkspaceCLIWrapper(executor=executor, fallback_handler=fallback)
        result = wrapper.run("calendar-list-events", {"calendar": "primary"})

        self.assertTrue(result.success)
        self.assertEqual(result.execution_layer, "api")
        self.assertEqual(result.error_category, "parse_failure")
        self.assertEqual(result.parsed_payload, {"source": "api"})

    def test_create_event_builds_expected_gws_command(self) -> None:
        captured: list[list[str]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "event": {
                            "id": "evt-1",
                            "summary": "Project sync",
                            "start": {"dateTime": "2026-03-16T11:00:00"},
                            "end": {"dateTime": "2026-03-16T11:30:00"},
                        }
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.create_event("Project sync", "2026-03-16T11:00:00", "2026-03-16T11:30:00")

        self.assertTrue(result.success)
        cmd = captured[0]
        self.assertIn(self._cli_name(cmd), {"gws", "gws.cmd", "gws.exe"})
        self.assertEqual(cmd[1:5], ["calendar", "events", "insert", "--params"])
        self.assertEqual(json.loads(cmd[5]), {"calendarId": "primary"})
        self.assertEqual(cmd[6], "--json")
        self.assertEqual(
            json.loads(cmd[7]),
            {
                "summary": "Project sync",
                "start": {"dateTime": "2026-03-16T11:00:00"},
                "end": {"dateTime": "2026-03-16T11:30:00"},
            },
        )
        self.assertEqual(cmd[-2:], ["--format", "json"])
        self.assertEqual(result.parsed_payload["title"], "Project sync")

    def test_create_event_includes_timezone_and_attendees(self) -> None:
        captured: list[list[str]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "event": {
                            "id": "evt-2",
                            "summary": "Project sync",
                            "start": {"dateTime": "2026-03-16T11:00:00+05:30", "timeZone": "Asia/Kolkata"},
                            "end": {"dateTime": "2026-03-16T11:30:00+05:30", "timeZone": "Asia/Kolkata"},
                        }
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.create_event(
            "Project sync",
            "2026-03-16T11:00:00+05:30",
            "2026-03-16T11:30:00+05:30",
            time_zone="Asia/Kolkata",
            attendees=["rahul@example.com", "neha@example.com"],
            send_updates="all",
        )

        self.assertTrue(result.success)
        params = json.loads(captured[0][5])
        body = json.loads(captured[0][7])
        self.assertEqual(params, {"calendarId": "primary", "sendUpdates": "all"})
        self.assertEqual(body["start"]["timeZone"], "Asia/Kolkata")
        self.assertEqual(body["end"]["timeZone"], "Asia/Kolkata")
        self.assertEqual(
            body["attendees"],
            [{"email": "rahul@example.com"}, {"email": "neha@example.com"}],
        )

    def test_list_messages_parses_gmail_message_shape(self) -> None:
        captured: list[list[str]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "messages": [
                            {"id": "msg-1", "threadId": "thread-1", "snippet": "Schedule a sync"}
                        ]
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.list_messages(limit=1)

        self.assertTrue(result.success)
        self.assertIn(self._cli_name(captured[0]), {"gws", "gws.cmd", "gws.exe"})
        self.assertEqual(captured[0][1:6], ["gmail", "users", "messages", "list", "--params"])
        self.assertEqual(
            json.loads(captured[0][6]),
            {"userId": "me", "maxResults": 1, "q": "in:inbox"},
        )
        self.assertEqual(
            result.parsed_payload,
            [
                {
                    "id": "msg-1",
                    "thread_id": "thread-1",
                    "snippet": "Schedule a sync",
                    "internal_date": "",
                    "label_ids": [],
                }
            ],
        )

    def test_list_messages_preserves_label_ids(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "messages": [
                            {
                                "id": "msg-9",
                                "threadId": "t-9",
                                "snippet": "Hello",
                                "internalDate": "1710000000000",
                                "labelIds": ["INBOX", "UNREAD"],
                            }
                        ]
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.list_messages(limit=1)

        row = result.parsed_payload[0]
        self.assertEqual(row["label_ids"], ["INBOX", "UNREAD"])
        self.assertEqual(row["internal_date"], "1710000000000")
 
    def test_list_events_includes_time_window_params(self) -> None:
        captured: list[list[str]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(command)
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"items": []}), stderr="")

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.list_events(
            limit=5,
            time_min="2026-04-11T00:00:00",
            time_max="2026-04-18T23:59:59",
        )

        self.assertTrue(result.success)
        params = json.loads(captured[0][5])
        self.assertEqual(params["calendarId"], "primary")
        self.assertEqual(params["maxResults"], 5)
        self.assertEqual(params["timeMin"], "2026-04-11T00:00:00")
        self.assertEqual(params["timeMax"], "2026-04-18T23:59:59")

    def test_read_message_builds_expected_gws_command(self) -> None:
        captured: list[list[str]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "headers": {
                            "From": "rahul@example.com",
                            "Subject": "Project sync",
                            "Date": "Mon, 16 Mar 2026 10:00:00 +0530",
                        },
                        "body": "Please schedule a project sync.",
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.read_message("msg-1")

        self.assertTrue(result.success)
        self.assertTrue(captured[0][0].endswith("gws") or captured[0][0].endswith("gws.exe"))
        self.assertEqual(
            captured[0][1:],
            [
                "gmail",
                "+read",
                "--id",
                "msg-1",
                "--headers",
                "--format",
                "json",
            ],
        )
        self.assertEqual(result.parsed_payload["sender"], "rahul@example.com")
        self.assertEqual(result.parsed_payload["subject"], "Project sync")
        self.assertEqual(result.parsed_payload["body"], "Please schedule a project sync.")

    def test_send_message_builds_expected_gws_command(self) -> None:
        captured: list[list[str]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps({"message": {"id": "msg-2", "threadId": "thread-9", "labelIds": ["SENT"]}}),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.send_message(
            to="rahul@example.com",
            subject="Re: Meeting scheduling",
            body="How about tomorrow at 11?",
            thread_id="thread-9",
        )

        self.assertTrue(result.success)
        cmd = captured[0]
        self.assertIn(self._cli_name(cmd), {"gws", "gws.cmd", "gws.exe"})
        self.assertEqual(cmd[1:6], ["gmail", "users", "messages", "send", "--params"])
        self.assertEqual(json.loads(cmd[6]), {"userId": "me"})
        self.assertEqual(cmd[7], "--json")
        send_body = json.loads(cmd[8])
        self.assertIn("raw", send_body)
        self.assertEqual(send_body.get("threadId"), "thread-9")
        self.assertEqual(cmd[-2:], ["--format", "json"])
        self.assertEqual(result.parsed_payload["thread_id"], "thread-9")

    def test_get_message_builds_expected_gws_command(self) -> None:
        captured: list[list[str]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "id": "msg-1",
                        "threadId": "thread-1",
                        "snippet": "Schedule a sync",
                        "payload": {
                            "headers": [
                                {"name": "Subject", "value": "Project sync"},
                                {"name": "From", "value": "rahul@example.com"},
                            ]
                        },
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.get_message("msg-1")

        self.assertTrue(result.success)
        cmd = captured[0]
        self.assertIn(self._cli_name(cmd), {"gws", "gws.cmd", "gws.exe"})
        self.assertEqual(cmd[1:6], ["gmail", "users", "messages", "get", "--params"])
        self.assertEqual(
            json.loads(cmd[6]),
            {"userId": "me", "id": "msg-1", "format": "metadata"},
        )
        self.assertEqual(result.parsed_payload["subject"], "Project sync")
        self.assertEqual(result.parsed_payload["from"], "rahul@example.com")


if __name__ == "__main__":
    unittest.main()
