import json
import subprocess
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from unittest.mock import Mock, call

import httpx
import pytest

from backend import chat_engine as chat
from backend.persistence.db import connect, utc_now
from backend.services import gws, uploads_store

USER = "chat-workspace-user"


def run_turn(message, view_context=None):
    history = [{"role": "user", "content": message, "view_context_json": json.dumps(view_context)}]
    return chat.handle_chat_turn(
        user_id=USER,
        user_email="reader@example.test",
        granted_scopes=[],
        user_message=message,
        conversation_history=history,
    )


@pytest.fixture
def offline_chat(monkeypatch):
    monkeypatch.setenv("WORKSPACE_DEMO_MODE", "false")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    token = Mock(return_value="fake-chat-token")
    monkeypatch.setattr(chat, "_current_access_token", token)
    provider = Mock(side_effect=AssertionError("unexpected model lookup"))
    monkeypatch.setattr(chat, "get_llm_provider", provider)
    cli = Mock(side_effect=AssertionError("unexpected gws subprocess"))
    monkeypatch.setattr(gws.subprocess, "run", cli)
    resolve = Mock(return_value="/fake/gws")
    monkeypatch.setattr(gws, "resolve_gws_binary", resolve)
    monkeypatch.setattr(chat, "resolve_gws_binary", resolve)
    return token, provider, cli, resolve


@pytest.fixture
def google_http(monkeypatch):
    handler = Mock(side_effect=AssertionError("unexpected Google HTTP request"))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(chat.httpx, "post", client.post)
        monkeypatch.setattr(chat.httpx, "get", client.get)
        yield handler


@pytest.mark.parametrize(
    ("provider_reply", "expected"),
    [
        ("  Rae approved the updated budget.  ", "Rae approved the updated budget."),
        ("", None),
        (httpx.ReadTimeout("model deadline"), None),
    ],
)
def test_selected_gmail_thread_uses_only_supplied_context(offline_chat, provider_reply, expected):
    token, provider_lookup, cli, _ = offline_chat
    generate = provider_lookup.return_value.generate_content
    provider_lookup.side_effect = None
    if isinstance(provider_reply, Exception):
        generate.side_effect = provider_reply
    else:
        generate.return_value = chat.LLMResponse(text=provider_reply)
    thread = {
        "kind": "gmail.thread",
        "subject": "Budget &amp; forecast",
        "message_count": 2,
        "participants": ["Rae", "Morgan"],
        "messages": [
            {"sender": "Morgan", "body": "Can you review the revised budget?"},
            {"sender": "Rae", "snippet": "I approve the revised budget."},
        ],
    }

    result = run_turn("Summarize this thread", {"selection": [thread]})

    kwargs = generate.call_args.kwargs
    assert json.dumps(thread, ensure_ascii=False) in kwargs["contents"][0].parts[0].text
    assert kwargs["function_declarations"] == []
    if expected:
        assert result.assistant_content == expected
    else:
        assert 'Selected thread: "Budget & forecast".' in result.assistant_content
        assert "Message count: 2." in result.assistant_content
        assert "Participants: Rae, Morgan." in result.assistant_content
        assert "- Rae: I approve the revised budget." in result.assistant_content
    assert result.tool_calls == []
    cli.assert_not_called()
    token.assert_not_called()


@pytest.mark.parametrize(
    ("message", "selection", "service"),
    [
        ("Summarize this selected thread", None, "Gmail thread"),
        ("Summarize this selected thread", [{"kind": "calendar.event"}], "Gmail thread"),
        ("When is this event", None, "Calendar event"),
        ("When is this event", {"unexpected": "shape"}, "Calendar event"),
    ],
)
def test_chat_asks_for_the_correct_panel_selection(offline_chat, message, selection, service):
    result = run_turn(message, {"selection": selection} if selection is not None else None)
    assert f"Select a {service}" in result.assistant_content
    assert result.tool_calls == []
    offline_chat[1].assert_not_called()


def test_selected_calendar_summary_displays_inclusive_all_day_range_and_rsvp(offline_chat):
    context = {
        "selection": [
            {
                "kind": "calendar.event",
                "title": "Team offsite",
                "start": "2026-12-11",
                "end": "2026-12-14",
                "is_all_day": True,
                "location": "HQ &amp; remote",
                "description": "Quarterly planning",
                "attendees": [{"name": "Rae", "response_status": "accepted"}, None, {"email": "guest@example.test"}],
                "recurrence": ["RRULE:FREQ=MONTHLY"],
                "hangout_link": "https://meet.google.com/demo",
            }
        ]
    }

    result = run_turn("Who is attending this event", context)

    assert 'Selected event: "Team offsite".' in result.assistant_content
    assert "When: Dec 11 to Dec 13 (all day)." in result.assistant_content
    assert "Where: HQ & remote." in result.assistant_content
    assert "Attendees: Rae (accepted), guest@example.test." in result.assistant_content
    assert "Description: Quarterly planning" in result.assistant_content
    assert "A meeting link is attached" in result.assistant_content
    assert "part of a recurring series" in result.assistant_content
    assert result.tool_calls == []
    offline_chat[1].assert_not_called()


