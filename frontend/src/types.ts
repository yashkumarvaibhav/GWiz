export type AuthStatus = "loading" | "anonymous" | "authenticated";

export type UserProfile = {
  id: string;
  email: string;
  name?: string | null;
  picture_url?: string | null;
};

export type AuthMeResponse = {
  user: UserProfile;
  scopes: string[];
  recommended_scopes: string[];
  invite_only?: boolean;
  is_operator?: boolean;
};

export type AuthConfigResponse = {
  invite_only: boolean;
};

export type InviteBannerInfo = {
  inviter: string;
  note: string;
  expires_at: number;
  max_uses: number;
};

export type InviteQueryFlag = "open" | "used" | "expired" | "invalid";

export type AuthErrorFlag =
  | "wrong_google_account"
  | "google_account_used"
  | "session_expired"
  | "invalid_google_account"
  | "access_denied";

export type SigninResponse = {
  user_id: string;
  connected: boolean;
  disabled: boolean;
};

export type SignupResponse = {
  user_id: string;
  connected: boolean;
};

export type UsageInfo = {
  used: number;
  limit: number | null;
  remaining: number | null;
  reset_at: string;
  user_id: string | null;
  connected: boolean;
};

export type OperatorStats = {
  google_accounts: number;
  ai_today: number;
  open_invites: number;
};

export type OperatorInviteStatus = "open" | "used" | "expired" | "revoked";

export type OperatorInviteItem = {
  id: string;
  inviter: string;
  label: string;
  note: string;
  created_at: number;
  expires_at: number;
  max_uses: number;
  revoked: number;
  uses: number;
  status: OperatorInviteStatus;
};

export type OperatorCreateInvitePayload = {
  label: string;
  note: string;
  days: 3 | 7 | 14;
  max_uses: number;
};

export type OperatorCreateInviteResponse = {
  id: string;
  link: string;
  email_text: string;
  expires_at: number;
};

export type OperatorPersonStatus = "active" | "limit_reached" | "disabled" | "deleted_blocked";

export type OperatorPersonItem = {
  id: string;
  user_id: string | null;
  invite_label: string | null;
  email: string | null;
  ai_today: number | null;
  status: OperatorPersonStatus;
  deleted_at?: string;
};

export type ScopeUpgradeResponse = {
  auth_url: string;
};

export type GenericPanelColumn = {
  key: string;
  label: string;
  primary?: boolean;
  format?: string | null;
};

export type GenericPanelConfig = {
  service: string;
  list_endpoint: string;
  columns: GenericPanelColumn[];
  detail_endpoint: string;
  detail_renderer: string;
};

export type GenericPanelCollection = {
  id: string;
  label: string;
};

export type GenericPanelRow = {
  id: string;
  [key: string]: unknown;
};

export type GenericPanelListResponse = {
  service: string;
  rows: GenericPanelRow[];
  next_page_token?: string | null;
  active_collection_id?: string | null;
  collections: GenericPanelCollection[];
};

export type GenericPanelDetailResponse = {
  service: string;
  item: GenericPanelRow;
};

export type ChatSpaceMember = {
  user_id: string;
  display_name?: string | null;
  role?: string | null;
  member_type?: string | null;
  is_self: boolean;
};

export type ChatMessageItem = {
  id: string;
  text?: string | null;
  sender_id?: string | null;
  sender_name?: string | null;
  sender_type?: string | null;
  is_self: boolean;
  create_time?: string | null;
  attachment_names: string[];
  quoted_text?: string | null;
  is_forwarded: boolean;
  link_labels: string[];
};

export type ChatSpaceMessagesResponse = {
  space_id: string;
  display_name?: string | null;
  space_type?: string | null;
  members: ChatSpaceMember[];
  messages: ChatMessageItem[];
};

export type ResolveConfirmationResponse = {
  session: ChatSessionSummary;
  assistant_message: StoredMessage;
  tool_calls: ToolCallRecord[];
  confirmation: ConfirmationRecord;
  pending_confirmation?: ConfirmationRecord | null;
  // Bug 2 follow-up: additional assistant messages (e.g. action
  // receipts showing exactly what was sent) persisted alongside the
  // primary assistant_message.
  additional_messages?: StoredMessage[];
};


export type ChatSessionSummary = {
  id: string;
  title?: string | null;
  created_at: string;
  updated_at: string;
};

export type StoredMessage = {
  id: string;
  role: string;
  content: string;
  view_context_json?: string | null;
  metadata_json?: string | null;
  ts: string;
};

export type PromptOptionChip = {
  label: string;
  value: string;
};

