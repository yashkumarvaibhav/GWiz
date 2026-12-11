from __future__ import annotations

import json
import os
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from typing import Any
from urllib import error, parse, request

from backend.utils.mock_data import mock_cli_result
from backend.models.agent_models import CommandResult


@dataclass(frozen=True, slots=True)
class ApiSpec:
    method: str
    url: str


API_SPECS: dict[str, ApiSpec] = {
    "gmail-list-messages": ApiSpec("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages"),
    "gmail-get-message": ApiSpec("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}"),
    "gmail-send-message": ApiSpec("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"),
    "calendar-list-events": ApiSpec("GET", "https://www.googleapis.com/calendar/v3/calendars/{calendar}/events"),
    "calendar-create-event": ApiSpec("POST", "https://www.googleapis.com/calendar/v3/calendars/{calendar}/events"),
    "calendar-create-reminder": ApiSpec("POST", "https://www.googleapis.com/calendar/v3/calendars/{calendar}/events"),
    "docs-get-document": ApiSpec("GET", "https://docs.googleapis.com/v1/documents/{document_id}"),
}


class RawWorkspaceAPIClient:
    def __init__(self, access_token: str | None = None, timeout_seconds: int = 15) -> None:
        self._access_token = access_token
        self._timeout_seconds = timeout_seconds

    def _resolve_token(self) -> str | None:
        # Check standard environment variables first
        token = self._access_token or os.getenv("GOOGLE_WORKSPACE_ACCESS_TOKEN") or os.getenv("WORKSPACE_ACCESS_TOKEN")
        if token:
            return token
            
        # Dynamically load from local web OAuth tokens if available
        try:
            import sys
            is_test_env = any("pytest" in arg or "test" in arg for arg in sys.argv) or "unittest" in sys.modules
            if not is_test_env:
                oauth_path = os.getenv("WORKSPACE_OAUTH_TOKEN_PATH", "").strip()
                if oauth_path and os.path.exists(oauth_path):
                    import json
                    with open(oauth_path, encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict):
                            return data.get("access_token")
        except (OSError, ValueError):
            pass
            
        return None

    def handle(self, action: str, params: dict[str, str]) -> CommandResult:
        token = self._resolve_token()
        if not token:
            return CommandResult(
                success=False,
                command=["raw-api", action],
                stdout="",
                stderr="No Google Workspace access token configured for raw API fallback.",
                execution_layer="api",
                error_category="missing_api_token",
            )

        spec = API_SPECS.get(action)
        if spec is None:
            return CommandResult(
                success=False,
                command=["raw-api", action],
                stdout="",
                stderr="Unsupported raw API fallback action.",
                execution_layer="api",
                error_category="unsupported_action",
            )

        try:
            response_payload = self._request(spec, action, params)
        except error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            return CommandResult(
                success=False,
                command=["raw-api", action],
                stdout="",
                stderr=body or str(exc),
                execution_layer="api",
                error_category="http_error",
            )
        except (error.URLError, TimeoutError) as exc:
            return CommandResult(
                success=False,
                command=["raw-api", action],
                stdout="",
                stderr=str(exc),
                execution_layer="api",
                error_category="network_error",
            )
        except ValueError as exc:
            return CommandResult(
                success=False,
                command=["raw-api", action],
                stdout="",
                stderr=str(exc),
                execution_layer="api",
                error_category="serialization_error",
            )

        return CommandResult(
            success=True,
            command=["raw-api", action],
            stdout=json.dumps(response_payload),
            stderr="",
            execution_layer="api",
            parsed_payload=self._normalize(action, response_payload),
        )

    def _request(self, spec: ApiSpec, action: str, params: dict[str, str]) -> dict[str, Any]:
        url, data = self._build_request_parts(spec, action, params)
        token = self._resolve_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"

        req = request.Request(  # noqa: S310  Fixed HTTPS Google endpoints from API_SPECS.
            url=url, method=spec.method, headers=headers, data=data
        )
        with request.urlopen(req, timeout=self._timeout_seconds) as response:  # noqa: S310  Fixed HTTPS Google endpoints.
            payload = response.read().decode("utf-8")
        decoded = json.loads(payload) if payload else {}
        if not isinstance(decoded, dict):
            raise ValueError("Expected a JSON object from the Google Workspace API.")
        return decoded

    @staticmethod
    def _build_request_parts(spec: ApiSpec, action: str, params: dict[str, str]) -> tuple[str, bytes | None]:
        calendar = parse.quote(params.get("calendar", "primary"), safe="")
        document_id = parse.quote(params.get("document_id", ""), safe="")
        message_id = parse.quote(params.get("message_id", ""), safe="")
        url = spec.url.format(calendar=calendar, document_id=document_id, message_id=message_id)

        if action == "gmail-list-messages":
            query_params = {"q": params.get("query", "in:inbox"), "maxResults": params.get("limit", "10")}
            return f"{url}?{parse.urlencode(query_params)}", None

        if action == "gmail-send-message":
            message_lines = [
                f"To: {params.get('to', '')}",
                f"Subject: {params.get('subject', 'Workspace assistant reply')}",
                "Content-Type: text/plain; charset=utf-8",
                "",
                params.get("body", ""),
            ]
            payload: dict[str, Any] = {
                "raw": urlsafe_b64encode("\r\n".join(message_lines).encode("utf-8")).decode("utf-8")
            }
            thread_id = params.get("thread_id", "")
            if thread_id:
                payload["threadId"] = thread_id
            return url, json.dumps(payload).encode("utf-8")

        if action == "gmail-get-message":
            query_params = {"format": "metadata", "metadataHeaders": ["From", "Subject", "To"]}
            return f"{url}?{parse.urlencode(query_params, doseq=True)}", None

        if action == "calendar-list-events":
            query_params = {"maxResults": params.get("limit", "10"), "singleEvents": "true", "orderBy": "startTime"}
            if params.get("time_min"):
                query_params["timeMin"] = params["time_min"]
            if params.get("time_max"):
                query_params["timeMax"] = params["time_max"]
            return f"{url}?{parse.urlencode(query_params)}", None

        if action == "calendar-create-event":
            attendees = [email.strip() for email in params.get("attendees", "").split(",") if email.strip()]
            payload = {
                "summary": params.get("title", "Scheduled meeting"),
                "start": {"dateTime": params.get("start", "")},
                "end": {"dateTime": params.get("end", "")},
            }
            if params.get("time_zone"):
                payload["start"]["timeZone"] = params["time_zone"]
                payload["end"]["timeZone"] = params["time_zone"]
            if attendees:
                payload["attendees"] = [{"email": email} for email in attendees]
            if params.get("send_updates"):
                url = f"{url}?{parse.urlencode({'sendUpdates': params['send_updates']})}"
            return url, json.dumps(payload).encode("utf-8")

        if action == "calendar-create-reminder":
            reminder_at = params.get("reminder_at") or params.get("start", "")
            payload = {
                "summary": params.get("title", "Reminder"),
                "start": {"dateTime": reminder_at},
                "end": {"dateTime": reminder_at},
            }
            return url, json.dumps(payload).encode("utf-8")

        if action == "docs-get-document":
            return url, None

        raise ValueError(f"Unsupported action: {action}")

    @staticmethod
    def _normalize(action: str, payload: dict[str, Any]) -> object:
        if action == "gmail-list-messages":
            items = payload.get("messages", [])
            return [
                {
                    "id": item.get("id"),
                    "thread_id": item.get("threadId"),
                    "snippet": item.get("snippet", ""),
                    "internal_date": item.get("internalDate", ""),
                    "label_ids": [str(x) for x in (item.get("labelIds") or [])],
                }
                for item in items
            ]

        if action == "gmail-send-message":
            return {
                "id": payload.get("id"),
                "thread_id": payload.get("threadId"),
                "label_ids": payload.get("labelIds", []),
            }

        if action == "gmail-get-message":
            headers = {
                header.get("name", "").lower(): header.get("value", "")
                for header in ((payload.get("payload") or {}).get("headers") or [])
                if isinstance(header, dict)
            }
            return {
                "id": payload.get("id"),
                "thread_id": payload.get("threadId"),
                "snippet": payload.get("snippet", ""),
                "subject": headers.get("subject", ""),
                "from": headers.get("from", ""),
                "to": headers.get("to", ""),
            }

        if action == "calendar-list-events":
            items = payload.get("items", [])
            return [
                {
                    "id": item.get("id"),
                    "title": item.get("summary"),
                    "start": (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date"),
                    "end": (item.get("end") or {}).get("dateTime") or (item.get("end") or {}).get("date"),
                }
                for item in items
            ]

        if action in {"calendar-create-event", "calendar-create-reminder"}:
            return {
                "id": payload.get("id"),
                "title": payload.get("summary"),
                "start": (payload.get("start") or {}).get("dateTime") or (payload.get("start") or {}).get("date"),
                "end": (payload.get("end") or {}).get("dateTime") or (payload.get("end") or {}).get("date"),
                "html_link": payload.get("htmlLink"),
            }

        if action == "docs-get-document":
            body = payload.get("body", {})
            content = []
            for element in body.get("content", []):
                paragraph = element.get("paragraph", {})
                for item in paragraph.get("elements", []):
                    text_run = item.get("textRun", {})
                    text = text_run.get("content")
                    if text:
                        content.append(text.strip())
            return {
                "document_id": payload.get("documentId"),
                "title": payload.get("title", "Untitled document"),
                "content": " ".join(part for part in content if part).strip(),
            }

        return payload


class WorkspaceFallbackRouter:
    def __init__(self, api_client: RawWorkspaceAPIClient | None = None) -> None:
        self._api_client = api_client or RawWorkspaceAPIClient()

    def handle(self, action: str, params: dict[str, str]) -> CommandResult:
        import os
        workspace_mode = os.getenv("WORKSPACE_DATA_MODE", "hybrid").lower()
        
        if workspace_mode != "mock":
            api_result = self._api_client.handle(action, params)
            if api_result.success:
                return api_result
            if workspace_mode == "live":
                return api_result

        mock_result = mock_cli_result(action, params)
        if mock_result.success:
            stderr_prefix = f"{api_result.stderr} | " if workspace_mode != "mock" else ""
            return CommandResult(
                success=True,
                command=["fallback-router", action],
                stdout="" if workspace_mode == "mock" else api_result.stdout,
                stderr=f"{stderr_prefix}Falling back to mock mode." if workspace_mode != "mock" else "Running in mock mode.",
                execution_layer="mock",
                parsed_payload=mock_result.parsed_payload,
                error_category=api_result.error_category if workspace_mode != "mock" else None,
            )

        return api_result if workspace_mode != "mock" else mock_result
