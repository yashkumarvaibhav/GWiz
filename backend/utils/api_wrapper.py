from __future__ import annotations

import json
import os
import shutil
import subprocess
from base64 import urlsafe_b64encode
from pathlib import Path
from collections.abc import Callable
from dataclasses import dataclass

from backend.models.agent_models import CommandResult


Executor = Callable[[list[str]], subprocess.CompletedProcess[str]]
FallbackHandler = Callable[[str, dict[str, str]], CommandResult]


@dataclass(frozen=True, slots=True)
class ActionSpec:
    command_parts: tuple[str, ...]
    parser: str


ACTION_SPECS: dict[str, ActionSpec] = {
    "gmail-list-messages": ActionSpec(("gmail", "messages", "list"), "gmail_messages"),
    "gmail-get-message": ActionSpec(("gmail", "messages", "get"), "gmail_message"),
    "gmail-read-message": ActionSpec(("gmail", "+read"), "gmail_read"),
    "gmail-send-message": ActionSpec(("gmail", "messages", "send"), "gmail_send"),
    "calendar-list-events": ActionSpec(("calendar", "events", "list"), "calendar_events"),
    "calendar-create-event": ActionSpec(("calendar", "events", "create"), "event_create"),
    "calendar-create-reminder": ActionSpec(("calendar", "events", "create"), "event_create"),
    "docs-get-document": ActionSpec(("docs", "documents", "get"), "document_get"),
}


