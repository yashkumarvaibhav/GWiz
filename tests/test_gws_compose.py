"""Unit tests for server-side composers (R3).

HALLUCINATION_MITIGATION_PLAN.md §5 R3, §14 PR-2 #8/9/10/11. The composer
infrastructure plus `classroom.grade_summary` (this commit). Subsequent
commits add `gmail.thread_summary` (#9), `calendar.day_agenda` (#10), and
pagination caps (#11).

`execute_workspace_argv` is patched so tests don't depend on the gws CLI
binary, OAuth tokens, or network. The point of these tests is the
composer's JOIN logic and argv shape, not the underlying transport.
"""

from __future__ import annotations

import json
from typing import Any

from backend.services import gws_compose as compose_module
from backend.services.gws import ExecutionOutcome
from backend.services.gws_compose import (
    ComposerError,
    _parse_flags,
    execute_compose,
    known_composer_keys,
)


# -- Flag parsing --------------------------------------------------------------


def test_parse_flags_empty():
    assert _parse_flags([]) == {}


def test_parse_flags_single_pair():
    assert _parse_flags(["--course", "c1"]) == {"course": "c1"}


def test_parse_flags_multiple_pairs():
    assert _parse_flags(["--course", "c1", "--date", "2026-05-26"]) == {
        "course": "c1",
        "date": "2026-05-26",
    }


def test_parse_flags_rejects_positional():
    import pytest

    with pytest.raises(ComposerError, match="positional"):
        _parse_flags(["positional", "--key", "v"])


def test_parse_flags_rejects_dangling_flag():
    import pytest

    with pytest.raises(ComposerError, match="requires a value"):
        _parse_flags(["--course"])


def test_parse_flags_rejects_duplicate_keys():
    """Copilot review: the docstring promises no repeated keys; the parser
    must reject them rather than silently keep the last value."""
    import pytest

    with pytest.raises(ComposerError, match="more than once"):
        _parse_flags(["--course", "c1", "--course", "c2"])


def test_parse_flags_rejects_empty_key():
    """A bare '--' is not a valid flag name."""
    import pytest

    with pytest.raises(ComposerError, match="empty"):
        _parse_flags(["--", "value"])


# -- Dispatcher contract -------------------------------------------------------


def test_execute_compose_rejects_short_argv():
    outcome = execute_compose(["classroom"], access_token="x")
    assert outcome.exit_code == 2
    assert "service" in outcome.stderr.lower() and "intent" in outcome.stderr.lower()


def test_execute_compose_rejects_unknown_composer():
    outcome = execute_compose(["foo", "bar"], access_token="x")
    assert outcome.exit_code == 2
    assert "unknown composer" in outcome.stderr.lower()


def test_known_composer_keys_includes_classroom_grade_summary():
    assert "classroom.grade_summary" in known_composer_keys()


# -- classroom.grade_summary ---------------------------------------------------


def _make_outcome(payload: dict[str, Any]) -> ExecutionOutcome:
    return ExecutionOutcome(
        source="cli",
        exit_code=0,
        stderr="",
        duration_ms=1,
        payload=payload,
        raw_stdout="",
    )


def _stub_execute_workspace_argv(monkeypatch, scripted: list[tuple[list[str], ExecutionOutcome]]) -> list[list[str]]:
    """Replace execute_workspace_argv with a script that yields outcomes in
    order. Returns a list capturing the argv each call received."""
    captured: list[list[str]] = []
    iterator = iter(scripted)

    def _fake(argv, access_token):
        captured.append(list(argv))
        try:
            expected_prefix, outcome = next(iterator)
        except StopIteration as exc:
            raise AssertionError(f"execute_workspace_argv called more times than scripted: argv={argv}") from exc
        # Sanity-check the argv shape matches what we expected at this step.
        for token in expected_prefix:
            assert token in argv, f"expected '{token}' in argv {argv}"
        return outcome

    monkeypatch.setattr(compose_module, "execute_workspace_argv", _fake)
    return captured


