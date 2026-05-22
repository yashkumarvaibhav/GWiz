from __future__ import annotations

from backend.routes import panels


def test_task_collection_uses_title_and_id() -> None:
    collection = panels._task_collection({"id": "list-1", "title": "Research backlog"})

    assert collection.id == "list-1"
    assert collection.label == "Research backlog"


def test_task_row_includes_list_context_and_flags() -> None:
    row = panels._task_row(
        {
            "id": "task-1",
            "title": "Review paper draft",
            "status": "needsAction",
            "updated": "2026-05-16T08:00:00Z",
            "notes": "Flag methods section",
            "hidden": False,
            "deleted": False,
        },
        "list-1",
        "Research backlog",
    )

    assert row["id"] == "task-1"
    assert row["title"] == "Review paper draft"
    assert row["tasklist_id"] == "list-1"
    assert row["tasklist_title"] == "Research backlog"
    assert row["status"] == "needsAction"
    assert row["hidden"] is False
    assert row["deleted"] is False


def test_task_detail_includes_assignment_metadata() -> None:
    detail = panels._task_detail(
        {
            "id": "task-1",
            "title": "Submit revision",
            "assignmentInfo": {
                "surfaceType": "DOCUMENT",
                "linkToTask": "https://tasks.google.com/task/1",
                "driveResourceInfo": {
                    "driveFileId": "drive-123",
                    "resourceKey": "rk-1",
                },
                "spaceInfo": {
                    "space": "spaces/AAA",
                },
            },
        },
        "list-1",
        "Research backlog",
    )

    assert detail["assignment_surface"] == "DOCUMENT"
    assert detail["assignment_link"] == "https://tasks.google.com/task/1"
    assert detail["drive_file_id"] == "drive-123"
    assert detail["drive_resource_key"] == "rk-1"
    assert detail["space"] == "spaces/AAA"