from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class UserProfile(BaseModel):
    id: str
    email: str
    name: str | None = None
    picture_url: str | None = None


class AuthMeResponse(BaseModel):
    user: UserProfile
    scopes: list[str]
    recommended_scopes: list[str]


class ScopeUpgradeRequest(BaseModel):
    scopes: list[str]


class ScopeUpgradeResponse(BaseModel):
    auth_url: str


class CreateSessionRequest(BaseModel):
    title: str | None = None


class UpdateSessionRequest(BaseModel):
    title: str


class ChatSessionSummary(BaseModel):
    id: str
    title: str | None = None
    created_at: str
    updated_at: str


class StoredMessage(BaseModel):
    id: str
    role: str
    content: str
    view_context_json: str | None = None
    metadata_json: str | None = None
    ts: str


class ToolCallRecord(BaseModel):
    id: str
    message_id: str
    tool: str
    argv: list[str]
    result_json: Any | None = None
    exit_code: int
    duration_ms: int
    metadata: dict[str, Any] | None = None
    ts: str


class ConfirmationRecord(BaseModel):
    id: str
    session_id: str
    argv: list[str]
    preview: dict[str, Any]
    risk_class: str
    status: str
    edited_argv: list[str] | None = None
    created_at: str
    resolved_at: str | None = None


class SessionDetailResponse(BaseModel):
    session: ChatSessionSummary
    messages: list[StoredMessage]
    tool_calls: list[ToolCallRecord] = []
    pending_confirmation: ConfirmationRecord | None = None


class PanelSnapshot(BaseModel):
    service: str
    fetched_at: str
    payload: dict[str, Any]


class ViewContextAttachment(BaseModel):
    upload_id: str
    filename: str = "attachment"
    mime_type: str = "application/octet-stream"
    size_bytes: int | None = None


class ViewContext(BaseModel):
    active_service: str
    selection: list[dict[str, Any]] = []
    # Both fields must be declared: pydantic's default extra="ignore" was
    # silently dropping panel_snapshot before it ever reached
    # view_context_json (B4 grounding) — declared fields survive the
    # model_dump_json round-trip.
    panel_snapshot: PanelSnapshot | None = None
    attachments: list[ViewContextAttachment] | None = None


class PostMessageRequest(BaseModel):
    text: str
    view_context: ViewContext | None = None


class PostMessageResponse(BaseModel):
    session: ChatSessionSummary
    user_message: StoredMessage
    assistant_message: StoredMessage
    tool_calls: list[ToolCallRecord]
    pending_confirmation: ConfirmationRecord | None = None


class EditConfirmationRequest(BaseModel):
    to: list[str] | None = None
    subject: str | None = None
    body: str | None = None


class ResolveConfirmationResponse(BaseModel):
    session: ChatSessionSummary
    assistant_message: StoredMessage
    tool_calls: list[ToolCallRecord]
    confirmation: ConfirmationRecord
    pending_confirmation: ConfirmationRecord | None = None
    # Bug 2 follow-up: additional assistant messages persisted in this
    # operation but distinct from the primary assistant_message.
    # Currently used for "action receipt" cards that show what was
    # actually sent (recipient, subject, body) so the chat transcript
    # records the action details. Empty list when none.
    additional_messages: list[StoredMessage] = []


class GwsStatus(BaseModel):
    configured_path: str
    resolved_path: str | None = None
    available: bool
    version: str | None = None


class SetupStatus(BaseModel):
    oauth_configured: bool
    session_secret_configured: bool
    explicit_token_key_configured: bool


class HealthResponse(BaseModel):
    status: str
    app: str
    database_path: str
    gws: GwsStatus
    setup: SetupStatus
    demo_mode: bool = False


class GmailThreadSummary(BaseModel):
    id: str
    subject: str
    sender: str
    snippet: str
    date: str | None = None
    message_count: int
    unread: bool = False
    starred: bool = False
    participants: list[str] = []


class GmailAttachment(BaseModel):
    id: str
    filename: str
    mime_type: str = ""
    size_bytes: int | None = None
    # Inline parts (cid-referenced images) render in the body; the rest show
    # as downloadable attachment chips.
    inline: bool = False


