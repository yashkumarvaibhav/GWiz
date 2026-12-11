"""Server-side composers for known JOIN-heavy chat intents (R3).

HALLUCINATION_MITIGATION_PLAN.md §5 R3 + §14 PR-2 #8/9/10. Each composer
runs the 2-3 underlying gws_exec calls itself and returns a single joined
payload. The LLM then cites one tool_call_id with a clean json_path into
that joined structure (R2 / PR-2 #12) instead of joining two arrays by id
in prose — which is the H3 root cause.

Each composer:
- Accepts argv flags (after `<service> <intent>`)
- Calls execute_workspace_argv under the hood (so demo mode / REST fallback
  still apply)
- Returns a plain dict suitable for `result_json`

Pagination caps for `*.list` resources are enforced here via `_paginate_list` (R5) so composers return bounded, deterministic payloads.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from email.utils import getaddresses
from typing import Any
from collections.abc import Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.services.gws import ExecutionOutcome, execute_workspace_argv


class ComposerError(Exception):
    """Raised when a composer cannot produce a payload (bad args, upstream
    tool failure, etc.). The dispatcher converts this into a non-zero
    ExecutionOutcome the LLM sees as a tool error."""


def _paginate_list(
    argv_prefix: list[str],
    base_params: dict[str, Any],
    items_key: str,
    access_token: str | None,
    *,
    max_pages: int,
    max_items: int,
) -> tuple[list[Any], bool, int]:
    """Follow `nextPageToken` for a `*.list` call up to per-composer caps.

    HALLUCINATION_MITIGATION_PLAN.md §5 R5: pagination lives inside composers,
    not in gws_exec, so the cap is per-resource and the caller knows the
    payload shape. Returns:
        (items, truncated, pages_fetched)
    where `truncated` is True when the cap was hit before nextPageToken
    became empty. The caller surfaces `truncated` in the composer payload
    so the LLM can decide whether to narrow params.

    Argv shape: argv_prefix is everything up to (but not including)
    `--params`, e.g. ["classroom", "courses", "courseWork", "list"]. The
    helper appends `--params <json>` with `pageToken` injected from the
    previous response.
    """
    aggregated: list[Any] = []
    page_token: str | None = None
    pages_fetched = 0
    truncated = False

    for _ in range(max_pages):
        params = dict(base_params)
        if page_token:
            params["pageToken"] = page_token
        argv = [*argv_prefix, "--params", json.dumps(params)]
        outcome = execute_workspace_argv(argv, access_token)
        pages_fetched += 1
        if outcome.exit_code != 0:
            raise ComposerError(
                f"{' '.join(argv_prefix)} failed (exit {outcome.exit_code}): "
                f"{outcome.stderr.strip() or 'no stderr'}"
            )
        payload = outcome.payload if isinstance(outcome.payload, dict) else {}
        page_items = payload.get(items_key) or []
        if isinstance(page_items, list):
            aggregated.extend(page_items)
        page_token = payload.get("nextPageToken")
        if len(aggregated) >= max_items:
            # We've met or exceeded the item cap. This is genuine
            # truncation ONLY if there is more data we're dropping —
            # either we overshot the cap on this page, or the server
            # signalled another page. If the data fit EXACTLY in
            # max_items with no further page, nothing was lost
            # (Copilot review: the prior `>= max_items` unconditionally
            # marked truncated, a false positive on exact fits).
            if len(aggregated) > max_items or page_token:
                truncated = True
            aggregated = aggregated[:max_items]
            break
        if not page_token:
            break
    else:
        # Loop exhausted the page budget without breaking → truncated
        # iff the server still had more pages to give.
        truncated = bool(page_token)

    return aggregated, truncated, pages_fetched


def _parse_flags(tokens: Sequence[str]) -> dict[str, str]:
    """Parse a flat sequence of `--key value` pairs into a flag dict.

    Composers use a restricted argv syntax: each flag is `--key` followed
    by exactly one value (no boolean flags, no repeated keys). This keeps
    the LLM's argv shape predictable and matches the existing
    gws_exec `--params` convention.
    """
    flags: dict[str, str] = {}
    i = 0
    tokens_list = list(tokens)
    while i < len(tokens_list):
        token = tokens_list[i]
        if not token.startswith("--"):
            raise ComposerError(
                f"Composer flags must use --key value form; got positional '{token}'"
            )
        key = token[2:]
        if not key:
            raise ComposerError("Flag name cannot be empty (got '--')")
        if key in flags:
            # The docstring promises "no repeated keys" — enforce it rather
            # than silently overwriting, which would make the composed query
            # ambiguous and hard to debug (Copilot review).
            raise ComposerError(f"Flag --{key} was provided more than once")
        if i + 1 >= len(tokens_list):
            raise ComposerError(f"Flag --{key} requires a value")
        flags[key] = tokens_list[i + 1]
        i += 2
    return flags


# ---------------------------------------------------------------------------
# classroom.grade_summary
# ---------------------------------------------------------------------------


def _classroom_grade_summary(
    flags: dict[str, str],
    access_token: str | None,
) -> dict[str, Any]:
    """Compose course + coursework + my submissions into a single joined
    payload. Mirrors backend/api/panels.py:1400-1479.

    Required flag: --course <courseId>.

    Output shape (per HALLUCINATION_MITIGATION_PLAN.md §5 R3):
        {
          "course": {"id": "...", "name": "..."},
          "coursework": [
            {
              "id": "...", "title": "...", "maxPoints": <int|float|None>,
              "mySubmission": {
                "assignedGrade": <number|None>,
                "state": "...",
                "late": <bool>,
                "turnedIn": <bool>,
              } | None
            }
          ]
        }
    """
    course_id = flags.get("course")
    if not course_id:
        raise ComposerError("classroom.grade_summary requires --course <courseId>")

    course_outcome = execute_workspace_argv(
        ["classroom", "courses", "get", "--params", json.dumps({"id": course_id})],
        access_token,
    )
    if course_outcome.exit_code != 0:
        raise ComposerError(
            f"classroom.courses.get failed (exit {course_outcome.exit_code}): "
            f"{course_outcome.stderr.strip() or 'no stderr'}"
        )
    course_payload = course_outcome.payload if isinstance(course_outcome.payload, dict) else {}

    coursework_items, cw_truncated, _ = _paginate_list(
        ["classroom", "courses", "courseWork", "list"],
        {"courseId": course_id, "pageSize": 100},
        items_key="courseWork",
        access_token=access_token,
        max_pages=5,
        max_items=500,
    )

    submissions_items, subs_truncated, _ = _paginate_list(
        ["classroom", "courses", "courseWork", "studentSubmissions", "list"],
        {
            "courseId": course_id,
            "courseWorkId": "-",
            "userId": "me",
            "pageSize": 200,
        },
        items_key="studentSubmissions",
        access_token=access_token,
        max_pages=5,
        max_items=1000,
    )

    submissions_by_cw_id: dict[str, dict[str, Any]] = {}
    for submission in submissions_items:
        if not isinstance(submission, dict):
            continue
        cw_id = str(submission.get("courseWorkId") or "").strip()
        if cw_id:
            submissions_by_cw_id[cw_id] = submission

    coursework_out: list[dict[str, Any]] = []
    for item in coursework_items:
        if not isinstance(item, dict):
            continue
        cw_id = str(item.get("id") or "").strip()
        if not cw_id:
            continue
        submission = submissions_by_cw_id.get(cw_id)
        my_submission: dict[str, Any] | None = None
        if submission is not None:
            state_str = str(submission.get("state") or "")
            my_submission = {
                "assignedGrade": submission.get("assignedGrade"),
                "state": state_str or None,
                "late": bool(submission.get("late", False)),
                "turnedIn": state_str.upper() in {"TURNED_IN", "RETURNED"},
            }
        coursework_out.append({
            "id": cw_id,
            "title": item.get("title"),
            "maxPoints": item.get("maxPoints"),
            "mySubmission": my_submission,
        })

    result: dict[str, Any] = {
        "course": {
            "id": str(course_payload.get("id") or course_id),
            "name": course_payload.get("name"),
        },
        "coursework": coursework_out,
    }
    if cw_truncated or subs_truncated:
        # R5 truncation marker: tells the LLM (and downstream R2 validator)
        # that some rows past the cap were dropped. The LLM should narrow
        # via --courseWork or a smaller scope before answering exhaustively.
        result["truncated"] = True
        result["truncated_reason"] = {
            "coursework_capped": cw_truncated,
            "submissions_capped": subs_truncated,
            "coursework_cap_pages": 5,
            "submissions_cap_pages": 5,
        }
    return result


# ---------------------------------------------------------------------------
# gmail.thread_summary
# ---------------------------------------------------------------------------


def _header_value(headers: Sequence[Any], name: str) -> str:
    """Find the value of the named header (case-insensitive) in a Gmail
    payload's headers array. Returns empty string if not present."""
    name_lower = name.lower()
    for header in headers or []:
        if not isinstance(header, dict):
            continue
        if str(header.get("name", "")).lower() == name_lower:
            return str(header.get("value", "") or "")
    return ""