def test_classroom_grade_summary_joins_three_calls(monkeypatch):
    """Happy path: three underlying calls, all succeed, output joins them
    by courseWorkId. Mirrors panels.py:1400-1479."""
    scripted = [
        (["classroom", "courses", "get"], _make_outcome({"id": "c123", "name": "GRS"})),
        (["classroom", "courses", "courseWork", "list"], _make_outcome({
            "courseWork": [
                {"id": "cw1", "title": "PA01", "maxPoints": 31},
                {"id": "cw2", "title": "PA02", "maxPoints": 31},
                {"id": "cw3", "title": "Project", "maxPoints": 100},
            ],
        })),
        (["classroom", "courses", "courseWork", "studentSubmissions", "list"], _make_outcome({
            "studentSubmissions": [
                {"courseWorkId": "cw1", "assignedGrade": 30, "state": "RETURNED", "late": False},
                {"courseWorkId": "cw2", "assignedGrade": 31, "state": "RETURNED"},
                {"courseWorkId": "cw3", "state": "TURNED_IN"},  # no grade yet
            ],
        })),
    ]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["classroom", "grade_summary", "--course", "c123"], access_token="t")
    assert outcome.exit_code == 0
    payload = outcome.payload
    assert payload is not None
    assert payload["course"] == {"id": "c123", "name": "GRS"}
    coursework = payload["coursework"]
    assert len(coursework) == 3

    # Row 0: PA01, returned with grade 30/31
    assert coursework[0] == {
        "id": "cw1",
        "title": "PA01",
        "maxPoints": 31,
        "mySubmission": {"assignedGrade": 30, "state": "RETURNED", "late": False, "turnedIn": True},
    }
    # Row 1: PA02, returned with grade 31/31 (no `late` key in source → False)
    assert coursework[1]["mySubmission"] == {
        "assignedGrade": 31,
        "state": "RETURNED",
        "late": False,
        "turnedIn": True,
    }
    # Row 2: Project, turned in but no grade yet
    assert coursework[2]["mySubmission"] == {
        "assignedGrade": None,
        "state": "TURNED_IN",
        "late": False,
        "turnedIn": True,
    }


def test_classroom_grade_summary_unjoined_submission_dropped(monkeypatch):
    """A studentSubmission with no matching courseWorkId in coursework.list
    is dropped — it could not be aligned to a row. This is the same defensive
    behavior as panels.py and prevents the JOIN-in-prose error class."""
    scripted = [
        (["classroom", "courses", "get"], _make_outcome({"id": "c1", "name": "GRS"})),
        (["classroom", "courses", "courseWork", "list"], _make_outcome({
            "courseWork": [{"id": "cw1", "title": "PA01", "maxPoints": 31}],
        })),
        (["classroom", "courses", "courseWork", "studentSubmissions", "list"], _make_outcome({
            "studentSubmissions": [
                {"courseWorkId": "cw1", "assignedGrade": 30, "state": "RETURNED"},
                {"courseWorkId": "cw-orphan", "assignedGrade": 999, "state": "RETURNED"},
            ],
        })),
    ]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["classroom", "grade_summary", "--course", "c1"], access_token="t")
    assert outcome.exit_code == 0
    coursework = outcome.payload["coursework"]
    assert len(coursework) == 1
    # The orphan grade (999) must not appear anywhere in the joined output.
    assert "999" not in json.dumps(outcome.payload)


def test_classroom_grade_summary_no_submission_yet(monkeypatch):
    """Coursework with no matching submission gets mySubmission=None."""
    scripted = [
        (["classroom", "courses", "get"], _make_outcome({"id": "c1", "name": "GRS"})),
        (["classroom", "courses", "courseWork", "list"], _make_outcome({
            "courseWork": [{"id": "cw1", "title": "Future Project", "maxPoints": 100}],
        })),
        (["classroom", "courses", "courseWork", "studentSubmissions", "list"], _make_outcome({"studentSubmissions": []})),
    ]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["classroom", "grade_summary", "--course", "c1"], access_token="t")
    assert outcome.payload["coursework"][0]["mySubmission"] is None