def tool(name, /, **args):
    return chat._dispatch_tool(chat.LLMFunctionCallRequest("test-call", name, args), USER)


@pytest.mark.parametrize("binary_missing", [False, True])
def test_workspace_read_uses_cli_and_only_marks_result_when_rest_was_needed(offline_chat, google_http, binary_missing):
    _, _, cli, resolve = offline_chat
    if binary_missing:
        resolve.return_value = None
        google_http.side_effect = None
        google_http.return_value = httpx.Response(200, json={"files": [{"id": "rest-file"}]})
    else:
        cli.side_effect = lambda argv, **kwargs: subprocess.CompletedProcess(
            argv, 0, '{"files":[{"id":"cli-file"}]}', ""
        )
    argv = ["drive", "files", "list", "--params", '{"q":"trashed = false"}']

    result = tool("gws_exec", argv=argv)

    assert result.exit_code == 0
    if binary_missing:
        cli.assert_not_called()
        [request] = google_http.call_args.args
        assert request.url.path == "/drive/v3/files"
        assert request.url.params["q"] == "trashed = false"
        assert request.headers["Authorization"] == "Bearer fake-chat-token"
        assert result.result_json == {"files": [{"id": "rest-file"}]}
        assert result.metadata == {"source": "rest_fallback", "via_fallback": True, "via_demo": False}
    else:
        assert cli.call_args.args == (["/fake/gws", *argv, "--format", "json"],)
        assert cli.call_args.kwargs["env"]["GOOGLE_WORKSPACE_CLI_TOKEN"] == "fake-chat-token"
        assert result.result_json == {"files": [{"id": "cli-file"}]}
        assert result.metadata is None
        google_http.assert_not_called()


def test_workspace_read_retries_auth_once_and_does_not_replace_a_permission_error(offline_chat, google_http):
    token, _, cli, _ = offline_chat
    token.side_effect = ["fake-old-token", "fake-next-token"]
    expired = {"error": {"code": 401, "message": "Invalid Credentials"}}
    forbidden = {"error": {"code": 403, "message": "Calendar access denied"}}
    cli.side_effect = [
        subprocess.CompletedProcess(["gws"], 2, json.dumps(expired), ""),
        subprocess.CompletedProcess(["gws"], 2, json.dumps(forbidden), ""),
    ]

    result = tool("gws_exec", argv=["calendar", "events", "list"])

    assert [invocation.kwargs["env"]["GOOGLE_WORKSPACE_CLI_TOKEN"] for invocation in cli.call_args_list] == [
        "fake-old-token",
        "fake-next-token",
    ]
    assert token.call_args_list == [call(USER), call(USER)]
    assert result.exit_code == 2 and result.result_json == forbidden
    google_http.assert_not_called()


def test_missing_gws_help_is_a_recoverable_tool_error(offline_chat):
    _, _, cli, resolve = offline_chat
    resolve.return_value = None

    result = tool("gws_help", path="calendar.events")

    assert result.exit_code != 0
    assert result.result_json == {"error": "gws binary is not available"}
    cli.assert_not_called()


def test_gws_schema_can_return_a_json_schema_or_cli_diagnostic(offline_chat):
    _, _, cli, _ = offline_chat
    cli.side_effect = [
        subprocess.CompletedProcess(["gws"], 0, '{"name":"list","method":"GET"}', ""),
        subprocess.CompletedProcess(["gws"], 1, "", "Unknown method"),
    ]

    schema = tool("gws_schema", method="drive.files.list")
    unknown = tool("gws_schema", method="drive.files.unknown")

    assert cli.call_args_list[0].args == (["/fake/gws", "schema", "drive.files.list"],)
    assert schema.exit_code == 0 and schema.result_json == {"name": "list", "method": "GET"}
    assert unknown.exit_code == 1 and unknown.result_json == {"raw": "Unknown method"}


@pytest.fixture
def staged_file():
    def stage(filename, mime, content, user=USER):
        with connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO users (id, google_sub, email, created_at) VALUES (?, ?, ?, ?)",
                (user, user, f"{user}@example.test", utc_now()),
            )
        return uploads_store.stage_upload(user, filename, mime, content)["id"]

    return stage


