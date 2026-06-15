"""Native-look panel endpoints: editors create, tasks writes, people, chat.

Same conventions as test_calendar_panel_actions.py: these are human-initiated
panel actions (no chat confirmation gate); writes go over REST so tests stub
_google_rest, reads that stay on the gws CLI stub _run_panel_gws. Query()
defaults only resolve through FastAPI, so they are passed explicitly.
"""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from backend.api import panels
from backend.dependencies import CurrentUser
from backend.models.schemas import (
    ChatMessageSendRequest,
    ContactCreateRequest,
    EditorFileCreateRequest,
    TaskCreateRequest,
    TaskListCreateRequest,
    TaskStatusRequest,
)


def _user() -> CurrentUser:
    return CurrentUser(session_id="sess-1", id="user-1", email="user@example.com")


# --- Docs/Sheets/Slides -----------------------------------------------------


def test_create_editor_file_uses_service_mime_and_untitled_name(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["json_body"] = kwargs.get("json_body")
        return {"id": "file-1", "name": "Untitled spreadsheet", "mimeType": panels.GOOGLE_SHEET_MIME}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    result = panels.create_editor_file("sheets", EditorFileCreateRequest(title="  "), current_user=_user())

    assert result.service == "sheets"
    assert result.item["id"] == "file-1"
    assert captured["method"] == "POST"
    assert str(captured["url"]).endswith("/drive/v3/files")
    assert captured["json_body"] == {"name": "Untitled spreadsheet", "mimeType": panels.GOOGLE_SHEET_MIME}


def test_create_editor_file_rejects_unknown_service() -> None:
    with pytest.raises(HTTPException) as unknown:
        panels.create_editor_file("people", EditorFileCreateRequest(title="x"), current_user=_user())
    assert unknown.value.status_code == 404


def test_list_editor_files_owner_filter(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_gws(user_id, argv):
        captured["argv"] = argv
        return {"files": []}

    monkeypatch.setattr(panels, "_run_panel_gws", fake_gws)

    panels.list_docs_generic(query=None, owner="me", page_size=80, page_token=None, current_user=_user())

    params = json.loads(captured["argv"][-1])
    assert "'me' in owners" in params["q"]
    assert f"mimeType = '{panels.GOOGLE_DOC_MIME}'" in params["q"]


# --- Tasks ------------------------------------------------------------------


def test_create_task_builds_due_date_and_validates(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["json_body"] = kwargs.get("json_body")
        return {"id": "task-1", "title": "Submit report", "status": "needsAction"}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    result = panels.create_task(
        "list@1",
        TaskCreateRequest(title=" Submit report ", notes="Line 1\nLine 2", due="2026-06-20"),
        current_user=_user(),
    )

    assert result.item["id"] == "task-1"
    assert captured["method"] == "POST"
    assert str(captured["url"]).endswith("/lists/list%401/tasks")
    body = captured["json_body"]
    assert body["title"] == "Submit report"
    assert "Line 2" in body["notes"]
    assert body["due"] == "2026-06-20T00:00:00.000Z"

    with pytest.raises(HTTPException) as bad_due:
        panels.create_task("l1", TaskCreateRequest(title="X", due="20-06-2026"), current_user=_user())
    assert bad_due.value.status_code == 422

    with pytest.raises(HTTPException) as no_title:
        panels.create_task("l1", TaskCreateRequest(title="   "), current_user=_user())
    assert no_title.value.status_code == 422


def test_set_task_status_patches_and_delete_targets_task(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_rest(user_id, method, url, **kwargs):
        calls.append({"method": method, "url": url, "json_body": kwargs.get("json_body")})
        return {"id": "task-2", "title": "X", "status": "completed"}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    panels.set_task_status("l1", "task-2", TaskStatusRequest(completed=True), current_user=_user())
    panels.set_task_status("l1", "task-2", TaskStatusRequest(completed=False), current_user=_user())
    result = panels.delete_task("l1", "task-2", current_user=_user())

    assert result == {"id": "task-2"}
    assert [call["method"] for call in calls] == ["PATCH", "PATCH", "DELETE"]
    assert calls[0]["json_body"] == {"status": "completed"}
    assert calls[1]["json_body"] == {"status": "needsAction"}
    assert str(calls[2]["url"]).endswith("/lists/l1/tasks/task-2")


def test_create_task_list(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["url"] = url
        captured["json_body"] = kwargs.get("json_body")
        return {"id": "new-list", "title": "Errands"}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    collection = panels.create_task_list(TaskListCreateRequest(title=" Errands "), current_user=_user())

    assert collection.id == "new-list"
    assert collection.label == "Errands"
    assert str(captured["url"]).endswith("/users/@me/lists")
    assert captured["json_body"] == {"title": "Errands"}


# --- People -----------------------------------------------------------------


def test_list_people_contacts_filters_query_and_returns_collections(monkeypatch) -> None:
    def fake_gws(user_id, argv):
        assert argv[:4] == ["people", "people", "connections", "list"]
        return {
            "connections": [
                {"resourceName": "people/c1", "names": [{"displayName": "Asha Rao"}], "emailAddresses": [{"value": "asha@x.com"}]},
                {"resourceName": "people/c2", "names": [{"displayName": "Vik Singh"}]},
            ]
        }

    monkeypatch.setattr(panels, "_run_panel_gws", fake_gws)

    result = panels.list_people_generic(
        collection_id=None, query="asha", page_size=80, page_token=None, current_user=_user()
    )

    assert result.active_collection_id == "contacts"
    assert [collection.id for collection in result.collections] == ["contacts", "other", "directory"]
    assert [row["name"] for row in result.rows] == ["Asha Rao"]


def test_list_people_other_collection_uses_rest(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["url"] = url
        captured["params"] = kwargs.get("params")
        return {"otherContacts": [{"resourceName": "otherContacts/o1", "names": [{"displayName": "Mailer"}]}]}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    result = panels.list_people_generic(
        collection_id="other", query=None, page_size=80, page_token=None, current_user=_user()
    )

    assert result.active_collection_id == "other"
    assert str(captured["url"]).endswith("/otherContacts")
    assert captured["params"]["readMask"] == panels.PEOPLE_OTHER_FIELDS
    assert result.rows[0]["id"] == "o1"


def test_create_contact_builds_person_and_validates_email(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["url"] = url
        captured["json_body"] = kwargs.get("json_body")
        return {"resourceName": "people/c9", "names": [{"displayName": "New Person"}]}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    result = panels.create_person_contact(
        ContactCreateRequest(name="New Person", email="new@example.com", phone="123", organization="Acme"),
        current_user=_user(),
    )

    assert result.item["id"] == "c9"
    assert str(captured["url"]).endswith("/people:createContact")
    body = captured["json_body"]
    assert body["names"] == [{"givenName": "New", "familyName": "Person"}]
    assert body["emailAddresses"] == [{"value": "new@example.com"}]
    assert body["phoneNumbers"] == [{"value": "123"}]
    assert body["organizations"] == [{"name": "Acme"}]

    with pytest.raises(HTTPException) as bad_email:
        panels.create_person_contact(ContactCreateRequest(name="X", email="nope"), current_user=_user())
    assert bad_email.value.status_code == 422


def test_delete_contact_targets_person(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["method"] = method
        captured["url"] = url
        return {}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    result = panels.delete_person_contact("c9", current_user=_user())

    assert result == {"id": "c9"}
    assert captured["method"] == "DELETE"
    assert str(captured["url"]).endswith("/people/c9:deleteContact")


# --- Chat -------------------------------------------------------------------


def _chat_rest_stub(calls: list[dict[str, object]]):
    def fake_rest(user_id, method, url, **kwargs):
        calls.append({"method": method, "url": url, "params": kwargs.get("params"), "json_body": kwargs.get("json_body")})
        url_text = str(url)
        if url_text.endswith("/people/me"):
            return {"resourceName": "people/111"}
        if url_text.endswith("people:batchGet"):
            return {
                "responses": [
                    {"person": {"resourceName": "people/111", "names": [{"displayName": "Me Myself"}]}},
                    {"person": {"resourceName": "people/222", "names": [{"displayName": "Asha Rao"}]}},
                ]
            }
        if url_text.endswith("/members"):
            # Like production: user-auth memberships carry no displayName.
            return {
                "memberships": [
                    {"role": "ROLE_MEMBER", "member": {"name": "users/111", "type": "HUMAN"}},
                    {"role": "ROLE_MEMBER", "member": {"name": "users/222", "type": "HUMAN"}},
                ]
            }
        if url_text.endswith("/messages"):
            return {
                "messages": [
                    {"name": "spaces/s1/messages/m2", "text": "newest", "sender": {"name": "users/111", "type": "HUMAN"}, "createTime": "2026-06-12T10:01:00Z"},
                    {"name": "spaces/s1/messages/m1", "text": "oldest", "sender": {"name": "users/222", "type": "HUMAN"}, "createTime": "2026-06-12T10:00:00Z"},
                ]
            }
        # spaces.get
        return {"name": "spaces/s1", "spaceType": "DIRECT_MESSAGE"}

    return fake_rest


def test_chat_messages_resolve_names_and_sort_ascending(monkeypatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(panels, "_google_rest", _chat_rest_stub(calls))

    result = panels.list_chat_space_messages("s1", page_size=60, current_user=_user())

    assert result.display_name == "Asha Rao"  # DM labeled with the other member
    assert [message.id for message in result.messages] == ["m1", "m2"]
    assert result.messages[0].sender_name == "Asha Rao"
    assert result.messages[0].is_self is False
    assert result.messages[1].is_self is True
    assert any(member.is_self for member in result.members)


def test_send_chat_message_posts_text(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["json_body"] = kwargs.get("json_body")
        return {"name": "spaces/s1/messages/m9", "text": "hello", "sender": {"name": "users/111"}, "createTime": "2026-06-12T11:00:00Z"}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    message = panels.send_chat_space_message("s1", ChatMessageSendRequest(text="hello"), current_user=_user())

    assert message.id == "m9"
    assert message.is_self is True
    assert captured["method"] == "POST"
    assert str(captured["url"]).endswith("/spaces/s1/messages")
    assert captured["json_body"] == {"text": "hello"}

    with pytest.raises(HTTPException) as empty_text:
        panels.send_chat_space_message("s1", ChatMessageSendRequest(text="   "), current_user=_user())
    assert empty_text.value.status_code == 422


def test_chat_spaces_list_labels_direct_messages(monkeypatch) -> None:
    def fake_gws(user_id, argv):
        return {
            "spaces": [
                {"name": "spaces/team", "displayName": "Team room", "spaceType": "SPACE"},
                {"name": "spaces/dm1", "spaceType": "DIRECT_MESSAGE"},
            ]
        }

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(panels, "_run_panel_gws", fake_gws)
    monkeypatch.setattr(panels, "_google_rest", _chat_rest_stub(calls))
    monkeypatch.setattr(panels, "_current_access_token", lambda user_id: "tok")

    result = panels.list_chat_spaces_generic(query=None, page_size=80, page_token=None, current_user=_user())

    by_id = {row["id"]: row for row in result.rows}
    assert by_id["team"]["display_name"] == "Team room"
    assert by_id["dm1"]["display_name"] == "Asha Rao"
    assert by_id["dm1"]["dm_partner"] == "Asha Rao"


# --- Chat message content extraction ----------------------------------------
# Google Chat returns forwarded files and annotation-only messages with no
# top-level text, so the row must surface the quoted snapshot / annotations
# instead of rendering blank.


def test_chat_message_forwarded_file_surfaces_snapshot_content() -> None:
    message = {
        "name": "spaces/s1/messages/m1",
        "sender": {"name": "users/222", "type": "HUMAN"},
        "createTime": "2026-06-15T05:32:16Z",
        "quotedMessageMetadata": {
            "quoteType": "FORWARD",
            "quotedMessageSnapshot": {
                "text": "https://docs.google.com/spreadsheets/d/abc/edit",
                "attachments": [
                    {"contentName": "track", "contentType": "application/vnd.google-apps.spreadsheet"}
                ],
            },
        },
    }

    row = panels._chat_message_row(message, {}, "")

    assert row.text is None
    assert row.is_forwarded is True
    assert row.quoted_text == "https://docs.google.com/spreadsheets/d/abc/edit"
    assert row.attachment_names == ["track"]


def test_chat_message_quote_without_type_is_reply_not_forward() -> None:
    # A bare quote (no quoteType) is a REPLY; the reply keeps its own text.
    message = {
        "name": "spaces/s1/messages/m2",
        "sender": {"name": "users/222", "type": "HUMAN"},
        "text": "see above",
        "quotedMessageMetadata": {
            "quotedMessageSnapshot": {"text": "original message"},
        },
    }

    row = panels._chat_message_row(message, {}, "")

    assert row.text == "see above"
    assert row.is_forwarded is False
    assert row.quoted_text == "original message"


def test_chat_message_forwarded_annotation_only_surfaces_link() -> None:
    message = {
        "name": "spaces/s1/messages/m3",
        "sender": {"name": "users/222", "type": "HUMAN"},
        "quotedMessageMetadata": {
            "quoteType": "FORWARD",
            "quotedMessageSnapshot": {
                "annotations": [
                    {
                        "type": "RICH_LINK",
                        "richLinkMetadata": {"uri": "https://example.com/doc", "richLinkType": "DRIVE_FILE"},
                    }
                ],
            },
        },
    }

    row = panels._chat_message_row(message, {}, "")

    assert row.text is None
    assert row.is_forwarded is True
    assert row.link_labels == ["https://example.com/doc"]


def test_chat_message_dedupes_links_and_ignores_mentions() -> None:
    message = {
        "name": "spaces/s1/messages/m4",
        "sender": {"name": "users/222", "type": "HUMAN"},
        "annotations": [
            {"type": "USER_MENTION", "userMention": {"user": {"name": "users/333"}}},
            {"type": "RICH_LINK", "richLinkMetadata": {"uri": "https://a.test", "richLinkType": "DRIVE_FILE"}},
            {"type": "RICH_LINK", "richLinkMetadata": {"uri": "https://a.test", "richLinkType": "DRIVE_FILE"}},
            {"type": "RICH_LINK", "richLinkMetadata": {"richLinkType": "MEET_SPACE", "meetSpaceLinkData": {}}},
        ],
    }

    row = panels._chat_message_row(message, {}, "")

    assert row.link_labels == ["https://a.test", "Video call"]


def test_chat_message_unnamed_attachment_falls_back() -> None:
    message = {
        "name": "spaces/s1/messages/m5",
        "sender": {"name": "users/222", "type": "HUMAN"},
        "attachment": [
            {"contentType": "image/png"},
            {},
        ],
    }

    row = panels._chat_message_row(message, {}, "")

    assert row.attachment_names == ["image/png", "Attachment"]
