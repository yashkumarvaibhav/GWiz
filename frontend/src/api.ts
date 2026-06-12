import type {
  AuthMeResponse,
  CalendarEventDetail,
  CalendarEventListResponse,
  CalendarListResponse,
  ChatSessionSummary,
  ClarificationAnswerPayload,
  ClarificationResumeResponse,
  DriveAbout,
  DriveFileDetail,
  DriveFileListResponse,
  DriveFileSummary,
  StagedUpload,
  EditConfirmationRequest,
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
  UserPreferences,
  ViewContext,
} from "./types";

class RequestError extends Error {
  status: number;

  constructor(message: string, status: number) {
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

    try {
      const payload = await response.json();
      if (payload && typeof payload === "object" && "detail" in payload && typeof payload.detail === "string") {
        message = payload.detail;
      }
    } catch {
      const fallback = await response.text().catch(() => "");
      if (fallback.trim()) {
        message = fallback.trim();
      }
    }

    throw new RequestError(message, response.status);
  }

  return response.json() as Promise<T>;
}

export async function fetchAuthState(): Promise<AuthMeResponse> {
  return requestJson<AuthMeResponse>("/auth/me");
}

export async function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health");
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
): Promise<PostMessageResponse> {
  return requestJson<PostMessageResponse>(`/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(viewContext ? { text, view_context: viewContext } : { text }),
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

export async function fetchGenericPanelConfig(service: string): Promise<GenericPanelConfig> {
  return requestJson<GenericPanelConfig>(`/panels/generic/${encodeURIComponent(service)}/config`);
}

export async function fetchGenericPanelRows(
  service: string,
  options?: {
    collectionId?: string | null;
    query?: string;
  },
): Promise<GenericPanelListResponse> {
  const searchParams = new URLSearchParams();

  if (options?.collectionId) {
    searchParams.set("collection_id", options.collectionId);
  }

  if (options?.query?.trim()) {
    searchParams.set("query", options.query.trim());
  }

  const queryString = searchParams.toString();
  return requestJson<GenericPanelListResponse>(
    `/panels/generic/${encodeURIComponent(service)}/list${queryString ? `?${queryString}` : ""}`,
  );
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
): Promise<ClarificationResumeResponse> {
  return requestJson<ClarificationResumeResponse>(
    `/sessions/${sessionId}/clarifications/${clarificationId}/answer`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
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

export { RequestError };
