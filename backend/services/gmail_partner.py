from __future__ import annotations

from typing import Any

from backend.utils.mock_data import sample_inbox
from backend.models.agent_models import WorkspaceEmail
from backend.services.base import WorkspaceServiceBase


def extract_email_address(value: str) -> str:
    text = str(value or "").strip()
    if "<" in text and ">" in text:
        start = text.find("<") + 1
        end = text.find(">", start)
        if end > start:
            candidate = text[start:end].strip()
            if candidate:
                return candidate
    return text


def _message_to_email(item: dict[str, Any], index: int) -> WorkspaceEmail:
    snippet = str(item.get("snippet") or "").strip()
    body = str(item.get("body") or "").strip()
    subject_value = str(item.get("subject") or "").strip()
    sender = str(item.get("sender") or item.get("from") or "gmail").strip()
    message_id = str(item.get("id") or "").strip() or f"cli-email-{index}"
    thread_id = str(item.get("thread_id") or item.get("threadId") or "").strip()
    internal_date = str(item.get("internal_date") or item.get("internalDate") or "").strip()
    raw_labels = item.get("label_ids") or item.get("labelIds") or []
    label_ids = [str(x) for x in raw_labels] if isinstance(raw_labels, list) else []

    preview = body or snippet or "(no preview)"
    subject = subject_value or preview
    if len(subject) > 78:
        subject = f"{subject[:75]}..."

    return WorkspaceEmail(
        email_id=message_id,
        sender=sender,
        subject=subject,
        body=preview,
        unread=True,
        thread_id=thread_id,
        snippet=snippet,
        internal_date=internal_date,
        label_ids=label_ids,
    )


class GmailService(WorkspaceServiceBase):
    def list_inbox(self) -> list[WorkspaceEmail]:
        return self.list_inbox_details()["emails"]

    def list_inbox_details(self) -> dict[str, Any]:
        result = self.workspace_wrapper.list_messages()
        if result.success and isinstance(result.parsed_payload, list):
            emails: list[WorkspaceEmail] = []
            for index, item in enumerate(result.parsed_payload, start=1):
                if not isinstance(item, dict):
                    continue
                enriched = dict(item)
                message_id = str(enriched.get("id") or "").strip()
                email = _message_to_email(enriched, index)

                detail_result = self.workspace_wrapper.get_message(email.email_id)
                if detail_result.success and isinstance(detail_result.parsed_payload, dict):
                    detail = detail_result.parsed_payload
                    email = WorkspaceEmail(
                        email_id=email.email_id,
                        sender=str(detail.get("from") or email.sender),
                        subject=str(detail.get("subject") or email.subject or "No subject"),
                        body=str(detail.get("snippet") or email.body),
                        unread=email.unread,
                        thread_id=email.thread_id or str(detail.get("thread_id") or ""),
                        snippet=str(detail.get("snippet") or email.snippet),
                        internal_date=email.internal_date,
                        label_ids=email.label_ids,
                    )

                if message_id and not str(email.snippet or "").strip():
                    read_result = self.workspace_wrapper.read_message(message_id)
                    if read_result.success and isinstance(read_result.parsed_payload, dict):
                        enriched.update(read_result.parsed_payload)
                        email = _message_to_email(enriched, index)

                emails.append(email)
            return {
                "emails": emails,
                "execution_layer": result.execution_layer,
                "warning": result.stderr if result.execution_layer != "cli" else "",
                "error_category": result.error_category,
            }

        return {
            "emails": sample_inbox(),
            "execution_layer": "mock",
            "warning": result.stderr or "Live Gmail inbox unavailable. Showing sample inbox data instead.",
            "error_category": result.error_category,
        }
    def send_reply_draft(
        self,
        to: str,
        subject: str,
        body: str,
        thread_id: str = "",
        message_id: str = "",
    ):
        return self.workspace_wrapper.send_message(
            to=to,
            subject=subject,
            body=body,
            thread_id=thread_id,
            message_id=message_id,
        )
