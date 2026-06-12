"""Calendar panel endpoints: calendar list, create, delete, RSVP.

These are human-initiated (clicked in the Calendar-shaped panel), so they
execute directly instead of going through the chat confirmation gate. All of
them travel over REST (the gws CLI's --params JSON cannot split body vs
query for writes), so tests stub _google_rest and assert on the requests.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.api import panels
from backend.dependencies import CurrentUser
from backend.models.schemas import CalendarEventCreateRequest, CalendarEventRespondRequest


def _user() -> CurrentUser:
    return CurrentUser(session_id="sess-1", id="user-1", email="user@example.com")


def test_list_calendars_filters_hidden_and_sorts_primary_first(monkeypatch) -> None:
    def fake_rest(user_id, method, url, **kwargs):
        assert method == "GET"
        assert url.endswith("/users/me/calendarList")
        return {
            "items": [
                {"id": "z@group.calendar.google.com", "summary": "Zeta team", "accessRole": "reader", "selected": True, "backgroundColor": "#9fe1e7"},
                {"id": "hidden@x", "summary": "Hidden", "hidden": True},
                {"id": "user@example.com", "summary": "user@example.com", "primary": True, "accessRole": "owner"},
                {"id": "a@group.calendar.google.com", "summary": "Alpha", "accessRole": "writer"},
            ]
        }

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    result = panels.list_calendars(current_user=_user())

    assert [entry.id for entry in result.calendars] == [
        "user@example.com",
        "a@group.calendar.google.com",
        "z@group.calendar.google.com",
    ]
    assert result.calendars[0].primary is True
    assert result.calendars[0].selected is True
    assert result.calendars[1].selected is False
    assert result.calendars[2].background_color == "#9fe1e7"
    assert result.calendars[1].background_color is None


def test_create_event_builds_timed_body_with_guests_and_meet(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["params"] = kwargs.get("params")
        captured["json_body"] = kwargs.get("json_body")
        return {"id": "evt-1", "summary": "Standup", "start": {"dateTime": "2026-06-15T09:00:00+05:30"}}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    detail = panels.create_calendar_event(
        CalendarEventCreateRequest(
            title="  Standup ",
            description="Daily sync\nBring updates",
            location="Room 4",
            start="2026-06-15T09:00:00",
            end="2026-06-15T09:30:00",
            time_zone="Asia/Kolkata",
            attendees=["alice@example.com", "alice@example.com", "bob@example.com"],
            add_meet=True,
            notify_guests=True,
        ),
        current_user=_user(),
    )

    assert detail.id == "evt-1"
    assert captured["method"] == "POST"
    assert str(captured["url"]).endswith("/calendars/primary/events")

    body = captured["json_body"]
    assert body["summary"] == "Standup"
    assert body["start"] == {"dateTime": "2026-06-15T09:00:00", "timeZone": "Asia/Kolkata"}
    assert body["end"] == {"dateTime": "2026-06-15T09:30:00", "timeZone": "Asia/Kolkata"}
    assert body["location"] == "Room 4"
    assert "Bring updates" in body["description"]
    assert body["attendees"] == [{"email": "alice@example.com"}, {"email": "bob@example.com"}]
    assert body["conferenceData"]["createRequest"]["conferenceSolutionKey"] == {"type": "hangoutsMeet"}

    params = captured["params"]
    assert params["sendUpdates"] == "all"
    assert params["conferenceDataVersion"] == 1


def test_create_event_all_day_uses_date_keys_and_no_notifications(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["params"] = kwargs.get("params")
        captured["json_body"] = kwargs.get("json_body")
        return {"id": "evt-2", "summary": "Offsite", "start": {"date": "2026-06-20"}}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    panels.create_calendar_event(
        CalendarEventCreateRequest(
            title="Offsite",
            start="2026-06-20",
            end="2026-06-21",
            is_all_day=True,
        ),
        current_user=_user(),
    )

    body = captured["json_body"]
    assert body["start"] == {"date": "2026-06-20"}
    assert body["end"] == {"date": "2026-06-21"}
    assert "attendees" not in body
    assert captured["params"]["sendUpdates"] == "none"


def test_create_event_rejects_bad_guest_email_and_missing_boundary() -> None:
    with pytest.raises(HTTPException) as bad_email:
        panels.create_calendar_event(
            CalendarEventCreateRequest(
                title="X",
                start="2026-06-20T10:00:00",
                end="2026-06-20T11:00:00",
                attendees=["not-an-email"],
            ),
            current_user=_user(),
        )
    assert bad_email.value.status_code == 422

    with pytest.raises(HTTPException) as no_start:
        panels.create_calendar_event(
            CalendarEventCreateRequest(title="X", start="  ", end="2026-06-20T11:00:00"),
            current_user=_user(),
        )
    assert no_start.value.status_code == 422


def test_delete_event_targets_calendar_and_skips_notifications(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_rest(user_id, method, url, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["params"] = kwargs.get("params")
        return {}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    # Query() defaults only resolve through FastAPI, so pass them explicitly.
    result = panels.delete_calendar_event(
        "evt-9",
        calendar_id="team@group.calendar.google.com",
        notify_guests=False,
        current_user=_user(),
    )

    assert result == {"id": "evt-9"}
    assert captured["method"] == "DELETE"
    assert str(captured["url"]).endswith("/calendars/team%40group.calendar.google.com/events/evt-9")
    assert captured["params"]["sendUpdates"] == "none"


def test_respond_patches_self_attendee_only(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_rest(user_id, method, url, **kwargs):
        calls.append({"method": method, "url": url, "json_body": kwargs.get("json_body")})
        if method == "GET":
            return {
                "id": "evt-5",
                "attendees": [
                    {"email": "boss@example.com", "responseStatus": "accepted"},
                    {"email": "user@example.com", "self": True, "responseStatus": "needsAction"},
                ],
            }
        return {"id": "evt-5", "summary": "1:1", "start": {"dateTime": "2026-06-16T10:00:00+05:30"}}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    detail = panels.respond_calendar_event(
        "evt-5",
        CalendarEventRespondRequest(response="Declined"),
        calendar_id="primary",
        current_user=_user(),
    )

    assert detail.id == "evt-5"
    assert [call["method"] for call in calls] == ["GET", "PATCH"]
    patched = calls[1]["json_body"]["attendees"]
    assert patched[0]["responseStatus"] == "accepted"
    assert patched[1]["responseStatus"] == "declined"


def test_respond_rejects_unknown_value_and_non_attendee(monkeypatch) -> None:
    with pytest.raises(HTTPException) as bad_value:
        panels.respond_calendar_event(
            "evt-5",
            CalendarEventRespondRequest(response="maybe-later"),
            calendar_id="primary",
            current_user=_user(),
        )
    assert bad_value.value.status_code == 422

    monkeypatch.setattr(panels, "_google_rest", lambda *a, **k: {"id": "evt-5", "attendees": []})
    with pytest.raises(HTTPException) as not_attendee:
        panels.respond_calendar_event(
            "evt-5",
            CalendarEventRespondRequest(response="accepted"),
            calendar_id="primary",
            current_user=_user(),
        )
    assert not_attendee.value.status_code == 409