def test_classroom_grade_summary_missing_course_flag():
    outcome = execute_compose(["classroom", "grade_summary"], access_token="t")
    assert outcome.exit_code == 2
    assert "--course" in outcome.stderr


def test_classroom_grade_summary_upstream_get_failure(monkeypatch):
    """If courses.get fails, the composer surfaces the error and does not
    proceed to the downstream calls."""
    scripted = [
        (["classroom", "courses", "get"], ExecutionOutcome(
            source="cli", exit_code=1, stderr="course not found", duration_ms=1, payload=None, raw_stdout="",
        )),
    ]
    captured = _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["classroom", "grade_summary", "--course", "bad"], access_token="t")
    assert outcome.exit_code == 2
    assert "course not found" in outcome.stderr
    # Should NOT have called coursework.list or submissions.list.
    assert len(captured) == 1


def test_classroom_grade_summary_argv_shape_matches_plan(monkeypatch):
    """The three underlying argv shapes must match panels.py:1400-1479 so
    composer output is byte-equal to the panel detail for the same course."""
    scripted = [
        (["classroom", "courses", "get"], _make_outcome({"id": "c1", "name": "x"})),
        (["classroom", "courses", "courseWork", "list"], _make_outcome({"courseWork": []})),
        (["classroom", "courses", "courseWork", "studentSubmissions", "list"], _make_outcome({"studentSubmissions": []})),
    ]
    captured = _stub_execute_workspace_argv(monkeypatch, scripted)

    execute_compose(["classroom", "grade_summary", "--course", "c1"], access_token="t")

    # courses.get
    assert captured[0] == ["classroom", "courses", "get", "--params", json.dumps({"id": "c1"})]
    # coursework.list
    assert captured[1] == [
        "classroom", "courses", "courseWork", "list",
        "--params", json.dumps({"courseId": "c1", "pageSize": 100}),
    ]
    # studentSubmissions.list — matches panels.py:1431
    assert captured[2] == [
        "classroom", "courses", "courseWork", "studentSubmissions", "list",
        "--params", json.dumps({
            "courseId": "c1", "courseWorkId": "-", "userId": "me", "pageSize": 200,
        }),
    ]


# -- gmail.thread_summary ------------------------------------------------------


def _gmail_message(*, message_id: str, subject: str = "", frm: str = "", to: str = "", cc: str = "", internal_ms: int = 0, snippet: str = "") -> dict[str, Any]:
    """Build a minimal Gmail message payload shaped like threads.get returns."""
    headers = []
    if subject:
        headers.append({"name": "Subject", "value": subject})
    if frm:
        headers.append({"name": "From", "value": frm})
    if to:
        headers.append({"name": "To", "value": to})
    if cc:
        headers.append({"name": "Cc", "value": cc})
    return {
        "id": message_id,
        "internalDate": str(internal_ms),
        "snippet": snippet,
        "payload": {"headers": headers},
    }


def test_known_composer_keys_includes_gmail_thread_summary():
    assert "gmail.thread_summary" in known_composer_keys()


def test_gmail_thread_summary_normalises_multi_message_thread(monkeypatch):
    """A two-message thread → participants union, latest snippet, ISO timestamp."""
    scripted = [
        (["gmail", "users", "threads", "get"], _make_outcome({
            "id": "t1",
            "messages": [
                _gmail_message(
                    message_id="m1",
                    subject="Project Update",
                    frm="alice@example.com",
                    to="bob@example.com",
                    internal_ms=1_700_000_000_000,
                    snippet="First note",
                ),
                _gmail_message(
                    message_id="m2",
                    frm="bob@example.com",
                    to="alice@example.com",
                    cc="carol@example.com",
                    internal_ms=1_700_000_100_000,
                    snippet="Reply with details",
                ),
            ],
        })),
    ]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["gmail", "thread_summary", "--thread", "t1"], access_token="t")
    assert outcome.exit_code == 0
    payload = outcome.payload
    assert payload["thread_id"] == "t1"
    assert payload["subject"] == "Project Update"
    assert sorted(payload["participants"]) == ["alice@example.com", "bob@example.com", "carol@example.com"]
    assert payload["message_count"] == 2
    # last_message_at is from the LATER internalDate (1700000100000)
    assert payload["last_message_at"] == "2023-11-14T22:15:00Z"
    assert payload["snippet"] == "Reply with details"


