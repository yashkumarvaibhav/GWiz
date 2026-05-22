from __future__ import annotations

import re

from backend.services.docs_service import summarize_document
from backend.models.agent_models import DocumentSummarySuggestion
from backend.services.base import WorkspaceServiceBase


class DocsService(WorkspaceServiceBase):
    def __init__(self, workspace_wrapper=None):
        if workspace_wrapper is None:
            from backend.utils.api_wrapper import WorkspaceCLIWrapper
            workspace_wrapper = WorkspaceCLIWrapper()
        super().__init__(workspace_wrapper)
    DOC_ID_PATTERN = re.compile(r"/document/d/([a-zA-Z0-9_-]+)")
    BARE_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{20,}$")

    def fetch_document(self, document_id: str) -> dict[str, str] | None:
        result = self.workspace_wrapper.get_document(document_id)
        if result.success and isinstance(result.parsed_payload, dict):
            return {
                "document_id": str(result.parsed_payload.get("document_id", document_id)),
                "title": str(result.parsed_payload.get("title", "Untitled document")),
                "content": str(result.parsed_payload.get("content", "")),
            }
        return None

    def summarize(self, document_query: str, fallback_text: str | None = None) -> DocumentSummarySuggestion:
        document_id = self.extract_document_id(document_query)
        if document_id:
            return self.summarize_document_id(document_id)
        return summarize_document(document_query, fallback_text=fallback_text)

    def summarize_document_id(self, document_id: str) -> DocumentSummarySuggestion:
        document = self.fetch_document(document_id)
        if document is None:
            return summarize_document(document_id)
        return summarize_document(
            document.get("title", document_id),
            fallback_text=document.get("content", ""),
            source_message=f"Summarize fetched Google Doc {document_id}.",
        )

    @classmethod
    def extract_document_id(cls, value: str) -> str | None:
        text = value.strip()
        if not text:
            return None
        url_match = cls.DOC_ID_PATTERN.search(text)
        if url_match:
            return url_match.group(1)
        if cls.BARE_ID_PATTERN.fullmatch(text):
            return text
        return None

    def list_documents(self, query: str = "", limit: int = 20) -> list[dict[str, str]]:
        """
        List Google Docs for the user, optionally filtered by a search query (title substring).
        Returns a list of dicts: { 'document_id': ..., 'title': ... }
        """
        drive_query = "mimeType = 'application/vnd.google-apps.document'"
        if query:
            drive_query += f" and name contains '{query}'"
        params = {"q": drive_query, "pageSize": limit}
        result = self.workspace_wrapper.run(
            "drive-files-list", {"params": params}
        )
        print("[DEBUG] RAW DOCS API RESULT:", result)
        docs = []
        # The Drive API returns files in 'files' key inside the parsed_payload dict
        files = []
        if result.success and result.parsed_payload:
            if isinstance(result.parsed_payload, dict) and "files" in result.parsed_payload:
                files = result.parsed_payload["files"]
            elif isinstance(result.parsed_payload, list):
                files = result.parsed_payload
        for item in files:
            docs.append({
                "document_id": str(item.get("id", "")),
                "title": str(item.get("name", "Untitled document")),
            })
        return docs
