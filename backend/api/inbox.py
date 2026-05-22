"""/inbox and /inbox/threads — partner-ported endpoints.

Partner's main.py exposed `GET /inbox` and `GET /inbox/threads` via
`agent_controller.list_inbox_details()` and `list_inbox_threads()`, which sat on
top of partner's GmailService + WorkspaceCLIWrapper stack.

Our branch already has a richer `/panels/gmail/threads` endpoint that exposes
the same underlying data via our per-user Gmail integration. To preserve
partner's surface without duplicating the panels.py code, these endpoints
delegate to the underlying panels handlers and return a payload shaped
similarly to partner's.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from backend.api.panels import list_gmail_threads
from backend.dependencies import CurrentUser, get_current_user


router = APIRouter(prefix="/inbox", tags=["inbox"])


@router.get("", response_model=None)
def list_inbox(
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Partner's GET /inbox — list of recent inbox threads with a small detail envelope.

    Delegates to /panels/gmail/threads (label_id=INBOX, page_size=50) and wraps the
    response in the dict envelope partner's `agent_controller.list_inbox_details()` used.
    """
    response = list_gmail_threads(
        label_id="INBOX",
        page_size=50,
        page_token=None,
        query=None,
        current_user=current_user,
    )
    payload = response.model_dump()
    return {
        "threads": payload.get("threads", []),
        "next_page_token": payload.get("next_page_token"),
        "source": "panels.gmail.threads",
    }


@router.get("/threads", response_model=None)
def list_inbox_threads(
    current_user: CurrentUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Partner's GET /inbox/threads — flat list of inbox threads."""
    response = list_gmail_threads(
        label_id="INBOX",
        page_size=50,
        page_token=None,
        query=None,
        current_user=current_user,
    )
    return [thread.model_dump() for thread in response.threads]
