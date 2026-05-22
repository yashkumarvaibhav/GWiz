from __future__ import annotations

from backend.routes import panels


def test_generic_drive_row_flattens_drive_summary_fields() -> None:
    row = panels._generic_drive_row(
        {
            "id": "doc-123",
            "name": "Project brief",
            "mimeType": "application/vnd.google-apps.document",
            "modifiedTime": "2026-05-16T09:30:00Z",
            "owners": [{"displayName": "Siddhartha", "emailAddress": "sid@example.com"}],
            "webViewLink": "https://docs.google.com/document/d/doc-123/edit",
            "thumbnailLink": "https://example.com/thumb.png",
        }
    )

    assert row["title"] == "Project brief"
    assert row["owner"] == "Siddhartha"
    assert row["mime_label"] == "Google Doc"
    assert row["preview_link"] == "https://docs.google.com/document/d/doc-123/preview"


def test_generic_drive_detail_flattens_export_links_and_description() -> None:
    detail = panels._generic_drive_detail(
        {
            "id": "sheet-456",
            "name": "Budget",
            "mimeType": "application/vnd.google-apps.spreadsheet",
            "description": "Quarterly budget",
            "createdTime": "2026-05-10T09:00:00Z",
            "modifiedTime": "2026-05-16T09:30:00Z",
            "owners": [{"displayName": "Siddhartha", "emailAddress": "sid@example.com"}],
            "exportLinks": {"application/pdf": "https://example.com/budget.pdf"},
        }
    )

    assert detail["title"] == "Budget"
    assert detail["description"] == "Quarterly budget"
    assert detail["created"] == "2026-05-10T09:00:00Z"
    assert detail["export_pdf_link"] == "https://example.com/budget.pdf"
    assert detail["mime_label"] == "Google Sheet"


def test_generic_drive_panel_config_uses_file_renderer() -> None:
    config = panels._generic_drive_panel_config("slides")

    assert config.service == "slides"
    assert config.detail_renderer == "file"
    assert config.columns[0].key == "title"