def _gmail_thread_summary(
    flags: dict[str, str],
    access_token: str | None,
) -> dict[str, Any]:
    """Compose a Gmail thread.get response into a normalised summary.

    HALLUCINATION_MITIGATION_PLAN.md §5 R3 output:

        {
          "thread_id":       "<id>",
          "subject":         "...",       # from the first message's Subject header
          "participants":    [...],       # union of From / To / Cc across messages
          "message_count":   <int>,
          "last_message_at": "<ISO8601 UTC>",  # from max internalDate
          "snippet":         "..."        # last message's snippet
        }

    Required flag: --thread <threadId>.
    """
    thread_id = flags.get("thread")
    if not thread_id:
        raise ComposerError("gmail.thread_summary requires --thread <threadId>")

    outcome = execute_workspace_argv(
        [
            "gmail", "users", "threads", "get",
            "--params", json.dumps({"userId": "me", "id": thread_id, "format": "full"}),
        ],
        access_token,
    )
    if outcome.exit_code != 0:
        raise ComposerError(
            f"gmail.threads.get failed (exit {outcome.exit_code}): "
            f"{outcome.stderr.strip() or 'no stderr'}"
        )
    payload = outcome.payload if isinstance(outcome.payload, dict) else {}
    messages = payload.get("messages") or []
    if not isinstance(messages, list):
        messages = []

    subject = ""
    participants: list[str] = []
    seen_participants: set[str] = set()
    last_internal_ms: int | None = None
    last_snippet = ""

    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        message_payload = message.get("payload") or {}
        headers = message_payload.get("headers") or [] if isinstance(message_payload, dict) else []

        if index == 0 and not subject:
            subject = _header_value(headers, "Subject")

        for header_name in ("From", "To", "Cc"):
            raw = _header_value(headers, header_name)
            if not raw:
                continue
            for _name, email_addr in getaddresses([raw]):
                addr = (email_addr or "").strip().lower()
                if addr and addr not in seen_participants:
                    seen_participants.add(addr)
                    participants.append(addr)

        internal_date = message.get("internalDate")
        if internal_date is not None:
            try:
                internal_ms = int(internal_date)
            except (TypeError, ValueError):
                internal_ms = None
            if internal_ms is not None:
                if last_internal_ms is None or internal_ms > last_internal_ms:
                    last_internal_ms = internal_ms
                    last_snippet = str(message.get("snippet", "") or "")

    last_message_at: str | None = None
    if last_internal_ms is not None:
        last_message_at = (
            datetime.fromtimestamp(last_internal_ms / 1000.0, tz=UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )

    return {
        "thread_id": str(payload.get("id") or thread_id),
        "subject": subject,
        "participants": participants,
        "message_count": len(messages),
        "last_message_at": last_message_at,
        "snippet": last_snippet,
    }


# ---------------------------------------------------------------------------
# calendar.day_agenda
# ---------------------------------------------------------------------------


def _day_bounds_iso(date_str: str, tz_name: str) -> tuple[str, str]:
    """Return (timeMin, timeMax) RFC3339 strings for the given calendar
    date in the given IANA timezone. Range is [00:00 local, 24:00 local),
    converted to UTC for the Calendar API.
    """
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ComposerError(f"Unknown timezone '{tz_name}': {exc}") from exc
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ComposerError(f"--date must be YYYY-MM-DD; got {date_str!r}") from exc
    start_local = datetime.combine(day, datetime.min.time(), tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return (
        start_local.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        end_local.astimezone(UTC).isoformat().replace("+00:00", "Z"),
    )


def _calendar_event_endpoint(point: Any) -> str:
    """Calendar event start/end is `{"dateTime": "...", "timeZone": "..."}`
    or `{"date": "YYYY-MM-DD"}` for all-day events. Return whichever string
    is present, preferring dateTime."""
    if not isinstance(point, dict):
        return ""
    return str(point.get("dateTime") or point.get("date") or "")


def _calendar_day_agenda(
    flags: dict[str, str],
    access_token: str | None,
) -> dict[str, Any]:
    """Compose calendar.events.list for one day into a normalised agenda.

    HALLUCINATION_MITIGATION_PLAN.md §5 R3 output:

        {
          "date":     "YYYY-MM-DD",
          "timezone": "<IANA zone>",
          "events":   [
            {
              "id":              "...",
              "summary":         "...",
              "start":           "<RFC3339 or date>",
              "end":             "<RFC3339 or date>",
              "location":        "..." | None,
              "attendees_count": <int>,
            }
          ]
        }

    Required flag: --date YYYY-MM-DD.
    Optional flag: --tz <IANA zone> (default UTC).
    """
    date_str = flags.get("date")
    if not date_str:
        raise ComposerError("calendar.day_agenda requires --date YYYY-MM-DD")
    tz_name = flags.get("tz") or "UTC"

    time_min, time_max = _day_bounds_iso(date_str, tz_name)

    items, ev_truncated, _ = _paginate_list(
        ["calendar", "events", "list"],
        {
            "calendarId": "primary",
            "timeMin": time_min,
            "timeMax": time_max,
            "singleEvents": True,
            "orderBy": "startTime",
            "maxResults": 250,
        },
        items_key="items",
        access_token=access_token,
        max_pages=3,
        max_items=750,
    )

    events_out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        attendees = item.get("attendees") or []
        attendees_count = len(attendees) if isinstance(attendees, list) else 0
        events_out.append({
            "id": str(item["id"]),
            "summary": item.get("summary"),
            "start": _calendar_event_endpoint(item.get("start")),
            "end": _calendar_event_endpoint(item.get("end")),
            "location": item.get("location"),
            "attendees_count": attendees_count,
        })

    result: dict[str, Any] = {
        "date": date_str,
        "timezone": tz_name,
        "events": events_out,
    }
    if ev_truncated:
        result["truncated"] = True
        result["truncated_reason"] = {"events_capped": True, "events_cap_pages": 3}
    return result


# ---------------------------------------------------------------------------
# drive.files_list
# ---------------------------------------------------------------------------

# Compact projection for chat display. The heavy fields the Drive API can
# return (thumbnailLink, iconLink, webContentLink) are deliberately excluded:
# a chat file listing needs name + type + when + a click-through link, nothing
# more. Keeping rows small is what lets a 50-200 file list fit in one tool
# result instead of busting the per-call size cap and forcing the model to
# shrink pageSize and re-query until it runs out of tool steps.
_DRIVE_LIST_FIELDS = "id,name,mimeType,modifiedTime,webViewLink"

# Server-side caps. "list all my docs" must return everything up to a sane
# ceiling in a SINGLE composer call — the model cannot hand-paginate page by
# page within its tool-step budget. 200 files covers the overwhelming majority
# of personal Drives; past that we mark truncated=True and tell the model how
# many were dropped.
_DRIVE_LIST_MAX_PAGES = 5
_DRIVE_LIST_MAX_ITEMS = 200


def _drive_files_list(
    flags: dict[str, str],
    access_token: str | None,
) -> dict[str, Any]:
    """List the user's Drive files in one bounded, compact payload.

    Fixes the "list all my docs" tool-loop blow-up: instead of the model
    discovering the command (gws_help + gws_schema) and then hand-paginating
    drive.files.list page by page — each verbose page tripping the per-call
    size cap — this composer paginates server-side, projects only the fields a
    chat listing needs, and returns every file (up to the cap) under one
    tool_call_id the model can render as a markdown bulleted list.

    Optional flags:
      --mime  <mimeType>  restrict to one type, e.g.
                          application/vnd.google-apps.document for Google Docs.
      --query <q>         a raw Drive `q` expression (overrides --mime), for
                          anything more specific than a single mimeType.
      --cap   <N>         lower the item ceiling below the default 200.

    Output shape:
        {
          "files": [{"id","name","mimeType","modifiedTime","webViewLink"}, ...],
          "count": <int>,            # number of files actually returned
          "query": "<effective q>",
          "truncated": <bool>,       # present+True iff files past the cap dropped
        }
    """
    mime = (flags.get("mime") or "").strip()
    raw_query = (flags.get("query") or "").strip()

    if raw_query:
        query = raw_query
    elif mime:
        # Escape per Drive query syntax: backslash first, then single quote
        # (e.g. 'Valentine\'s Day'). Drive uses BACKSLASH escaping, not
        # SQL-style '' doubling. mimeTypes never contain these characters, but
        # escape defensively so a crafted --mime can't break out of the q
        # string literal.
        safe_mime = mime.replace("\\", "\\\\").replace("'", "\\'")
        query = f"mimeType = '{safe_mime}' and trashed = false"
    else:
        query = "trashed = false"

    max_items = _DRIVE_LIST_MAX_ITEMS
    cap_flag = (flags.get("cap") or "").strip()
    if cap_flag:
        try:
            requested = int(cap_flag)
        except ValueError as exc:
            raise ComposerError(f"--cap must be an integer, got '{cap_flag}'") from exc
        if requested < 1:
            raise ComposerError("--cap must be a positive integer")
        max_items = min(requested, _DRIVE_LIST_MAX_ITEMS)

    items, truncated, _ = _paginate_list(
        ["drive", "files", "list"],
        {
            "q": query,
            "pageSize": 100,
            "orderBy": "modifiedTime desc",
            # Include shared-drive items so the listing matches what the user
            # sees in their Drive (and what the Drive panel returns); without
            # these, files.list silently omits shared drives. includeItems...
            # requires supportsAllDrives=true.
            "supportsAllDrives": True,
            "includeItemsFromAllDrives": True,
            "fields": f"files({_DRIVE_LIST_FIELDS}),nextPageToken",
        },
        items_key="files",
        access_token=access_token,
        max_pages=_DRIVE_LIST_MAX_PAGES,
        max_items=max_items,
    )

    files_out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        files_out.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "mimeType": item.get("mimeType"),
            "modifiedTime": item.get("modifiedTime"),
            "webViewLink": item.get("webViewLink"),
        })

    result: dict[str, Any] = {
        "files": files_out,
        "count": len(files_out),
        "query": query,
    }
    if truncated:
        result["truncated"] = True
        result["truncated_reason"] = {
            "item_cap": max_items,
            "page_cap": _DRIVE_LIST_MAX_PAGES,
        }
    return result


