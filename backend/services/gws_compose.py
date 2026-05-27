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

Pagination caps for `*.list` resources land in PR-2 #11; this commit ships
the basic composer.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from email.utils import getaddresses
from typing import Any, Callable

from backend.services.gws import ExecutionOutcome, execute_workspace_argv


class ComposerError(Exception):
    """Raised when a composer cannot produce a payload (bad args, upstream
    tool failure, etc.). The dispatcher converts this into a non-zero
    ExecutionOutcome the LLM sees as a tool error."""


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

    coursework_outcome = execute_workspace_argv(
        [
            "classroom", "courses", "courseWork", "list",
            "--params", json.dumps({"courseId": course_id, "pageSize": 100}),
        ],
        access_token,
    )
    coursework_payload = coursework_outcome.payload if isinstance(coursework_outcome.payload, dict) else {}
    coursework_items = coursework_payload.get("courseWork", []) or []

    submissions_outcome = execute_workspace_argv(
        [
            "classroom", "courses", "courseWork", "studentSubmissions", "list",
            "--params", json.dumps({
                "courseId": course_id,
                "courseWorkId": "-",
                "userId": "me",
                "pageSize": 200,
            }),
        ],
        access_token,
    )
    submissions_payload = submissions_outcome.payload if isinstance(submissions_outcome.payload, dict) else {}
    submissions_items = submissions_payload.get("studentSubmissions", []) or []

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

    return {
        "course": {
            "id": str(course_payload.get("id") or course_id),
            "name": course_payload.get("name"),
        },
        "coursework": coursework_out,
    }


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
# Composer registry + dispatcher
# ---------------------------------------------------------------------------


ComposerFn = Callable[[dict[str, str], str | None], dict[str, Any]]


_COMPOSERS: dict[str, ComposerFn] = {
    "classroom.grade_summary": _classroom_grade_summary,
    "gmail.thread_summary": _gmail_thread_summary,
    # PR-2 #10 will add "calendar.day_agenda"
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
