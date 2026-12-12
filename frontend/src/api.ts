import type {
  AuthConfigResponse,
  AuthMeResponse,
  CalendarEventDetail,
  CalendarEventListResponse,
  CalendarListResponse,
  ChatMessageItem,
  ChatSessionSummary,
  ChatSpaceMessagesResponse,
  ClarificationAnswerPayload,
  ClarificationResumeResponse,
  DriveAbout,
  DriveFileDetail,
  DriveFileListResponse,
  DriveFileSummary,
  InviteBannerInfo,
  OperatorCreateInvitePayload,
  OperatorCreateInviteResponse,
  OperatorInviteItem,
  OperatorPersonItem,
  OperatorStats,
  SigninResponse,
  SignupResponse,
  StagedUpload,
  EditConfirmationRequest,
  GenericPanelCollection,
  GenericPanelConfig,
  GenericPanelDetailResponse,
  GenericPanelListResponse,
  GmailAttachment,
  GmailSendRequest,
  GmailSendResponse,
  GmailThreadDetail,
  GmailThreadListResponse,
  HealthResponse,
  MemoryEntry,
  MemoryListResponse,
  NasaTlxSubmission,
  PostMessageResponse,
  ResolveConfirmationResponse,
  ScopeUpgradeResponse,
  SessionDetailResponse,
  UpdatePreferencesRequest,
  UpdateSessionRequest,
  UpsertMemoryRequest,
  UsageInfo,
  UserPreferences,
  ViewContext,
  ActionItem,
  ActionListResponse,
  ActionScanStatus,
  ActionExecuteResponse,
  GmailInsight,
  UpdateActionRequest,
} from "./types";

class RequestError extends Error {
  status: number;

  constructor(
    message: string,
    status: number,
    readonly code?: string,
    readonly detailData?: Record<string, unknown>,
  ) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(input: RequestInfo, init?: RequestInit): Promise<T> {
  const response = await fetch(input, {
    credentials: "include",
    ...init,
  });

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    let code: string | undefined;
    let detailData: Record<string, unknown> | undefined;

    try {
      const payload = await response.json();
      if (payload && typeof payload === "object") {
        if (typeof payload.detail === "string") {
          message = payload.detail;
        } else if (payload.detail && typeof payload.detail === "object" && !Array.isArray(payload.detail)) {
          detailData = payload.detail as Record<string, unknown>;
          if (typeof detailData.code === "string") {
            code = detailData.code;
          }
          if (typeof detailData.message === "string") {
            message = detailData.message;
          }
        } else if (Array.isArray(payload.detail) && payload.detail.length > 0) {
          const firstMsg = (payload.detail[0] as { msg?: unknown } | undefined)?.msg;
          if (typeof firstMsg === "string") {
            message = firstMsg;
          }
        }
        if (!code && typeof payload.code === "string") {
          code = payload.code;
        }
      }
    } catch {
      const fallback = await response.text().catch(() => "");
      if (fallback.trim()) {
        message = fallback.trim();
      }
    }

    throw new RequestError(message, response.status, code, detailData);
  }

  return response.json() as Promise<T>;
}

export async function fetchAuthConfig(): Promise<AuthConfigResponse> {
  return requestJson<AuthConfigResponse>("/auth/config");
}

export async function fetchAuthState(): Promise<AuthMeResponse> {
  return requestJson<AuthMeResponse>("/auth/me");
}

export async function fetchSystemHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/system/health");
}

export async function fetchGoogleSignInAvailable(): Promise<boolean> {
  const response = await fetch("/auth/google/login", { method: "HEAD" });
  if (response.status === 503) {
    return false;
  }
  if (!response.ok) {
    throw new RequestError(`Request failed with status ${response.status}`, response.status);
  }
  return true;
}

export async function fetchSessions(limit = 20, offset = 0): Promise<ChatSessionSummary[]> {
  const searchParams = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });

  return requestJson<ChatSessionSummary[]>(`/sessions?${searchParams.toString()}`);
}

export async function createSession(title?: string): Promise<ChatSessionSummary> {
  return requestJson<ChatSessionSummary>("/sessions", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(title ? { title } : {}),
  });
}

export async function fetchSession(sessionId: string): Promise<SessionDetailResponse> {
  return requestJson<SessionDetailResponse>(`/sessions/${sessionId}`);
}