// HALLUCINATION_MITIGATION_PLAN.md §11, §14 PR-2 #13/#14. Validated table
// payloads ride on assistant message metadata and the frontend renders them
// deterministically from this shape — no Markdown parsing involved.
export type StructuredTableColumn = {
  key: string;
  label: string;
};
export type CellSource = {
  tool_call_id: string;
  json_path: string;
};
export type StructuredTableCell = {
  value: string | number | boolean | null;
  source: CellSource | null;
};
export type StructuredTableRow = {
  cells: Record<string, StructuredTableCell>;
};
export type StructuredTable = {
  title: string;
  columns: StructuredTableColumn[];
  rows: StructuredTableRow[];
  notes?: string | null;
  source_tool_call_ids: string[];
};

export type MessageMetadata = {
  prompt_options?: {
    kind: string;
    query?: string;
    options: PromptOptionChip[];
  };
  // Phase 7 M4.3: planner clarification payload surfaced on an
  // assistant message when the LangGraph planner pauses on clarify.
  _planner_clarification?: PlannerClarification;
  _planner_run_id?: string;
  _planner_resumed?: boolean;
  _planner_pending_confirmation_id?: string;
  _planner_fallback?: boolean;
  _planner_fallback_category?: string;
  _action_receipt_for_confirmation?: string;
  _action_receipt_decision?: string;
  _clarification_answer_for?: string;
  // HALLUCINATION_MITIGATION_PLAN.md PR-1 #1: set on every assistant turn at
  // answer-assembly time; read on the prior turn by R1's verification-intent
  // gate (PR-1 #3) and later by the UI provenance work in PR-3.
  tool_grounded?: boolean;
  // R2 / PR-2 #13: validated structured tables from this turn. The frontend
  // renders them deterministically below the assistant's prose.
  structured_blocks?: StructuredTable[];
  // R1 / PR-1 #3: turn returned the fixed refusal text because the
  // verification-intent gate fired and the retry pass also failed to
  // produce a fresh read-only call. Useful for UI cues.
  verification_intent_refusal?: boolean;
};

// Phase 7 M4.3 — typed clarification payload from the planner.
// See backend/agents/planner_graph.py:clarify().
export type PlannerClarificationKind =
  | "single_choice"
  | "multi_choice"
  | "free_text"
  | "confirm_danger";

export type PlannerClarificationOption = {
  id: string;
  label: string;
  secondary?: string;
};

export type PlannerClarification = {
  clarification_id: string;
  kind: PlannerClarificationKind;
  question: string;
  secondary?: string;
  options?: PlannerClarificationOption[];
  free_text_allowed: boolean;
  validation?: {
    min_selections?: number;
    max_selections?: number | null;
    require_free_text_if_other?: boolean;
  };
};

export type ClarificationAnswerPayload = {
  selected_option_ids: string[];
  free_text?: string | null;
};

export type ClarificationResumeResponse = {
  session: ChatSessionSummary;
  // Bug 2 fix: the user's answer is now persisted as a real user
  // message so the transcript shows what they picked.
  user_message: StoredMessage;
  assistant_message: StoredMessage;
  tool_calls: ToolCallRecord[];
  pending_confirmation?: ConfirmationRecord | null;
};

export type ToolCallMetadata = {
  via_fallback?: boolean;
  via_demo?: boolean;
  source?: "cli" | "rest_fallback" | "demo";
  [key: string]: unknown;
};

export type ToolCallRecord = {
  id: string;
  message_id: string;
  tool: string;
  argv: string[];
  result_json?: unknown;
  exit_code: number;
  duration_ms: number;
  metadata?: ToolCallMetadata | null;
  ts: string;
};

export type ConfirmationPreview = {
  kind: string;
  mode?: string | null;
  summary: string;
  title?: string | null;
  to?: string[];
  subject?: string | null;
  body?: string | null;
  body_preview?: string | null;
  thread_id?: string | null;
  in_reply_to?: string | null;
  references?: string | null;
  recipient_hint?: string | null;
  recipient_options?: Array<{
    label: string;
    email: string;
  }>;
  start?: string | null;
  end?: string | null;
  time_zone?: string | null;
  when_label?: string | null;
  location?: string | null;
  calendar_id?: string | null;
  label_name?: string | null;
  event_id?: string | null;
  patch?: Record<string, unknown> | null;
  availability_required?: boolean;
  availability_checked?: boolean;
  availability_checked_emails?: string[];
  editable_fields?: string[];
  argv?: string[];
};

export type ConfirmationRecord = {
  id: string;
  session_id: string;
  argv: string[];
  preview: ConfirmationPreview;
  risk_class: string;
  status: string;
  edited_argv?: string[] | null;
  created_at: string;
  resolved_at?: string | null;
};

export type SessionDetailResponse = {
  session: ChatSessionSummary;
  messages: StoredMessage[];
  tool_calls: ToolCallRecord[];
  pending_confirmation?: ConfirmationRecord | null;
};