def test_attachment_upload_consumes_staging_once_and_reports_each_sharing_result(
    offline_chat,
    google_http,
    staged_file,
):
    data = b"Approved amounts: 100, 200"
    upload_id = staged_file("budget.txt", "text/plain", data)
    google_http.side_effect = [
        httpx.Response(200, json={"id": "drive-id", "webViewLink": "https://drive.google.com/file/d/drive-id/view"}),
        httpx.Response(200, json={"id": "permission"}),
        httpx.Response(403, json={"error": {"message": "Sharing blocked by policy"}}),
        httpx.ReadTimeout("permission request timed out"),
    ]
    args = {
        "upload_id": upload_id,
        "name": "approved-budget.txt",
        "parent_id": "folder-id",
        "share_with": ["allowed@example.test", "blocked@example.test", "slow@example.test", "not-an-address"],
    }

    result = tool("drive_upload_staged", **args)

    assert result.exit_code == 0 and result.result_json["uploaded"]["id"] == "drive-id"
    assert result.result_json["shared_with"] == ["allowed@example.test"]
    assert result.result_json["share_failures"] == [
        {"email": "blocked@example.test", "error": "Sharing blocked by policy"},
        {"email": "slow@example.test", "error": "ReadTimeout"},
    ]
    upload, *permissions = [invocation.args[0] for invocation in google_http.call_args_list]
    assert upload.method == "POST" and upload.url.path == "/upload/drive/v3/files"
    assert upload.headers["Authorization"] == "Bearer fake-chat-token"
    assert upload.url.params["uploadType"] == "multipart"
    mime_message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {upload.headers['Content-Type']}\r\n\r\n".encode() + upload.content
    )
    metadata, media = list(mime_message.iter_parts())
    assert json.loads(metadata.get_payload(decode=True)) == {"name": "approved-budget.txt", "parents": ["folder-id"]}
    assert media.get_payload(decode=True) == data
    for permission, email in zip(permissions, args["share_with"][:3], strict=True):
        assert permission.url.path == "/drive/v3/files/drive-id/permissions"
        assert permission.url.params["sendNotificationEmail"] == "false"
        assert json.loads(permission.content) == {"role": "reader", "type": "user", "emailAddress": email}
    assert uploads_store.get_readable_upload(USER, upload_id)["status"] == "consumed"
    assert "already uploaded" in tool("drive_upload_staged", **args).result_json["error"]
    assert tool("read_staged_attachment", upload_id=upload_id).result_json["text"] == data.decode()
    assert google_http.call_count == 4


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (httpx.ReadTimeout("upload deadline"), "Drive upload failed: ReadTimeout"),
        (
            httpx.Response(403, json={"error": {"message": "Cannot write to destination"}}),
            "Cannot write to destination",
        ),
        (httpx.Response(502, text="bad gateway"), "Drive rejected the upload"),
    ],
)
def test_failed_upload_preserves_staged_source_for_retry(offline_chat, google_http, staged_file, reply, message):
    upload_id = staged_file("budget.txt", "text/plain", b"content")
    if isinstance(reply, Exception):
        google_http.side_effect = reply
    else:
        google_http.side_effect = None
        google_http.return_value = reply

    result = tool("drive_upload_staged", upload_id=upload_id, share_with=["allowed@example.test"])

    assert result.exit_code != 0 and message in result.result_json["error"]
    assert uploads_store.get_staged_upload(USER, upload_id) is not None
    assert google_http.call_count == 1


@pytest.mark.parametrize(
    ("filename", "mime", "contents", "error"),
    [
        ("broken.pdf", "application/pdf", b"not a PDF", "Could not extract text from broken.pdf"),
        ("picture.png", "image/png", b"not text", "not a text-extractable format"),
    ],
)
def test_attachment_tool_reports_unreadable_files(offline_chat, staged_file, filename, mime, contents, error):
    upload_id = staged_file(filename, mime, contents)

    result = tool("read_staged_attachment", upload_id=upload_id)

    assert result.exit_code != 0 and error in result.result_json["error"]


def test_attachment_tool_truncates_large_text_and_hides_another_users_file(offline_chat, staged_file, google_http):
    upload_id = staged_file("notes.md", "text/markdown", b"x" * 20000)
    other_id = staged_file("private.txt", "text/plain", b"private", user="other-user")

    result = tool("read_staged_attachment", upload_id=upload_id)
    for name in ("read_staged_attachment", "drive_upload_staged"):
        denied = tool(name, upload_id=other_id)
        assert denied.exit_code != 0 and "No staged attachment" in denied.result_json["error"]
    google_http.assert_not_called()

    assert result.exit_code == 0
    assert result.result_json["truncated"] and result.result_json["size_bytes"] == 20000
    assert result.result_json["text"] == "x" * 18000 + "\n...[truncated]"


def test_html_only_email_excerpt_omits_script_and_style_blocks():
    message = EmailMessage()
    message.make_alternative()
    message.add_alternative(
        "<p>Budget approved.</p><script>hidden()</script><style>.hidden{color:red}</style>",
        subtype="html",
    )

    assert chat._decode_email_body(message) == "Budget approved."