export async function renameSession(sessionId: string, title: string): Promise<ChatSessionSummary> {
  return requestJson<ChatSessionSummary>(`/sessions/${sessionId}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ title } satisfies UpdateSessionRequest),
  });
}

export async function deleteSession(sessionId: string): Promise<void> {
  const response = await fetch(`/sessions/${sessionId}`, {
    method: "DELETE",
    credentials: "include",
  });

  if (!response.ok && response.status !== 204) {
    throw new RequestError(`Request failed with status ${response.status}`, response.status);
  }
}

export async function postSessionMessage(
  sessionId: string,
  text: string,
  viewContext?: ViewContext | null,
  signal?: AbortSignal,
): Promise<PostMessageResponse> {
  return requestJson<PostMessageResponse>(`/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(viewContext ? { text, view_context: viewContext } : { text }),
    signal,
  });
}

export async function fetchGmailThreads(
  pageSize = 50,
  pageToken?: string | null,
  labelId?: string | null,
  query?: string,
  refresh = false,
): Promise<GmailThreadListResponse> {
  const searchParams = new URLSearchParams({
    page_size: String(pageSize),
  });

  if (pageToken) {
    searchParams.set("page_token", pageToken);
  }

  if (labelId !== undefined && labelId !== null) {
    searchParams.set("label_id", labelId);
  }

  if (query?.trim()) {
    searchParams.set("query", query.trim());
  }

  if (refresh) {
    searchParams.set("refresh", "1");
  }

  return requestJson<GmailThreadListResponse>(`/panels/gmail/threads?${searchParams.toString()}`);
}

export async function fetchGmailThread(threadId: string, refresh = false): Promise<GmailThreadDetail> {
  return requestJson<GmailThreadDetail>(`/panels/gmail/threads/${threadId}${refresh ? "?refresh=1" : ""}`);
}

export async function sendGmailMessage(payload: GmailSendRequest): Promise<GmailSendResponse> {
  return requestJson<GmailSendResponse>("/panels/gmail/send", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function sendGmailMessageWithAttachments(
  payload: GmailSendRequest,
  files: File[],
): Promise<GmailSendResponse> {
  const form = new FormData();
  form.set("payload", JSON.stringify(payload));
  for (const file of files) {
    form.append("files", file);
  }
  return requestJson<GmailSendResponse>("/panels/gmail/send-with-attachments", {
    method: "POST",
    body: form,
  });
}

export async function modifyGmailThread(
  threadId: string,
  addLabelIds: string[],
  removeLabelIds: string[],
): Promise<void> {
  await requestJson<{ id: string }>(`/panels/gmail/threads/${encodeURIComponent(threadId)}/modify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ add_label_ids: addLabelIds, remove_label_ids: removeLabelIds }),
  });
}

export async function trashGmailThread(threadId: string): Promise<void> {
  await requestJson<{ id: string }>(`/panels/gmail/threads/${encodeURIComponent(threadId)}/trash`, {
    method: "POST",
  });
}

export function gmailAttachmentUrl(messageId: string, attachment: GmailAttachment): string {
  const searchParams = new URLSearchParams({ mime: attachment.mime_type || "application/octet-stream" });
  if (attachment.filename) {
    searchParams.set("filename", attachment.filename);
  }
  return `/panels/gmail/messages/${encodeURIComponent(messageId)}/attachments/${encodeURIComponent(attachment.id)}?${searchParams.toString()}`;
}

export async function fetchCalendarEvents(
  start: string,
  end: string,
  calendarId = "primary",
  query?: string,
  pageSize = 60,
  pageToken?: string | null,
): Promise<CalendarEventListResponse> {
  const searchParams = new URLSearchParams({
    start,
    end,
    calendar_id: calendarId,
    page_size: String(pageSize),
  });

  if (query?.trim()) {
    searchParams.set("query", query.trim());
  }

  if (pageToken) {
    searchParams.set("page_token", pageToken);
  }

  return requestJson<CalendarEventListResponse>(`/panels/calendar/events?${searchParams.toString()}`);
}

export async function fetchCalendarEvent(eventId: string, calendarId = "primary"): Promise<CalendarEventDetail> {
  const searchParams = new URLSearchParams({
    calendar_id: calendarId,
  });
  return requestJson<CalendarEventDetail>(`/panels/calendar/events/${eventId}?${searchParams.toString()}`);
}

export async function fetchCalendarList(): Promise<CalendarListResponse> {
  return requestJson<CalendarListResponse>("/panels/calendar/calendars");
}

export type CalendarEventCreatePayload = {
  calendar_id: string;
  title: string;
  description: string;
  location: string;
  start: string;
  end: string;
  is_all_day: boolean;
  time_zone?: string;
  attendees: string[];
  add_meet: boolean;
  notify_guests: boolean;
};

export async function createCalendarEvent(payload: CalendarEventCreatePayload): Promise<CalendarEventDetail> {
  return requestJson<CalendarEventDetail>("/panels/calendar/events", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteCalendarEvent(eventId: string, calendarId = "primary"): Promise<void> {
  const searchParams = new URLSearchParams({ calendar_id: calendarId });
  await requestJson<{ id: string }>(
    `/panels/calendar/events/${encodeURIComponent(eventId)}?${searchParams.toString()}`,
    { method: "DELETE" },
  );
}

export async function respondCalendarEvent(
  eventId: string,
  calendarId: string,
  response: "accepted" | "tentative" | "declined",
): Promise<CalendarEventDetail> {
  const searchParams = new URLSearchParams({ calendar_id: calendarId });
  return requestJson<CalendarEventDetail>(
    `/panels/calendar/events/${encodeURIComponent(eventId)}/respond?${searchParams.toString()}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ response }),
    },
  );
}