def test_gmail_thread_summary_handles_single_message(monkeypatch):
    scripted = [
        (["gmail", "users", "threads", "get"], _make_outcome({
            "id": "t1",
            "messages": [
                _gmail_message(
                    message_id="m1",
                    subject="Hello",
                    frm="alice@example.com",
                    to="bob@example.com",
                    internal_ms=1_700_000_000_000,
                    snippet="hi",
                ),
            ],
        })),
    ]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["gmail", "thread_summary", "--thread", "t1"], access_token="t")
    assert outcome.payload["message_count"] == 1
    assert outcome.payload["snippet"] == "hi"


def test_gmail_thread_summary_missing_thread_flag():
    outcome = execute_compose(["gmail", "thread_summary"], access_token="t")
    assert outcome.exit_code == 2
    assert "--thread" in outcome.stderr


def test_gmail_thread_summary_upstream_failure(monkeypatch):
    scripted = [
        (["gmail", "users", "threads", "get"], ExecutionOutcome(
            source="cli", exit_code=1, stderr="not found", duration_ms=1, payload=None, raw_stdout="",
        )),
    ]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["gmail", "thread_summary", "--thread", "bad"], access_token="t")
    assert outcome.exit_code == 2
    assert "not found" in outcome.stderr


def test_gmail_thread_summary_argv_shape(monkeypatch):
    """Single underlying threads.get with format=full so headers + snippet are
    present in the response."""
    scripted = [
        (["gmail", "users", "threads", "get"], _make_outcome({"id": "t1", "messages": []})),
    ]
    captured = _stub_execute_workspace_argv(monkeypatch, scripted)

    execute_compose(["gmail", "thread_summary", "--thread", "t1"], access_token="t")

    assert captured == [[
        "gmail", "users", "threads", "get",
        "--params", json.dumps({"userId": "me", "id": "t1", "format": "full"}),
    ]]


# -- calendar.day_agenda -------------------------------------------------------


def test_known_composer_keys_includes_calendar_day_agenda():
    assert "calendar.day_agenda" in known_composer_keys()


def test_calendar_day_agenda_normalises_events(monkeypatch):
    scripted = [
        (["calendar", "events", "list"], _make_outcome({
            "items": [
                {
                    "id": "ev1",
                    "summary": "Standup",
                    "start": {"dateTime": "2026-05-26T09:00:00Z"},
                    "end": {"dateTime": "2026-05-26T09:30:00Z"},
                    "location": "Zoom",
                    "attendees": [{"email": "a@x"}, {"email": "b@x"}],
                },
                {
                    "id": "ev2",
                    "summary": "All-day workshop",
                    "start": {"date": "2026-05-26"},
                    "end": {"date": "2026-05-27"},
                    # no attendees, no location
                },
                {"id": "", "summary": "skipped (no id)"},  # filtered out
            ],
        })),
    ]
    captured = _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["calendar", "day_agenda", "--date", "2026-05-26"], access_token="t")
    assert outcome.exit_code == 0
    payload = outcome.payload
    assert payload["date"] == "2026-05-26"
    assert payload["timezone"] == "UTC"
    assert len(payload["events"]) == 2
    assert payload["events"][0] == {
        "id": "ev1",
        "summary": "Standup",
        "start": "2026-05-26T09:00:00Z",
        "end": "2026-05-26T09:30:00Z",
        "location": "Zoom",
        "attendees_count": 2,
    }
    assert payload["events"][1] == {
        "id": "ev2",
        "summary": "All-day workshop",
        "start": "2026-05-26",
        "end": "2026-05-27",
        "location": None,
        "attendees_count": 0,
    }

    # UTC day bounds: 2026-05-26T00:00Z .. 2026-05-27T00:00Z
    sent_params = json.loads(captured[0][captured[0].index("--params") + 1])
    assert sent_params["timeMin"] == "2026-05-26T00:00:00Z"
    assert sent_params["timeMax"] == "2026-05-27T00:00:00Z"
    assert sent_params["singleEvents"] is True
    assert sent_params["orderBy"] == "startTime"
    assert sent_params["calendarId"] == "primary"


