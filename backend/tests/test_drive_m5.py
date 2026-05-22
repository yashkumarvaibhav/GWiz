from __future__ import annotations

from backend.routes import panels


def test_drive_file_summary_marks_folder_and_owner() -> None:
    summary = panels._drive_file_summary(
        {
            "id": "folder-123",
            "name": "Research",
            "mimeType": "application/vnd.google-apps.folder",
            "modifiedTime": "2026-05-12T10:30:00Z",
            "owners": [{"displayName": "Siddhartha", "emailAddress": "sid@example.com"}],
            "parents": ["root"],
            "shared": True,
            "starred": True,
        }
    )

    assert summary.id == "folder-123"
    assert summary.is_folder is True
    assert summary.preview_link is None
    assert summary.owner_name == "Siddhartha"
    assert summary.owner_email == "sid@example.com"
    assert summary.parent_ids == ["root"]
    assert summary.shared is True
    assert summary.starred is True


def test_drive_file_detail_builds_preview_and_export_links() -> None:
    detail = panels._drive_file_detail(
        {
            "id": "doc-456",
            "name": "Plan Draft",
            "mimeType": "application/vnd.google-apps.document",
            "description": "Working draft",
            "createdTime": "2026-05-10T09:00:00Z",
            "modifiedTime": "2026-05-12T10:30:00Z",
            "size": "4096",
            "iconLink": "https://example.com/icon.png",
            "thumbnailLink": "https://example.com/thumb.png",
            "webViewLink": "https://docs.google.com/document/d/doc-456/edit",
            "webContentLink": "https://content.example.com/doc-456",
            "fileExtension": "gdoc",
            "owners": [{"displayName": "Siddhartha", "emailAddress": "sid@example.com"}],
            "exportLinks": {"application/pdf": "https://example.com/export.pdf"},
            "parents": ["folder-123"],
        }
    )

    assert detail.is_folder is False
    assert detail.preview_link == "https://docs.google.com/document/d/doc-456/preview"
    assert detail.size_bytes == 4096
    assert detail.description == "Working draft"
    assert detail.file_extension == "gdoc"
    assert detail.export_links == {"application/pdf": "https://example.com/export.pdf"}
    assert len(detail.owners) == 1
    assert detail.owners[0].display_name == "Siddhartha"