// "home" is composed client-side (root folders + recent files) and is never
// sent to the backend as a collection parameter.
export type DriveCollection = "home" | "my-drive" | "shared" | "recent" | "starred" | "trash";

export async function fetchDriveFiles(
  parentId?: string | null,
  query?: string,
  pageSize = 80,
  pageToken?: string | null,
  collection: DriveCollection = "my-drive",
): Promise<DriveFileListResponse> {
  const searchParams = new URLSearchParams({
    page_size: String(pageSize),
  });

  if (parentId && collection === "my-drive") {
    searchParams.set("parent_id", parentId);
  }

  if (collection !== "my-drive") {
    searchParams.set("collection", collection);
  }

  if (query?.trim()) {
    searchParams.set("query", query.trim());
  }

  if (pageToken) {
    searchParams.set("page_token", pageToken);
  }

  return requestJson<DriveFileListResponse>(`/panels/drive/files?${searchParams.toString()}`);
}

export async function fetchDriveFile(fileId: string): Promise<DriveFileDetail> {
  return requestJson<DriveFileDetail>(`/panels/drive/files/${fileId}`);
}

export async function fetchDriveAbout(): Promise<DriveAbout> {
  return requestJson<DriveAbout>("/panels/drive/about");
}

export async function createDriveFolder(name: string, parentId?: string | null): Promise<DriveFileSummary> {
  return requestJson<DriveFileSummary>("/panels/drive/folders", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ name, parent_id: parentId ?? null }),
  });
}

export async function uploadDriveFile(file: File, parentId?: string | null): Promise<DriveFileSummary> {
  const form = new FormData();
  form.set("file", file);
  if (parentId) {
    form.set("parent_id", parentId);
  }
  return requestJson<DriveFileSummary>("/panels/drive/upload", {
    method: "POST",
    body: form,
  });
}

export async function setDriveFileTrashed(fileId: string, trashed: boolean): Promise<DriveFileSummary> {
  return requestJson<DriveFileSummary>(
    `/panels/drive/files/${encodeURIComponent(fileId)}/${trashed ? "trash" : "restore"}`,
    { method: "POST" },
  );
}

export async function stageUpload(file: File): Promise<StagedUpload> {
  const form = new FormData();
  form.set("file", file);
  return requestJson<StagedUpload>("/uploads", {
    method: "POST",
    body: form,
  });
}

export async function deleteStagedUpload(uploadId: string): Promise<void> {
  const response = await fetch(`/uploads/${encodeURIComponent(uploadId)}`, {
    credentials: "include",
    method: "DELETE",
  });
  if (!response.ok && response.status !== 404) {
    throw new RequestError(`Could not remove the attachment (status ${response.status}).`, response.status);
  }
}

export function uploadContentUrl(uploadId: string): string {
  return `/uploads/${encodeURIComponent(uploadId)}/content`;
}