# ---------------------------------------------------------------------------
# Composer registry + dispatcher
# ---------------------------------------------------------------------------


ComposerFn = Callable[[dict[str, str], str | None], dict[str, Any]]


_COMPOSERS: dict[str, ComposerFn] = {
    "classroom.grade_summary": _classroom_grade_summary,
    "gmail.thread_summary": _gmail_thread_summary,
    "calendar.day_agenda": _calendar_day_agenda,
    "drive.files_list": _drive_files_list,
}


def execute_compose(argv: Sequence[str], access_token: str | None) -> ExecutionOutcome:
    """Run a gws_compose argv against the registered composer.

    argv shape: [service, intent, --flag1, val1, --flag2, val2, ...]
    Example: ["classroom", "grade_summary", "--course", "c123"]

    Returns a single ExecutionOutcome whose `payload` is the joined dict.
    The chat dispatcher wraps this in a ToolExecution; R2's present_table
    validator then cites that ToolExecution.id with a json_path into the
    joined structure (no JOIN-in-prose required).
    """
    started = time.perf_counter()
    if len(argv) < 2:
        return ExecutionOutcome(
            source="compose",
            exit_code=2,
            stderr="gws_compose argv must be [service, intent, ...flags]",
            duration_ms=int((time.perf_counter() - started) * 1000),
            payload=None,
            raw_stdout="",
        )

    service, intent = argv[0], argv[1]
    key = f"{service}.{intent}"
    composer = _COMPOSERS.get(key)
    if composer is None:
        available = ", ".join(sorted(_COMPOSERS.keys())) or "(none registered)"
        return ExecutionOutcome(
            source="compose",
            exit_code=2,
            stderr=f"Unknown composer '{key}'. Available: {available}",
            duration_ms=int((time.perf_counter() - started) * 1000),
            payload=None,
            raw_stdout="",
        )

    try:
        flags = _parse_flags(argv[2:])
        payload = composer(flags, access_token)
    except ComposerError as exc:
        return ExecutionOutcome(
            source="compose",
            exit_code=2,
            stderr=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
            payload=None,
            raw_stdout="",
        )

    return ExecutionOutcome(
        source="compose",
        exit_code=0,
        stderr="",
        duration_ms=int((time.perf_counter() - started) * 1000),
        payload=payload,
        raw_stdout="",
    )


def known_composer_keys() -> list[str]:
    """Sorted list of composer keys, for system-prompt hints and tests."""
    return sorted(_COMPOSERS.keys())
