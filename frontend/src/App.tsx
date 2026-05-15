import { CSSProperties, FormEvent, KeyboardEvent, UIEvent, useEffect, useRef, useState } from "react";
import DOMPurify from "dompurify";

import {
  approveConfirmation,
  cancelConfirmation,
  createSession,
  deleteSession,
  editConfirmation,
  fetchCalendarEvent,
  fetchCalendarEvents,
  fetchDriveFile,
  fetchDriveFiles,
  fetchGenericPanelConfig,
  fetchGenericPanelDetail,
  fetchGenericPanelRows,
  fetchGmailThread,
  fetchGmailThreads,
  fetchHealth,
  fetchSession,
  fetchSessions,
  postSessionMessage,
  renameSession,
  startScopeUpgrade,
  startGoogleLogin,
} from "./api";
import { useAuthStore } from "./stores/authStore";
import type {
  CalendarEventDetail,
  CalendarEventSummary,
  ChatSessionSummary,
  ConfirmationPreview,
  DriveFileDetail,
  DriveFileSummary,
  GenericPanelColumn,
  GenericPanelCollection,
  GenericPanelConfig,
  GenericPanelRow,
  GmailThreadDetail,
  GmailThreadMessage,
  GmailThreadSummary,
  HealthResponse,
  MessageMetadata,
  ResolveConfirmationResponse,
  SessionDetailResponse,
  StoredMessage,
  ToolCallRecord,
  ViewContext,
} from "./types";


function parseMessageMetadata(value: string | null | undefined): MessageMetadata | null {
  if (!value) {
    return null;
  }
  try {
    const parsed = JSON.parse(value);
    return typeof parsed === "object" && parsed !== null ? (parsed as MessageMetadata) : null;
  } catch {
    return null;
  }
}


type SetupTone = "ready" | "pending" | "advisory";
type ConfirmationAction = "approve" | "edit" | "cancel";
type WorkspaceService = "gmail" | "calendar" | "drive" | "docs" | "sheets" | "slides" | "people" | "classroom" | "chat" | "tasks";
type GenericPanelService = "docs" | "sheets" | "slides" | "people" | "classroom" | "chat" | "tasks";
type CalendarViewMode = "agenda" | "week";

type GenericPanelState = {
  config: GenericPanelConfig | null;
  rows: GenericPanelRow[];
  collections: GenericPanelCollection[];
  activeCollectionId: string | null;
  query: string;
  activeItem: GenericPanelRow | null;
  loading: boolean;
  detailLoading: boolean;
  error: string | null;
  selectedRowIds: string[];
};


function createEmptyGenericPanelState(): GenericPanelState {
  return {
    config: null,
    rows: [],
    collections: [],
    activeCollectionId: null,
    query: "",
    activeItem: null,
    loading: false,
    detailLoading: false,
    error: null,
    selectedRowIds: [],
  };
}


function isGenericPanelService(service: WorkspaceService): service is GenericPanelService {
  return service === "docs" || service === "sheets" || service === "slides" || service === "people" || service === "classroom" || service === "chat" || service === "tasks";
}


function genericPanelServiceSingular(service: GenericPanelService): string {
  if (service === "docs") {
    return "document";
  }
  if (service === "sheets") {
    return "sheet";
  }
  if (service === "slides") {
    return "presentation";
  }
  if (service === "people") {
    return "contact";
  }
  if (service === "classroom") {
    return "course";
  }
  if (service === "chat") {
    return "space";
  }
  return "task";
}


function genericPanelNeedsDriveScope(service: GenericPanelService): boolean {
  return service === "docs" || service === "sheets" || service === "slides";
}


function SetupCard({
  label,
  detail,
  state,
  tone,
}: {
  label: string;
  detail: string;
  state: string;
  tone: SetupTone;
}) {
  return (
    <article className={`setup-card ${tone}`}>
      <div className="setup-card-header">
        <strong>{label}</strong>
        <span className="setup-state">{state}</span>
      </div>
      <p className="panel-copy">{detail}</p>
    </article>
  );
}