// Probe whether a staged file's bytes are still available. HEAD avoids pulling
// the payload; a non-ok response (typically 410 once the 24 h TTL purges it)
// tells the caller to show the "not retained" message instead of navigating to
// a broken tab. Navigation itself then hits the same URL so the server's
// security headers (disposition, nosniff, CSP) govern how bytes are served.
export async function isUploadAvailable(uploadId: string): Promise<boolean> {
  try {
    const response = await fetch(uploadContentUrl(uploadId), {
      credentials: "include",
      method: "HEAD",
    });
    return response.ok;
  } catch {
    return false;
  }
}

export async function fetchGenericPanelConfig(service: string): Promise<GenericPanelConfig> {
  return requestJson<GenericPanelConfig>(`/panels/generic/${encodeURIComponent(service)}/config`);
}

export async function fetchGenericPanelRows(
  service: string,
  options?: {
    collectionId?: string | null;
    query?: string;
    owner?: string | null;
  },
): Promise<GenericPanelListResponse> {
  const searchParams = new URLSearchParams();

  if (options?.collectionId) {
    searchParams.set("collection_id", options.collectionId);
  }

  if (options?.query?.trim()) {
    searchParams.set("query", options.query.trim());
  }

  if (options?.owner) {
    searchParams.set("owner", options.owner);
  }

  const queryString = searchParams.toString();
  return requestJson<GenericPanelListResponse>(
    `/panels/generic/${encodeURIComponent(service)}/list${queryString ? `?${queryString}` : ""}`,
  );
}

export async function createEditorFile(service: string, title = ""): Promise<GenericPanelDetailResponse> {
  return requestJson<GenericPanelDetailResponse>(`/panels/generic/${encodeURIComponent(service)}/files`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
}

export async function createTaskList(title: string): Promise<GenericPanelCollection> {
  return requestJson<GenericPanelCollection>("/panels/tasks/lists", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
}

export type TaskCreatePayload = {
  title: string;
  notes?: string;
  due?: string;
};

export async function createTask(tasklistId: string, payload: TaskCreatePayload): Promise<GenericPanelDetailResponse> {
  return requestJson<GenericPanelDetailResponse>(`/panels/tasks/lists/${encodeURIComponent(tasklistId)}/tasks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: payload.title, notes: payload.notes ?? "", due: payload.due ?? "" }),
  });
}

export async function setTaskCompleted(
  tasklistId: string,
  taskId: string,
  completed: boolean,
): Promise<GenericPanelDetailResponse> {
  return requestJson<GenericPanelDetailResponse>(
    `/panels/tasks/lists/${encodeURIComponent(tasklistId)}/tasks/${encodeURIComponent(taskId)}/status`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ completed }),
    },
  );
}

export async function deleteTask(tasklistId: string, taskId: string): Promise<void> {
  await requestJson<{ id: string }>(
    `/panels/tasks/lists/${encodeURIComponent(tasklistId)}/tasks/${encodeURIComponent(taskId)}`,
    { method: "DELETE" },
  );
}

export type ContactCreatePayload = {
  name: string;
  email?: string;
  phone?: string;
  organization?: string;
};

export async function createContact(payload: ContactCreatePayload): Promise<GenericPanelDetailResponse> {
  return requestJson<GenericPanelDetailResponse>("/panels/generic/people/contacts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: payload.name,
      email: payload.email ?? "",
      phone: payload.phone ?? "",
      organization: payload.organization ?? "",
    }),
  });
}

export async function deleteContact(personId: string): Promise<void> {
  await requestJson<{ id: string }>(`/panels/generic/people/contacts/${encodeURIComponent(personId)}`, {
    method: "DELETE",
  });
}

export async function fetchChatSpaceMessages(spaceId: string): Promise<ChatSpaceMessagesResponse> {
  return requestJson<ChatSpaceMessagesResponse>(`/panels/chat/spaces/${encodeURIComponent(spaceId)}/messages`);
}

export async function sendChatSpaceMessage(spaceId: string, text: string): Promise<ChatMessageItem> {
  return requestJson<ChatMessageItem>(`/panels/chat/spaces/${encodeURIComponent(spaceId)}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
}

export async function fetchGenericPanelDetail(
  service: string,
  itemId: string,
  options?: {
    collectionId?: string | null;
  },
): Promise<GenericPanelDetailResponse> {
  const searchParams = new URLSearchParams();

  if (options?.collectionId) {
    searchParams.set("collection_id", options.collectionId);
  }

  const queryString = searchParams.toString();
  return requestJson<GenericPanelDetailResponse>(
    `/panels/generic/${encodeURIComponent(service)}/${encodeURIComponent(itemId)}${queryString ? `?${queryString}` : ""}`,
  );
}

export async function approveConfirmation(confirmationId: string): Promise<ResolveConfirmationResponse> {
  return requestJson<ResolveConfirmationResponse>(`/confirmations/${confirmationId}/approve`, {
    method: "POST",
  });
}

export async function editConfirmation(
  confirmationId: string,
  payload: EditConfirmationRequest,
): Promise<ResolveConfirmationResponse> {
  return requestJson<ResolveConfirmationResponse>(`/confirmations/${confirmationId}/edit`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export async function cancelConfirmation(confirmationId: string): Promise<ResolveConfirmationResponse> {
  return requestJson<ResolveConfirmationResponse>(`/confirmations/${confirmationId}/cancel`, {
    method: "POST",
  });
}

// Phase 7 M4.3 — answer a planner clarification by POSTing to the resume
// endpoint. Returns the planner's next assistant message (or another
// clarification card if the planner produced a chain of ambiguities).
export async function submitClarificationAnswer(
  sessionId: string,
  clarificationId: string,
  payload: ClarificationAnswerPayload,
  signal?: AbortSignal,
): Promise<ClarificationResumeResponse> {
  return requestJson<ClarificationResumeResponse>(
    `/sessions/${sessionId}/clarifications/${clarificationId}/answer`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    },
  );
}

export async function logout(): Promise<void> {
  const response = await fetch("/auth/logout", {
    method: "POST",
    credentials: "include",
  });

  if (!response.ok && response.status !== 204) {
    throw new RequestError(`Logout failed with status ${response.status}`, response.status);
  }
}

export async function deleteAccount(confirmation: string): Promise<void> {
  const response = await fetch("/auth/account/delete", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmation }),
  });

  if (!response.ok) {
    throw new RequestError("Account deletion could not be completed. Try again or contact support.", response.status);
  }
}

export async function startScopeUpgrade(scopes: string[]): Promise<void> {
  const payload = await requestJson<ScopeUpgradeResponse>("/auth/scope_upgrade", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ scopes }),
  });

  window.location.assign(payload.auth_url);
}

