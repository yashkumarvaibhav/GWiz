from __future__ import annotations

from backend.routes import panels


def test_classroom_course_row_flattens_course_fields() -> None:
    row = panels._classroom_course_row(
        {
            "id": "course-1",
            "name": "ML Systems",
            "section": "Monsoon 2026",
            "courseState": "ACTIVE",
            "ownerId": "teacher-123",
            "alternateLink": "https://classroom.google.com/c/course-1",
        }
    )

    assert row["id"] == "course-1"
    assert row["name"] == "ML Systems"
    assert row["section"] == "Monsoon 2026"
    assert row["state"] == "ACTIVE"
    assert row["owner_id"] == "teacher-123"


def test_classroom_course_detail_includes_description_and_folder() -> None:
    detail = panels._classroom_course_detail(
        {
            "id": "course-2",
            "name": "Research Methods",
            "description": "Weekly seminar",
            "descriptionHeading": "Course overview",
            "teacherFolder": {"id": "folder-123"},
        }
    )

    assert detail["id"] == "course-2"
    assert detail["description"] == "Weekly seminar"
    assert detail["heading"] == "Course overview"
    assert detail["teacher_folder_id"] == "folder-123"


def test_classroom_panel_config_uses_course_renderer() -> None:
    config = panels._classroom_panel_config()

    assert config.service == "classroom"
    assert config.detail_renderer == "course"
    assert config.columns[0].key == "name"