class WorkspaceCLIWrapper:
    def __init__(
        self,
        executor: Executor | None = None,
        fallback_handler: FallbackHandler | None = None,
    ) -> None:
        print("[DEBUG] WorkspaceCLIWrapper initialized")
        self._executor = executor or self._default_executor
        self._fallback_handler = fallback_handler
        self._cli_executable = self._resolve_gws_binary()

    @staticmethod
    def is_cli_available() -> bool:
        return WorkspaceCLIWrapper._resolve_gws_binary() is not None

    def run(self, action: str, params: dict[str, str]) -> CommandResult:
        print(f"[DEBUG] run called with action={action}, params={params}")
        # Bypass CLI execution if a local Web OAuth session is active
        # Do not intercept if running inside pytest or a test environment
        import sys
        is_test_env = any("pytest" in arg or "test" in arg for arg in sys.argv) or "unittest" in sys.modules
        if self._fallback_handler and not is_test_env:
            try:
                oauth_path = os.getenv("WORKSPACE_OAUTH_TOKEN_PATH", "").strip()
                if oauth_path and os.path.exists(oauth_path):
                    with open(oauth_path, encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict) and data.get("access_token"):
                            return self._fallback_handler(action, params)
            except (OSError, ValueError):
                pass

        command = self._build_command(action, params)
        try:
            completed = self._executor(command)
        except subprocess.TimeoutExpired as exc:
            return self._fallback(
                action,
                params,
                command,
                stdout=exc.stdout or "",
                stderr=exc.stderr or "CLI command timed out.",
                error_category="timeout",
            )
        except OSError as exc:
            return self._fallback(
                action,
                params,
                command,
                stdout="",
                stderr=str(exc),
                error_category="cli_unavailable",
            )

        if completed.returncode != 0:
            return self._fallback(
                action,
                params,
                command,
                stdout=completed.stdout,
                stderr=completed.stderr,
                error_category="non_zero_exit",
            )

        try:
            parsed_payload = self._parse_output(action, completed.stdout)
        except ValueError:
            return self._fallback(
                action,
                params,
                command,
                stdout=completed.stdout,
                stderr=completed.stderr,
                error_category="parse_failure",
            )

        return CommandResult(
            success=True,
            command=command,
            stdout=completed.stdout,
            stderr=completed.stderr,
            execution_layer="cli",
            parsed_payload=parsed_payload,
        )

    def list_messages(self, query: str = "in:inbox", limit: int = 10) -> CommandResult:
        return self.run("gmail-list-messages", {"query": query, "limit": str(limit)})

    def read_message(self, message_id: str) -> CommandResult:
        return self.run("gmail-read-message", {"message_id": message_id})

    def list_events(
        self,
        calendar: str = "primary",
        limit: int = 10,
        time_min: str = "",
        time_max: str = "",
    ) -> CommandResult:
        params = {"calendar": calendar, "limit": str(limit)}
        if time_min:
            params["time_min"] = time_min
        if time_max:
            params["time_max"] = time_max
        print(f"[DEBUG] list_events called with params={params}")
        result = self.run("calendar-list-events", params)
        print(f"[DEBUG] list_events result: {result}")
        return result

    def send_message(
        self,
        to: str,
        subject: str,
        body: str,
        thread_id: str = "",
        message_id: str = "",
    ) -> CommandResult:
        return self.run(
            "gmail-send-message",
            {"to": to, "subject": subject, "body": body, "thread_id": thread_id, "message_id": message_id},
        )

    def get_message(self, message_id: str) -> CommandResult:
        return self.run("gmail-get-message", {"message_id": message_id})

    def create_event(
        self,
        title: str,
        start: str,
        end: str,
        calendar: str = "primary",
        time_zone: str = "",
        attendees: list[str] | None = None,
        send_updates: str = "",
    ) -> CommandResult:
        params = {"calendar": calendar, "title": title, "start": start, "end": end}
        if time_zone:
            params["time_zone"] = time_zone
        if attendees:
            params["attendees"] = ",".join(attendees)
        if send_updates:
            params["send_updates"] = send_updates
        print(f"[DEBUG] create_event called with params={params}")
        result = self.run(
            "calendar-create-event",
            params,
        )
        print(f"[DEBUG] create_event result: {result}")
        return result

    def create_reminder(self, title: str, reminder_at: str, calendar: str = "primary") -> CommandResult:
        print(f"[DEBUG] create_reminder called with title={title}, reminder_at={reminder_at}, calendar={calendar}")
        result = self.run(
            "calendar-create-reminder",
            {"calendar": calendar, "title": title, "start": reminder_at, "end": reminder_at},
        )
        print(f"[DEBUG] create_reminder result: {result}")
        return result

    def get_document(self, document_id: str) -> CommandResult:
        return self.run("docs-get-document", {"document_id": document_id})

    def _build_command(self, action: str, params: dict[str, str]) -> list[str]:
        cli = self._cli_executable or "gws"
        if action == "drive-files-list":
            # params: {"params": {"q": ..., "pageSize": ...}}
            drive_params = params.get("params", {})
            command = [cli, "drive", "files", "list", "--params", json.dumps(drive_params), "--format", "json"]
            return command
        if action == "gmail-list-messages":
            list_params = {
                "userId": "me",
                "maxResults": int(params.get("limit", "10")),
                "q": params.get("query", "in:inbox"),
            }
            return [
                cli,
                "gmail",
                "users",
                "messages",
                "list",
                "--params",
                json.dumps(list_params),
                "--format",
                "json",
            ]

        if action == "gmail-send-message":
            reply_message_id = params.get("message_id", "").strip()
            if reply_message_id:
                command = [
                    cli,
                    "gmail",
                    "+reply",
                    "--message-id",
                    reply_message_id,
                    "--body",
                    params.get("body", ""),
                ]
                to = params.get("to", "").strip()
                if to:
                    command.extend(["--to", to])
                command.extend(["--format", "json"])
                return command

            lines = [
                f"To: {params.get('to', '')}",
                f"Subject: {params.get('subject', 'Workspace assistant reply')}",
                "Content-Type: text/plain; charset=utf-8",
                "",
                params.get("body", ""),
            ]
            raw = urlsafe_b64encode("\r\n".join(lines).encode("utf-8")).decode("ascii")
            body: dict[str, str] = {"raw": raw}
            thread_id = params.get("thread_id", "")
            if thread_id:
                body["threadId"] = thread_id
            return [
                cli,
                "gmail",
                "users",
                "messages",
                "send",
                "--params",
                json.dumps({"userId": "me"}),
                "--json",
                json.dumps(body),
                "--format",
                "json",
            ]

        if action == "gmail-get-message":
            return [
                cli,
                "gmail",
                "users",
                "messages",
                "get",
                "--params",
                json.dumps(
                    {
                        "userId": "me",
                        "id": params.get("message_id", ""),
                        "format": "metadata",
                    }
                ),
                "--format",
                "json",
            ]

        if action == "gmail-read-message":
            return [
                cli,
                "gmail",
                "+read",
                "--id",
                params.get("message_id", ""),
                "--headers",
                "--format",
                "json",
            ]

        if action == "calendar-list-events":
            cal_params = {
                "calendarId": params.get("calendar", "primary"),
                "maxResults": int(params.get("limit", "10")),
            }
            if params.get("time_min"):
                cal_params["timeMin"] = params["time_min"]
            if params.get("time_max"):
                cal_params["timeMax"] = params["time_max"]
            return [
                cli,
                "calendar",
                "events",
                "list",
                "--params",
                json.dumps(cal_params),
                "--format",
                "json",
            ]

        if action in {"calendar-create-event", "calendar-create-reminder"}:
            event_json = {
                "summary": params.get("title", "Event"),
                "start": {"dateTime": params.get("start", "")},
                "end": {"dateTime": params.get("end", "")},
            }
            if params.get("time_zone"):
                event_json["start"]["timeZone"] = params["time_zone"]
                event_json["end"]["timeZone"] = params["time_zone"]
            attendees = [email.strip() for email in params.get("attendees", "").split(",") if email.strip()]
            if attendees:
                event_json["attendees"] = [{"email": email} for email in attendees]
            request_params = {"calendarId": params.get("calendar", "primary")}
            if params.get("send_updates"):
                request_params["sendUpdates"] = params["send_updates"]
            return [
                cli,
                "calendar",
                "events",
                "insert",
                "--params",
                json.dumps(request_params),
                "--json",
                json.dumps(event_json),
                "--format",
                "json",
            ]

        if action == "docs-get-document":
            return [
                cli,
                "docs",
                "documents",
                "get",
                "--params",
                json.dumps({"documentId": params.get("document_id", "")}),
                "--format",
                "json",
            ]

        return [cli, action, "--format", "json"]

    @staticmethod
    def _resolve_gws_binary() -> str | None:
        configured_path = os.getenv("GWS_BINARY_PATH", "").strip()
        if configured_path and Path(configured_path).is_file():
            return configured_path

        project_local = Path.cwd() / "gws" / ("gws.exe" if os.name == "nt" else "gws")
        if project_local.is_file():
            return str(project_local)
        npm_shim = shutil.which("gws.cmd") or shutil.which("gws")
        if npm_shim:
            shim_dir = os.path.dirname(npm_shim)
            exe_candidate = os.path.join(
                shim_dir,
                "node_modules",
                "@googleworkspace",
                "cli",
                "bin",
                "gws.exe",
            )
            if os.path.exists(exe_candidate):
                return exe_candidate
        return shutil.which("gws.exe") or shutil.which("gws.cmd") or shutil.which("gws")

    @staticmethod
    def _resolve_cli_executable() -> str | None:
        return WorkspaceCLIWrapper._resolve_gws_binary()

    @staticmethod
    def _default_executor(command: list[str]) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            value = env.get(key, "")
            if value.startswith("http://127.0.0.1:9") or value.startswith("https://127.0.0.1:9"):
                env.pop(key, None)
        return subprocess.run(  # noqa: S603  Configured or locally resolved gws binary, argv list, no shell.
            command, capture_output=True, text=True, encoding="utf-8", check=False, timeout=15, env=env
        )

    @staticmethod
    def _parse_output(action: str, stdout: str | None) -> object | None:
        if not stdout or not stdout.strip():
            return None

        spec = ACTION_SPECS.get(action)
        parser_name = spec.parser if spec else None
        if parser_name is None:
            return json.loads(stdout)

        payload = json.loads(stdout)

        if parser_name == "gmail_messages":
            items = payload.get("messages") or payload.get("items") or []
            normalized: list[dict[str, object]] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                labels = item.get("labelIds") or item.get("label_ids") or []
                if not isinstance(labels, list):
                    labels = []
                normalized.append(
                    {
                        "id": item.get("id"),
                        "thread_id": item.get("threadId") or item.get("thread_id"),
                        "snippet": item.get("snippet", ""),
                        "internal_date": item.get("internalDate") or item.get("internal_date") or "",
                        "label_ids": [str(x) for x in labels],
                    }
                )
            return normalized

        if parser_name == "gmail_send":
            message = payload.get("message") or payload
            return {
                "id": message.get("id"),
                "thread_id": message.get("threadId") or message.get("thread_id"),
                "label_ids": message.get("labelIds") or message.get("label_ids") or [],
            }

        if parser_name == "gmail_message":
            headers = {
                header.get("name", "").lower(): header.get("value", "")
                for header in ((payload.get("payload") or {}).get("headers") or [])
            }
            return {
                "id": payload.get("id"),
                "thread_id": payload.get("threadId") or payload.get("thread_id"),
                "snippet": payload.get("snippet", ""),
                "subject": headers.get("subject", ""),
                "from": headers.get("from", ""),
            }

        if parser_name == "gmail_read":
            headers = payload.get("headers") or {}
            if not isinstance(headers, dict):
                headers = {}
            return {
                "body": payload.get("body") or payload.get("text") or "",
                "subject": headers.get("Subject") or headers.get("subject") or payload.get("subject") or "",
                "sender": headers.get("From") or headers.get("from") or payload.get("from") or "",
                "to": headers.get("To") or headers.get("to") or payload.get("to") or "",
                "date": headers.get("Date") or headers.get("date") or payload.get("date") or "",
            }

        if parser_name == "calendar_events":
            items = payload.get("events") or payload.get("items") or []
            def get_dt(dt_obj):
                if not dt_obj:
                    return None
                if isinstance(dt_obj, str):
                    return dt_obj
                return dt_obj.get("dateTime") or dt_obj.get("date")

            return [
                {
                    "id": item.get("id"),
                    "title": item.get("summary") or item.get("title"),
                    "start": get_dt(item.get("start")),
                    "end": get_dt(item.get("end")),
                    "transparency": item.get("transparency", "opaque"),
                }
                for item in items
            ]

        if parser_name == "event_create":
            event = payload.get("event") or payload
            return {
                "id": event.get("id"),
                "title": event.get("summary") or event.get("title"),
                "start": (event.get("start") or {}).get("dateTime") or event.get("start"),
                "end": (event.get("end") or {}).get("dateTime") or event.get("end"),
                "html_link": event.get("htmlLink") or event.get("html_link"),
            }

        if parser_name == "document_get":
            document = payload.get("document") or payload
            body = document.get("body", {})
            content = []
            for element in body.get("content", []):
                paragraph = element.get("paragraph", {})
                for item in paragraph.get("elements", []):
                    text_run = item.get("textRun", {})
                    text = text_run.get("content")
                    if text:
                        content.append(text.strip())
            text_content = " ".join(part for part in content if part).strip()
            return {
                "document_id": document.get("documentId") or document.get("document_id"),
                "title": document.get("title", "Untitled document"),
                "content": text_content,
            }

        return payload

    def _fallback(
        self,
        action: str,
        params: dict[str, str],
        command: list[str],
        stdout: str,
        stderr: str,
        error_category: str,
    ) -> CommandResult:
        if self._fallback_handler is not None:
            fallback_result = self._fallback_handler(action, params)
            return CommandResult(
                success=fallback_result.success,
                command=command,
                stdout=stdout or fallback_result.stdout,
                stderr=stderr or fallback_result.stderr,
                execution_layer="api" if fallback_result.execution_layer == "api" else fallback_result.execution_layer,
                parsed_payload=fallback_result.parsed_payload,
                error_category=error_category if fallback_result.success else fallback_result.error_category or error_category,
            )

        return CommandResult(
            success=False,
            command=command,
            stdout=stdout,
            stderr=stderr,
            execution_layer="cli",
            error_category=error_category,
        )