export function startGoogleLogin(): void {
  window.location.assign("/auth/google/login");
}

export async function submitNasaTlx(payload: NasaTlxSubmission): Promise<NasaTlxSubmission> {
  return requestJson<NasaTlxSubmission>("/evaluation/nasa-tlx", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchPreferences(): Promise<UserPreferences> {
  return requestJson<UserPreferences>("/preferences");
}

export async function updatePreferences(payload: UpdatePreferencesRequest): Promise<UserPreferences> {
  return requestJson<UserPreferences>("/preferences", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchMemory(): Promise<MemoryListResponse> {
  return requestJson<MemoryListResponse>("/memory");
}

export async function upsertMemory(key: string, payload: UpsertMemoryRequest): Promise<MemoryEntry> {
  return requestJson<MemoryEntry>(`/memory/${encodeURIComponent(key)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteMemory(key: string): Promise<void> {
  const response = await fetch(`/memory/${encodeURIComponent(key)}`, {
    method: "DELETE",
    credentials: "include",
  });
  if (!response.ok && response.status !== 204) {
    throw new RequestError(`Request failed with status ${response.status}`, response.status);
  }
}

// --- Actions tab (feat/actions-tab) -----------------------------------------

export async function fetchActions(): Promise<ActionListResponse> {
  return requestJson<ActionListResponse>("/actions");
}

export async function fetchAction(actionId: string): Promise<ActionItem> {
  return requestJson<ActionItem>(`/actions/${encodeURIComponent(actionId)}`);
}

export async function updateAction(
  actionId: string,
  payload: UpdateActionRequest,
): Promise<ActionItem> {
  return requestJson<ActionItem>(`/actions/${encodeURIComponent(actionId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function startActionScan(): Promise<ActionScanStatus> {
  return requestJson<ActionScanStatus>("/actions/scan", { method: "POST" });
}

export async function fetchScanStatus(): Promise<ActionScanStatus> {
  return requestJson<ActionScanStatus>("/actions/scan/status");
}

export async function refineAction(actionId: string, instruction: string): Promise<ActionItem> {
  const res = await requestJson<{ item: ActionItem }>(`/actions/${encodeURIComponent(actionId)}/refine`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instruction }),
  });
  return res.item;
}

export async function executeAction(
  actionId: string,
  idempotencyKey: string,
): Promise<ActionExecuteResponse> {
  return requestJson<ActionExecuteResponse>(`/actions/${encodeURIComponent(actionId)}/execute`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ idempotency_key: idempotencyKey }),
  });
}

export async function fetchGmailInsight(threadId: string): Promise<GmailInsight> {
  return requestJson<GmailInsight>(`/actions/gmail-insight/${encodeURIComponent(threadId)}`);
}

export async function fetchThreadActions(threadId: string): Promise<ActionItem[]> {
  const res = await requestJson<{ items: ActionItem[] }>(
    `/actions/for-thread/${encodeURIComponent(threadId)}`,
  );
  return res.items;
}

// --- Invite-only auth & operator APIs ---------------------------------------

export function isDailyLimitError(error: unknown): boolean {
  return error instanceof RequestError && error.status === 429 && error.code === "daily_limit_reached";
}

export function extractDailyLimitResetAt(error: unknown): string | undefined {
  if (error instanceof RequestError && typeof error.detailData?.reset_at === "string") {
    return error.detailData.reset_at;
  }
  return undefined;
}

export async function fetchInviteBanner(): Promise<InviteBannerInfo> {
  return requestJson<InviteBannerInfo>("/auth/invite");
}

export async function checkUserIdAvailability(userId: string): Promise<{ available: boolean }> {
  return requestJson<{ available: boolean }>("/auth/availability", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId }),
  });
}