def test_calendar_day_agenda_respects_tz_flag(monkeypatch):
    scripted = [
        (["calendar", "events", "list"], _make_outcome({"items": []})),
    ]
    captured = _stub_execute_workspace_argv(monkeypatch, scripted)

    execute_compose(
        ["calendar", "day_agenda", "--date", "2026-05-26", "--tz", "Asia/Kolkata"],
        access_token="t",
    )

    # IST is UTC+05:30 → 2026-05-26 00:00 IST == 2026-05-25 18:30 UTC
    sent_params = json.loads(captured[0][captured[0].index("--params") + 1])
    assert sent_params["timeMin"] == "2026-05-25T18:30:00Z"
    assert sent_params["timeMax"] == "2026-05-26T18:30:00Z"


def test_calendar_day_agenda_invalid_date_format():
    outcome = execute_compose(["calendar", "day_agenda", "--date", "May 26"], access_token="t")
    assert outcome.exit_code == 2
    assert "YYYY-MM-DD" in outcome.stderr


def test_calendar_day_agenda_unknown_timezone():
    outcome = execute_compose(
        ["calendar", "day_agenda", "--date", "2026-05-26", "--tz", "Mars/Phobos"],
        access_token="t",
    )
    assert outcome.exit_code == 2
    assert "timezone" in outcome.stderr.lower()


def test_calendar_day_agenda_missing_date_flag():
    outcome = execute_compose(["calendar", "day_agenda"], access_token="t")
    assert outcome.exit_code == 2
    assert "--date" in outcome.stderr


# -- R5: pagination caps -------------------------------------------------------


def _outcome_with_next(items_key: str, items: list[Any], next_token: str | None = None) -> ExecutionOutcome:
    payload: dict[str, Any] = {items_key: items}
    if next_token is not None:
        payload["nextPageToken"] = next_token
    return _make_outcome(payload)


def test_classroom_grade_summary_paginates_submissions(monkeypatch):
    """Two pages of submissions, then exhausted. All rows must appear in
    the joined output."""
    scripted = [
        (["classroom", "courses", "get"], _make_outcome({"id": "c1", "name": "GRS"})),
        (["classroom", "courses", "courseWork", "list"], _outcome_with_next("courseWork", [
            {"id": "cw1", "title": "PA01", "maxPoints": 31},
            {"id": "cw2", "title": "PA02", "maxPoints": 31},
        ])),
        (["classroom", "courses", "courseWork", "studentSubmissions", "list"], _outcome_with_next("studentSubmissions", [
            {"courseWorkId": "cw1", "assignedGrade": 30, "state": "RETURNED"},
        ], next_token="tok-page-2")),
        (["classroom", "courses", "courseWork", "studentSubmissions", "list"], _outcome_with_next("studentSubmissions", [
            {"courseWorkId": "cw2", "assignedGrade": 31, "state": "RETURNED"},
        ])),
    ]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["classroom", "grade_summary", "--course", "c1"], access_token="t")
    assert outcome.exit_code == 0
    assert outcome.payload.get("truncated") is None  # both pages fit
    coursework = outcome.payload["coursework"]
    # Both rows have their submission joined from across the two pages.
    assert coursework[0]["mySubmission"]["assignedGrade"] == 30
    assert coursework[1]["mySubmission"]["assignedGrade"] == 31


