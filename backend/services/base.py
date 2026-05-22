from __future__ import annotations

from backend.utils.api_wrapper import WorkspaceCLIWrapper


class WorkspaceServiceBase:
    def __init__(self, workspace_wrapper: WorkspaceCLIWrapper) -> None:
        self.workspace_wrapper = workspace_wrapper