export type StagedUpload = {
  id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  status: string;
  created_at: string;
  expires_at: string;
};

// Attachment metadata parsed back out of a user message's view_context_json so
// the transcript can show (and link to) the files that were attached.
export type MessageAttachment = {
  upload_id: string;
  filename: string;
  mime_type?: string;
  size_bytes?: number | null;
};

export type ViewContext = {
  active_service: string;
  selection: Array<Record<string, unknown>>;
  // Agent-mediated attachments staged via POST /uploads; the backend
  // announces them to the model as an [ATTACHMENTS] block and
  // drive_upload_staged consumes them by upload_id.
  attachments?: Array<{
    upload_id: string;
    filename: string;
    mime_type: string;
    size_bytes: number;
  }>;
  // HALLUCINATION_MITIGATION_PLAN.md §5 B4 + post-PR-3 review fix:
  // optional panel snapshot the backend's _extract_fresh_panel_snapshot
  // consumes. Shape pinned to the backend contract — service identifier,
  // ISO timestamp, and the joined panel payload (same shape as the
  // matching gws_compose return).
  panel_snapshot?: {
    service: string;
    fetched_at: string;
    payload: Record<string, unknown>;
  };
};

export type PostMessageResponse = {
  session: ChatSessionSummary;
  user_message: StoredMessage;
  assistant_message: StoredMessage;
  tool_calls: ToolCallRecord[];
  pending_confirmation?: ConfirmationRecord | null;
};

export type EditConfirmationRequest = {
  to?: string[];
  subject?: string;
  body?: string;
};

export type UpdateSessionRequest = {
  title: string;
};

export type GwsStatus = {
  configured_path: string;
  resolved_path?: string | null;
  available: boolean;
  version?: string | null;
};

export type SetupStatus = {
  oauth_configured: boolean;
  session_secret_configured: boolean;
  explicit_token_key_configured: boolean;
};

export type HealthResponse = {
  status: string;
  app: string;
  database_path: string;
  gws: GwsStatus;
  setup: SetupStatus;
  demo_mode?: boolean;
};

export type ResponseStyle = "concise" | "balanced" | "detailed";

export type UserPreferences = {
  preferred_meeting_duration_minutes: number;
  preferred_hour_start: number;
  preferred_hour_end: number;
  default_timezone: string;
  response_style: ResponseStyle;
  updated_at?: string | null;
};

export type UpdatePreferencesRequest = {
  preferred_meeting_duration_minutes: number;
  preferred_hour_start: number;
  preferred_hour_end: number;
  default_timezone: string;
  response_style: ResponseStyle;
};

export type MemorySource = "user" | "llm";

export type MemoryEntry = {
  key: string;
  value: string;
  pinned: boolean;
  source: MemorySource;
  updated_at: string;
};

export type MemoryListResponse = {
  entries: MemoryEntry[];
  total: number;
  cap: number;
};

export type UpsertMemoryRequest = {
  value: string;
  pinned: boolean;
};

// PARTNER_UI_TODO.md "Evaluation" — NASA-TLX workload rating posted to
// POST /evaluation/nasa-tlx. Axes use the study's 0–100 scale; the
// backend enforces ge=0/le=100 on every axis.
export type NasaTlxSubmission = {
  task_id: string;
  mental_demand: number;
  physical_demand: number;
  context_switching: number;
  temporal_demand: number;
  performance: number;
  effort: number;
  frustration: number;
  notes?: string;
};

export type GmailThreadSummary = {
  id: string;
  subject: string;
  sender: string;
  snippet: string;
  date?: string | null;
  message_count: number;
  unread: boolean;
  starred: boolean;
  participants: string[];
};

export type GmailAttachment = {
  id: string;
  filename: string;
  mime_type: string;
  size_bytes?: number | null;
  inline: boolean;
};

export type GmailThreadMessage = {
  id: string;
  sender: string;
  to?: string | null;
  cc?: string | null;
  subject?: string | null;
  date?: string | null;
  snippet: string;
  body: string;
  html_body?: string | null;
  label_ids: string[];
  attachments?: GmailAttachment[];
  rfc_message_id?: string | null;
  references?: string | null;
};

export type GmailSendRequest = {
  to: string[];
  cc?: string[];
  bcc?: string[];
  subject?: string;
  body_text?: string;
  thread_id?: string | null;
  in_reply_to?: string | null;
  references?: string | null;
};

export type GmailSendResponse = {
  id: string;
  thread_id?: string | null;
  label_ids: string[];
};

export type GmailThreadDetail = {
  id: string;
  subject: string;
  snippet: string;
  message_count: number;
  participants: string[];
  messages: GmailThreadMessage[];
};

export type GmailThreadListResponse = {
  threads: GmailThreadSummary[];
  next_page_token?: string | null;
};