class GmailThreadMessage(BaseModel):
    id: str
    sender: str
    to: str | None = None
    cc: str | None = None
    subject: str | None = None
    date: str | None = None
    snippet: str = ""
    body: str = ""
    html_body: str | None = None
    label_ids: list[str] = []
    attachments: list[GmailAttachment] = []
    # RFC 2822 headers needed to thread replies correctly (In-Reply-To /
    # References on the outgoing message).
    rfc_message_id: str | None = None
    references: str | None = None


class GmailThreadDetail(BaseModel):
    id: str
    subject: str
    snippet: str
    message_count: int
    participants: list[str] = []
    messages: list[GmailThreadMessage]


class GmailThreadListResponse(BaseModel):
    threads: list[GmailThreadSummary]
    next_page_token: str | None = None


class GmailSendRequest(BaseModel):
    to: list[str]
    cc: list[str] = []
    bcc: list[str] = []
    subject: str = ""
    body_text: str = ""
    thread_id: str | None = None
    in_reply_to: str | None = None
    references: str | None = None


class GmailSendResponse(BaseModel):
    id: str
    thread_id: str | None = None
    label_ids: list[str] = []


class GmailThreadModifyRequest(BaseModel):
    add_label_ids: list[str] = []
    remove_label_ids: list[str] = []


class CalendarEventAttendee(BaseModel):
    email: str | None = None
    name: str | None = None
    response_status: str | None = None
    organizer: bool = False
    self: bool = False


class CalendarEventSummary(BaseModel):
    id: str
    calendar_id: str
    title: str
    start: str
    end: str | None = None
    is_all_day: bool = False
    location: str | None = None
    hangout_link: str | None = None
    conference_label: str | None = None
    attendee_count: int = 0
    status: str | None = None
    event_type: str | None = None


class CalendarEventDetail(BaseModel):
    id: str
    calendar_id: str
    title: str
    description: str = ""
    start: str
    end: str | None = None
    is_all_day: bool = False
    location: str | None = None
    html_link: str | None = None
    hangout_link: str | None = None
    conference_label: str | None = None
    attendee_count: int = 0
    status: str | None = None
    event_type: str | None = None
    recurrence: list[str] = []
    attendees: list[CalendarEventAttendee] = []
    organizer: CalendarEventAttendee | None = None


class CalendarEventListResponse(BaseModel):
    calendar_id: str
    range_start: str
    range_end: str
    events: list[CalendarEventSummary]
    next_page_token: str | None = None


class CalendarListEntry(BaseModel):
    id: str
    summary: str
    primary: bool = False
    access_role: str | None = None
    selected: bool = False
    background_color: str | None = None


class CalendarListResponse(BaseModel):
    calendars: list[CalendarListEntry]


class CalendarEventCreateRequest(BaseModel):
    calendar_id: str = "primary"
    title: str = ""
    description: str = ""
    location: str = ""
    start: str
    end: str
    is_all_day: bool = False
    time_zone: str | None = None
    attendees: list[str] = []
    add_meet: bool = False
    notify_guests: bool = True


class CalendarEventRespondRequest(BaseModel):
    response: str


class EditorFileCreateRequest(BaseModel):
    title: str = ""


class TaskListCreateRequest(BaseModel):
    title: str


class TaskCreateRequest(BaseModel):
    title: str
    notes: str = ""
    due: str = ""


class TaskStatusRequest(BaseModel):
    completed: bool


class ContactCreateRequest(BaseModel):
    name: str
    email: str = ""
    phone: str = ""
    organization: str = ""


class ChatMessageSendRequest(BaseModel):
    text: str


class ChatSpaceMember(BaseModel):
    user_id: str
    display_name: str | None = None
    role: str | None = None
    member_type: str | None = None
    is_self: bool = False


class ChatMessageItem(BaseModel):
    id: str
    text: str | None = None
    sender_id: str | None = None
    sender_name: str | None = None
    sender_type: str | None = None
    is_self: bool = False
    create_time: str | None = None
    attachment_names: list[str] = []