type ClassroomStreamPost = {
  id?: string;
  text?: string | null;
  state?: string | null;
  creation_time?: string | null;
  update_time?: string | null;
  alternate_link?: string | null;
};

type ClassroomMaterial = {
  id?: string;
  title?: string | null;
  description?: string | null;
  state?: string | null;
  creation_time?: string | null;
  alternate_link?: string | null;
};

type ClassroomSubmissionSummary = {
  id?: string;
  state?: string | null;
  late?: boolean;
  assigned_grade?: number | null;
  draft_grade?: number | null;
  alternate_link?: string | null;
  update_time?: string | null;
};

type ClassroomCourseworkItem = {
  id?: string;
  title?: string | null;
  description?: string | null;
  work_type?: string | null;
  state?: string | null;
  max_points?: number | null;
  due?: string | null;
  alternate_link?: string | null;
  submission?: ClassroomSubmissionSummary | null;
};

type ClassroomGradeSummary = {
  earned?: number | null;
  max?: number | null;
};

function formatClassroomTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString([], { month: "short", day: "numeric", year: "numeric" });
}

function ClassroomCourseDetail({ item, serviceLabel }: { item: GenericPanelRow; serviceLabel: string }) {
  const stream = (item.stream as ClassroomStreamPost[] | undefined) ?? [];
  const coursework = (item.coursework as ClassroomCourseworkItem[] | undefined) ?? [];
  const materials = (item.materials as ClassroomMaterial[] | undefined) ?? [];
  const gradeSummary = (item.grade_summary as ClassroomGradeSummary | undefined) ?? {};
  const courseLink = typeof item.alternate_link === "string" ? item.alternate_link : null;
  const description = typeof item.description === "string" ? item.description : null;
  const section = typeof item.section === "string" ? item.section : null;
  const room = typeof item.room === "string" ? item.room : null;
  const ownerId = typeof item.owner_id === "string" ? item.owner_id : null;
  const courseState = typeof item.state === "string" ? item.state : null;
  const courseName = typeof item.name === "string" ? item.name : serviceLabel;

  return (
    <div className="reader-scroll-shell">
      <div className="drive-detail-meta">
        {section ? <p>Section: {section}</p> : null}
        {room ? <p>Room: {room}</p> : null}
        {courseState ? <p>State: {courseState}</p> : null}
        {ownerId ? <p>Owner ID: {ownerId}</p> : null}
      </div>

      {courseLink ? (
        <div className="calendar-link-row">
          <a className="secondary-button calendar-link-button" href={courseLink} rel="noreferrer noopener" target="_blank">
            Open {courseName} in Classroom
          </a>
        </div>
      ) : null}

      {description ? (
        <section className="calendar-detail-section">
          <h4>About this course</h4>
          <p className="calendar-description">{description}</p>
        </section>
      ) : null}

      {gradeSummary.max != null && gradeSummary.max > 0 ? (
        <section className="calendar-detail-section">
          <h4>My grade summary</h4>
          <p className="calendar-description">
            <strong>{gradeSummary.earned ?? 0}</strong> / {gradeSummary.max} points across graded assignments
            {gradeSummary.max > 0
              ? ` (${Math.round(((gradeSummary.earned ?? 0) / gradeSummary.max) * 1000) / 10}%)`
              : null}
          </p>
        </section>
      ) : null}

      <section className="calendar-detail-section">
        <h4>Classwork ({coursework.length})</h4>
        {coursework.length === 0 ? (
          <p className="calendar-description">No assignments published yet.</p>
        ) : (
          <div className="calendar-attendee-list">
            {coursework.map((work) => {
              const submission = work.submission;
              const graded = submission?.assigned_grade ?? submission?.draft_grade;
              const stateLabel = submission?.state ?? (work.state ?? "—");
              return (
                <div className="calendar-attendee-row" key={work.id ?? work.title ?? Math.random()}>
                  <div className="calendar-attendee-copy">
                    <strong className="calendar-attendee-name">
                      {work.alternate_link ? (
                        <a href={work.alternate_link} rel="noreferrer noopener" target="_blank">{work.title ?? "Untitled"}</a>
                      ) : (
                        work.title ?? "Untitled"
                      )}
                    </strong>
                    <span className="calendar-attendee-email">
                      {work.work_type ?? "ASSIGNMENT"} · Due {formatClassroomTimestamp(work.due)}
                      {work.max_points != null ? ` · Max ${work.max_points}` : ""}
                    </span>
                  </div>
                  <span className="scope-pill">
                    {graded != null ? `${graded}${work.max_points != null ? ` / ${work.max_points}` : ""}` : stateLabel}
                    {submission?.late ? " · LATE" : ""}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="calendar-detail-section">
        <h4>Stream ({stream.length})</h4>
        {stream.length === 0 ? (
          <p className="calendar-description">No announcements yet.</p>
        ) : (
          <div className="calendar-attendee-list">
            {stream.map((post) => (
              <div className="calendar-attendee-row" key={post.id ?? Math.random()}>
                <div className="calendar-attendee-copy">
                  <strong className="calendar-attendee-name">{formatClassroomTimestamp(post.creation_time)}</strong>
                  <span className="calendar-attendee-email">{post.text ?? "(no text)"}</span>
                </div>
                {post.alternate_link ? (
                  <a className="scope-pill" href={post.alternate_link} rel="noreferrer noopener" target="_blank">Open</a>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </section>

      {materials.length > 0 ? (
        <section className="calendar-detail-section">
          <h4>Materials ({materials.length})</h4>
          <div className="calendar-attendee-list">
            {materials.map((material) => (
              <div className="calendar-attendee-row" key={material.id ?? Math.random()}>
                <div className="calendar-attendee-copy">
                  <strong className="calendar-attendee-name">
                    {material.alternate_link ? (
                      <a href={material.alternate_link} rel="noreferrer noopener" target="_blank">{material.title ?? "Untitled material"}</a>
                    ) : (
                      material.title ?? "Untitled material"
                    )}
                  </strong>
                  {material.description ? <span className="calendar-attendee-email">{material.description}</span> : null}
                </div>
                {material.state ? <span className="scope-pill">{material.state}</span> : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}


function buildConfirmationDraft(preview: ConfirmationPreview | null | undefined) {
  return {
    to: (preview?.to ?? []).join(", "),
    subject: preview?.subject ?? "",
    body: preview?.body ?? preview?.body_preview ?? "",
  };
}


function splitRecipients(value: string): string[] {
  return value
    .split(",")
    .map((recipient) => recipient.trim())
    .filter(Boolean);
}


function editableConfirmationPayload(
  draft: { to: string; subject: string; body: string },
  editableFields: string[],
) {
  const payload: { to?: string[]; subject?: string; body?: string } = {};

  if (editableFields.includes("to")) {
    payload.to = splitRecipients(draft.to);
  }

  if (editableFields.includes("subject")) {
    payload.subject = draft.subject;
  }

  if (editableFields.includes("body")) {
    payload.body = draft.body;
  }

  return payload;
}


function formatSessionTimestamp(value: string): string {
  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return "Updated recently";
  }

  return timestamp.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function formatGmailTimestamp(value: string | null | undefined, mode: "list" | "detail" = "list"): string {
  if (!value) {
    return "";
  }

  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return value;
  }

  return timestamp.toLocaleString([], mode === "list"
    ? {
        month: "short",
        day: "numeric",
      }
    : {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
}

function truncateText(value: string, limit: number): string {
  const normalized = value.trim();
  if (normalized.length <= limit) {
    return normalized;
  }
  return normalized.slice(0, limit - 3).trimEnd() + "...";
}

function sanitizeEmailUrl(value: string | null, kind: "src" | "href"): string | null {
  if (!value) {
    return null;
  }

  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }

  if (trimmed.startsWith("#")) {
    return trimmed;
  }

  const normalized = trimmed.startsWith("//") ? `https:${trimmed}` : trimmed;
  const lowercase = normalized.toLowerCase();
  const allowedPrefixes = kind === "src"
    ? ["http://", "https://", "data:"]
    : ["http://", "https://", "mailto:", "tel:"];

  return allowedPrefixes.some((prefix) => lowercase.startsWith(prefix)) ? normalized : null;
}

function sanitizeEmailHtml(value: string): string {
  const sanitized = DOMPurify.sanitize(value, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ["script", "style", "link", "meta", "base", "form", "input", "button", "textarea", "select", "option"],
  });

  const parser = new DOMParser();
  const documentRoot = parser.parseFromString(sanitized, "text/html");

  documentRoot.querySelectorAll<HTMLElement>("[src]").forEach((element) => {
    const sanitizedUrl = sanitizeEmailUrl(element.getAttribute("src"), "src");
    if (sanitizedUrl) {
      element.setAttribute("src", sanitizedUrl);
      return;
    }

    element.removeAttribute("src");
  });

  documentRoot.querySelectorAll<HTMLAnchorElement>("a[href]").forEach((element) => {
    const sanitizedUrl = sanitizeEmailUrl(element.getAttribute("href"), "href");
    if (sanitizedUrl) {
      element.setAttribute("href", sanitizedUrl);
      element.setAttribute("target", "_blank");
      element.setAttribute("rel", "noreferrer noopener");
      return;
    }

    element.removeAttribute("href");
  });

  documentRoot.querySelectorAll<HTMLImageElement>("img").forEach((element) => {
    element.removeAttribute("width");
    element.removeAttribute("height");
    element.setAttribute("loading", "lazy");
  });

  return documentRoot.body.innerHTML;
}

function buildThreadSelectionItem(thread: GmailThreadSummary, detail?: GmailThreadDetail): Record<string, unknown> {
  return {
    kind: "gmail.thread",
    id: thread.id,
    subject: detail?.subject ?? thread.subject,
    sender: thread.sender,
    snippet: detail?.snippet ?? thread.snippet,
    date: thread.date,
    message_count: detail?.message_count ?? thread.message_count,
    participants: detail?.participants ?? thread.participants,
    messages: detail
      ? detail.messages.slice(-3).map((message) => ({
          id: message.id,
          sender: message.sender,
          date: message.date,
          snippet: truncateText(message.snippet, 180),
          body: truncateText(message.body || message.snippet, 600),
        }))
      : undefined,
  };
}

function buildMessageSelectionItem(thread: GmailThreadDetail, message: GmailThreadMessage): Record<string, unknown> {
  return {
    kind: "gmail.message",
    id: message.id,
    thread_id: thread.id,
    subject: message.subject ?? thread.subject,
    sender: message.sender,
    from: message.sender,
    to: message.to,
    date: message.date,
    snippet: truncateText(message.snippet, 220),
    body: truncateText(message.body || message.snippet, 1200),
  };
}

function isIsoDateOnly(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(value);
}

function parseCalendarBoundary(value: string | null | undefined, isAllDay: boolean): Date | null {
  if (!value) {
    return null;
  }

  const parsed = new Date(isAllDay && isIsoDateOnly(value) ? `${value}T00:00:00` : value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function startOfLocalDay(value: Date): Date {
  const nextValue = new Date(value);
  nextValue.setHours(0, 0, 0, 0);
  return nextValue;
}

function shiftCalendarAnchor(anchorIso: string, days: number): string {
  const anchor = new Date(anchorIso);
  const nextValue = startOfLocalDay(Number.isNaN(anchor.getTime()) ? new Date() : anchor);
  nextValue.setDate(nextValue.getDate() + days);
  return nextValue.toISOString();
}

function getCalendarRangeForView(anchorIso: string, view: CalendarViewMode): { start: string; end: string } {
  const anchor = new Date(anchorIso);
  const start = startOfLocalDay(Number.isNaN(anchor.getTime()) ? new Date() : anchor);

  if (view === "week") {
    const dayOffset = (start.getDay() + 6) % 7;
    start.setDate(start.getDate() - dayOffset);
  }

  const end = new Date(start);
  end.setDate(end.getDate() + 7);
  return {
    start: start.toISOString(),
    end: end.toISOString(),
  };
}

function formatCalendarRangeLabel(startIso: string, endIso: string, view: CalendarViewMode): string {
  const start = new Date(startIso);
  const end = new Date(endIso);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
    return view === "week" ? "This week" : "Next 7 days";
  }

  const inclusiveEnd = new Date(end);
  inclusiveEnd.setDate(inclusiveEnd.getDate() - 1);

  if (view === "week") {
    return `Week of ${start.toLocaleDateString([], { month: "short", day: "numeric" })}`;
  }

  if (start.getMonth() === inclusiveEnd.getMonth()) {
    return `${start.toLocaleDateString([], { month: "short", day: "numeric" })} - ${inclusiveEnd.toLocaleDateString([], { day: "numeric" })}`;
  }

  return `${start.toLocaleDateString([], { month: "short", day: "numeric" })} - ${inclusiveEnd.toLocaleDateString([], { month: "short", day: "numeric" })}`;
}

function formatCalendarEventDate(
  start: string,
  end: string | null | undefined,
  isAllDay: boolean,
  mode: "list" | "detail" = "list",
): string {
  const startDate = parseCalendarBoundary(start, isAllDay);
  if (!startDate) {
    return "";
  }

  if (isAllDay) {
    const rawEndDate = parseCalendarBoundary(end, true);
    const endDate = rawEndDate ? new Date(rawEndDate) : null;
    if (endDate) {
      endDate.setDate(endDate.getDate() - 1);
    }

    const sameDay = !endDate || startDate.toDateString() === endDate.toDateString();
    if (sameDay) {
      return startDate.toLocaleDateString([], {
        weekday: mode === "detail" ? "long" : "short",
        month: "short",
        day: "numeric",
      });
    }

    return `${startDate.toLocaleDateString([], { month: "short", day: "numeric" })} - ${endDate?.toLocaleDateString([], { month: "short", day: "numeric" })}`;
  }

  const startLabel = startDate.toLocaleString([], mode === "detail"
    ? {
        weekday: "long",
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      }
    : {
        weekday: "short",
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
  const endDate = parseCalendarBoundary(end, false);
  if (!endDate) {
    return startLabel;
  }

  return `${startLabel} - ${endDate.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}

function formatDriveTimestamp(value: string | null | undefined): string {
  if (!value) {
    return "Updated recently";
  }

  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return value;
  }

  return timestamp.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function formatDriveFileSize(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "";
  }

  const units = ["B", "KB", "MB", "GB", "TB"];
  let size = value;
  let unitIndex = 0;
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex += 1;
  }

  const rounded = size >= 10 || unitIndex === 0 ? Math.round(size) : Math.round(size * 10) / 10;
  return `${rounded} ${units[unitIndex]}`;
}

function driveMimeLabel(mimeType: string, isFolder: boolean): string {
  if (isFolder) {
    return "Folder";
  }

  if (mimeType === "application/vnd.google-apps.document") {
    return "Google Doc";
  }
  if (mimeType === "application/vnd.google-apps.spreadsheet") {
    return "Google Sheet";
  }
  if (mimeType === "application/vnd.google-apps.presentation") {
    return "Google Slides";
  }
  if (mimeType === "application/pdf") {
    return "PDF";
  }
  if (mimeType.startsWith("image/")) {
    return "Image";
  }
  if (mimeType.startsWith("video/")) {
    return "Video";
  }
  if (mimeType.startsWith("audio/")) {
    return "Audio";
  }

  const suffix = mimeType.split("/").pop();
  return suffix ? suffix.replace(/[-+.]/g, " ") : mimeType || "File";
}