export type CalendarEventAttendee = {
  email?: string | null;
  name?: string | null;
  response_status?: string | null;
  organizer: boolean;
  self: boolean;
};

export type CalendarEventSummary = {
  id: string;
  calendar_id: string;
  title: string;
  start: string;
  end?: string | null;
  is_all_day: boolean;
  location?: string | null;
  hangout_link?: string | null;
  conference_label?: string | null;
  attendee_count: number;
  status?: string | null;
  event_type?: string | null;
};

export type CalendarEventDetail = {
  id: string;
  calendar_id: string;
  title: string;
  description: string;
  start: string;
  end?: string | null;
  is_all_day: boolean;
  location?: string | null;
  html_link?: string | null;
  hangout_link?: string | null;
  conference_label?: string | null;
  attendee_count: number;
  status?: string | null;
  event_type?: string | null;
  recurrence: string[];
  attendees: CalendarEventAttendee[];
  organizer?: CalendarEventAttendee | null;
};

export type CalendarEventListResponse = {
  calendar_id: string;
  range_start: string;
  range_end: string;
  events: CalendarEventSummary[];
  next_page_token?: string | null;
};

export type CalendarListEntry = {
  id: string;
  summary: string;
  primary: boolean;
  access_role?: string | null;
  selected: boolean;
  background_color?: string | null;
};

export type CalendarListResponse = {
  calendars: CalendarListEntry[];
};

export type DriveOwner = {
  display_name?: string | null;
  email?: string | null;
};

export type DriveFileSummary = {
  id: string;
  name: string;
  mime_type: string;
  modified_time?: string | null;
  size_bytes?: number | null;
  icon_link?: string | null;
  thumbnail_link?: string | null;
  web_view_link?: string | null;
  preview_link?: string | null;
  parent_ids: string[];
  owner_name?: string | null;
  owner_email?: string | null;
  is_folder: boolean;
  trashed: boolean;
  starred: boolean;
  shared: boolean;
};

export type DriveFileDetail = DriveFileSummary & {
  description: string;
  created_time?: string | null;
  drive_id?: string | null;
  file_extension?: string | null;
  folder_color_rgb?: string | null;
  web_content_link?: string | null;
  export_links: Record<string, string>;
  owners: DriveOwner[];
};

export type DriveFileListResponse = {
  parent_id?: string | null;
  query?: string | null;
  files: DriveFileSummary[];
  next_page_token?: string | null;
};

export type DriveAbout = {
  storage_used?: number | null;
  storage_in_drive?: number | null;
  storage_limit?: number | null;
  user_email?: string | null;
  user_name?: string | null;
  user_photo?: string | null;
};

// --- Actions tab (feat/actions-tab) -----------------------------------------

export type ActionKind = "announcement" | "reply_needed" | "action_needed" | "bulk_digest";
export type ActionStatus = "pending" | "completed";
export type ActionExecStatus = "idle" | "executing" | "sent" | "failed" | "unknown";
export type ActionCompletionReason = "read" | "tackled" | "sent" | "dismissed";

export type ActionDraft = {
  to: string[];
  cc: string[];
  bcc: string[];
  subject: string;
  body: string;
  in_reply_to?: string | null;
  references?: string | null;
};

export type ActionChatTurn = {
  role: string;
  content: string;
  ts?: string;
};

export type ActionItem = {
  id: string;
  source: string;
  source_key: string;
  thread_id?: string | null;
  anchor_message_id?: string | null;
  fingerprint?: string | null;
  kind: ActionKind;
  status: ActionStatus;
  completion_reason?: ActionCompletionReason | null;
  title: string;
  summary?: string | null;
  urgency?: string | null;
  context?: Record<string, unknown> | null;
  ai_draft?: string | null;
  draft?: ActionDraft | null;
  chat: ActionChatTurn[];
  exec_status: ActionExecStatus;
  sent_message_id?: string | null;
  exec_error?: string | null;
  source_last_ts?: string | null;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
};

export type ActionScanStatus = {
  status: "idle" | "running" | "error";
  processed_through?: string | null;
  last_error?: string | null;
  found_count: number;
  started_at?: string | null;
  finished_at?: string | null;
};

export type ActionListResponse = {
  pending: ActionItem[];
  completed: ActionItem[];
  scan: ActionScanStatus;
};

export type UpdateActionRequest = {
  status?: ActionStatus;
  completion_reason?: ActionCompletionReason;
  draft?: ActionDraft;
};

export type ActionExecuteResponse = {
  item: ActionItem;
  sent_message_id?: string | null;
  already_executed: boolean;
};

export type GmailInsight = {
  summary: string;
  suggestion: string;
};

export type ThreadActionsResponse = {
  items: ActionItem[];
};