export async function signupWithInvite(userId: string, password: string): Promise<SignupResponse> {
  return requestJson<SignupResponse>("/auth/signup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, password, accept_terms: true }),
  });
}

export async function signinWithPassword(userId: string, password: string): Promise<SigninResponse> {
  return requestJson<SigninResponse>("/auth/signin", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, password }),
  });
}

export async function checkResetToken(token: string): Promise<{ needs_user_id: boolean }> {
  return requestJson<{ needs_user_id: boolean }>("/auth/reset/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  });
}

export async function submitPasswordReset(
  token: string,
  password: string,
  userId?: string,
): Promise<{ user_id: string }> {
  return requestJson<{ user_id: string }>("/auth/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(userId ? { token, password, user_id: userId } : { token, password }),
  });
}

export async function fetchUsage(): Promise<UsageInfo> {
  return requestJson<UsageInfo>("/auth/usage");
}

export async function fetchOperatorStats(): Promise<OperatorStats> {
  return requestJson<OperatorStats>("/operator/stats");
}

export async function fetchOperatorInvites(): Promise<OperatorInviteItem[]> {
  return requestJson<OperatorInviteItem[]>("/operator/invites");
}

export async function createOperatorInvite(
  payload: OperatorCreateInvitePayload,
): Promise<OperatorCreateInviteResponse> {
  return requestJson<OperatorCreateInviteResponse>("/operator/invites", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function revokeOperatorInvite(inviteId: string): Promise<{ status: string }> {
  return requestJson<{ status: string }>(`/operator/invites/${encodeURIComponent(inviteId)}/revoke`, {
    method: "POST",
  });
}

export async function fetchOperatorPeople(): Promise<OperatorPersonItem[]> {
  return requestJson<OperatorPersonItem[]>("/operator/people");
}

export async function manageOperatorPerson(
  accountId: string,
  action: "disable" | "enable" | "reset",
): Promise<{ disabled?: boolean; link?: string }> {
  return requestJson<{ disabled?: boolean; link?: string }>(
    `/operator/people/${encodeURIComponent(accountId)}/${action}`,
    { method: "POST" },
  );
}

export async function allowTombstoneAccount(key: string): Promise<{ allowed: boolean }> {
  return requestJson<{ allowed: boolean }>(`/operator/tombstones/${encodeURIComponent(key)}`, {
    method: "DELETE",
  });
}

export { RequestError };