def test_classroom_grade_summary_marks_truncated_when_cap_hit(monkeypatch):
    """Provide 5 pages of submissions each still carrying nextPageToken so
    the 5-page cap is hit. Payload must carry truncated=True."""
    course_get = (["classroom", "courses", "get"], _make_outcome({"id": "c1", "name": "GRS"}))
    coursework_list = (["classroom", "courses", "courseWork", "list"], _outcome_with_next("courseWork", []))
    page_with_token = (
        ["classroom", "courses", "courseWork", "studentSubmissions", "list"],
        _outcome_with_next("studentSubmissions", [], next_token="tok"),
    )
    scripted = [course_get, coursework_list, page_with_token, page_with_token, page_with_token, page_with_token, page_with_token]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["classroom", "grade_summary", "--course", "c1"], access_token="t")
    assert outcome.exit_code == 0
    assert outcome.payload.get("truncated") is True
    assert outcome.payload["truncated_reason"]["submissions_capped"] is True
    assert outcome.payload["truncated_reason"]["submissions_cap_pages"] == 5


def test_paginate_list_injects_page_token(monkeypatch):
    """The helper must inject pageToken from the previous response into the
    next request's params."""
    captured: list[dict[str, Any]] = []
    iterator = iter([
        _outcome_with_next("items", ["a"], next_token="tok-1"),
        _outcome_with_next("items", ["b"]),
    ])

    def _fake(argv, access_token):
        params_index = argv.index("--params") + 1
        captured.append(json.loads(argv[params_index]))
        return next(iterator)

    monkeypatch.setattr(compose_module, "execute_workspace_argv", _fake)
    from backend.services.gws_compose import _paginate_list

    items, truncated, pages = _paginate_list(
        ["x", "list"], {"foo": "bar"}, items_key="items",
        access_token="t", max_pages=5, max_items=100,
    )
    assert items == ["a", "b"]
    assert truncated is False
    assert pages == 2
    # First page: no pageToken; second page: pageToken="tok-1"
    assert "pageToken" not in captured[0]
    assert captured[1]["pageToken"] == "tok-1"


# -- drive.files_list ----------------------------------------------------------


def _drive_file(i: int) -> dict[str, Any]:
    """A Drive file row as the API returns it, including heavy fields the
    composer must drop."""
    return {
        "id": f"file-{i}",
        "name": f"Doc {i}",
        "mimeType": "application/vnd.google-apps.document",
        "modifiedTime": "2026-06-14T03:00:00.000Z",
        "webViewLink": f"https://docs.google.com/document/d/file-{i}/edit",
        # Heavy fields that must NOT survive into the composer payload:
        "thumbnailLink": "https://lh3.googleusercontent.com/" + "x" * 200,
        "iconLink": "https://drive-thirdparty.googleusercontent.com/16/type/x",
    }


def test_drive_files_list_registered():
    assert "drive.files_list" in known_composer_keys()


def test_drive_files_list_default_query_and_compact_fields(monkeypatch):
    """No flags: lists non-trashed files, projecting only the compact fields
    (heavy thumbnail/icon fields are dropped)."""
    captured = _stub_execute_workspace_argv(monkeypatch, [
        (["drive", "files", "list"], _outcome_with_next("files", [_drive_file(1), _drive_file(2)])),
    ])

    outcome = execute_compose(["drive", "files_list"], access_token="t")
    assert outcome.exit_code == 0
    payload = outcome.payload
    assert payload["count"] == 2
    assert payload["query"] == "trashed = false"
    assert payload.get("truncated") is None
    # Only the five compact keys survive — no thumbnailLink/iconLink leakage.
    assert set(payload["files"][0].keys()) == {
        "id", "name", "mimeType", "modifiedTime", "webViewLink",
    }
    # The request asked Drive for exactly the compact projection.
    params = json.loads(captured[0][captured[0].index("--params") + 1])
    assert params["fields"] == "files(id,name,mimeType,modifiedTime,webViewLink),nextPageToken"
    assert params["q"] == "trashed = false"