class ChatSpaceMessagesResponse(BaseModel):
    space_id: str
    display_name: str | None = None
    space_type: str | None = None
    members: list[ChatSpaceMember] = []
    messages: list[ChatMessageItem] = []


class DriveOwner(BaseModel):
    display_name: str | None = None
    email: str | None = None


class DriveFileSummary(BaseModel):
    id: str
    name: str
    mime_type: str
    modified_time: str | None = None
    size_bytes: int | None = None
    icon_link: str | None = None
    thumbnail_link: str | None = None
    web_view_link: str | None = None
    preview_link: str | None = None
    parent_ids: list[str] = []
    owner_name: str | None = None
    owner_email: str | None = None
    is_folder: bool = False
    trashed: bool = False
    starred: bool = False
    shared: bool = False


class DriveFileDetail(DriveFileSummary):
    description: str = ""
    created_time: str | None = None
    drive_id: str | None = None
    file_extension: str | None = None
    folder_color_rgb: str | None = None
    web_content_link: str | None = None
    export_links: dict[str, str] = {}
    owners: list[DriveOwner] = []


class DriveFileListResponse(BaseModel):
    parent_id: str | None = None
    query: str | None = None
    files: list[DriveFileSummary]
    next_page_token: str | None = None


class DriveAboutResponse(BaseModel):
    storage_used: int | None = None
    storage_in_drive: int | None = None
    storage_limit: int | None = None
    user_email: str | None = None
    user_name: str | None = None
    user_photo: str | None = None


class DriveFolderCreateRequest(BaseModel):
    name: str
    parent_id: str | None = None


class GenericPanelColumn(BaseModel):
    key: str
    label: str
    primary: bool = False
    format: str | None = None


class GenericPanelConfigResponse(BaseModel):
    service: str
    list_endpoint: str
    columns: list[GenericPanelColumn]
    detail_endpoint: str
    detail_renderer: str


class GenericPanelCollection(BaseModel):
    id: str
    label: str


class GenericPanelListResponse(BaseModel):
    service: str
    rows: list[dict[str, Any]]
    next_page_token: str | None = None
    active_collection_id: str | None = None
    collections: list[GenericPanelCollection] = []


class GenericPanelDetailResponse(BaseModel):
    service: str
    item: dict[str, Any]


# ---------------------------------------------------------------------------
# Phase 6 — Preferences + Shared Memory
# ---------------------------------------------------------------------------


ResponseStyle = Literal["concise", "balanced", "detailed"]


class UserPreferences(BaseModel):
    """Per-user typed preferences. Defaults mirror the DB schema so callers
    that haven't saved anything yet still get a usable record."""

    preferred_meeting_duration_minutes: int = Field(default=30, ge=5, le=480)
    preferred_hour_start: int = Field(default=9, ge=0, le=23)
    preferred_hour_end: int = Field(default=18, ge=1, le=24)
    default_timezone: str = Field(default="UTC", min_length=1, max_length=64)
    response_style: ResponseStyle = "balanced"
    updated_at: str | None = None

    @field_validator("preferred_hour_end")
    @classmethod
    def _end_after_start(cls, v: int, info) -> int:
        start = info.data.get("preferred_hour_start")
        if start is not None and v <= start:
            raise ValueError("preferred_hour_end must be greater than preferred_hour_start")
        return v


class UpdatePreferencesRequest(BaseModel):
    preferred_meeting_duration_minutes: int = Field(ge=5, le=480)
    preferred_hour_start: int = Field(ge=0, le=23)
    preferred_hour_end: int = Field(ge=1, le=24)
    default_timezone: str = Field(min_length=1, max_length=64)
    response_style: ResponseStyle


MemorySource = Literal["user", "llm"]


class MemoryEntry(BaseModel):
    key: str
    value: str
    pinned: bool = False
    source: MemorySource = "user"
    updated_at: str


class MemoryListResponse(BaseModel):
    entries: list[MemoryEntry]
    total: int
    cap: int


class UpsertMemoryRequest(BaseModel):
    value: str = Field(min_length=1, max_length=4096)
    pinned: bool = False