def test_drive_files_list_mime_flag_builds_query(monkeypatch):
    _stub_execute_workspace_argv(monkeypatch, [
        (["drive", "files", "list"], _outcome_with_next("files", [_drive_file(1)])),
    ])
    outcome = execute_compose(
        ["drive", "files_list", "--mime", "application/vnd.google-apps.document"],
        access_token="t",
    )
    assert outcome.exit_code == 0
    assert outcome.payload["query"] == (
        "mimeType = 'application/vnd.google-apps.document' and trashed = false"
    )


def test_drive_files_list_raw_query_overrides_mime(monkeypatch):
    _stub_execute_workspace_argv(monkeypatch, [
        (["drive", "files", "list"], _outcome_with_next("files", [])),
    ])
    outcome = execute_compose(
        ["drive", "files_list", "--mime", "application/pdf", "--query", "name contains 'thesis'"],
        access_token="t",
    )
    assert outcome.exit_code == 0
    assert outcome.payload["query"] == "name contains 'thesis'"


def test_drive_files_list_paginates_fifty_docs(monkeypatch):
    """The user's explicit requirement: 50 docs spread across pages must ALL
    come back in a single composer call, untruncated."""
    page1 = [_drive_file(i) for i in range(40)]   # full page → carries a token
    page2 = [_drive_file(i) for i in range(40, 50)]
    _stub_execute_workspace_argv(monkeypatch, [
        (["drive", "files", "list"], _outcome_with_next("files", page1, next_token="tok-2")),
        (["drive", "files", "list"], _outcome_with_next("files", page2)),
    ])
    outcome = execute_compose(["drive", "files_list"], access_token="t")
    assert outcome.exit_code == 0
    assert outcome.payload["count"] == 50
    assert outcome.payload.get("truncated") is None
    names = [f["name"] for f in outcome.payload["files"]]
    assert names[0] == "Doc 0" and names[-1] == "Doc 49"


def test_drive_files_list_marks_truncated_past_cap(monkeypatch):
    """More files than the cap → truncated marker, list clipped to the cap."""
    pages = [
        (["drive", "files", "list"],
         _outcome_with_next("files", [_drive_file(i) for i in range(p * 100, p * 100 + 100)], next_token="more"))
        for p in range(5)
    ]
    _stub_execute_workspace_argv(monkeypatch, pages)
    outcome = execute_compose(["drive", "files_list"], access_token="t")
    assert outcome.exit_code == 0
    assert outcome.payload["truncated"] is True
    assert outcome.payload["count"] == 200  # _DRIVE_LIST_MAX_ITEMS
    assert outcome.payload["truncated_reason"]["item_cap"] == 200


def test_drive_files_list_cap_flag_lowers_ceiling(monkeypatch):
    _stub_execute_workspace_argv(monkeypatch, [
        (["drive", "files", "list"],
         _outcome_with_next("files", [_drive_file(i) for i in range(10)], next_token="more")),
    ])
    outcome = execute_compose(["drive", "files_list", "--cap", "5"], access_token="t")
    assert outcome.exit_code == 0
    assert outcome.payload["count"] == 5
    assert outcome.payload["truncated"] is True


def test_drive_files_list_rejects_bad_cap():
    outcome = execute_compose(["drive", "files_list", "--cap", "notnum"], access_token="t")
    assert outcome.exit_code == 2
    assert "cap" in outcome.stderr.lower()


def test_drive_files_list_upstream_failure(monkeypatch):
    _stub_execute_workspace_argv(monkeypatch, [
        (["drive", "files", "list"], ExecutionOutcome(
            source="cli", exit_code=3, stderr="drive boom", duration_ms=1, payload=None, raw_stdout="",
        )),
    ])
    outcome = execute_compose(["drive", "files_list"], access_token="t")
    assert outcome.exit_code == 2
    assert "drive boom" in outcome.stderr


def test_paginate_list_respects_max_items(monkeypatch):
    """When the cumulative item count exceeds max_items, the helper
    truncates and marks truncated=True without fetching another page."""
    iterator = iter([
        _outcome_with_next("items", list(range(60)), next_token="tok-1"),
        _outcome_with_next("items", list(range(60, 120)), next_token="tok-2"),
    ])

    def _fake(argv, access_token):
        return next(iterator)

    monkeypatch.setattr(compose_module, "execute_workspace_argv", _fake)
    from backend.services.gws_compose import _paginate_list

    items, truncated, pages = _paginate_list(
        ["x", "list"], {}, items_key="items",
        access_token="t", max_pages=5, max_items=100,
    )
    assert len(items) == 100  # truncated to cap
    assert truncated is True
    assert pages == 2  # second page filled past the cap, so we stopped


def test_paginate_list_exact_fit_is_not_truncated(monkeypatch):
    """Copilot review: a single page returning EXACTLY max_items with no
    nextPageToken must NOT be marked truncated — all data fit, nothing
    was dropped."""
    iterator = iter([
        _outcome_with_next("items", list(range(100))),  # exactly 100, no token
    ])

    def _fake(argv, access_token):
        return next(iterator)

    monkeypatch.setattr(compose_module, "execute_workspace_argv", _fake)
    from backend.services.gws_compose import _paginate_list

    items, truncated, pages = _paginate_list(
        ["x", "list"], {}, items_key="items",
        access_token="t", max_pages=5, max_items=100,
    )
    assert len(items) == 100
    assert truncated is False  # exact fit, not truncated
    assert pages == 1


def test_paginate_list_exact_fit_with_next_token_is_truncated(monkeypatch):
    """If a page hits exactly max_items AND the server signals another
    page, that IS truncation — there's more data we won't fetch."""
    iterator = iter([
        _outcome_with_next("items", list(range(100)), next_token="more"),
    ])

    def _fake(argv, access_token):
        return next(iterator)

    monkeypatch.setattr(compose_module, "execute_workspace_argv", _fake)
    from backend.services.gws_compose import _paginate_list

    items, truncated, pages = _paginate_list(
        ["x", "list"], {}, items_key="items",
        access_token="t", max_pages=5, max_items=100,
    )
    assert len(items) == 100
    assert truncated is True  # exact count but more pages exist
    assert pages == 1


def test_calendar_day_agenda_marks_truncated_when_cap_hit(monkeypatch):
    """3 pages with nextPageToken → cap hit, truncated=True."""
    page_with_token = (["calendar", "events", "list"], _outcome_with_next("items", [], next_token="tok"))
    scripted = [page_with_token, page_with_token, page_with_token]
    _stub_execute_workspace_argv(monkeypatch, scripted)

    outcome = execute_compose(["calendar", "day_agenda", "--date", "2026-05-26"], access_token="t")
    assert outcome.exit_code == 0
    assert outcome.payload.get("truncated") is True
    assert outcome.payload["truncated_reason"]["events_capped"] is True


# -- tool_grounded recognises gws_compose --------------------------------------


def test_compute_tool_grounded_recognises_gws_compose():
    """R1's flag must be set when a composer call succeeded — composers are
    read-only by construction even though their argv has no traditional verb."""
    from backend.chat_engine import ToolExecution, compute_tool_grounded

    call = ToolExecution(
        tool="gws_compose",
        argv=["classroom", "grade_summary", "--course", "c1"],
        result_json={"course": {}, "coursework": []},
        exit_code=0,
        duration_ms=1,
    )
    assert compute_tool_grounded([call]) is True


def test_compute_tool_grounded_failed_compose_is_not_grounded():
    """A failed composer (exit != 0) must not flip the flag — there's no
    fresh data to verify against."""
    from backend.chat_engine import ToolExecution, compute_tool_grounded

    call = ToolExecution(
        tool="gws_compose",
        argv=["classroom", "grade_summary", "--course", "bad"],
        result_json={"stderr": "course not found"},
        exit_code=2,
        duration_ms=1,
    )
    assert compute_tool_grounded([call]) is False
