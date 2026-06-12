import { ChangeEvent, CSSProperties, FormEvent, KeyboardEvent, UIEvent, useEffect, useRef, useState } from "react";
import DOMPurify from "dompurify";
import {
  Archive,
  ArrowLeft,
  ArrowUp,
  Ban,
  BookOpen,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Clock,
  Cloud,
  Copy,
  Download,
  ExternalLink,
  Eye,
  File,
  FileText,
  Film,
  Folder,
  FolderInput,
  FolderPlus,
  Forward,
  Gauge,
  HardDrive,
  Home,
  Image,
  Inbox,
  Info,
  Layers,
  LayoutGrid,
  Link2,
  List,
  Mail,
  MailOpen,
  MoreHorizontal,
  MoreVertical,
  Music,
  Paperclip,
  PanelLeft,
  PanelRightClose,
  PanelRightOpen,
  Pencil,
  Plus,
  Presentation,
  Reply,
  RotateCw,
  Search,
  Send,
  Sparkles,
  Star,
  Table2,
  Tag,
  Trash2,
  Upload,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import type { DriveCollection } from "./api";

import {
  approveConfirmation,
  cancelConfirmation,
  createSession,
  deleteSession,
  editConfirmation,
  fetchCalendarEvent,
  fetchCalendarEvents,
  createDriveFolder,
  deleteStagedUpload,
  fetchDriveAbout,
  fetchDriveFile,
  fetchDriveFiles,
  setDriveFileTrashed,
  stageUpload,
  uploadDriveFile,
  fetchGenericPanelConfig,
  fetchGenericPanelDetail,
  fetchGenericPanelRows,
  fetchGmailThread,
  fetchGmailThreads,
  fetchHealth,
  gmailAttachmentUrl,
  modifyGmailThread,
  trashGmailThread,
  fetchSession,
  fetchSessions,
  postSessionMessage,
  renameSession,
  startScopeUpgrade,
  startGoogleLogin,
  submitClarificationAnswer,
} from "./api";
import { ClarificationCard } from "./components/ClarificationCard";
import { GmailCompose, type GmailComposeDraft } from "./components/GmailCompose";
import { StructuredBlocksRenderer } from "./components/StructuredBlocksRenderer";
import { DismissibleBanner } from "./components/DismissibleBanner";
import { LandingPage } from "./components/landing/LandingPage";
import { MarkdownMessage } from "./components/MarkdownMessage";
import { NasaTlxModal } from "./components/NasaTlxModal";
import { SettingsPanel } from "./components/SettingsPanel";
import { ThinkingIndicator } from "./components/ThinkingIndicator";
import { VoiceDictation } from "./components/VoiceDictation";
import { useAuthStore } from "./stores/authStore";
import type {
  CalendarEventDetail,
  CalendarEventSummary,
  ChatSessionSummary,
  ConfirmationPreview,
  DriveFileDetail,
  DriveAbout,
  DriveFileSummary,
  StagedUpload,
  GmailAttachment,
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

function createOptimisticUserMessage(content: string): StoredMessage {
  const randomId = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

  return {
    id: `optimistic-user-${randomId}`,
    role: "user",
    content,
    ts: new Date().toISOString(),
  };
}

function messageElementId(messageId: string): string {
  return `message-${messageId}`;
}


type ConfirmationAction = "approve" | "edit" | "cancel";
type WorkspaceService = "gmail" | "calendar" | "drive" | "docs" | "sheets" | "slides" | "people" | "classroom" | "chat" | "tasks";
type GenericPanelService = "docs" | "sheets" | "slides" | "people" | "classroom" | "chat" | "tasks";
type CalendarViewMode = "agenda" | "week";
type ScrollTarget = {
  element: Element;
  listenerTarget: Element | Window;
};

const CHAT_BOTTOM_THRESHOLD_PX = 96;

type GenericPanelState = {
  config: GenericPanelConfig | null;
  rows: GenericPanelRow[];
  collections: GenericPanelCollection[];
  activeCollectionId: string | null;
  query: string;
  activeItem: GenericPanelRow | null;
  // HALLUCINATION_MITIGATION_PLAN.md §5 B4 + post-PR-3 review fix:
  // ISO8601 timestamp captured when activeItem was last refreshed. Used
  // by buildViewContext to assemble the panel_snapshot so the backend's
  // _extract_fresh_panel_snapshot can decide whether to trust the
  // snapshot under PANEL_SNAPSHOT_MAX_AGE_SECONDS (default 30s).
  activeItemFetchedAt: string | null;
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
    activeItemFetchedAt: null,
    loading: false,
    detailLoading: false,
    error: null,
    selectedRowIds: [],
  };
}

function isScrollableY(element: Element): boolean {
  const style = window.getComputedStyle(element);
  if (style.overflowY !== "auto" && style.overflowY !== "scroll") {
    return false;
  }
  return element.scrollHeight > element.clientHeight;
}

function resolveTranscriptScrollTarget(anchor: HTMLElement): ScrollTarget {
  let current = anchor.parentElement;
  while (current) {
    if (isScrollableY(current)) {
      return { element: current, listenerTarget: current };
    }
    current = current.parentElement;
  }

  return {
    element: document.scrollingElement ?? document.documentElement,
    listenerTarget: window,
  };
}

function isNearScrollBottom(element: Element): boolean {
  return element.scrollTop + element.clientHeight >= element.scrollHeight - CHAT_BOTTOM_THRESHOLD_PX;
}


function isGenericPanelService(service: WorkspaceService): service is GenericPanelService {
  // Classroom has its own native shell now (cl-*); it stays in the
  // GenericPanelService TYPE so the selection/snapshot builders keep
  // accepting it, but it no longer routes through the generic panel.
  return service === "docs" || service === "sheets" || service === "slides" || service === "people" || service === "chat" || service === "tasks";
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


type ClassroomAttachment = {
  kind: "drive" | "form" | "youtube" | "link";
  title: string;
  link?: string | null;
  thumbnail?: string | null;
};

type ClassroomStreamPost = {
  id?: string;
  text?: string | null;
  state?: string | null;
  creation_time?: string | null;
  update_time?: string | null;
  alternate_link?: string | null;
  creator_user_id?: string | null;
  attachments?: ClassroomAttachment[] | null;
};

type ClassroomPerson = {
  user_id?: string | null;
  name?: string | null;
  email?: string | null;
  photo_url?: string | null;
};

type ClassroomMaterial = {
  id?: string;
  title?: string | null;
  description?: string | null;
  state?: string | null;
  creation_time?: string | null;
  alternate_link?: string | null;
  attachments?: ClassroomAttachment[] | null;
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
  attachments?: ClassroomAttachment[] | null;
};

type ClassroomGradeSummary = {
  earned?: number | null;
  max?: number | null;
};

const CLASSROOM_BANNER_COLORS = ["#3fada8", "#359a95", "#2f7e7a", "#52958f", "#4d4d4d", "#5f7a78"];

function classroomBannerColor(value: string): string {
  let hash = 0;
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 31 + value.charCodeAt(index)) | 0;
  }
  return CLASSROOM_BANNER_COLORS[Math.abs(hash) % CLASSROOM_BANNER_COLORS.length];
}

function formatClassroomTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString([], { month: "short", day: "numeric", year: "numeric" });
}

function classroomAttachmentIcon(kind: string) {
  switch (kind) {
    case "form":
      return <ClipboardList aria-hidden="true" size={15} />;
    case "youtube":
      return <Film aria-hidden="true" size={15} />;
    case "link":
      return <Link2 aria-hidden="true" size={15} />;
    default:
      return <FileText aria-hidden="true" size={15} />;
  }
}

// Renders Classroom post/assignment attachments as cards, like the chips the
// real Classroom shows under a post (Drive files, Forms, links, videos).
function ClassroomAttachmentCards({ attachments }: { attachments?: ClassroomAttachment[] | null }) {
  if (!attachments || attachments.length === 0) {
    return null;
  }
  return (
    <div className="cl-attachments">
      {attachments.map((attachment, index) => {
        const inner = (
          <>
            <span className="cl-attachment-icon">{classroomAttachmentIcon(attachment.kind)}</span>
            <span className="cl-attachment-text">
              <span className="cl-attachment-title">{attachment.title}</span>
              <span className="cl-attachment-kind">{attachment.kind}</span>
            </span>
          </>
        );
        return attachment.link ? (
          <a
            className="cl-attachment"
            href={attachment.link}
            key={`${attachment.title}-${index}`}
            rel="noreferrer noopener"
            target="_blank"
          >
            {inner}
          </a>
        ) : (
          <span className="cl-attachment" key={`${attachment.title}-${index}`}>
            {inner}
          </span>
        );
      })}
    </div>
  );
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

function quoteEmailBody(value: string): string {
  return truncateText(value, 2000)
    .split("\n")
    .map((line) => `> ${line}`)
    .join("\n");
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

  if (kind === "src") {
    // Same-origin attachment bytes served by our backend. Validate against
    // the browser's own URL normalization (which also folds ".." and "%2e"
    // dot-segments), then anchor the resolved path to exactly the
    // attachment endpoint shape — email HTML must not be able to point
    // <img> at any other authenticated endpoint on this origin.
    if (normalized.startsWith("/")) {
      try {
        const resolved = new URL(normalized, window.location.origin);
        if (
          resolved.origin === window.location.origin &&
          /^\/panels\/gmail\/messages\/[^/]+\/attachments\/[^/]+$/.test(resolved.pathname)
        ) {
          return resolved.pathname + resolved.search;
        }
      } catch {
        return null;
      }
      return null;
    }

    // data: URIs are confined to raster images — SVG can carry scripts.
    if (lowercase.startsWith("data:")) {
      return lowercase.startsWith("data:image/") && !lowercase.startsWith("data:image/svg") ? normalized : null;
    }

    return ["http://", "https://"].some((prefix) => lowercase.startsWith(prefix)) ? normalized : null;
  }

  const allowedPrefixes = ["http://", "https://", "mailto:", "tel:"];
  return allowedPrefixes.some((prefix) => lowercase.startsWith(prefix)) ? normalized : null;
}

// DOMPurify's default URI policy rejects data: URLs, which silently stripped
// inline images before sanitizeEmailUrl ever saw them. Extend the default
// regexp with data:; the per-attribute pass above still confines data: to
// img/src usage.
const EMAIL_URI_REGEXP = /^(?:(?:(?:f|ht)tps?|mailto|tel|data):|[^a-z]|[a-z+.-]+(?:[^a-z+.\-:]|$))/i;

function sanitizeEmailHtml(value: string): string {
  const sanitized = DOMPurify.sanitize(value, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ["script", "style", "link", "meta", "base", "form", "input", "button", "textarea", "select", "option"],
    // URL-bearing attributes the per-attribute pass below doesn't cover:
    // srcset/poster would otherwise carry URLs around the src/href policy.
    FORBID_ATTR: ["srcset", "poster"],
    ALLOWED_URI_REGEXP: EMAIL_URI_REGEXP,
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

const DRIVE_COLLECTIONS: Array<{ id: DriveCollection; label: string; icon: typeof HardDrive }> = [
  { id: "home", label: "Home", icon: Home },
  { id: "my-drive", label: "My Drive", icon: HardDrive },
  { id: "shared", label: "Shared with me", icon: Users },
  { id: "recent", label: "Recent", icon: Clock },
  { id: "starred", label: "Starred", icon: Star },
  { id: "trash", label: "Trash", icon: Trash2 },
];

const DRIVE_TYPE_FILTERS: Array<{ id: string; label: string }> = [
  { id: "folder", label: "Folders" },
  { id: "document", label: "Documents" },
  { id: "spreadsheet", label: "Spreadsheets" },
  { id: "presentation", label: "Presentations" },
  { id: "pdf", label: "PDFs" },
  { id: "image", label: "Images" },
  { id: "video", label: "Videos" },
  { id: "audio", label: "Audio" },
];

function driveTypeGroup(file: DriveFileSummary): string {
  if (file.is_folder) {
    return "folder";
  }
  const mime = file.mime_type;
  if (mime === "application/vnd.google-apps.document") return "document";
  if (mime === "application/vnd.google-apps.spreadsheet") return "spreadsheet";
  if (mime === "application/vnd.google-apps.presentation") return "presentation";
  if (mime === "application/pdf") return "pdf";
  if (mime.startsWith("image/")) return "image";
  if (mime.startsWith("video/")) return "video";
  if (mime.startsWith("audio/")) return "audio";
  return "other";
}

function DriveFileTypeIcon({ isFolder, mimeType }: { isFolder: boolean; mimeType: string }) {
  if (isFolder) {
    return <Folder aria-hidden="true" className="dr-file-icon dr-icon-folder" size={18} />;
  }

  let Icon = File;
  if (mimeType === "application/vnd.google-apps.document" || mimeType === "application/pdf") {
    Icon = FileText;
  } else if (mimeType === "application/vnd.google-apps.spreadsheet") {
    Icon = Table2;
  } else if (mimeType === "application/vnd.google-apps.presentation") {
    Icon = Presentation;
  } else if (mimeType.startsWith("image/")) {
    Icon = Image;
  } else if (mimeType.startsWith("video/")) {
    Icon = Film;
  } else if (mimeType.startsWith("audio/")) {
    Icon = Music;
  }
  return <Icon aria-hidden="true" className="dr-file-icon dr-icon-file" size={18} />;
}

function buildCalendarEventSelectionItem(event: CalendarEventDetail): Record<string, unknown> {
  return {
    kind: "calendar.event",
    id: event.id,
    calendar_id: event.calendar_id,
    title: event.title,
    start: event.start,
    end: event.end,
    is_all_day: event.is_all_day,
    location: event.location,
    description: truncateText(event.description, 600),
    attendee_count: event.attendee_count,
    attendees: event.attendees.slice(0, 6).map((attendee) => ({
      name: attendee.name,
      email: attendee.email,
      response_status: attendee.response_status,
    })),
    hangout_link: event.hangout_link,
    recurrence: event.recurrence,
  };
}

function buildDriveFileSelectionItem(file: DriveFileSummary | DriveFileDetail): Record<string, unknown> {
  return {
    kind: "drive.file",
    id: file.id,
    name: file.name,
    mime_type: file.mime_type,
    modified_time: file.modified_time,
    size_bytes: file.size_bytes,
    owner_name: file.owner_name,
    owner_email: file.owner_email,
    is_folder: file.is_folder,
    shared: file.shared,
    starred: file.starred,
    parent_ids: file.parent_ids,
    preview_link: file.preview_link,
    web_view_link: file.web_view_link,
  };
}

function genericPanelString(item: GenericPanelRow, key: string): string | null {
  const value = item[key];
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number") {
    return String(value);
  }
  return null;
}

function genericPanelBoolean(item: GenericPanelRow, key: string): boolean {
  return item[key] === true;
}

function formatGenericPanelDate(value: string | null | undefined): string {
  if (!value) {
    return "No date";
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

function formatGenericPanelValue(
  column: GenericPanelColumn | null | undefined,
  item: GenericPanelRow | null | undefined,
): string | null {
  if (!column || !item) {
    return null;
  }

  const value = genericPanelString(item, column.key);
  if (!value) {
    return null;
  }

  return column.format === "date" ? formatGenericPanelDate(value) : value;
}

function buildTaskSelectionItem(task: GenericPanelRow): Record<string, unknown> {
  return {
    kind: "tasks.task",
    id: task.id,
    title: genericPanelString(task, "title"),
    status: genericPanelString(task, "status"),
    due: genericPanelString(task, "due"),
    updated: genericPanelString(task, "updated"),
    notes: genericPanelString(task, "notes"),
    tasklist_id: genericPanelString(task, "tasklist_id"),
    tasklist_title: genericPanelString(task, "tasklist_title"),
    completed: genericPanelString(task, "completed"),
    assignment_surface: genericPanelString(task, "assignment_surface"),
    assignment_link: genericPanelString(task, "assignment_link"),
    web_view_link: genericPanelString(task, "web_view_link"),
  };
}

function buildGenericPanelSelectionItem(service: GenericPanelService, item: GenericPanelRow): Record<string, unknown> {
  if (service === "tasks") {
    return buildTaskSelectionItem(item);
  }

  if (service === "people") {
    return {
      kind: "people.person",
      id: item.id,
      resource_name: genericPanelString(item, "resource_name"),
      name: genericPanelString(item, "name"),
      email: genericPanelString(item, "email"),
      organization: genericPanelString(item, "organization"),
      phone: genericPanelString(item, "phone"),
    };
  }

  if (service === "classroom") {
    return {
      kind: "classroom.course",
      id: item.id,
      name: genericPanelString(item, "name"),
      section: genericPanelString(item, "section"),
      state: genericPanelString(item, "state"),
      owner_id: genericPanelString(item, "owner_id"),
      alternate_link: genericPanelString(item, "alternate_link"),
    };
  }

  if (service === "chat") {
    return {
      kind: "chat.space",
      id: item.id,
      resource_name: genericPanelString(item, "resource_name"),
      display_name: genericPanelString(item, "display_name"),
      space_type: genericPanelString(item, "space_type"),
      history_state: genericPanelString(item, "history_state"),
      space_uri: genericPanelString(item, "space_uri"),
    };
  }

  return {
    kind: `${service}.file`,
    id: item.id,
    title: genericPanelString(item, "title"),
    mime_type: genericPanelString(item, "mime_type"),
    modified: genericPanelString(item, "modified"),
    owner: genericPanelString(item, "owner"),
    web_view_link: genericPanelString(item, "web_view_link"),
    preview_link: genericPanelString(item, "preview_link"),
  };
}

function genericPanelCollectionId(service: GenericPanelService, item: GenericPanelRow): string | null {
  if (service === "tasks") {
    return genericPanelString(item, "tasklist_id");
  }

  return null;
}

function groupCalendarEventsByDay(events: CalendarEventSummary[]): Array<{ key: string; label: string; events: CalendarEventSummary[] }> {
  const groups = new Map<string, { key: string; label: string; events: CalendarEventSummary[] }>();

  for (const event of events) {
    const start = parseCalendarBoundary(event.start, event.is_all_day);
    const key = start ? start.toDateString() : event.start;
    const label = start
      ? start.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })
      : event.start;
    const existingGroup = groups.get(key);
    if (existingGroup) {
      existingGroup.events.push(event);
      continue;
    }

    groups.set(key, { key, label, events: [event] });
  }

  return Array.from(groups.values());
}

const SESSION_PAGE_SIZE = 20;
const GMAIL_PAGE_SIZE = 50;
const MAIL_GOOGLE_SCOPE = "https://mail.google.com/";
const GMAIL_MODIFY_SCOPE = "https://www.googleapis.com/auth/gmail.modify";
const CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar";
const CALENDAR_READ_SCOPE = "https://www.googleapis.com/auth/calendar.readonly";
const DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file";
const DRIVE_FULL_SCOPE = "https://www.googleapis.com/auth/drive";
const CONTACTS_SCOPE = "https://www.googleapis.com/auth/contacts";
const CONTACTS_READ_SCOPE = "https://www.googleapis.com/auth/contacts.readonly";
const CLASSROOM_COURSES_SCOPE = "https://www.googleapis.com/auth/classroom.courses";
const CLASSROOM_TEACHER_SCOPES = [
  "https://www.googleapis.com/auth/classroom.coursework.students",
  "https://www.googleapis.com/auth/classroom.rosters",
  "https://www.googleapis.com/auth/classroom.student-submissions.students.readonly",
  "https://www.googleapis.com/auth/classroom.profile.emails",
  "https://www.googleapis.com/auth/classroom.profile.photos",
];
const CHAT_SPACES_SCOPE = "https://www.googleapis.com/auth/chat.spaces";
const TASKS_SCOPE = "https://www.googleapis.com/auth/tasks";
const SCOPE_ALIAS_GROUPS: string[][] = [
  ["email", "https://www.googleapis.com/auth/userinfo.email"],
  ["profile", "https://www.googleapis.com/auth/userinfo.profile"],
];
const SCOPE_ALIASES: Record<string, string[]> = SCOPE_ALIAS_GROUPS.reduce<Record<string, string[]>>((acc, group) => {
  for (const scope of group) {
    acc[scope] = group;
  }
  return acc;
}, {});
function isScopeGranted(scope: string, grantedScopes: string[]): boolean {
  const aliases = SCOPE_ALIASES[scope] ?? [scope];
  return aliases.some((alias) => grantedScopes.includes(alias));
}
const WORKSPACE_SERVICES = [
  { id: "gmail", label: "Gmail" },
  { id: "calendar", label: "Calendar" },
  { id: "drive", label: "Drive" },
  { id: "docs", label: "Docs" },
  { id: "sheets", label: "Sheets" },
  { id: "slides", label: "Slides" },
  { id: "people", label: "People" },
  { id: "classroom", label: "Classroom" },
  { id: "chat", label: "Chat" },
  { id: "tasks", label: "Tasks" },
] as const;
const GMAIL_MAILBOXES = [
  { labelId: "INBOX", label: "Inbox" },
  { labelId: "STARRED", label: "Starred" },
  { labelId: "IMPORTANT", label: "Important" },
  { labelId: "SENT", label: "Sent" },
  { labelId: "DRAFT", label: "Drafts" },
  { labelId: "UNREAD", label: "Unread" },
  { labelId: "", label: "All mail" },
  { labelId: "SPAM", label: "Spam" },
  { labelId: "TRASH", label: "Trash" },
] as const;

const GMAIL_MAILBOX_ICONS: Record<string, typeof Inbox> = {
  INBOX: Inbox,
  STARRED: Star,
  IMPORTANT: Tag,
  SENT: Send,
  DRAFT: FileText,
  UNREAD: MailOpen,
  "": Layers,
  SPAM: Ban,
  TRASH: Trash2,
};

// Gmail shows the display name only in list rows and "Name <email>" in the
// reader; headers arrive as either `Name <email>` or a bare address.
function parseSenderParts(value: string): { name: string; email: string | null } {
  const match = /^\s*"?([^"<]*)"?\s*<([^>]+)>\s*$/.exec(value);
  if (match) {
    const email = match[2].trim();
    const name = match[1].trim();
    return { name: name || email.split("@")[0] || email, email };
  }

  const trimmed = value.trim();
  if (trimmed.includes("@") && !trimmed.includes(" ")) {
    return { name: trimmed.split("@")[0] || trimmed, email: trimmed };
  }
  return { name: trimmed || "Unknown sender", email: null };
}

// Avatar tints stay inside the app palette (teal family + inks) instead of
// Gmail's multicolour set, per the panel's "our colors, Gmail looks" rule.
const GMAIL_AVATAR_COLORS = ["#3fada8", "#359a95", "#2f7e7a", "#52958f", "#5f7a78", "#666666"];

function gmailAvatarColor(value: string): string {
  let hash = 0;
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 31 + value.charCodeAt(index)) | 0;
  }
  return GMAIL_AVATAR_COLORS[Math.abs(hash) % GMAIL_AVATAR_COLORS.length];
}

// Gmail-style list dates: time for today, "Jun 5" within the year,
// otherwise include the year.
function formatGmailRowDate(value: string | null | undefined): string {
  if (!value) {
    return "";
  }

  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return value;
  }

  const now = new Date();
  if (timestamp.toDateString() === now.toDateString()) {
    return timestamp.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }
  if (timestamp.getFullYear() === now.getFullYear()) {
    return timestamp.toLocaleDateString([], { month: "short", day: "numeric" });
  }
  return timestamp.toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" });
}

const CHAT_ROUTE_PREFIX = "/chat";

function chatPathForSession(sessionId: string): string {
  return `${CHAT_ROUTE_PREFIX}/${encodeURIComponent(sessionId)}`;
}

function sessionIdFromPath(pathname: string): string | null {
  const match = /^\/chat\/([^/]+)\/?$/.exec(pathname);
  if (!match) {
    return null;
  }

  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

function syncSessionPath(sessionId: string, mode: "push" | "replace" = "push"): void {
  const nextPath = chatPathForSession(sessionId);
  if (window.location.pathname === nextPath) {
    return;
  }

  if (mode === "replace") {
    window.history.replaceState(null, "", nextPath);
    return;
  }

  window.history.pushState(null, "", nextPath);
}

function mergeSessionPages(
  currentSessions: ChatSessionSummary[],
  incomingSessions: ChatSessionSummary[],
): ChatSessionSummary[] {
  const seen = new Set(currentSessions.map((session) => session.id));
  return [...currentSessions, ...incomingSessions.filter((session) => !seen.has(session.id))];
}


export default function App() {
  const [activeSession, setActiveSession] = useState<SessionDetailResponse | null>(null);
  const [activeService, setActiveService] = useState<WorkspaceService>("gmail");
  const [activeCalendarEvent, setActiveCalendarEvent] = useState<CalendarEventDetail | null>(null);
  const [activeDriveFile, setActiveDriveFile] = useState<DriveFileDetail | null>(null);
  const [activeThread, setActiveThread] = useState<GmailThreadDetail | null>(null);
  const [calendarAnchorDate, setCalendarAnchorDate] = useState<string>(() => startOfLocalDay(new Date()).toISOString());
  const [calendarDetailLoading, setCalendarDetailLoading] = useState(false);
  const [calendarError, setCalendarError] = useState<string | null>(null);
  const [calendarEvents, setCalendarEvents] = useState<CalendarEventSummary[]>([]);
  const [calendarLoading, setCalendarLoading] = useState(false);
  const [calendarView, setCalendarView] = useState<CalendarViewMode>("agenda");
  const [chatBootstrapping, setChatBootstrapping] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  // Phase 7 M4.3: clarification submit errors are scoped to the card that
  // produced them so a later/session-switched card does not inherit stale text.
  const [clarificationError, setClarificationError] = useState<{
    sessionId: string;
    clarificationId: string;
    message: string;
  } | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const [confirmationBusy, setConfirmationBusy] = useState<ConfirmationAction | null>(null);
  const [destructiveConfirmed, setDestructiveConfirmed] = useState(false);
  const [confirmationDraft, setConfirmationDraft] = useState({ to: "", subject: "", body: "" });
  const [conversationsCollapsed, setConversationsCollapsed] = useState(false);
  const [pendingSearchFocus, setPendingSearchFocus] = useState(false);
  const [sessionSearch, setSessionSearch] = useState("");
  const [draft, setDraft] = useState("");
  const [driveDetailLoading, setDriveDetailLoading] = useState(false);
  const [driveError, setDriveError] = useState<string | null>(null);
  const [driveFiles, setDriveFiles] = useState<DriveFileSummary[]>([]);
  const [driveFolderTrail, setDriveFolderTrail] = useState<Array<{ id: string | null; name: string }>>([
    { id: null, name: "My Drive" },
  ]);
  const [driveLoading, setDriveLoading] = useState(false);
  const [driveQuery, setDriveQuery] = useState("");
  const [driveCollection, setDriveCollection] = useState<DriveCollection>("home");
  const [driveView, setDriveView] = useState<"list" | "grid">("list");
  const [driveAbout, setDriveAbout] = useState<DriveAbout | null>(null);
  const [driveHomeFolders, setDriveHomeFolders] = useState<DriveFileSummary[]>([]);
  const [drivePreviewId, setDrivePreviewId] = useState<string | null>(null);
  const [driveTitleMenuOpen, setDriveTitleMenuOpen] = useState(false);
  const [driveBusy, setDriveBusy] = useState<string | null>(null);
  const [driveRefreshNonce, setDriveRefreshNonce] = useState(0);
  const [driveNewFolderOpen, setDriveNewFolderOpen] = useState(false);
  const [driveNewFolderName, setDriveNewFolderName] = useState("Untitled folder");
  const driveFileInputRef = useRef<HTMLInputElement | null>(null);
  const [clCourses, setClCourses] = useState<GenericPanelRow[]>([]);
  const [clCoursesLoading, setClCoursesLoading] = useState(false);
  const [clActiveCourse, setClActiveCourse] = useState<GenericPanelRow | null>(null);
  const [clDetailLoading, setClDetailLoading] = useState(false);
  const [clDetailFetchedAt, setClDetailFetchedAt] = useState<string | null>(null);
  const [clTab, setClTab] = useState<"stream" | "classwork" | "people">("stream");
  const [clExpandedWorkId, setClExpandedWorkId] = useState<string | null>(null);
  const [clShowArchived, setClShowArchived] = useState(false);
  const [clError, setClError] = useState<string | null>(null);
  const [driveSortKey, setDriveSortKey] = useState<"name" | "modified" | "size">("name");
  const [driveSortDir, setDriveSortDir] = useState<"asc" | "desc">("asc");
  const [driveTypeFilter, setDriveTypeFilter] = useState<string | null>(null);
  const [driveDetailsOpen, setDriveDetailsOpen] = useState(true);
  const [driveTypeMenuOpen, setDriveTypeMenuOpen] = useState(false);
  const [driveNewMenuOpen, setDriveNewMenuOpen] = useState(false);
  const [driveRowMenuId, setDriveRowMenuId] = useState<string | null>(null);
  const error = useAuthStore((state) => state.error);
  const [gmailError, setGmailError] = useState<string | null>(null);
  const [gmailLabelId, setGmailLabelId] = useState<string>("INBOX");
  const [gmailSearchDraft, setGmailSearchDraft] = useState("");
  const [gmailSearchQuery, setGmailSearchQuery] = useState("");
  const [gmailRefreshNonce, setGmailRefreshNonce] = useState(0);
  const [gmailPageHistory, setGmailPageHistory] = useState<Array<string | null>>([]);
  const [gmailCurrentPageToken, setGmailCurrentPageToken] = useState<string | null>(null);
  const [gmailLoading, setGmailLoading] = useState(false);
  const [gmailLoadingMore, setGmailLoadingMore] = useState(false);
  const [gmailNextPageToken, setGmailNextPageToken] = useState<string | null>(null);
  const [gmailThreads, setGmailThreads] = useState<GmailThreadSummary[]>([]);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  // NASA-TLX prompt: set to a task id to open the workload-rating modal.
  const [tlxPrompt, setTlxPrompt] = useState<{ taskId: string } | null>(null);
  // Gmail compose card (docked bottom-right, like Gmail). The nonce keys the
  // component so reopening always starts from the given prefill.
  const [composeDraft, setComposeDraft] = useState<GmailComposeDraft | null>(null);
  const [composeNonce, setComposeNonce] = useState(0);
  const [gmailSnackbar, setGmailSnackbar] = useState<string | null>(null);
  const [gmailActionBusy, setGmailActionBusy] = useState(false);
  const [chatActionsMenuOpen, setChatActionsMenuOpen] = useState(false);
  const [rowMenuOpenId, setRowMenuOpenId] = useState<string | null>(null);
  const [rowRenameId, setRowRenameId] = useState<string | null>(null);
  const [rowRenameDraft, setRowRenameDraft] = useState("");
  const [rowDeleteConfirmId, setRowDeleteConfirmId] = useState<string | null>(null);
  const [dismissedBanners, setDismissedBanners] = useState<Set<string>>(() => new Set());
  const dismissBanner = (key: string) =>
    setDismissedBanners((prev) => {
      if (prev.has(key)) return prev;
      const next = new Set(prev);
      next.add(key);
      return next;
    });
  const recommendedScopes = useAuthStore((state) => state.recommendedScopes);
  const refresh = useAuthStore((state) => state.refresh);
  const grantedScopes = useAuthStore((state) => state.scopes);
  const [selectedDriveFileIds, setSelectedDriveFileIds] = useState<string[]>([]);
  const [selectedMessageId, setSelectedMessageId] = useState<string | null>(null);
  const [selectedThreadIds, setSelectedThreadIds] = useState<string[]>([]);
  const [genericPanel, setGenericPanel] = useState<GenericPanelState>(() => createEmptyGenericPanelState());
  const [sessionActionBusy, setSessionActionBusy] = useState<"delete" | "rename" | null>(null);
  const [sessionDeleteConfirming, setSessionDeleteConfirming] = useState(false);
  const [sessionRenameOpen, setSessionRenameOpen] = useState(false);
  const [sessionTitleDraft, setSessionTitleDraft] = useState("");
  const [sessionsHasMore, setSessionsHasMore] = useState(false);
  const [sessionsLoadingMore, setSessionsLoadingMore] = useState(false);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const signOut = useAuthStore((state) => state.signOut);
  const [scopeUpgradeBusy, setScopeUpgradeBusy] = useState(false);
  const status = useAuthStore((state) => state.status);
  const [servicePaneWidth, setServicePaneWidth] = useState(760);
  const [servicePaneCollapsed, setServicePaneCollapsed] = useState(false);
  const [serviceResizeState, setServiceResizeState] = useState<{ startX: number; startWidth: number } | null>(null);
  const [threadLoading, setThreadLoading] = useState(false);
  const [threadMetaExpanded, setThreadMetaExpanded] = useState(false);
  const user = useAuthStore((state) => state.user);
  const [expandedMessageIds, setExpandedMessageIds] = useState<string[]>([]);
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const workspaceColumnsRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const composerFileInputRef = useRef<HTMLInputElement | null>(null);
  const [composerAttachments, setComposerAttachments] = useState<StagedUpload[]>([]);
  const [composerUploadBusy, setComposerUploadBusy] = useState(false);
  const railSearchRef = useRef<HTMLInputElement | null>(null);
  const chatActionsMenuRef = useRef<HTMLDivElement | null>(null);
  const chatActionsTriggerRef = useRef<HTMLButtonElement | null>(null);
  const transcriptBottomAnchorRef = useRef<HTMLDivElement | null>(null);
  const threadOpenSeqRef = useRef(0);
  // Stale-while-revalidate plumbing for the Gmail panel: keep the visible
  // rows while a same-mailbox fetch runs, force ?refresh=1 only from the
  // Refresh button, and serve recently opened threads from memory.
  const gmailListKeyRef = useRef("");
  const gmailForceRefreshRef = useRef(false);
  const gmailThreadCacheRef = useRef(new Map<string, { detail: GmailThreadDetail; fetchedAt: number }>());
  const stickToBottomRef = useRef(true);
  const pendingAssistantScrollIdRef = useRef<string | null>(null);
  const suppressNextBottomScrollRef = useRef(false);
  // Assistant messages that arrived during this view of the session get a
  // one-shot reveal animation; history rendered on session load does not.
  const revealMessageIdsRef = useRef(new Set<string>());
  const activeGenericPanelService = isGenericPanelService(activeService) ? activeService : null;

  // Chat-actions (···) menu: close on outside click / Escape, with listeners attached
  // only while the menu is open (avoid leaking document listeners).
  // Strip OAuth redirect params (?login=success, ?auth_error=...) from the URL
  // on first render so they don't persist across navigation.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.has("login") || params.has("auth_error")) {
      params.delete("login");
      params.delete("auth_error");
      const newSearch = params.toString();
      window.history.replaceState(
        null,
        "",
        newSearch ? `${window.location.pathname}?${newSearch}` : window.location.pathname,
      );
    }
  }, []);

  useEffect(() => {
    if (!chatActionsMenuOpen) {
      return undefined;
    }
    const handleMouseDown = (event: MouseEvent) => {
      if (chatActionsMenuRef.current && !chatActionsMenuRef.current.contains(event.target as Node)) {
        setChatActionsMenuOpen(false);
      }
    };
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setChatActionsMenuOpen(false);
        chatActionsTriggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [chatActionsMenuOpen]);

  // Reset the menus when switching conversations.
  useEffect(() => {
    setChatActionsMenuOpen(false);
    setRowMenuOpenId(null);
    setRowRenameId(null);
    setRowDeleteConfirmId(null);
  }, [activeSession?.session.id]);

  // Per-row conversation menu: close on outside click / Escape, listeners only while open.
  useEffect(() => {
    if (!rowMenuOpenId) {
      return undefined;
    }
    const handleMouseDown = (event: MouseEvent) => {
      const target = event.target as Element | null;
      if (!target?.closest?.(".session-row-menu-wrap")) {
        setRowMenuOpenId(null);
        setRowDeleteConfirmId(null);
      }
    };
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setRowMenuOpenId(null);
        setRowDeleteConfirmId(null);
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [rowMenuOpenId]);

  // When the collapsed-rail search icon expands the sidebar, the search input only mounts
  // after the expand render, so focus it on the next frame once expanded.
  useEffect(() => {
    if (!conversationsCollapsed && pendingSearchFocus) {
      const frame = requestAnimationFrame(() => railSearchRef.current?.focus());
      setPendingSearchFocus(false);
      return () => cancelAnimationFrame(frame);
    }
    return undefined;
  }, [conversationsCollapsed, pendingSearchFocus]);

  // Default the service pane collapsed on narrow viewports (open on desktop). Runs once on
  // mount so it sets the initial state without fighting later manual toggles.
  useEffect(() => {
    if (typeof window !== "undefined" && window.innerWidth < 1024) {
      setServicePaneCollapsed(true);
    }
  }, []);

  // Auto-grow the composer textarea from a min height up to a capped max, then scroll.
  // Runs on every draft change so programmatic updates (voice, starter chips) resize too.
  useEffect(() => {
    const node = composerRef.current;
    if (!node) {
      return;
    }
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 200)}px`;
  }, [draft]);

  // Gmail-style snackbar auto-dismiss ("Message sent", "2 conversations archived", …).
  useEffect(() => {
    if (!gmailSnackbar) {
      return undefined;
    }
    const timer = setTimeout(() => setGmailSnackbar(null), 4000);
    return () => clearTimeout(timer);
  }, [gmailSnackbar]);

  const starterPrompts = user
    ? [
        "show me unread emails from this week",
        "show my calendar this week",
        "show the files I changed recently in Drive",
        "summarize the thread about internship",
        `draft an email to ${user.email} saying I will be there tomorrow.`,
      ]
    : [
        "show me unread emails from this week",
        "show my calendar this week",
        "show the files I changed recently in Drive",
        "summarize the thread about internship",
      ];

  const greetingHour = new Date().getHours();
  const greetingTime =
    greetingHour < 12 ? "Good morning" : greetingHour < 18 ? "Good afternoon" : "Good evening";
  const greetingName = (user?.name ?? "").trim().split(/\s+/)[0];
  const greeting = greetingName ? `${greetingTime}, ${greetingName}` : greetingTime;

  useEffect(() => {
    let isDisposed = false;

    void refresh();

    void (async () => {
      try {
        const payload = await fetchHealth();

        if (!isDisposed) {
          setHealth(payload);
          setHealthError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setHealthError(requestError instanceof Error ? requestError.message : "Unable to reach the backend.");
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [refresh]);

  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated") {
      setActiveCalendarEvent(null);
      setActiveDriveFile(null);
      setActiveSession(null);
      setActiveService("gmail");
      setCalendarAnchorDate(startOfLocalDay(new Date()).toISOString());
      setCalendarDetailLoading(false);
      setCalendarError(null);
      setCalendarEvents([]);
      setCalendarLoading(false);
      setCalendarView("agenda");
      setDriveDetailLoading(false);
      setDriveError(null);
      setDriveFiles([]);
      setDriveFolderTrail([{ id: null, name: "My Drive" }]);
      setDriveLoading(false);
      setDriveQuery("");
      setSessions([]);
      setSessionsHasMore(false);
      setSessionsLoadingMore(false);
      setChatError(null);
      setConfirmationBusy(null);
      setConfirmationDraft({ to: "", subject: "", body: "" });
      setDraft("");
      setSelectedDriveFileIds([]);
      setGenericPanel(createEmptyGenericPanelState());
      return () => {
        isDisposed = true;
      };
    }

    setChatBootstrapping(true);

    void (async () => {
      try {
        let sessionList = await fetchSessions(SESSION_PAGE_SIZE, 0);
        const routedSessionId = sessionIdFromPath(window.location.pathname);
        let selectedSession = sessionList[0];

        if (routedSessionId) {
          const routedSession = sessionList.find((session) => session.id === routedSessionId);
          if (routedSession) {
            selectedSession = routedSession;
          } else {
            try {
              const routedDetail = await fetchSession(routedSessionId);
              sessionList = mergeSessionPages([routedDetail.session], sessionList);

              if (!isDisposed) {
                setSessions(sessionList);
                setSessionsHasMore(sessionList.length === SESSION_PAGE_SIZE);
                setActiveSession(routedDetail);
                syncSessionPath(routedDetail.session.id, "replace");
                setChatError(null);
              }
              return;
            } catch {
              selectedSession = sessionList[0];
            }
          }
        }

        if (!selectedSession) {
          selectedSession = await createSession("Inbox review");
          sessionList = [selectedSession];
        }

        const detail = await fetchSession(selectedSession.id);

        if (!isDisposed) {
          setSessions(sessionList);
          setSessionsHasMore(sessionList.length === SESSION_PAGE_SIZE);
          setActiveSession(detail);
          syncSessionPath(detail.session.id, "replace");
          setChatError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setChatError(requestError instanceof Error ? requestError.message : "Unable to load chat sessions.");
        }
      } finally {
        if (!isDisposed) {
          setChatBootstrapping(false);
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [status]);

  useEffect(() => {
    if (status !== "authenticated") {
      return undefined;
    }

    const handlePopState = () => {
      const routedSessionId = sessionIdFromPath(window.location.pathname);
      if (routedSessionId === activeSession?.session.id) {
        return;
      }

      setChatBootstrapping(true);
      void (async () => {
        try {
          let nextSummary = routedSessionId
            ? sessions.find((session) => session.id === routedSessionId) ?? null
            : sessions[0] ?? null;

          if (!nextSummary && routedSessionId) {
            const routedDetail = await fetchSession(routedSessionId);
            if (routedDetail) {
              setSessions((currentSessions) => {
                const remaining = currentSessions.filter((session) => session.id !== routedDetail.session.id);
                return [routedDetail.session, ...remaining];
              });
              setActiveSession(routedDetail);
              setChatError(null);
              return;
            }
          }

          if (!nextSummary) {
            nextSummary = await createSession("Inbox review");
            setSessions([nextSummary]);
          }

          const detail = await fetchSession(nextSummary.id);
          setActiveSession(detail);
          syncSessionPath(detail.session.id, "replace");
          setChatError(null);
        } catch (requestError) {
          setChatError(requestError instanceof Error ? requestError.message : "Unable to open the selected conversation.");
        } finally {
          setChatBootstrapping(false);
        }
      })();
    };

    window.addEventListener("popstate", handlePopState);
    return () => {
      window.removeEventListener("popstate", handlePopState);
    };
  }, [activeSession?.session.id, sessions, status]);

  useEffect(() => {
    if (!serviceResizeState) {
      return undefined;
    }

    const handleMouseMove = (event: MouseEvent) => {
      const container = workspaceColumnsRef.current;
      if (!container) {
        return;
      }

      const conversationWidth = conversationsCollapsed ? 60 : 260;
      const splitterWidth = 12;
      const minServiceWidth = 500;
      const minChatWidth = 300;
      const maxServiceWidth = Math.max(
        minServiceWidth,
        container.clientWidth - conversationWidth - splitterWidth - minChatWidth,
      );
      const nextWidth = Math.min(
        maxServiceWidth,
        Math.max(minServiceWidth, serviceResizeState.startWidth + (serviceResizeState.startX - event.clientX)),
      );
      setServicePaneWidth(nextWidth);
    };

    const handleMouseUp = () => {
      setServiceResizeState(null);
    };

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [conversationsCollapsed, serviceResizeState]);

  useEffect(() => {
    const container = workspaceColumnsRef.current;
    if (!container) {
      return;
    }

    // While the service pane is collapsed it has no grid track, so skip clamping and
    // preserve the last open width for restore-on-expand.
    if (servicePaneCollapsed) {
      return;
    }

    const conversationWidth = conversationsCollapsed ? 60 : 260;
    const splitterWidth = 12;
    const minServiceWidth = 500;
    const minChatWidth = 300;
    const maxServiceWidth = Math.max(
      minServiceWidth,
      container.clientWidth - conversationWidth - splitterWidth - minChatWidth,
    );
    if (servicePaneWidth > maxServiceWidth) {
      setServicePaneWidth(maxServiceWidth);
    }
  }, [conversationsCollapsed, servicePaneCollapsed, servicePaneWidth]);

  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated") {
      setActiveThread(null);
      setGmailError(null);
      setGmailLabelId("INBOX");
      setGmailSearchDraft("");
      setGmailSearchQuery("");
      setGmailPageHistory([]);
      setGmailCurrentPageToken(null);
      setGmailLoading(false);
      setGmailLoadingMore(false);
      setGmailNextPageToken(null);
      setGmailThreads([]);
      setSelectedMessageId(null);
      setSelectedThreadIds([]);
      setThreadLoading(false);
      setThreadMetaExpanded(false);
      setExpandedMessageIds([]);
      gmailListKeyRef.current = "";
      gmailForceRefreshRef.current = false;
      gmailThreadCacheRef.current.clear();
      setComposeDraft(null);
      setGmailSnackbar(null);
      return () => {
        isDisposed = true;
      };
    }

    if (activeService !== "gmail") {
      return () => {
        isDisposed = true;
      };
    }

    // Keep the current rows visible while reloading the same mailbox (page
    // turns, refresh) — only a different label/search means a different
    // dataset that must not linger on screen.
    const listKey = `${gmailLabelId}|${gmailSearchQuery}`;
    if (gmailListKeyRef.current !== listKey) {
      gmailListKeyRef.current = listKey;
      setGmailThreads([]);
      setGmailNextPageToken(null);
    }
    const forceRefresh = gmailForceRefreshRef.current;
    gmailForceRefreshRef.current = false;

    setActiveThread(null);
    setSelectedMessageId(null);
    setSelectedThreadIds([]);
    setThreadMetaExpanded(false);
    setExpandedMessageIds([]);
    setGmailLoading(true);

    void (async () => {
      try {
        // Gmail search spans all mail (no label filter) just like the real
        // client; label browsing applies only when no query is active.
        const threadPage = await fetchGmailThreads(
          GMAIL_PAGE_SIZE,
          gmailCurrentPageToken,
          gmailSearchQuery ? "" : gmailLabelId,
          gmailSearchQuery || undefined,
          forceRefresh,
        );

        if (!isDisposed) {
          setGmailThreads(threadPage.threads);
          setGmailNextPageToken(threadPage.next_page_token ?? null);
          setSelectedMessageId(null);
          setSelectedThreadIds([]);
          setThreadMetaExpanded(false);
          setExpandedMessageIds([]);
          setGmailError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setGmailError(requestError instanceof Error ? requestError.message : "Unable to load Gmail threads.");
        }
      } finally {
        if (!isDisposed) {
          setGmailLoading(false);
          setGmailLoadingMore(false);
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [activeService, gmailCurrentPageToken, gmailLabelId, gmailRefreshNonce, gmailSearchQuery, status]);

  const calendarRange = getCalendarRangeForView(calendarAnchorDate, calendarView);

  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated") {
      return () => {
        isDisposed = true;
      };
    }

    if (activeService !== "calendar") {
      return () => {
        isDisposed = true;
      };
    }

    setCalendarLoading(true);
    setCalendarDetailLoading(true);
    setActiveCalendarEvent(null);

    void (async () => {
      try {
        const payload = await fetchCalendarEvents(calendarRange.start, calendarRange.end);
        const firstEventId = payload.events[0]?.id;
        const detail = firstEventId ? await fetchCalendarEvent(firstEventId, payload.calendar_id) : null;

        if (!isDisposed) {
          setCalendarEvents(payload.events);
          setActiveCalendarEvent(detail);
          setCalendarError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setCalendarError(requestError instanceof Error ? requestError.message : "Unable to load Calendar events.");
        }
      } finally {
        if (!isDisposed) {
          setCalendarLoading(false);
          setCalendarDetailLoading(false);
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [activeService, calendarRange.end, calendarRange.start, status]);

  const currentDriveFolderId = driveFolderTrail[driveFolderTrail.length - 1]?.id ?? null;

  useEffect(() => {
    let isDisposed = false;
    const hasDrivePanelAccess = grantedScopes.includes(DRIVE_FULL_SCOPE);

    if (status !== "authenticated") {
      setActiveDriveFile(null);
      setDriveDetailLoading(false);
      setDriveError(null);
      setDriveFiles([]);
      setDriveLoading(false);
      setSelectedDriveFileIds([]);
      return () => {
        isDisposed = true;
      };
    }

    if (activeService !== "drive") {
      return () => {
        isDisposed = true;
      };
    }

    if (!hasDrivePanelAccess) {
      setActiveDriveFile(null);
      setDriveDetailLoading(false);
      setDriveError(null);
      setDriveFiles([]);
      setDriveLoading(false);
      setSelectedDriveFileIds([]);
      return () => {
        isDisposed = true;
      };
    }

    setDriveLoading(true);
    setDriveDetailLoading(true);
    setActiveDriveFile(null);
    setSelectedDriveFileIds([]);

    void (async () => {
      try {
        // Home mirrors drive.google.com: suggested folders from the My Drive
        // root next to the most recent files.
        if (driveCollection === "home") {
          const [rootPayload, recentPayload] = await Promise.all([
            fetchDriveFiles(null, driveQuery || undefined, 40, undefined, "my-drive"),
            fetchDriveFiles(null, driveQuery || undefined, 30, undefined, "recent"),
          ]);
          const preferredFile = recentPayload.files[0] ?? null;
          const detail = preferredFile ? await fetchDriveFile(preferredFile.id) : null;
          if (!isDisposed) {
            setDriveHomeFolders(rootPayload.files.filter((file) => file.is_folder).slice(0, 10));
            setDriveFiles(recentPayload.files);
            setActiveDriveFile(detail);
            setDriveError(null);
          }
          return;
        }

        const payload = await fetchDriveFiles(currentDriveFolderId, driveQuery || undefined, 80, undefined, driveCollection);
        const preferredFile = payload.files.find((file) => !file.is_folder) ?? payload.files[0] ?? null;
        const detail = preferredFile ? await fetchDriveFile(preferredFile.id) : null;

        if (!isDisposed) {
          setDriveFiles(payload.files);
          setActiveDriveFile(detail);
          setDriveError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setDriveError(requestError instanceof Error ? requestError.message : "Unable to load Drive files.");
        }
      } finally {
        if (!isDisposed) {
          setDriveLoading(false);
          setDriveDetailLoading(false);
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [activeService, currentDriveFolderId, driveCollection, driveQuery, driveRefreshNonce, grantedScopes, status]);

  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated") {
      setGenericPanel(createEmptyGenericPanelState());
      return () => {
        isDisposed = true;
      };
    }

    if (!activeGenericPanelService) {
      return () => {
        isDisposed = true;
      };
    }

    const hasGenericPanelAccess = activeGenericPanelService === "tasks"
      ? grantedScopes.includes(TASKS_SCOPE)
      : activeGenericPanelService === "people"
        ? grantedScopes.includes(CONTACTS_SCOPE) || grantedScopes.includes(CONTACTS_READ_SCOPE)
      : activeGenericPanelService === "classroom"
        ? grantedScopes.includes(CLASSROOM_COURSES_SCOPE)
      : activeGenericPanelService === "chat"
        ? grantedScopes.includes(CHAT_SPACES_SCOPE)
      : genericPanelNeedsDriveScope(activeGenericPanelService)
        ? grantedScopes.includes(DRIVE_FULL_SCOPE)
        : false;

    if (!hasGenericPanelAccess) {
      setGenericPanel((current) => ({
        ...createEmptyGenericPanelState(),
        query: current.query,
      }));
      return () => {
        isDisposed = true;
      };
    }

    setGenericPanel((current) => ({
      ...current,
      loading: true,
      detailLoading: true,
      activeItem: null,
      error: null,
      selectedRowIds: [],
    }));

    void (async () => {
      try {
        const [config, listing] = await Promise.all([
          fetchGenericPanelConfig(activeGenericPanelService),
          fetchGenericPanelRows(activeGenericPanelService, {
            collectionId: genericPanel.activeCollectionId,
            query: genericPanel.query || undefined,
          }),
        ]);
        const activeCollectionId = listing.active_collection_id ?? null;
        const firstRow = listing.rows[0] ?? null;
        const detailCollectionId = firstRow
          ? genericPanelCollectionId(activeGenericPanelService, firstRow) ?? activeCollectionId
          : null;
        const detail = firstRow
          ? await fetchGenericPanelDetail(activeGenericPanelService, firstRow.id, { collectionId: detailCollectionId })
          : null;

        if (!isDisposed) {
          setGenericPanel((current) => ({
            ...current,
            config,
            rows: listing.rows,
            collections: listing.collections,
            activeCollectionId,
            activeItem: detail?.item ?? null,
            activeItemFetchedAt: detail?.item ? new Date().toISOString() : null,
            loading: false,
            detailLoading: false,
            error: null,
            selectedRowIds: [],
          }));
        }
      } catch (requestError) {
        if (!isDisposed) {
          setGenericPanel((current) => ({
            ...current,
            loading: false,
            detailLoading: false,
            error: requestError instanceof Error ? requestError.message : `Unable to load ${activeGenericPanelService}.`,
          }));
        }
      } finally {
        if (!isDisposed) {
          setGenericPanel((current) => ({
            ...current,
            loading: false,
            detailLoading: false,
          }));
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [activeGenericPanelService, genericPanel.activeCollectionId, genericPanel.query, grantedScopes, status]);

  const pendingConfirmation = activeSession?.pending_confirmation ?? null;
  const confirmationEditableFields = pendingConfirmation?.preview.editable_fields ?? [];
  const isEditableConfirmation = confirmationEditableFields.length > 0;
  const confirmationSupportsRecipients = confirmationEditableFields.includes("to");
  const confirmationSupportsSubject = confirmationEditableFields.includes("subject");
  const confirmationSupportsBody = confirmationEditableFields.includes("body");
  const confirmationRecipients = splitRecipients(confirmationDraft.to);
  const confirmationCanSubmit = !isEditableConfirmation || (
    (!confirmationSupportsRecipients || confirmationRecipients.length > 0) &&
    (!confirmationSupportsSubject || confirmationDraft.subject.trim().length > 0) &&
    (!confirmationSupportsBody || confirmationDraft.body.trim().length > 0)
  );

  useEffect(() => {
    setConfirmationDraft(buildConfirmationDraft(pendingConfirmation?.preview));
    setDestructiveConfirmed(false);
  }, [pendingConfirmation?.id]);

  useEffect(() => {
    stickToBottomRef.current = true;
    pendingAssistantScrollIdRef.current = null;
    suppressNextBottomScrollRef.current = false;
    revealMessageIdsRef.current = new Set<string>();
    const frame = requestAnimationFrame(() => {
      transcriptBottomAnchorRef.current?.scrollIntoView({ block: "end" });
    });
    return () => cancelAnimationFrame(frame);
  }, [activeSession?.session.id]);

  useEffect(() => {
    const anchor = transcriptBottomAnchorRef.current;
    if (!anchor) {
      return undefined;
    }

    let cleanupScrollListener: () => void = () => {};
    let resizeFrame: number | null = null;

    const bindScrollListener = () => {
      const target = resolveTranscriptScrollTarget(anchor);
      const handleScroll = () => {
        stickToBottomRef.current = isNearScrollBottom(target.element);
      };
      target.listenerTarget.addEventListener("scroll", handleScroll, { passive: true });
      cleanupScrollListener = () => target.listenerTarget.removeEventListener("scroll", handleScroll);
    };

    bindScrollListener();

    const handleResize = () => {
      cleanupScrollListener();
      bindScrollListener();
      if (stickToBottomRef.current) {
        if (resizeFrame !== null) {
          cancelAnimationFrame(resizeFrame);
        }
        resizeFrame = requestAnimationFrame(() => {
          transcriptBottomAnchorRef.current?.scrollIntoView({ block: "end" });
        });
      }
    };

    window.addEventListener("resize", handleResize);
    return () => {
      cleanupScrollListener();
      window.removeEventListener("resize", handleResize);
      if (resizeFrame !== null) {
        cancelAnimationFrame(resizeFrame);
      }
    };
  }, [activeSession?.session.id, activeSession?.messages.length]);

  useEffect(() => {
    if (!stickToBottomRef.current) {
      return undefined;
    }
    const frame = requestAnimationFrame(() => {
      const assistantMessageId = pendingAssistantScrollIdRef.current;
      if (assistantMessageId) {
        document.getElementById(messageElementId(assistantMessageId))?.scrollIntoView({ block: "start" });
        pendingAssistantScrollIdRef.current = null;
        suppressNextBottomScrollRef.current = true;
        return;
      }

      if (suppressNextBottomScrollRef.current && !chatBusy) {
        suppressNextBottomScrollRef.current = false;
        return;
      }

      transcriptBottomAnchorRef.current?.scrollIntoView({ block: "end" });
    });
    return () => cancelAnimationFrame(frame);
  }, [activeSession?.session.id, activeSession?.messages.length, chatBusy, Boolean(pendingConfirmation)]);

  useEffect(() => {
    setSessionTitleDraft(activeSession?.session.title ?? "");
    setSessionRenameOpen(false);
    setSessionDeleteConfirming(false);
    setClarificationError(null);
  }, [activeSession?.session.id, activeSession?.session.title]);

  const followTranscriptProgress = () => {
    stickToBottomRef.current = true;
    suppressNextBottomScrollRef.current = false;
    requestAnimationFrame(() => {
      transcriptBottomAnchorRef.current?.scrollIntoView({ block: "end" });
    });
  };

  const query = new URLSearchParams(window.location.search);
  const banner = query.get("auth_error")
    ? "Google sign-in could not be completed. Please try again."
    : "";
  const authStatusLabel =
    status === "loading" ? "Checking access" : status === "authenticated" ? "Connected" : "Ready for sign-in";
  const oauthConfigured = health?.setup.oauth_configured ?? false;
  const gwsAvailable = health?.gws.available ?? false;
  const gwsConfiguredPath = health?.gws.configured_path ?? "";
  const demoMode = health?.demo_mode ?? false;

  const syncSessionSummary = (session: ChatSessionSummary) => {
    setSessions((currentSessions) => {
      const remaining = currentSessions.filter((item) => item.id !== session.id);
      return [session, ...remaining];
    });
  };

  const activateSession = (
    detail: SessionDetailResponse,
    historyMode: "push" | "replace" | "none" = "push",
  ) => {
    syncSessionSummary(detail.session);
    setActiveSession(detail);
    if (historyMode !== "none") {
      syncSessionPath(detail.session.id, historyMode);
    }
  };

  const applyConfirmationResolution = (response: ResolveConfirmationResponse) => {
    syncSessionSummary(response.session);
    setActiveSession((currentSession) => {
      if (!currentSession || currentSession.session.id !== response.session.id) {
        return currentSession;
      }

      // Bug 2 follow-up: append the action-receipt assistant messages
      // returned in additional_messages alongside the primary
      // assistant_message. They record what was actually sent (recipient,
      // subject, body, and any edit diff).
      const newMessages = [
        response.assistant_message,
        ...(response.additional_messages ?? []),
      ];
      for (const newMessage of newMessages) {
        revealMessageIdsRef.current.add(newMessage.id);
      }
      return {
        session: response.session,
        messages: [...currentSession.messages, ...newMessages],
        tool_calls: [...currentSession.tool_calls, ...response.tool_calls],
        pending_confirmation: response.pending_confirmation ?? null,
      };
    });

    // FEATURE_CHECKLIST.md "Auto-triggering NASA-TLX study modal on task
    // completion": a resolved confirmation with no follow-up pending
    // confirmation marks the end of a reviewed task.
    if (!response.pending_confirmation) {
      setTlxPrompt({ taskId: `confirmation:${response.confirmation.id}` });
    }
  };

  const renameCurrentSession = async () => {
    if (!activeSession) {
      return;
    }

    const nextTitle = sessionTitleDraft.trim();
    if (!nextTitle) {
      return;
    }

    setSessionActionBusy("rename");
    try {
      const updatedSession = await renameSession(activeSession.session.id, nextTitle);
      syncSessionSummary(updatedSession);
      setActiveSession((currentSession) => {
        if (!currentSession || currentSession.session.id !== updatedSession.id) {
          return currentSession;
        }

        return {
          ...currentSession,
          session: updatedSession,
        };
      });
      setSessionRenameOpen(false);
      setChatError(null);
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to rename the conversation.");
    } finally {
      setSessionActionBusy(null);
    }
  };

  const deleteCurrentSession = async () => {
    if (!activeSession) {
      return;
    }

    const deletingSessionId = activeSession.session.id;
    setSessionActionBusy("delete");
    try {
      await deleteSession(deletingSessionId);
      const remainingSessions = sessions.filter((session) => session.id !== deletingSessionId);
      setSessions(remainingSessions);
      setSessionDeleteConfirming(false);
      setChatError(null);

      if (remainingSessions[0]) {
        const nextDetail = await fetchSession(remainingSessions[0].id);
        activateSession(nextDetail, "replace");
      } else {
        const session = await createSession("New conversation");
        const detail = await fetchSession(session.id);
        setSessions([session]);
        activateSession(detail, "replace");
      }
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to delete the conversation.");
    } finally {
      setSessionActionBusy(null);
    }
  };

  const openSession = async (sessionId: string) => {
    setChatBootstrapping(true);
    try {
      const detail = await fetchSession(sessionId);
      activateSession(detail);
      setChatError(null);
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to open the selected conversation.");
    } finally {
      setChatBootstrapping(false);
    }
  };

  // Id-based rename/delete for the per-row and title menus (operate on any session, not
  // just the active one).
  const renameSessionById = async (sessionId: string, nextTitleRaw: string) => {
    const nextTitle = nextTitleRaw.trim();
    if (!nextTitle) {
      setRowRenameId(null);
      return;
    }
    try {
      const updatedSession = await renameSession(sessionId, nextTitle);
      syncSessionSummary(updatedSession);
      setActiveSession((currentSession) =>
        currentSession && currentSession.session.id === updatedSession.id
          ? { ...currentSession, session: updatedSession }
          : currentSession,
      );
      setChatError(null);
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to rename the conversation.");
    } finally {
      setRowRenameId(null);
    }
  };

  const deleteSessionById = async (sessionId: string) => {
    try {
      await deleteSession(sessionId);
      const remainingSessions = sessions.filter((session) => session.id !== sessionId);
      setSessions(remainingSessions);
      setRowMenuOpenId(null);
      setRowDeleteConfirmId(null);
      setChatError(null);

      // Only re-route the active conversation if it's the one being deleted.
      if (activeSession?.session.id === sessionId) {
        if (remainingSessions[0]) {
          const nextDetail = await fetchSession(remainingSessions[0].id);
          activateSession(nextDetail, "replace");
        } else {
          const session = await createSession("New conversation");
          const detail = await fetchSession(session.id);
          setSessions([session]);
          activateSession(detail, "replace");
        }
      }
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to delete the conversation.");
    }
  };

  const startNewSession = async () => {
    setChatBootstrapping(true);
    try {
      const session = await createSession("New conversation");
      const detail = await fetchSession(session.id);
      activateSession(detail);
      setChatError(null);
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to start a new conversation.");
    } finally {
      setChatBootstrapping(false);
    }
  };

  const showThreadDetail = (detail: GmailThreadDetail) => {
    setActiveThread(detail);
    setSelectedMessageId(null);
    setThreadMetaExpanded(false);
    const lastMessage = detail.messages[detail.messages.length - 1];
    setExpandedMessageIds(lastMessage?.id ? [lastMessage.id] : []);
    setGmailError(null);
  };

  const openThread = async (threadId: string) => {
    // Opening a conversation marks it read, like Gmail. Optimistic: unbold
    // the row immediately; the label change is fire-and-forget.
    const openedRow = gmailThreads.find((row) => row.id === threadId);
    if (openedRow?.unread) {
      setGmailThreads((rows) => rows.map((row) => (row.id === threadId ? { ...row, unread: false } : row)));
      void modifyGmailThread(threadId, [], ["UNREAD"]).catch((requestError) => {
        setGmailThreads((rows) => rows.map((row) => (row.id === threadId ? { ...row, unread: true } : row)));
        setGmailError(
          requestError instanceof Error ? requestError.message : "Unable to mark the conversation as read.",
        );
      });
    }

    // Recently opened threads come straight from memory — no spinner, no
    // network — matching Gmail's instant back-and-forth feel.
    const cached = gmailThreadCacheRef.current.get(threadId);
    if (cached && Date.now() - cached.fetchedAt < 60_000) {
      threadOpenSeqRef.current += 1;
      setThreadLoading(false);
      showThreadDetail(cached.detail);
      return;
    }

    // Sequence token: pressing Back or opening another thread while this
    // fetch is in flight supersedes it, so a stale response can't reopen
    // the reader over the list (or clobber a newer thread).
    const requestSeq = threadOpenSeqRef.current + 1;
    threadOpenSeqRef.current = requestSeq;
    setThreadLoading(true);
    try {
      const detail = await fetchGmailThread(threadId);
      const cache = gmailThreadCacheRef.current;
      cache.set(threadId, { detail, fetchedAt: Date.now() });
      while (cache.size > 50) {
        const oldestKey = cache.keys().next().value;
        if (oldestKey === undefined) {
          break;
        }
        cache.delete(oldestKey);
      }
      if (threadOpenSeqRef.current !== requestSeq) {
        return;
      }
      showThreadDetail(detail);
    } catch (requestError) {
      if (threadOpenSeqRef.current !== requestSeq) {
        return;
      }
      setGmailError(requestError instanceof Error ? requestError.message : "Unable to open the selected Gmail thread.");
    } finally {
      if (threadOpenSeqRef.current === requestSeq) {
        setThreadLoading(false);
      }
    }
  };

  const openCalendarEvent = async (eventId: string, calendarId = "primary") => {
    setCalendarDetailLoading(true);
    try {
      const detail = await fetchCalendarEvent(eventId, calendarId);
      setActiveCalendarEvent(detail);
      setCalendarError(null);
    } catch (requestError) {
      setCalendarError(requestError instanceof Error ? requestError.message : "Unable to open the selected Calendar event.");
    } finally {
      setCalendarDetailLoading(false);
    }
  };

  useEffect(() => {
    let isDisposed = false;
    if (status !== "authenticated" || activeService !== "classroom" || !grantedScopes.includes(CLASSROOM_COURSES_SCOPE)) {
      return () => {
        isDisposed = true;
      };
    }
    setClCoursesLoading(true);
    void (async () => {
      try {
        const payload = await fetchGenericPanelRows("classroom");
        if (!isDisposed) {
          setClCourses(payload.rows);
          setClError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setClError(requestError instanceof Error ? requestError.message : "Unable to load your classes.");
        }
      } finally {
        if (!isDisposed) {
          setClCoursesLoading(false);
        }
      }
    })();
    return () => {
      isDisposed = true;
    };
  }, [activeService, grantedScopes, status]);

  useEffect(() => {
    if (status !== "authenticated" || activeService !== "drive" || driveAbout) {
      return;
    }
    let isDisposed = false;
    void fetchDriveAbout()
      .then((about) => {
        if (!isDisposed) {
          setDriveAbout(about);
        }
      })
      .catch(() => {
        /* the storage meter is decorative; ignore failures */
      });
    return () => {
      isDisposed = true;
    };
  }, [activeService, driveAbout, status]);

  // Single click mirrors Drive: select the item and surface it in the
  // details panel. Folders are selectable too (files.get works for them).
  const selectDriveItem = async (file: DriveFileSummary) => {
    setDriveRowMenuId(null);
    setDriveDetailLoading(true);
    try {
      const detail = await fetchDriveFile(file.id);
      setActiveDriveFile(detail);
      setDriveError(null);
    } catch (requestError) {
      setDriveError(requestError instanceof Error ? requestError.message : "Unable to open the selected Drive file.");
    } finally {
      setDriveDetailLoading(false);
    }
  };

  // Double click mirrors Drive: enter folders, open the full-screen
  // preview overlay for files.
  const openDriveItem = (file: DriveFileSummary) => {
    if (file.is_folder) {
      setDriveFolderTrail((currentTrail) =>
        driveCollection === "my-drive"
          ? [...currentTrail, { id: file.id, name: file.name }]
          : [{ id: null, name: "My Drive" }, { id: file.id, name: file.name }],
      );
      setDriveCollection("my-drive");
      setActiveDriveFile(null);
      setDriveQuery("");
      setSelectedDriveFileIds([]);
      return;
    }
    setDrivePreviewId(file.id);
    void selectDriveItem(file);
  };

  const changeDriveCollection = (collection: DriveCollection) => {
    setDriveCollection(collection);
    setDriveFolderTrail([{ id: null, name: "My Drive" }]);
    setActiveDriveFile(null);
    setDriveQuery("");
    setSelectedDriveFileIds([]);
    setDriveTypeFilter(null);
    setDriveRowMenuId(null);
    setDrivePreviewId(null);
    setDriveTitleMenuOpen(false);
    if (collection === "shared" || collection === "recent" || collection === "home") {
      setDriveSortKey("modified");
      setDriveSortDir("desc");
    } else {
      setDriveSortKey("name");
      setDriveSortDir("asc");
    }
  };

  const refreshDrive = () => setDriveRefreshNonce((nonce) => nonce + 1);

  const handleDriveCreateFolder = async () => {
    const name = driveNewFolderName.trim() || "Untitled folder";
    setDriveNewFolderOpen(false);
    setDriveBusy(`Creating “${name}”…`);
    try {
      await createDriveFolder(name, driveCollection === "my-drive" ? currentDriveFolderId : null);
      setDriveError(null);
      refreshDrive();
    } catch (requestError) {
      setDriveError(requestError instanceof Error ? requestError.message : "Unable to create the folder.");
    } finally {
      setDriveBusy(null);
    }
  };

  const handleDriveUploadChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!files.length) {
      return;
    }
    const parentId = driveCollection === "my-drive" ? currentDriveFolderId : null;
    try {
      for (let index = 0; index < files.length; index += 1) {
        setDriveBusy(`Uploading ${files[index].name} (${index + 1}/${files.length})…`);
        await uploadDriveFile(files[index], parentId);
      }
      setDriveError(null);
    } catch (requestError) {
      setDriveError(requestError instanceof Error ? requestError.message : "Upload failed.");
    } finally {
      setDriveBusy(null);
      refreshDrive();
    }
  };

  const handleDriveSetTrashed = async (file: DriveFileSummary, trashed: boolean) => {
    setDriveRowMenuId(null);
    setDriveBusy(trashed ? `Moving “${file.name}” to trash…` : `Restoring “${file.name}”…`);
    try {
      await setDriveFileTrashed(file.id, trashed);
      setSelectedDriveFileIds((ids) => ids.filter((id) => id !== file.id));
      if (activeDriveFile?.id === file.id) {
        setActiveDriveFile(null);
      }
      setDriveError(null);
      refreshDrive();
    } catch (requestError) {
      setDriveError(requestError instanceof Error ? requestError.message : "The trash update failed.");
    } finally {
      setDriveBusy(null);
    }
  };

  const handleDriveTrashSelected = async () => {
    const ids = [...selectedDriveFileIds];
    if (!ids.length) {
      return;
    }
    setDriveBusy(`Moving ${ids.length} item${ids.length === 1 ? "" : "s"} to trash…`);
    try {
      for (const id of ids) {
        await setDriveFileTrashed(id, true);
      }
      setSelectedDriveFileIds([]);
      setDriveError(null);
      refreshDrive();
    } catch (requestError) {
      setDriveError(requestError instanceof Error ? requestError.message : "The trash update failed.");
    } finally {
      setDriveBusy(null);
    }
  };

  const openClassroomCourse = async (course: GenericPanelRow) => {
    setClActiveCourse(course);
    setClTab("stream");
    setClExpandedWorkId(null);
    setClDetailFetchedAt(null);
    setClDetailLoading(true);
    try {
      const payload = await fetchGenericPanelDetail("classroom", course.id);
      setClActiveCourse(payload.item);
      setClDetailFetchedAt(new Date().toISOString());
      setClError(null);
    } catch (requestError) {
      setClError(requestError instanceof Error ? requestError.message : "Unable to open the course.");
    } finally {
      setClDetailLoading(false);
    }
  };

  const closeClassroomCourse = () => {
    setClActiveCourse(null);
    setClDetailFetchedAt(null);
    setClExpandedWorkId(null);
  };

  const toggleDriveSort = (key: "name" | "modified" | "size") => {
    if (driveSortKey === key) {
      setDriveSortDir((dir) => (dir === "asc" ? "desc" : "asc"));
    } else {
      setDriveSortKey(key);
      setDriveSortDir(key === "name" ? "asc" : "desc");
    }
  };

  const jumpToDriveFolder = (index: number) => {
    setDriveFolderTrail((currentTrail) => currentTrail.slice(0, index + 1));
    setActiveDriveFile(null);
    setDriveQuery("");
    setSelectedDriveFileIds([]);
  };

  const toggleDriveSelection = (fileId: string) => {
    setSelectedDriveFileIds((currentIds) =>
      currentIds.includes(fileId) ? currentIds.filter((id) => id !== fileId) : [...currentIds, fileId],
    );
  };

  const openGenericPanelItem = async (item: GenericPanelRow) => {
    if (!activeGenericPanelService) {
      return;
    }

    const collectionId = genericPanelCollectionId(activeGenericPanelService, item);
    if (activeGenericPanelService === "tasks" && !collectionId) {
      setGenericPanel((current) => ({
        ...current,
        error: "This task is missing its task list identifier.",
      }));
      return;
    }

    setGenericPanel((current) => ({
      ...current,
      detailLoading: true,
    }));
    try {
      const detail = await fetchGenericPanelDetail(activeGenericPanelService, item.id, { collectionId });
      setGenericPanel((current) => ({
        ...current,
        activeItem: detail.item,
        activeItemFetchedAt: new Date().toISOString(),
        error: null,
      }));
    } catch (requestError) {
      setGenericPanel((current) => ({
        ...current,
        error: requestError instanceof Error ? requestError.message : `Unable to open the selected ${genericPanelServiceSingular(activeGenericPanelService)}.`,
      }));
    } finally {
      setGenericPanel((current) => ({
        ...current,
        detailLoading: false,
      }));
    }
  };

  const toggleGenericPanelSelection = (itemId: string) => {
    setGenericPanel((current) => ({
      ...current,
      selectedRowIds: current.selectedRowIds.includes(itemId)
        ? current.selectedRowIds.filter((id) => id !== itemId)
        : [...current.selectedRowIds, itemId],
    }));
  };

  const changeGenericPanelCollection = (nextCollectionId: string) => {
    if (nextCollectionId === genericPanel.activeCollectionId) {
      return;
    }

    setGenericPanel((current) => ({
      ...current,
      activeCollectionId: nextCollectionId,
      activeItem: null,
      selectedRowIds: [],
    }));
  };

  const changeGmailMailbox = (labelId: string) => {
    // Clicking any label always returns to the list view, like Gmail's nav.
    setActiveThread(null);
    setSelectedMessageId(null);

    if (labelId === gmailLabelId && !gmailSearchQuery) {
      return;
    }

    setGmailPageHistory([]);
    setGmailCurrentPageToken(null);
    setGmailLoadingMore(false);
    setGmailSearchDraft("");
    setGmailSearchQuery("");
    setGmailLabelId(labelId);
  };

  const submitGmailSearch = () => {
    const nextQuery = gmailSearchDraft.trim();
    if (nextQuery === gmailSearchQuery) {
      return;
    }

    setGmailPageHistory([]);
    setGmailCurrentPageToken(null);
    setGmailLoadingMore(false);
    setActiveThread(null);
    setSelectedMessageId(null);
    setGmailSearchQuery(nextQuery);
  };

  const clearGmailSearch = () => {
    setGmailSearchDraft("");
    if (!gmailSearchQuery) {
      return;
    }

    setGmailPageHistory([]);
    setGmailCurrentPageToken(null);
    setGmailLoadingMore(false);
    setActiveThread(null);
    setSelectedMessageId(null);
    setGmailSearchQuery("");
  };

  const refreshGmailThreads = () => {
    if (gmailLoading || gmailLoadingMore) {
      return;
    }
    gmailForceRefreshRef.current = true;
    gmailThreadCacheRef.current.clear();
    setGmailRefreshNonce((nonce) => nonce + 1);
  };

  const closeGmailThread = () => {
    threadOpenSeqRef.current += 1;
    setActiveThread(null);
    setSelectedMessageId(null);
    setThreadLoading(false);
    setThreadMetaExpanded(false);
    setExpandedMessageIds([]);
  };

  const toggleSelectAllGmailThreads = () => {
    setSelectedMessageId(null);
    setSelectedThreadIds((currentIds) =>
      gmailThreads.length > 0 && currentIds.length === gmailThreads.length
        ? []
        : gmailThreads.map((thread) => thread.id),
    );
  };

  // Compose / reply / forward open the docked compose card and send real
  // mail through POST /panels/gmail/send, exactly like Gmail. The
  // assistant-drafted path is still available via "Use in chat".
  const openCompose = (draft: GmailComposeDraft) => {
    setComposeNonce((nonce) => nonce + 1);
    setComposeDraft(draft);
  };

  const startComposeFromGmail = () => {
    openCompose({ mode: "new", to: "", cc: "", bcc: "", subject: "", body: "" });
  };

  const startReplyFromGmail = (mode: "reply" | "forward") => {
    if (!activeThread) {
      return;
    }

    const lastMessage = activeThread.messages[activeThread.messages.length - 1];
    if (!lastMessage) {
      return;
    }

    const baseSubject = lastMessage.subject ?? activeThread.subject;
    const sentAt = formatGmailTimestamp(lastMessage.date, "detail");
    const sourceText = lastMessage.body || lastMessage.snippet || "";

    if (mode === "reply") {
      const senderParts = parseSenderParts(lastMessage.sender);
      openCompose({
        mode,
        to: senderParts.email ?? lastMessage.sender,
        cc: "",
        bcc: "",
        subject: /^re:/i.test(baseSubject) ? baseSubject : `Re: ${baseSubject}`,
        body: `\n\nOn ${sentAt}, ${lastMessage.sender} wrote:\n${quoteEmailBody(sourceText)}\n`,
        threadId: activeThread.id,
        inReplyTo: lastMessage.rfc_message_id ?? null,
        references:
          [lastMessage.references, lastMessage.rfc_message_id].filter(Boolean).join(" ") || null,
      });
      return;
    }

    openCompose({
      mode,
      to: "",
      cc: "",
      bcc: "",
      subject: /^fwd?:/i.test(baseSubject) ? baseSubject : `Fwd: ${baseSubject}`,
      body: `\n\n---------- Forwarded message ----------\nFrom: ${lastMessage.sender}\nDate: ${sentAt}\nSubject: ${baseSubject}\nTo: ${lastMessage.to ?? ""}\n\n${truncateText(sourceText, 4000)}\n`,
      threadId: activeThread.id,
    });
  };

  const handleComposeSent = (info: { threadId: string | null }) => {
    setComposeDraft(null);
    setGmailSnackbar("Message sent");
    if (info.threadId) {
      gmailThreadCacheRef.current.delete(info.threadId);
    }
  };

  const toggleThreadStar = async (thread: GmailThreadSummary) => {
    const nextStarred = !thread.starred;
    setGmailThreads((rows) => rows.map((row) => (row.id === thread.id ? { ...row, starred: nextStarred } : row)));
    try {
      await modifyGmailThread(thread.id, nextStarred ? ["STARRED"] : [], nextStarred ? [] : ["STARRED"]);
      gmailThreadCacheRef.current.delete(thread.id);
    } catch (requestError) {
      setGmailThreads((rows) =>
        rows.map((row) => (row.id === thread.id ? { ...row, starred: thread.starred } : row)),
      );
      setGmailError(requestError instanceof Error ? requestError.message : "Unable to update the star.");
    }
  };

  const runGmailThreadAction = async (
    threadIds: string[],
    action: "archive" | "trash" | "read" | "unread",
  ) => {
    if (!threadIds.length || gmailActionBusy) {
      return;
    }

    setGmailActionBusy(true);
    const previousRows = gmailThreads;

    // Optimistic updates: archived/trashed rows leave the current view
    // (archive only hides rows while browsing the inbox); read state flips
    // in place — mirroring how Gmail's list reacts immediately.
    if (action === "trash" || (action === "archive" && gmailLabelId === "INBOX" && !gmailSearchQuery)) {
      setGmailThreads((rows) => rows.filter((row) => !threadIds.includes(row.id)));
    } else if (action === "read" || action === "unread") {
      setGmailThreads((rows) =>
        rows.map((row) => (threadIds.includes(row.id) ? { ...row, unread: action === "unread" } : row)),
      );
    }
    setSelectedThreadIds((currentIds) => currentIds.filter((id) => !threadIds.includes(id)));
    if (activeThread && threadIds.includes(activeThread.id) && action !== "read") {
      closeGmailThread();
    }

    try {
      await Promise.all(
        threadIds.map((threadId) =>
          action === "trash"
            ? trashGmailThread(threadId)
            : modifyGmailThread(
                threadId,
                action === "unread" ? ["UNREAD"] : [],
                action === "read" ? ["UNREAD"] : action === "archive" ? ["INBOX"] : [],
              ),
        ),
      );
      threadIds.forEach((threadId) => gmailThreadCacheRef.current.delete(threadId));
      const noun = threadIds.length === 1 ? "conversation" : "conversations";
      const verb =
        action === "archive"
          ? "archived"
          : action === "trash"
            ? "moved to Trash"
            : action === "read"
              ? "marked as read"
              : "marked as unread";
      setGmailSnackbar(`${threadIds.length} ${noun} ${verb}`);
    } catch (requestError) {
      setGmailThreads(previousRows);
      setGmailError(requestError instanceof Error ? requestError.message : "Unable to update the conversation.");
    } finally {
      setGmailActionBusy(false);
    }
  };

  const goToNextGmailPage = () => {
    if (!gmailNextPageToken || gmailLoadingMore || gmailLoading) {
      return;
    }

    setGmailLoadingMore(true);
    setGmailPageHistory((currentHistory) => [...currentHistory, gmailCurrentPageToken]);
    setGmailCurrentPageToken(gmailNextPageToken);
  };

  const goToPreviousGmailPage = () => {
    if (!gmailPageHistory.length || gmailLoadingMore || gmailLoading) {
      return;
    }

    const previousPageToken = gmailPageHistory[gmailPageHistory.length - 1] ?? null;
    setGmailLoadingMore(true);
    setGmailPageHistory((currentHistory) => currentHistory.slice(0, -1));
    setGmailCurrentPageToken(previousPageToken);
  };

  const toggleThreadSelection = (threadId: string) => {
    setSelectedMessageId(null);
    setSelectedThreadIds((currentIds) =>
      currentIds.includes(threadId) ? currentIds.filter((id) => id !== threadId) : [...currentIds, threadId],
    );
  };

  const selectMessageForChat = (messageId: string) => {
    setSelectedThreadIds([]);
    setSelectedMessageId((currentMessageId) => (currentMessageId === messageId ? null : messageId));
  };

  const toggleMessageExpanded = (messageId: string) => {
    setExpandedMessageIds((currentExpandedIds) =>
      currentExpandedIds.includes(messageId)
        ? currentExpandedIds.filter((id) => id !== messageId)
        : [...currentExpandedIds, messageId],
    );
  };

  const buildBaseViewContext = (): ViewContext | null => {
    // Classroom's native shell: the open course is the selection, and the
    // already-fetched detail doubles as a panel snapshot for B4 grounding.
    if (activeService === "classroom") {
      if (clActiveCourse) {
        return {
          active_service: "classroom",
          selection: [buildGenericPanelSelectionItem("classroom", clActiveCourse)],
          ...(clDetailFetchedAt
            ? {
                panel_snapshot: {
                  service: "classroom",
                  fetched_at: clDetailFetchedAt,
                  payload: clActiveCourse as unknown as Record<string, unknown>,
                },
              }
            : {}),
        };
      }
      return null;
    }

    if (activeService === "calendar" && activeCalendarEvent) {
      return {
        active_service: "calendar",
        selection: [buildCalendarEventSelectionItem(activeCalendarEvent)],
      };
    }

    if (activeService === "drive") {
      if (selectedDriveFileIds.length > 0) {
        const selection = selectedDriveFileIds
          .map((fileId) => {
            const file = driveFiles.find((candidate) => candidate.id === fileId);
            if (!file) {
              return null;
            }
            return buildDriveFileSelectionItem(activeDriveFile?.id === fileId ? activeDriveFile : file);
          })
          .filter((item): item is Record<string, unknown> => item !== null);

        if (selection.length > 0) {
          return { active_service: "drive", selection };
        }
      }

      if (activeDriveFile) {
        return {
          active_service: "drive",
          selection: [buildDriveFileSelectionItem(activeDriveFile)],
        };
      }
    }

    // HALLUCINATION_MITIGATION_PLAN.md §5 B4 + post-PR-3 review fix:
    // attach a panel_snapshot when the user is staring at a classroom
    // course panel. The backend's _extract_fresh_panel_snapshot wraps
    // this into a synthetic ToolExecution the present_table validator
    // can cite, so the LLM doesn't need to re-fetch the same data.
    const panelSnapshot = (
      activeGenericPanelService === "classroom"
      && genericPanel.activeItem
      && genericPanel.activeItemFetchedAt
    )
      ? {
          service: "classroom",
          fetched_at: genericPanel.activeItemFetchedAt,
          payload: genericPanel.activeItem as unknown as Record<string, unknown>,
        }
      : undefined;

    if (activeGenericPanelService) {
      if (genericPanel.selectedRowIds.length > 0) {
        const selection = genericPanel.selectedRowIds
          .map((itemId) => {
            if (genericPanel.activeItem?.id === itemId) {
              return buildGenericPanelSelectionItem(activeGenericPanelService, genericPanel.activeItem);
            }

            const item = genericPanel.rows.find((candidate) => candidate.id === itemId);
            return item ? buildGenericPanelSelectionItem(activeGenericPanelService, item) : null;
          })
          .filter((item): item is Record<string, unknown> => item !== null);

        if (selection.length > 0) {
          return {
            active_service: activeGenericPanelService,
            selection,
            ...(panelSnapshot ? { panel_snapshot: panelSnapshot } : {}),
          };
        }
      }

      if (genericPanel.activeItem) {
        return {
          active_service: activeGenericPanelService,
          selection: [buildGenericPanelSelectionItem(activeGenericPanelService, genericPanel.activeItem)],
          ...(panelSnapshot ? { panel_snapshot: panelSnapshot } : {}),
        };
      }
    }

    if (selectedMessageId && activeThread) {
      const selectedMessage = activeThread.messages.find((message) => message.id === selectedMessageId);
      if (selectedMessage) {
        return {
          active_service: "gmail",
          selection: [buildMessageSelectionItem(activeThread, selectedMessage)],
        };
      }
    }

    if (selectedThreadIds.length > 0) {
      const selection = selectedThreadIds
        .map((threadId) => {
          const thread = gmailThreads.find((candidate) => candidate.id === threadId);
          if (!thread) {
            return null;
          }

          return buildThreadSelectionItem(thread, activeThread?.id === threadId ? activeThread : undefined);
        })
        .filter((item): item is Record<string, unknown> => item !== null);

      if (selection.length > 0) {
        return { active_service: "gmail", selection };
      }
    }

    return null;
  };

  const buildViewContext = (): ViewContext | null => {
    const base = buildBaseViewContext();
    if (!composerAttachments.length) {
      return base;
    }
    return {
      ...(base ?? { active_service: activeService, selection: [] }),
      attachments: composerAttachments.map((item) => ({
        upload_id: item.id,
        filename: item.filename,
        mime_type: item.mime_type,
        size_bytes: item.size_bytes,
      })),
    };
  };

  const handleComposerFilesChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!files.length) {
      return;
    }
    setComposerUploadBusy(true);
    try {
      for (const file of files) {
        const staged = await stageUpload(file);
        setComposerAttachments((current) => [...current, staged]);
      }
      setChatError(null);
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Could not stage the attachment.");
    } finally {
      setComposerUploadBusy(false);
    }
  };

  const removeComposerAttachment = async (uploadId: string) => {
    setComposerAttachments((current) => current.filter((item) => item.id !== uploadId));
    try {
      await deleteStagedUpload(uploadId);
    } catch {
      // The staged row expires on its own within 24 h.
    }
  };

  const contextLabel = activeService === "calendar"
    ? activeCalendarEvent
      ? "Using the selected Calendar event as chat context."
      : null
    : activeService === "drive"
      ? selectedDriveFileIds.length > 0
        ? `Using ${selectedDriveFileIds.length} selected Drive item${selectedDriveFileIds.length === 1 ? "" : "s"} as chat context.`
        : activeDriveFile
          ? "Using the open Drive file as chat context."
          : null
    : activeGenericPanelService
      ? genericPanel.selectedRowIds.length > 0
        ? `Using ${genericPanel.selectedRowIds.length} selected ${genericPanelServiceSingular(activeGenericPanelService)}${genericPanel.selectedRowIds.length === 1 ? "" : "s"} as chat context.`
        : genericPanel.activeItem
          ? `Using the open ${genericPanelServiceSingular(activeGenericPanelService)} as chat context.`
          : null
    : selectedMessageId
      ? "Using the selected Gmail message as chat context."
      : selectedThreadIds.length > 0
        ? `Using ${selectedThreadIds.length} selected Gmail thread${selectedThreadIds.length === 1 ? "" : "s"} as chat context.`
        : null;
  const currentGmailMailbox = GMAIL_MAILBOXES.find((mailbox) => mailbox.labelId === gmailLabelId) ?? GMAIL_MAILBOXES[0];
  const currentGmailMailboxName = currentGmailMailbox.label;
  const currentGmailMailboxNameLower = currentGmailMailbox.label.toLowerCase();
  const gmailPageNumber = gmailPageHistory.length + 1;
  const currentDriveFolderName = driveFolderTrail[driveFolderTrail.length - 1]?.name ?? "My Drive";
  const driveCollectionLabel = DRIVE_COLLECTIONS.find((entry) => entry.id === driveCollection)?.label ?? "My Drive";
  const visibleDriveFiles = (() => {
    const filtered = driveTypeFilter
      ? driveFiles.filter((file) => driveTypeGroup(file) === driveTypeFilter)
      : driveFiles;
    const direction = driveSortDir === "asc" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      if (a.is_folder !== b.is_folder) {
        return a.is_folder ? -1 : 1;
      }
      if (driveSortKey === "name") {
        return direction * a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" });
      }
      if (driveSortKey === "modified") {
        return direction * (a.modified_time ?? "").localeCompare(b.modified_time ?? "");
      }
      return direction * ((a.size_bytes ?? -1) - (b.size_bytes ?? -1));
    });
  })();
  const driveGridFolders = visibleDriveFiles.filter((file) => file.is_folder);
  const driveGridFiles = visibleDriveFiles.filter((file) => !file.is_folder);
  const driveTypeFilterLabel = DRIVE_TYPE_FILTERS.find((entry) => entry.id === driveTypeFilter)?.label ?? null;
  const drivePreviewIndex = drivePreviewId ? driveGridFiles.findIndex((file) => file.id === drivePreviewId) : -1;
  const drivePreviewFile = drivePreviewIndex >= 0 ? driveGridFiles[drivePreviewIndex] : null;
  const driveSingleSelected =
    selectedDriveFileIds.length === 1
      ? driveFiles.find((file) => file.id === selectedDriveFileIds[0]) ?? null
      : null;
  const driveSingleSelectedDownload =
    driveSingleSelected && activeDriveFile?.id === driveSingleSelected.id
      ? activeDriveFile.web_content_link ?? null
      : null;

  const clStream = (clActiveCourse?.stream as ClassroomStreamPost[] | undefined) ?? [];
  const clCoursework = (clActiveCourse?.coursework as ClassroomCourseworkItem[] | undefined) ?? [];
  const clMaterials = (clActiveCourse?.materials as ClassroomMaterial[] | undefined) ?? [];
  const clTeachers = (clActiveCourse?.teachers as ClassroomPerson[] | undefined) ?? [];
  const clStudents = (clActiveCourse?.students as ClassroomPerson[] | undefined) ?? [];
  const clGrade = (clActiveCourse?.grade_summary as ClassroomGradeSummary | undefined) ?? {};
  const clTeacherById = new Map(clTeachers.map((person) => [person.user_id ?? "", person]));
  const clUpcoming = clCoursework
    .filter((work) => {
      if (!work.due) return false;
      const due = new Date(work.due).getTime();
      return !Number.isNaN(due) && due >= Date.now();
    })
    .sort((a, b) => new Date(a.due ?? 0).getTime() - new Date(b.due ?? 0).getTime())
    .slice(0, 4);

  // Real Classroom keeps active classes on Home and archived ones under a
  // separate "Archived classes" view; the API's courseState lets us do the
  // same so the home grid isn't 9 archived courses deep.
  const clActiveCourses = clCourses.filter(
    (course) => String(course.state ?? "ACTIVE").toUpperCase() !== "ARCHIVED",
  );
  const clArchivedCourses = clCourses.filter(
    (course) => String(course.state ?? "").toUpperCase() === "ARCHIVED",
  );

  const renderClassroomCard = (course: GenericPanelRow) => {
    const ownerName = typeof course.owner_name === "string" ? course.owner_name : null;
    const ownerPhoto = typeof course.owner_photo_url === "string" ? course.owner_photo_url : null;
    const courseName = String(course.name ?? "Course");
    return (
      <div className="cl-card" key={course.id}>
        <button className="cl-card-main" onClick={() => void openClassroomCourse(course)} type="button">
          <span className="cl-card-banner" style={{ background: classroomBannerColor(course.id) }}>
            <span className="cl-card-heading">
              <span className="cl-card-name" title={courseName}>
                {courseName}
              </span>
              {typeof course.section === "string" && course.section ? (
                <span className="cl-card-section">{course.section}</span>
              ) : null}
              {ownerName ? <span className="cl-card-teacher">{ownerName}</span> : null}
            </span>
            {ownerPhoto ? (
              <img alt="" className="cl-card-avatar" src={ownerPhoto} />
            ) : ownerName ? (
              <span className="cl-card-avatar cl-avatar-fallback" style={{ background: gmailAvatarColor(ownerName) }}>
                {ownerName.charAt(0).toUpperCase()}
              </span>
            ) : null}
          </span>
          <span className="cl-card-body" />
        </button>
        <span className="cl-card-footer">
          <button
            aria-label="Open classwork"
            className="dr-icon-button"
            onClick={() => {
              setClTab("classwork");
              void openClassroomCourse(course);
            }}
            title="Classwork"
            type="button"
          >
            <ClipboardList aria-hidden="true" size={15} />
          </button>
          {typeof course.alternate_link === "string" ? (
            <a
              aria-label="Open in Classroom"
              className="dr-icon-button"
              href={course.alternate_link}
              rel="noreferrer noopener"
              target="_blank"
              title="Open in Classroom"
            >
              <ExternalLink aria-hidden="true" size={15} />
            </a>
          ) : null}
        </span>
      </div>
    );
  };

  const renderDriveItemMenu = (file: DriveFileSummary) =>
    driveRowMenuId === file.id ? (
      <>
        <button aria-label="Close menu" className="dr-menu-backdrop" onClick={() => setDriveRowMenuId(null)} type="button" />
        <div className="dr-menu dr-item-menu" role="menu">
          {!file.is_folder ? (
            <button
              className="dr-menu-item"
              onClick={() => {
                setDrivePreviewId(file.id);
                setDriveRowMenuId(null);
                void selectDriveItem(file);
              }}
              type="button"
            >
              <Eye aria-hidden="true" size={15} />
              <span>Preview</span>
            </button>
          ) : null}
          {file.web_view_link ? (
            <a
              className="dr-menu-item"
              href={file.web_view_link}
              onClick={() => setDriveRowMenuId(null)}
              rel="noreferrer noopener"
              target="_blank"
            >
              <ExternalLink aria-hidden="true" size={15} />
              <span>Open in Drive</span>
            </a>
          ) : null}
          <button
            className="dr-menu-item"
            onClick={() => {
              toggleDriveSelection(file.id);
              setDriveRowMenuId(null);
            }}
            type="button"
          >
            <Sparkles aria-hidden="true" size={15} />
            <span>{selectedDriveFileIds.includes(file.id) ? "Remove from chat context" : "Use in chat"}</span>
          </button>
          {driveCollection === "trash" ? (
            <button className="dr-menu-item" onClick={() => void handleDriveSetTrashed(file, false)} type="button">
              <RotateCw aria-hidden="true" size={15} />
              <span>Restore</span>
            </button>
          ) : (
            <button className="dr-menu-item" onClick={() => void handleDriveSetTrashed(file, true)} type="button">
              <Trash2 aria-hidden="true" size={15} />
              <span>Move to trash</span>
            </button>
          )}
        </div>
      </>
    ) : null;

  useEffect(() => {
    if (!drivePreviewFile) {
      return;
    }
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setDrivePreviewId(null);
      } else if (event.key === "ArrowRight" && drivePreviewIndex < driveGridFiles.length - 1) {
        setDrivePreviewId(driveGridFiles[drivePreviewIndex + 1].id);
      } else if (event.key === "ArrowLeft" && drivePreviewIndex > 0) {
        setDrivePreviewId(driveGridFiles[drivePreviewIndex - 1].id);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drivePreviewFile, drivePreviewIndex, driveGridFiles]);
  const activeServiceLabel = WORKSPACE_SERVICES.find((service) => service.id === activeService)?.label ?? "Workspace";
  const genericPanelPrimaryColumn = genericPanel.config?.columns.find((column) => column.primary) ?? genericPanel.config?.columns[0] ?? null;
  const genericPanelStatusColumn = genericPanel.config?.columns.find((column) => column.key === "status") ?? null;
  const genericPanelSecondaryColumns = genericPanel.config?.columns.filter((column) => column.key !== genericPanelPrimaryColumn?.key) ?? [];
  const genericPanelCurrentCollectionLabel = genericPanel.collections.find((collection) => collection.id === genericPanel.activeCollectionId)?.label
    ?? activeServiceLabel;
  const calendarRangeLabel = formatCalendarRangeLabel(calendarRange.start, calendarRange.end, calendarView);
  const calendarDayGroups = groupCalendarEventsByDay(calendarEvents);
  const hasGmailFullAccess = grantedScopes.includes(MAIL_GOOGLE_SCOPE);
  const hasGmailAccess = hasGmailFullAccess || grantedScopes.includes(GMAIL_MODIFY_SCOPE);
  const hasCalendarFullAccess = grantedScopes.includes(CALENDAR_SCOPE);
  const hasCalendarAccess = hasCalendarFullAccess || grantedScopes.includes(CALENDAR_READ_SCOPE);
  const hasDriveFileAccess = grantedScopes.includes(DRIVE_FILE_SCOPE);
  const hasDriveFullAccess = grantedScopes.includes(DRIVE_FULL_SCOPE);
  const hasPeopleAccess = grantedScopes.includes(CONTACTS_SCOPE) || grantedScopes.includes(CONTACTS_READ_SCOPE);
  const hasClassroomAccess = grantedScopes.includes(CLASSROOM_COURSES_SCOPE);
  const hasClassroomTeacherAccess = CLASSROOM_TEACHER_SCOPES.every((scope) => grantedScopes.includes(scope));
  const missingClassroomTeacherScopes = CLASSROOM_TEACHER_SCOPES.filter((scope) => !grantedScopes.includes(scope));
  const hasChatAccess = grantedScopes.includes(CHAT_SPACES_SCOPE);
  const hasTasksAccess = grantedScopes.includes(TASKS_SCOPE);
  const missingRecommendedScopes = recommendedScopes.filter((scope) => !isScopeGranted(scope, grantedScopes));
  const fullWorkspaceScopeNotice = missingRecommendedScopes.length > 0
    ? {
        title: "Full Workspace CLI access is still limited",
        detail: `This account is missing ${missingRecommendedScopes.length} recommended permission${missingRecommendedScopes.length === 1 ? "" : "s"} for the broader gws CLI surface. Current Gmail, Calendar, or Drive features may still work, but wider Workspace commands can fail until the missing access is granted.`,
        buttonLabel: "Grant full Workspace CLI access",
        scopes: missingRecommendedScopes,
      }
    : null;
  const activeServiceScopeNotice = activeService === "gmail"
    ? !hasGmailAccess
      ? {
          tone: "missing",
          title: "Gmail access is missing",
          detail: "Grant full Gmail access to browse mailbox threads here and keep the wider gws CLI Gmail command surface available.",
          buttonLabel: "Grant Gmail access",
          scopes: [MAIL_GOOGLE_SCOPE],
        }
      : !hasGmailFullAccess
        ? {
            tone: "advisory",
            title: "Gmail access is limited",
            detail: "Basic mailbox actions can still work, but the full gws CLI Gmail surface is more reliable with complete Gmail permission.",
            buttonLabel: "Grant broader Gmail access",
            scopes: [MAIL_GOOGLE_SCOPE],
          }
        : null
    : activeService === "calendar"
      ? !hasCalendarAccess
        ? {
            tone: "missing",
            title: "Calendar access is missing",
            detail: "Grant full Calendar access to load events in the panel and keep the wider gws CLI scheduling surface available.",
            buttonLabel: "Grant Calendar access",
            scopes: [CALENDAR_SCOPE],
          }
        : !hasCalendarFullAccess
          ? {
              tone: "advisory",
              title: "Calendar access is limited",
              detail: "Event browsing can still work, but the full gws CLI Calendar surface is more reliable with complete Calendar permission.",
              buttonLabel: "Grant broader Calendar access",
              scopes: [CALENDAR_SCOPE],
            }
          : null
    : activeService === "drive"
      ? !hasDriveFileAccess && !hasDriveFullAccess
        ? {
            tone: "missing",
            title: "Drive access is missing",
            detail: "Grant Drive access to browse files in the panel and use share, move, copy, or search actions from chat.",
            buttonLabel: "Grant Drive access",
            scopes: [DRIVE_FULL_SCOPE],
          }
        : !hasDriveFullAccess
          ? {
              tone: "advisory",
              title: "Drive access is limited",
              detail: "The current Drive scope can work for narrower file access, but broader share, move, copy, and cross-service Drive actions work more reliably with full Drive permission.",
              buttonLabel: "Grant broader Drive access",
              scopes: [DRIVE_FULL_SCOPE],
            }
          : null
      : activeGenericPanelService === "tasks"
        ? !hasTasksAccess
          ? {
              tone: "missing",
              title: "Tasks access is missing",
              detail: "Grant Google Tasks access to browse task lists in the panel and use task selections as chat context.",
              buttonLabel: "Grant Tasks access",
              scopes: [TASKS_SCOPE],
            }
          : null
        : activeGenericPanelService === "people"
          ? !hasPeopleAccess
            ? {
                tone: "missing",
                title: "People access is missing",
                detail: "Grant Contacts access to browse people in the panel and use those selections as chat context.",
                buttonLabel: "Grant Contacts access",
                scopes: [CONTACTS_SCOPE],
              }
            : null
        : activeGenericPanelService === "classroom"
          ? !hasClassroomAccess
            ? {
                tone: "missing",
                title: "Classroom access is missing",
                detail: "Grant Classroom access to browse courses in the panel and use those selections as chat context.",
                buttonLabel: "Grant Classroom access",
                scopes: [CLASSROOM_COURSES_SCOPE],
              }
            : null
        : activeGenericPanelService === "chat"
          ? !hasChatAccess
            ? {
                tone: "missing",
                title: "Chat access is missing",
                detail: "Grant Chat spaces access to browse spaces in the panel and use those selections as chat context.",
                buttonLabel: "Grant Chat access",
                scopes: [CHAT_SPACES_SCOPE],
              }
            : null
        : activeGenericPanelService && genericPanelNeedsDriveScope(activeGenericPanelService) && !hasDriveFullAccess
          ? {
              tone: "missing",
              title: `${activeServiceLabel} access is missing`,
              detail: `Grant Drive access to browse ${activeServiceLabel.toLowerCase()} files in the panel and use those selections as chat context.`,
              buttonLabel: "Grant Drive access",
              scopes: [DRIVE_FULL_SCOPE],
            }
          : null;

  const workspaceColumnsStyle: CSSProperties = {
    "--conversation-column-width": conversationsCollapsed ? "60px" : "260px",
    "--service-column-width": `${servicePaneWidth}px`,
  } as CSSProperties;
  // Gmail, Drive, and Classroom render as single full-width shells
  // (.service-grid.single-shell); the two-column split only applies to the
  // remaining generic service panels.
  const serviceGridStyle: CSSProperties = {
    "--gmail-list-column-width": "320px",
  } as CSSProperties;

  const requestServiceScopeUpgrade = async (scopes: string[]) => {
    setScopeUpgradeBusy(true);
    setChatError(null);
    try {
      await startScopeUpgrade(scopes);
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to start the Google access upgrade.");
      setScopeUpgradeBusy(false);
    }
  };

  const sendMessage = async (text: string) => {
    const trimmedText = text.trim();
    if (!activeSession || !trimmedText || pendingConfirmation) {
      return;
    }

    const sessionId = activeSession.session.id;
    const optimisticUserMessage = createOptimisticUserMessage(trimmedText);
    followTranscriptProgress();
    setActiveSession((currentSession) => {
      if (!currentSession || currentSession.session.id !== sessionId) {
        return currentSession;
      }

      return {
        ...currentSession,
        messages: [...currentSession.messages, optimisticUserMessage],
      };
    });
    setDraft("");
    setChatBusy(true);
    setChatError(null);

    try {
      const response = await postSessionMessage(sessionId, trimmedText, buildViewContext());
      setComposerAttachments([]);
      syncSessionSummary(response.session);
      pendingAssistantScrollIdRef.current = response.assistant_message.id;
      revealMessageIdsRef.current.add(response.assistant_message.id);
      setActiveSession((currentSession) => {
        if (!currentSession || currentSession.session.id !== response.session.id) {
          return currentSession;
        }

        const messages = currentSession.messages.filter(
          (message) =>
            message.id !== optimisticUserMessage.id &&
            message.id !== response.user_message.id &&
            message.id !== response.assistant_message.id,
        );
        return {
          session: response.session,
          messages: [...messages, response.user_message, response.assistant_message],
          tool_calls: [...currentSession.tool_calls, ...response.tool_calls],
          pending_confirmation: response.pending_confirmation ?? currentSession.pending_confirmation ?? null,
        };
      });
    } catch (requestError) {
      setActiveSession((currentSession) => {
        if (!currentSession || currentSession.session.id !== sessionId) {
          return currentSession;
        }

        return {
          ...currentSession,
          messages: currentSession.messages.filter((message) => message.id !== optimisticUserMessage.id),
        };
      });
      setDraft((currentDraft) => (currentDraft.trim() ? currentDraft : trimmedText));
      setChatError(requestError instanceof Error ? requestError.message : "Unable to send the message.");
    } finally {
      setChatBusy(false);
    }
  };

  // Phase 7 M4.3 — submit a clarification answer and append the planner's
  // continuation to the visible transcript. POSTs to
  // /sessions/{sid}/clarifications/{cid}/answer.
  const handleClarificationSubmit = async (
    sessionId: string,
    clarificationId: string,
    answer: { selected_option_ids: string[]; free_text: string | null },
  ) => {
    followTranscriptProgress();
    setChatBusy(true);
    setClarificationError(null);
    try {
      const response = await submitClarificationAnswer(sessionId, clarificationId, answer);
      syncSessionSummary(response.session);
      setActiveSession((currentSession) => {
        if (!currentSession || currentSession.session.id !== response.session.id) {
          return currentSession;
        }
        // Bug 2 fix: append the user's persisted answer message AND
        // the planner's continuation, so the transcript records what
        // the user picked instead of going silent between question
        // and continuation.
        return {
          session: response.session,
          messages: [
            ...currentSession.messages,
            response.user_message,
            response.assistant_message,
          ],
          tool_calls: [...currentSession.tool_calls, ...response.tool_calls],
          pending_confirmation: response.pending_confirmation ?? null,
        };
      });
      revealMessageIdsRef.current.add(response.assistant_message.id);
    } catch (requestError) {
      const message = requestError instanceof Error
        ? requestError.message
        : "Unable to submit the answer.";
      setClarificationError({ sessionId, clarificationId, message });
    } finally {
      setChatBusy(false);
    }
  };

  const pendingConfirmationPanel = pendingConfirmation ? (
    <aside className="confirmation-drawer inline-confirmation-drawer">
      <div className="confirmation-header">
        <div>
          <p className="eyebrow">Awaiting approval</p>
          <h3>{pendingConfirmation.preview.summary}</h3>
        </div>
        <span className={`confirmation-risk ${pendingConfirmation.risk_class}`}>
          {pendingConfirmation.risk_class}
        </span>
      </div>

      {isEditableConfirmation ? (
        <div className="confirmation-form-grid">
          {confirmationSupportsRecipients && (pendingConfirmation.preview.recipient_options?.length ?? 0) > 0 ? (
            <label className="confirmation-field full-width">
              <span>Matches</span>
              <div className="confirmation-option-list">
                {(pendingConfirmation.preview.recipient_options ?? []).map((option) => (
                  <button
                    className={`confirmation-option ${confirmationDraft.to === option.email ? "active" : ""}`}
                    disabled={Boolean(confirmationBusy)}
                    key={option.email}
                    onClick={() =>
                      setConfirmationDraft((currentDraft) => ({ ...currentDraft, to: option.email }))
                    }
                    type="button"
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </label>
          ) : null}
          {confirmationSupportsRecipients ? (
            <label className="confirmation-field">
              <span>To</span>
              <input
                className="confirmation-input"
                disabled={Boolean(confirmationBusy)}
                onChange={(event) =>
                  setConfirmationDraft((currentDraft) => ({ ...currentDraft, to: event.target.value }))
                }
                placeholder={
                  (pendingConfirmation.preview.recipient_options?.length ?? 0) > 0
                    ? "Choose a match above or enter an email"
                    : undefined
                }
                value={confirmationDraft.to}
              />
            </label>
          ) : null}
          {confirmationSupportsSubject ? (
            <label className="confirmation-field">
              <span>Subject</span>
              <input
                className="confirmation-input"
                disabled={Boolean(confirmationBusy)}
                onChange={(event) =>
                  setConfirmationDraft((currentDraft) => ({ ...currentDraft, subject: event.target.value }))
                }
                value={confirmationDraft.subject}
              />
            </label>
          ) : null}
          {confirmationSupportsBody ? (
            <label className="confirmation-field full-width">
              <span>Body</span>
              <textarea
                className="confirmation-textarea"
                disabled={Boolean(confirmationBusy)}
                onChange={(event) =>
                  setConfirmationDraft((currentDraft) => ({ ...currentDraft, body: event.target.value }))
                }
                value={confirmationDraft.body}
              />
            </label>
          ) : null}
        </div>
      ) : (
        <p className="muted-copy">Review the command below before deciding whether to execute it.</p>
      )}

      <details className="raw-command">
        <summary>Raw command</summary>
        <pre>{pendingConfirmation.argv.join(" ")}</pre>
      </details>

      {pendingConfirmation.risk_class === "destructive" ? (
        <label className="destructive-check">
          <input
            checked={destructiveConfirmed}
            disabled={Boolean(confirmationBusy)}
            onChange={(event) => setDestructiveConfirmed(event.target.checked)}
            type="checkbox"
          />
          <span>I understand this will move the selected Gmail thread to trash.</span>
        </label>
      ) : null}

      <div className="confirmation-actions">
        <button
          className="secondary-button"
          disabled={Boolean(confirmationBusy)}
          onClick={() => void resolvePendingConfirmation("cancel")}
          type="button"
        >
          {confirmationBusy === "cancel" ? "Cancelling..." : "Cancel"}
        </button>
        {(pendingConfirmation.preview.editable_fields?.length ?? 0) > 0 ? (
          <button
            className="secondary-button"
            disabled={Boolean(confirmationBusy) || !confirmationCanSubmit}
            onClick={() => void resolvePendingConfirmation("edit")}
            type="button"
          >
            {confirmationBusy === "edit" ? "Applying edits..." : "Edit and approve"}
          </button>
        ) : null}
        <button
          className="primary-button"
          disabled={
            Boolean(confirmationBusy) ||
            !confirmationCanSubmit ||
            (pendingConfirmation.risk_class === "destructive" && !destructiveConfirmed)
          }
          onClick={() => void resolvePendingConfirmation("approve")}
          type="button"
        >
          {confirmationBusy === "approve" ? "Approving..." : "Approve"}
        </button>
      </div>
    </aside>
  ) : null;

  const resolvePendingConfirmation = async (action: ConfirmationAction) => {
    if (!pendingConfirmation) {
      return;
    }

    followTranscriptProgress();
    setConfirmationBusy(action);
    setChatError(null);
    try {
      if (action === "approve") {
        const response = isEditableConfirmation
          ? await editConfirmation(
            pendingConfirmation.id,
            editableConfirmationPayload(confirmationDraft, confirmationEditableFields),
          )
          : await approveConfirmation(pendingConfirmation.id);
        applyConfirmationResolution(response);
      }

      if (action === "edit") {
        const response = await editConfirmation(
          pendingConfirmation.id,
          editableConfirmationPayload(confirmationDraft, confirmationEditableFields),
        );
        applyConfirmationResolution(response);
      }

      if (action === "cancel") {
        const response = await cancelConfirmation(pendingConfirmation.id);
        applyConfirmationResolution(response);
      }
    } catch (requestError) {
      setChatError(requestError instanceof Error ? requestError.message : "Unable to resolve the pending confirmation.");
    } finally {
      setConfirmationBusy(null);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await sendMessage(draft);
  };

  const handleComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) {
      return;
    }

    event.preventDefault();
    if (chatBusy || !draft.trim()) {
      return;
    }

    void sendMessage(draft);
  };

  const loadMoreSessions = async () => {
    if (status !== "authenticated" || sessionsLoadingMore || !sessionsHasMore) {
      return;
    }

    setSessionsLoadingMore(true);
    try {
      const nextPage = await fetchSessions(SESSION_PAGE_SIZE, sessions.length);
      setSessions((currentSessions) => mergeSessionPages(currentSessions, nextPage));
      setSessionsHasMore(nextPage.length === SESSION_PAGE_SIZE);
    } catch (requestError) {
      setChatError(
        requestError instanceof Error ? requestError.message : "Unable to load older conversations.",
      );
    } finally {
      setSessionsLoadingMore(false);
    }
  };

  const handleSessionListScroll = (event: UIEvent<HTMLDivElement>) => {
    const element = event.currentTarget;
    if (element.scrollTop + element.clientHeight >= element.scrollHeight - 96) {
      void loadMoreSessions();
    }
  };

  const toolCallsForMessage = (message: StoredMessage): ToolCallRecord[] => {
    return activeSession?.tool_calls.filter((toolCall) => toolCall.message_id === message.id) ?? [];
  };

  // Single composer, rendered in both the empty (centered cluster) and conversation
  // (bottom-pinned) states so it stays identical, claude.ai-style.
  const composerForm = !pendingConfirmation ? (
    <>
      {composerAttachments.length > 0 || composerUploadBusy ? (
        <div className="composer-attachments">
          {composerAttachments.map((item) => (
            <span className="composer-attachment-chip" key={item.id}>
              <Paperclip aria-hidden="true" size={12} />
              <span className="composer-attachment-name">{item.filename}</span>
              <span className="composer-attachment-size">{formatDriveFileSize(item.size_bytes)}</span>
              <button
                aria-label={`Remove ${item.filename}`}
                className="composer-attachment-remove"
                onClick={() => void removeComposerAttachment(item.id)}
                type="button"
              >
                <X aria-hidden="true" size={12} />
              </button>
            </span>
          ))}
          {composerUploadBusy ? (
            <span className="composer-attachment-chip uploading">
              <RotateCw aria-hidden="true" className="gm-spin" size={12} />
              <span>Staging…</span>
            </span>
          ) : null}
        </div>
      ) : null}
      <form className="composer-form" onSubmit={handleSubmit}>
        <textarea
          className="composer-textarea"
          disabled={chatBusy}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={handleComposerKeyDown}
          placeholder="How can I help with your workspace?"
          ref={composerRef}
          rows={1}
          value={draft}
        />
        <div className="composer-actions">
          <button
            aria-label="Attach files for the assistant"
            className="composer-attach"
            disabled={chatBusy || composerUploadBusy}
            onClick={() => composerFileInputRef.current?.click()}
            title="Attach files (staged for the assistant, max 24 h)"
            type="button"
          >
            <Paperclip aria-hidden="true" size={16} />
          </button>
          <input
            hidden
            multiple
            onChange={(event) => void handleComposerFilesChange(event)}
            ref={composerFileInputRef}
            type="file"
          />
          <VoiceDictation
            disabled={chatBusy}
            onError={(message) => setChatError(message)}
            onTranscript={(text, isFinal) => {
              if (!isFinal) return;
              setDraft((current) => (current ? `${current.trimEnd()} ${text}` : text));
            }}
          />
          <div className="composer-actions-right">
            <span className="composer-hint" aria-hidden="true">⏎ send · ⇧⏎ newline</span>
            <button
              aria-label={chatBusy ? "Working" : "Send message"}
              className="composer-send"
              disabled={chatBusy || !draft.trim()}
              title="Send"
              type="submit"
            >
              <ArrowUp size={18} aria-hidden="true" />
            </button>
          </div>
        </div>
      </form>
      <p className="composer-disclaimer">GWiz is AI and can make mistakes. Please double-check responses.</p>
    </>
  ) : null;

  if (status === "authenticated" && user) {
    return (
      <div className="page-shell workspace-page-shell">
        <div className="page-grid" />
        <main className="workspace-layout">
          <section className="workspace-frame">
            <SettingsPanel open={settingsOpen} onClose={() => setSettingsOpen(false)} />
            <NasaTlxModal
              onClose={() => setTlxPrompt(null)}
              open={Boolean(tlxPrompt)}
              sessionId={activeSession?.session.id ?? ""}
              taskId={tlxPrompt?.taskId ?? ""}
              userId={user.email}
            />
            <button
              className="tlx-dock-button"
              onClick={() =>
                setTlxPrompt({ taskId: activeSession ? `manual:${activeSession.session.id}` : "manual" })
              }
              title="Rate the workload of your last task (NASA-TLX)"
              type="button"
            >
              <Gauge size={15} aria-hidden="true" />
              Rate workload
            </button>
            {composeDraft ? (
              <GmailCompose
                draft={composeDraft}
                key={composeNonce}
                onClose={() => setComposeDraft(null)}
                onSent={handleComposeSent}
              />
            ) : null}
            {gmailSnackbar ? (
              <div className="gm-snackbar" role="status">
                {gmailSnackbar}
              </div>
            ) : null}

            {demoMode ? (
              <div className="demo-mode-banner" role="alert">
                <strong>DEMO MODE</strong>
                <span>
                  Workspace data shown for Gmail threads, Calendar events, and Drive files is canned. Disable <code>WORKSPACE_DEMO_MODE</code> in the backend <code>.env</code> to see real data.
                </span>
              </div>
            ) : null}
            {error ? (
              <DismissibleBanner className="error-banner" onDismiss={() => useAuthStore.setState({ error: null })}>
                {error}
              </DismissibleBanner>
            ) : null}
            {healthError ? (
              <DismissibleBanner className="error-banner" onDismiss={() => setHealthError(null)}>
                {healthError}
              </DismissibleBanner>
            ) : null}
            {chatError ? (
              <DismissibleBanner className="error-banner" onDismiss={() => setChatError(null)}>
                {chatError}
              </DismissibleBanner>
            ) : null}
            {driveError ? (
              <DismissibleBanner className="error-banner" onDismiss={() => setDriveError(null)}>
                {driveError}
              </DismissibleBanner>
            ) : null}
            {gmailError ? (
              <DismissibleBanner className="error-banner" onDismiss={() => setGmailError(null)}>
                {gmailError}
              </DismissibleBanner>
            ) : null}
            {calendarError ? (
              <DismissibleBanner className="error-banner" onDismiss={() => setCalendarError(null)}>
                {calendarError}
              </DismissibleBanner>
            ) : null}
            {genericPanel.error ? (
              <DismissibleBanner
                className="error-banner"
                onDismiss={() => setGenericPanel((current) => ({ ...current, error: null }))}
              >
                {genericPanel.error}
              </DismissibleBanner>
            ) : null}
            {!gwsAvailable && !dismissedBanners.has("gws-unavailable") ? (
              <DismissibleBanner
                className="info-banner gws-unavailable-banner"
                onDismiss={() => dismissBanner("gws-unavailable")}
              >
                <div className="scope-upgrade-copy">
                  <strong>Workspace CLI not detected</strong>
                  <p className="panel-copy">
                    The backend looked for the <code>gws</code> binary at <code>{gwsConfiguredPath || "(unset)"}</code> and did not find it. Without the CLI, all Workspace tool calls (Gmail, Calendar, Drive, etc.) will fail. Install the gws CLI from <a href="https://github.com/googleworkspace/cli" rel="noreferrer noopener" target="_blank">googleworkspace/cli</a> and restart the backend, or set <code>GWS_BIN_PATH</code> in your <code>.env</code>.
                  </p>
                </div>
                <div className="scope-upgrade-actions">
                  <button
                    className="primary-button compact-button"
                    onClick={() => window.location.reload()}
                    type="button"
                  >
                    Refresh status
                  </button>
                </div>
              </DismissibleBanner>
            ) : null}
            {fullWorkspaceScopeNotice && !dismissedBanners.has("full-workspace-scope") ? (
              <DismissibleBanner
                className="info-banner scope-upgrade-banner advisory"
                onDismiss={() => dismissBanner("full-workspace-scope")}
              >
                <div className="scope-upgrade-copy">
                  <strong>{fullWorkspaceScopeNotice.title}</strong>
                  <p className="panel-copy">{fullWorkspaceScopeNotice.detail}</p>
                </div>
                <div className="scope-upgrade-actions">
                  <button
                    className="primary-button compact-button"
                    disabled={scopeUpgradeBusy}
                    onClick={() => void requestServiceScopeUpgrade(fullWorkspaceScopeNotice.scopes)}
                    type="button"
                  >
                    {scopeUpgradeBusy ? "Redirecting..." : fullWorkspaceScopeNotice.buttonLabel}
                  </button>
                </div>
              </DismissibleBanner>
            ) : null}
            {activeServiceScopeNotice && !dismissedBanners.has(`active-scope:${activeGenericPanelService ?? ""}`) ? (
              <DismissibleBanner
                className={`info-banner scope-upgrade-banner ${activeServiceScopeNotice.tone === "advisory" ? "advisory" : "missing"}`}
                onDismiss={() => dismissBanner(`active-scope:${activeGenericPanelService ?? ""}`)}
              >
                <div className="scope-upgrade-copy">
                  <strong>{activeServiceScopeNotice.title}</strong>
                  <p className="panel-copy">{activeServiceScopeNotice.detail}</p>
                </div>
                <div className="scope-upgrade-actions">
                  <button
                    className="primary-button compact-button"
                    disabled={scopeUpgradeBusy}
                    onClick={() => void requestServiceScopeUpgrade(activeServiceScopeNotice.scopes)}
                    type="button"
                  >
                    {scopeUpgradeBusy ? "Redirecting..." : activeServiceScopeNotice.buttonLabel}
                  </button>
                </div>
              </DismissibleBanner>
            ) : null}
            {activeGenericPanelService === "classroom" && hasClassroomAccess && !hasClassroomTeacherAccess && !dismissedBanners.has("classroom-teacher-scope") ? (
              <DismissibleBanner
                className="info-banner scope-upgrade-banner advisory"
                onDismiss={() => dismissBanner("classroom-teacher-scope")}
              >
                <div className="scope-upgrade-copy">
                  <strong>Teaching a course?</strong>
                  <p className="panel-copy">
                    Grant teacher-level Classroom access to view student rosters, grade submissions, and manage student-facing coursework. Student features keep working without this.
                  </p>
                </div>
                <div className="scope-upgrade-actions">
                  <button
                    className="primary-button compact-button"
                    disabled={scopeUpgradeBusy}
                    onClick={() => void requestServiceScopeUpgrade(missingClassroomTeacherScopes)}
                    type="button"
                  >
                    {scopeUpgradeBusy ? "Redirecting..." : "Grant teacher access"}
                  </button>
                </div>
              </DismissibleBanner>
            ) : null}

            <div
              className={`workspace-columns ${servicePaneCollapsed ? "service-collapsed" : ""}`}
              ref={workspaceColumnsRef}
              style={workspaceColumnsStyle}
            >
              <aside className={`workspace-conversations panel-surface ${conversationsCollapsed ? "collapsed" : ""}`}>
                {!conversationsCollapsed ? (
                  <div className="rail-brand">
                    <span className="rail-wordmark" title="GWiz — Google WorkSpace assistant">GWiz</span>
                  </div>
                ) : (
                  <div className="rail-brand collapsed">
                    <span className="rail-wordmark-mark" title="GWiz — Google WorkSpace assistant" aria-label="GWiz">G</span>
                  </div>
                )}
                <div className={`conversation-rail-toolbar ${conversationsCollapsed ? "collapsed" : ""}`}>
                  <button
                    aria-label={conversationsCollapsed ? "Expand sidebar" : "Collapse sidebar"}
                    className="icon-button workspace-menu-toggle"
                    onClick={() => setConversationsCollapsed((currentValue) => !currentValue)}
                    title={conversationsCollapsed ? "Expand sidebar" : "Collapse sidebar"}
                    type="button"
                  >
                    <PanelLeft size={18} aria-hidden="true" />
                  </button>
                  {!conversationsCollapsed ? (
                    <button className="new-chat-button" onClick={() => void startNewSession()} type="button">
                      <Plus size={16} aria-hidden="true" />
                      <span>New chat</span>
                    </button>
                  ) : (
                    <button
                      aria-label="New chat"
                      className="icon-button"
                      onClick={() => void startNewSession()}
                      title="New chat"
                      type="button"
                    >
                      <Plus size={18} aria-hidden="true" />
                    </button>
                  )}
                </div>

                {!conversationsCollapsed ? (
                  <div className="rail-search">
                    <Search size={15} aria-hidden="true" className="rail-search-icon" />
                    <input
                      aria-label="Search conversations"
                      className="rail-search-input"
                      onChange={(event) => setSessionSearch(event.target.value)}
                      placeholder="Search chats"
                      ref={railSearchRef}
                      type="text"
                      value={sessionSearch}
                    />
                  </div>
                ) : (
                  <button
                    aria-label="Search conversations"
                    className="icon-button rail-collapsed-search"
                    onClick={() => {
                      setConversationsCollapsed(false);
                      setPendingSearchFocus(true);
                    }}
                    title="Search"
                    type="button"
                  >
                    <Search size={18} aria-hidden="true" />
                  </button>
                )}

                {!conversationsCollapsed ? (
                  <div className="session-list conversation-rail" onScroll={handleSessionListScroll}>
                    <p className="eyebrow conversation-rail-label">Recents</p>
                    {(() => {
                      const query = sessionSearch.trim().toLowerCase();
                      const visibleSessions = query
                        ? sessions.filter((session) =>
                            (session.title || "Untitled conversation").toLowerCase().includes(query),
                          )
                        : sessions;

                      if (!visibleSessions.length) {
                        return (
                          <p className="session-list-note">
                            {query ? "No conversations match your search." : "No conversations yet."}
                          </p>
                        );
                      }

                      return visibleSessions.map((session) => (
                        <div
                          className={`session-row ${activeSession?.session.id === session.id ? "active" : ""} ${rowMenuOpenId === session.id ? "menu-open" : ""}`}
                          key={session.id}
                        >
                          {rowRenameId === session.id ? (
                            <input
                              aria-label="Rename conversation"
                              autoFocus
                              className="session-row-rename"
                              onBlur={() => {
                                // Commit on blur only when the title actually changed;
                                // otherwise treat the blur as a cancel (no network call),
                                // so accidental dismissals don't fire a rename.
                                const next = rowRenameDraft.trim();
                                if (!next || next === (session.title || "Untitled conversation")) {
                                  setRowRenameId(null);
                                  return;
                                }
                                void renameSessionById(session.id, rowRenameDraft);
                              }}
                              onChange={(event) => setRowRenameDraft(event.target.value)}
                              onClick={(event) => event.stopPropagation()}
                              onKeyDown={(event) => {
                                if (event.key === "Enter") {
                                  event.preventDefault();
                                  void renameSessionById(session.id, rowRenameDraft);
                                } else if (event.key === "Escape") {
                                  setRowRenameId(null);
                                }
                              }}
                              value={rowRenameDraft}
                            />
                          ) : (
                            <button
                              className="session-row-open"
                              onClick={() => void openSession(session.id)}
                              onDoubleClick={() => {
                                setRowRenameId(session.id);
                                setRowRenameDraft(session.title || "Untitled conversation");
                              }}
                              type="button"
                            >
                              <span className="session-row-title">{session.title || "Untitled conversation"}</span>
                              <span className="session-row-meta">Updated {formatSessionTimestamp(session.updated_at)}</span>
                            </button>
                          )}
                          <div className="session-row-menu-wrap">
                            <button
                              aria-expanded={rowMenuOpenId === session.id}
                              aria-haspopup="menu"
                              aria-label="Conversation actions"
                              className="session-row-menu-btn"
                              onClick={() => {
                                setRowMenuOpenId((current) => (current === session.id ? null : session.id));
                                setRowDeleteConfirmId(null);
                              }}
                              title="Conversation actions"
                              type="button"
                            >
                              <MoreHorizontal size={16} aria-hidden="true" />
                            </button>
                            {rowMenuOpenId === session.id ? (
                              <div className="chat-actions-menu" role="menu">
                                {rowDeleteConfirmId === session.id ? (
                                  <button
                                    className="chat-actions-menu-item danger"
                                    onClick={() => void deleteSessionById(session.id)}
                                    role="menuitem"
                                    type="button"
                                  >
                                    Confirm delete
                                  </button>
                                ) : (
                                  <>
                                    <button
                                      className="chat-actions-menu-item"
                                      onClick={() => {
                                        setRowMenuOpenId(null);
                                        setRowRenameId(session.id);
                                        setRowRenameDraft(session.title || "Untitled conversation");
                                      }}
                                      role="menuitem"
                                      type="button"
                                    >
                                      Rename
                                    </button>
                                    <button
                                      className="chat-actions-menu-item danger"
                                      onClick={() => setRowDeleteConfirmId(session.id)}
                                      role="menuitem"
                                      type="button"
                                    >
                                      Delete
                                    </button>
                                  </>
                                )}
                              </div>
                            ) : null}
                          </div>
                        </div>
                      ));
                    })()}

                    {sessionsLoadingMore ? <p className="session-list-note">Loading older conversations...</p> : null}
                    {!sessionsHasMore && sessions.length > 0 && !sessionSearch.trim() ? (
                      <p className="session-list-note">You are looking at the oldest saved conversations available.</p>
                    ) : null}
                  </div>
                ) : null}

                {!conversationsCollapsed ? (
                  <div className="conversation-rail-footer">
                    <div className="account-chip">
                      {user.picture_url ? (
                        <img alt={user.name ?? user.email} className="user-avatar account-avatar" src={user.picture_url} />
                      ) : (
                        <div className="user-avatar placeholder account-avatar">{(user.name ?? user.email).slice(0, 1)}</div>
                      )}
                      <span className="account-email">{user.email}</span>
                    </div>
                    <div className="account-actions">
                      <button
                        aria-label="Open settings"
                        className="secondary-button compact-button"
                        onClick={() => setSettingsOpen(true)}
                        type="button"
                      >
                        Settings
                      </button>
                      <button className="secondary-button compact-button" onClick={() => void signOut()} type="button">
                        Sign out
                      </button>
                    </div>
                  </div>
                ) : (
                  <button
                    aria-label="Expand sidebar"
                    className="rail-collapsed-account"
                    onClick={() => setConversationsCollapsed(false)}
                    title={user.email}
                    type="button"
                  >
                    {user.picture_url ? (
                      <img alt={user.name ?? user.email} className="user-avatar account-avatar" src={user.picture_url} />
                    ) : (
                      <div className="user-avatar placeholder account-avatar">{(user.name ?? user.email).slice(0, 1)}</div>
                    )}
                  </button>
                )}
              </aside>

              <section className="workspace-chat-panel panel-surface">
                <div className="chat-shell workspace-chat-shell">
                  {activeSession && activeSession.messages.length > 0 ? (
                  <div className="chat-toolbar">
                    <div className="chat-toolbar-title">
                      {sessionRenameOpen ? (
                        <input
                          className="session-title-input"
                          disabled={sessionActionBusy === "rename"}
                          onChange={(event) => setSessionTitleDraft(event.target.value)}
                          value={sessionTitleDraft}
                        />
                      ) : (
                        <div className="chat-title-wrap" ref={chatActionsMenuRef}>
                          <h3
                            onDoubleClick={() => {
                              setSessionTitleDraft(activeSession?.session.title ?? "");
                              setSessionRenameOpen(true);
                            }}
                            title="Double-click to rename"
                          >
                            {activeSession?.session.title ?? "Conversation"}
                          </h3>
                          <button
                            aria-expanded={chatActionsMenuOpen}
                            aria-haspopup="menu"
                            aria-label="Conversation actions"
                            className="chat-title-chevron"
                            disabled={Boolean(sessionActionBusy)}
                            onClick={() => setChatActionsMenuOpen((current) => !current)}
                            ref={chatActionsTriggerRef}
                            title="Conversation actions"
                            type="button"
                          >
                            <ChevronDown size={16} aria-hidden="true" />
                          </button>
                          {chatActionsMenuOpen ? (
                            <div className="chat-actions-menu" role="menu">
                              <button
                                className="chat-actions-menu-item"
                                onClick={() => {
                                  setChatActionsMenuOpen(false);
                                  setSessionTitleDraft(activeSession?.session.title ?? "");
                                  setSessionRenameOpen(true);
                                }}
                                role="menuitem"
                                type="button"
                              >
                                Rename
                              </button>
                              <button
                                className="chat-actions-menu-item danger"
                                onClick={() => {
                                  setChatActionsMenuOpen(false);
                                  setSessionDeleteConfirming(true);
                                }}
                                role="menuitem"
                                type="button"
                              >
                                Delete
                              </button>
                            </div>
                          ) : null}
                        </div>
                      )}
                    </div>
                    <div className="chat-toolbar-actions">
                      {sessionRenameOpen ? (
                        <>
                          <button
                            className="secondary-button compact-button"
                            disabled={Boolean(sessionActionBusy)}
                            onClick={() => {
                              setSessionRenameOpen(false);
                              setSessionTitleDraft(activeSession?.session.title ?? "");
                            }}
                            type="button"
                          >
                            Cancel
                          </button>
                          <button
                            className="primary-button compact-button"
                            disabled={sessionActionBusy === "rename" || !sessionTitleDraft.trim()}
                            onClick={() => void renameCurrentSession()}
                            type="button"
                          >
                            {sessionActionBusy === "rename" ? "Saving..." : "Save"}
                          </button>
                        </>
                      ) : sessionDeleteConfirming ? (
                        <>
                          <button
                            className="secondary-button compact-button"
                            disabled={Boolean(sessionActionBusy)}
                            onClick={() => setSessionDeleteConfirming(false)}
                            type="button"
                          >
                            Keep
                          </button>
                          <button
                            className="secondary-button compact-button danger-button"
                            disabled={sessionActionBusy === "delete"}
                            onClick={() => void deleteCurrentSession()}
                            type="button"
                          >
                            {sessionActionBusy === "delete" ? "Deleting..." : "Delete"}
                          </button>
                        </>
                      ) : null}
                    </div>
                  </div>
                  ) : null}

                  <div className="workspace-chat-content">
                    {contextLabel ? <div className="info-banner chat-context-banner">{contextLabel}</div> : null}

                    {chatBootstrapping && !activeSession ? (
                      <div className="loading-state">
                        <div className="loading-line" />
                        <div className="loading-line short" />
                        <div className="loading-line" />
                      </div>
                    ) : null}

                    {activeSession ? (
                      activeSession.messages.length ? (
                      <>
                      <div className="transcript workspace-transcript">
                        <div className="transcript-inner">
                            {activeSession.messages.map((message, messageIndex) => {
                              const toolCalls = toolCallsForMessage(message);
                              const metadata = parseMessageMetadata(message.metadata_json);
                              const promptOptions = metadata?.prompt_options?.options ?? [];
                              const isLastAssistant =
                                message.role === "assistant" &&
                                messageIndex === activeSession.messages.length - 1;
                              // Review fix High #5 + Round 3 Medium C:
                              // "Refresh from source" re-asks the user's
                              // ORIGINAL question prefixed with a
                              // verification phrase. Walking back one
                              // message is wrong when the immediately-
                              // preceding user message is a clarification
                              // answer — that would yield e.g.
                              // "recheck: GRS" instead of "recheck:
                              // marks?". We walk past clarification
                              // answers (which carry _clarification_answer_for
                              // in metadata_json) to find the original
                              // user prompt.
                              const originalUserMessage = (() => {
                                if (!isLastAssistant) return undefined;
                                for (let i = messageIndex - 1; i >= 0; i -= 1) {
                                  const m = activeSession.messages[i];
                                  if (!m || m.role !== "user") continue;
                                  const meta = parseMessageMetadata(m.metadata_json);
                                  // Skip clarification answers — they're
                                  // not "the question". Use widened
                                  // index access since the typed
                                  // MessageMetadata doesn't list this
                                  // internal-only key.
                                  if (meta && (meta as unknown as Record<string, unknown>)._clarification_answer_for) {
                                    continue;
                                  }
                                  return m;
                                }
                                return undefined;
                              })();
                              const refreshText = (
                                originalUserMessage
                                  ? `recheck: ${originalUserMessage.content}`
                                  : "recheck"
                              );
                              const clarification = metadata?._planner_clarification;
                              const showClarification =
                                Boolean(clarification) && isLastAssistant && !pendingConfirmation;
                              const clarificationErrorMessage =
                                clarificationError &&
                                clarification &&
                                clarificationError.sessionId === activeSession.session.id &&
                                clarificationError.clarificationId === clarification.clarification_id
                                  ? clarificationError.message
                                  : undefined;
                              return (
                                <article
                                  className={`message-card ${message.role === "user" ? "user" : "assistant"}${
                                    message.role === "assistant" && revealMessageIdsRef.current.has(message.id)
                                      ? " message-reveal"
                                      : ""
                                  }`}
                                  id={messageElementId(message.id)}
                                  key={message.id}
                                >
                                  {message.role === "assistant" ? (
                                    <MarkdownMessage content={message.content} />
                                  ) : (
                                    <p className="message-body">{message.content}</p>
                                  )}
                                  {message.role === "assistant" ? (
                                    <StructuredBlocksRenderer
                                      blocks={metadata?.structured_blocks}
                                      onRefreshFromSource={
                                        // PR-3 #23 + High #5 review fix:
                                        // only show on the most recent
                                        // assistant message; send the
                                        // original question prefixed with
                                        // "recheck:" so R1 arms AND the
                                        // model knows WHAT to re-verify.
                                        isLastAssistant
                                          ? () => void sendMessage(refreshText)
                                          : undefined
                                      }
                                      refreshDisabled={chatBusy}
                                    />
                                  ) : null}
                                  {message.role === "assistant" && message.content.trim() ? (
                                    <div className="message-actions">
                                      <button
                                        aria-label="Copy message"
                                        className="message-action-button"
                                        onClick={() => {
                                          void navigator.clipboard?.writeText(message.content);
                                          setCopiedMessageId(message.id);
                                          window.setTimeout(
                                            () => setCopiedMessageId((current) => (current === message.id ? null : current)),
                                            1500,
                                          );
                                        }}
                                        title="Copy"
                                        type="button"
                                      >
                                        <Copy size={14} aria-hidden="true" />
                                        <span>{copiedMessageId === message.id ? "Copied" : "Copy"}</span>
                                      </button>
                                    </div>
                                  ) : null}
                                  {showClarification && clarification && activeSession ? (
                                    <ClarificationCard
                                      clarification={clarification}
                                      disabled={chatBusy}
                                      errorMessage={clarificationErrorMessage}
                                      onSubmit={async (answer) => {
                                        await handleClarificationSubmit(
                                          activeSession.session.id,
                                          clarification.clarification_id,
                                          answer,
                                        );
                                      }}
                                    />
                                  ) : null}
                                  {isLastAssistant && promptOptions.length > 0 && !pendingConfirmation && !showClarification ? (
                                    <div className="prompt-option-chips">
                                      {promptOptions.map((option) => (
                                        <button
                                          className="prompt-option-chip"
                                          disabled={chatBusy}
                                          key={option.value}
                                          onClick={() => void sendMessage(option.value)}
                                          type="button"
                                        >
                                          {option.label}
                                        </button>
                                      ))}
                                    </div>
                                  ) : null}
                                  {toolCalls.length ? (
                                    (() => {
                                      const fallbackCount = toolCalls.filter(
                                        (tc) => tc.metadata?.via_fallback,
                                      ).length;
                                      return (
                                        <p className="tool-note">
                                          Workspace reads executed: {toolCalls.length}
                                          {fallbackCount > 0 ? (
                                            <span
                                              className="tool-badge tool-badge-fallback"
                                              title="Some calls bypassed the gws CLI and went straight to Google's REST API because the CLI was unavailable or failed. The data is real, just sourced differently."
                                            >
                                              {fallbackCount} via REST fallback
                                            </span>
                                          ) : null}
                                        </p>
                                      );
                                    })()
                                  ) : null}
                                </article>
                              );
                            })}
                            {chatBusy && !pendingConfirmation ? <ThinkingIndicator /> : null}
                            {pendingConfirmationPanel ? <div className="transcript-confirmation">{pendingConfirmationPanel}</div> : null}
                            <div className="transcript-bottom-anchor" ref={transcriptBottomAnchorRef} aria-hidden="true" />
                        </div>
                      </div>

                      {composerForm}
                      </>
                      ) : (
                        <div className="chat-empty-cluster">
                          <h1 className="greeting-headline">
                            <Sparkles className="greeting-mark" size={26} aria-hidden="true" />
                            <span>{greeting}</span>
                          </h1>
                          {composerForm}
                          {chatBusy ? <ThinkingIndicator /> : null}
                          <div className="starter-grid">
                            {starterPrompts.map((prompt) => (
                              <button
                                className="starter-button"
                                key={prompt}
                                onClick={() => void sendMessage(prompt)}
                                type="button"
                              >
                                {prompt}
                              </button>
                            ))}
                          </div>
                        </div>
                      )
                    ) : null}
                  </div>
                </div>
              </section>

              {!servicePaneCollapsed ? (
                <div
                  aria-label="Resize workspace service"
                  className="workspace-splitter"
                  onMouseDown={(event) => {
                    event.preventDefault();
                    setServiceResizeState({ startX: event.clientX, startWidth: servicePaneWidth });
                  }}
                  role="separator"
                />
              ) : null}

              <section className={`workspace-service panel-surface ${servicePaneCollapsed ? "collapsed" : ""}`}>
                <button
                  aria-label="Open workspace panel"
                  className="service-expand-tab"
                  onClick={() => setServicePaneCollapsed(false)}
                  title="Open workspace panel"
                  type="button"
                >
                  <PanelRightOpen size={18} aria-hidden="true" />
                </button>
                <div className="workspace-pane-header service-pane-header">
                  <div>
                    <p className="eyebrow">Workspace service</p>
                    <h3>{activeServiceLabel}</h3>
                  </div>
                  <div className="service-pane-header-actions">
                    <select
                      className="service-switcher"
                      onChange={(event) => setActiveService(event.target.value as WorkspaceService)}
                      value={activeService}
                    >
                      {WORKSPACE_SERVICES.map((service) => (
                        <option key={service.id} value={service.id}>
                          {service.label}
                        </option>
                      ))}
                    </select>
                    <button
                      aria-label="Collapse workspace panel"
                      className="icon-button"
                      onClick={() => setServicePaneCollapsed(true)}
                      title="Collapse panel"
                      type="button"
                    >
                      <PanelRightClose size={18} aria-hidden="true" />
                    </button>
                  </div>
                </div>

                <div
                  className={`service-grid ${activeService === "gmail" || activeService === "drive" || activeService === "classroom" ? "single-shell" : ""}`}
                  style={serviceGridStyle}
                >
                  {activeService === "gmail" ? (
                    <section className="service-subpanel gm-shell">
                      <div className="gm-topbar">
                        <form
                          className="gm-search"
                          onSubmit={(event) => {
                            event.preventDefault();
                            submitGmailSearch();
                          }}
                          role="search"
                        >
                          <Search aria-hidden="true" className="gm-search-icon" size={16} />
                          <input
                            aria-label="Search mail"
                            className="gm-search-input"
                            onChange={(event) => setGmailSearchDraft(event.target.value)}
                            placeholder="Search mail"
                            type="text"
                            value={gmailSearchDraft}
                          />
                          {gmailSearchDraft || gmailSearchQuery ? (
                            <button
                              aria-label="Clear search"
                              className="gm-search-clear"
                              onClick={clearGmailSearch}
                              title="Clear search"
                              type="button"
                            >
                              <X aria-hidden="true" size={15} />
                            </button>
                          ) : null}
                        </form>
                      </div>

                      <div className="gm-body">
                        <nav aria-label="Gmail mailboxes" className="gm-rail">
                          <button
                            className="gm-compose"
                            onClick={startComposeFromGmail}
                            title="Compose a new email"
                            type="button"
                          >
                            <Pencil aria-hidden="true" size={15} />
                            <span>Compose</span>
                          </button>
                          {GMAIL_MAILBOXES.map((mailbox) => {
                            const MailboxIcon = GMAIL_MAILBOX_ICONS[mailbox.labelId] ?? Inbox;
                            const isActiveMailbox = mailbox.labelId === gmailLabelId && !gmailSearchQuery;
                            return (
                              <button
                                className={`gm-label ${isActiveMailbox ? "active" : ""}`}
                                disabled={gmailLoading || gmailLoadingMore}
                                key={`${mailbox.labelId || "all"}-${mailbox.label}`}
                                onClick={() => changeGmailMailbox(mailbox.labelId)}
                                type="button"
                              >
                                <MailboxIcon aria-hidden="true" size={15} />
                                <span>{mailbox.label}</span>
                              </button>
                            );
                          })}
                        </nav>

                        <div className="gm-main">
                          {activeThread || threadLoading ? (
                            <div className="gm-reader">
                              <div className="gm-toolbar gm-reader-toolbar">
                                <button
                                  aria-label={`Back to ${currentGmailMailboxName}`}
                                  className="gm-icon-button"
                                  onClick={closeGmailThread}
                                  title={`Back to ${currentGmailMailboxName}`}
                                  type="button"
                                >
                                  <ArrowLeft aria-hidden="true" size={16} />
                                </button>
                                {activeThread ? (
                                  <>
                                    <button
                                      aria-label="Archive conversation"
                                      className="gm-icon-button"
                                      disabled={gmailActionBusy}
                                      onClick={() => void runGmailThreadAction([activeThread.id], "archive")}
                                      title="Archive"
                                      type="button"
                                    >
                                      <Archive aria-hidden="true" size={15} />
                                    </button>
                                    <button
                                      aria-label="Delete conversation"
                                      className="gm-icon-button"
                                      disabled={gmailActionBusy}
                                      onClick={() => void runGmailThreadAction([activeThread.id], "trash")}
                                      title="Delete"
                                      type="button"
                                    >
                                      <Trash2 aria-hidden="true" size={15} />
                                    </button>
                                    <button
                                      aria-label="Mark as unread"
                                      className="gm-icon-button"
                                      disabled={gmailActionBusy}
                                      onClick={() => void runGmailThreadAction([activeThread.id], "unread")}
                                      title="Mark as unread"
                                      type="button"
                                    >
                                      <Mail aria-hidden="true" size={15} />
                                    </button>
                                    <a
                                      aria-label="Open in Gmail"
                                      className="gm-icon-button gm-external-link"
                                      href={`https://mail.google.com/mail/u/0/#all/${activeThread.id}`}
                                      rel="noreferrer noopener"
                                      target="_blank"
                                      title="Open in Gmail"
                                    >
                                      <ExternalLink aria-hidden="true" size={15} />
                                    </a>
                                  </>
                                ) : null}
                              </div>

                              {threadLoading && !activeThread ? (
                                <div className="loading-state">
                                  <div className="loading-line" />
                                  <div className="loading-line short" />
                                  <div className="loading-line" />
                                </div>
                              ) : activeThread ? (
                                <div className="gm-reader-scroll">
                                  <div className="gm-subject-row">
                                    <h2 className="gm-subject">{activeThread.subject}</h2>
                                    <span className="gm-chip">{gmailSearchQuery ? "Search" : currentGmailMailboxName}</span>
                                  </div>

                                  <div className="gm-thread-meta">
                                    <button
                                      className="gm-meta-toggle"
                                      onClick={() => setThreadMetaExpanded((currentValue) => !currentValue)}
                                      type="button"
                                    >
                                      <span>
                                        {activeThread.message_count} message{activeThread.message_count === 1 ? "" : "s"}
                                        {" · "}
                                        {activeThread.participants.length} participant{activeThread.participants.length === 1 ? "" : "s"}
                                      </span>
                                      <ChevronDown
                                        aria-hidden="true"
                                        className={`gm-meta-chevron ${threadMetaExpanded ? "open" : ""}`}
                                        size={14}
                                      />
                                    </button>
                                    {threadMetaExpanded ? (
                                      <div className="gm-participants">
                                        {activeThread.participants.map((participant) => (
                                          <span className="gm-participant" key={participant}>
                                            {participant}
                                          </span>
                                        ))}
                                      </div>
                                    ) : null}
                                  </div>

                                  <div className="gm-message-list">
                                    {activeThread.messages.map((message) => {
                                      const senderParts = parseSenderParts(message.sender);
                                      const avatarColor = gmailAvatarColor(senderParts.email ?? senderParts.name);
                                      const attachments = (message.attachments ?? []).filter(
                                        (attachment: GmailAttachment) => !attachment.inline,
                                      );
                                      if (!expandedMessageIds.includes(message.id)) {
                                        return (
                                          <button
                                            className="gm-message-collapsed"
                                            key={message.id}
                                            onClick={() => toggleMessageExpanded(message.id)}
                                            type="button"
                                          >
                                            <span className="gm-avatar gm-avatar-sm" style={{ background: avatarColor }}>
                                              {senderParts.name.charAt(0).toUpperCase()}
                                            </span>
                                            <span className="gm-collapsed-sender">{senderParts.name}</span>
                                            <span className="gm-collapsed-snippet">{message.snippet || "(no preview)"}</span>
                                            {attachments.length > 0 ? (
                                              <Paperclip aria-hidden="true" className="gm-collapsed-clip" size={13} />
                                            ) : null}
                                            <span className="gm-collapsed-date">{formatGmailRowDate(message.date)}</span>
                                          </button>
                                        );
                                      }
                                      return (
                                        <article className="gm-message" key={message.id}>
                                          <header
                                            className="gm-message-head"
                                            onClick={() => toggleMessageExpanded(message.id)}
                                          >
                                            <span className="gm-avatar" style={{ background: avatarColor }}>
                                              {senderParts.name.charAt(0).toUpperCase()}
                                            </span>
                                            <div className="gm-message-meta">
                                              <div className="gm-message-topline">
                                                <span className="gm-message-sender">
                                                  <strong>{senderParts.name}</strong>
                                                  {senderParts.email ? (
                                                    <span className="gm-message-email">&lt;{senderParts.email}&gt;</span>
                                                  ) : null}
                                                </span>
                                                <span className="gm-message-date">{formatGmailTimestamp(message.date, "detail")}</span>
                                              </div>
                                              <span className="gm-message-to">to {message.to ?? "me"}</span>
                                            </div>
                                            <button
                                              className={`gm-context-button ${selectedMessageId === message.id ? "active" : ""}`}
                                              onClick={(event) => {
                                                event.stopPropagation();
                                                selectMessageForChat(message.id);
                                              }}
                                              title="Use this message as chat context"
                                              type="button"
                                            >
                                              <Sparkles aria-hidden="true" size={13} />
                                              {selectedMessageId === message.id ? "In chat" : "Use in chat"}
                                            </button>
                                          </header>
                                          {message.html_body ? (
                                            <div
                                              className="gm-message-body reader-message-html"
                                              dangerouslySetInnerHTML={{ __html: sanitizeEmailHtml(message.html_body) }}
                                            />
                                          ) : (
                                            <p className="gm-message-body gm-message-text">
                                              {message.body || message.snippet || "No readable body available."}
                                            </p>
                                          )}
                                          {attachments.length > 0 ? (
                                            <div className="gm-attachments">
                                              <p className="gm-attachments-title">
                                                {attachments.length} attachment{attachments.length === 1 ? "" : "s"}
                                              </p>
                                              <div className="gm-attachment-row">
                                                {attachments.map((attachment: GmailAttachment) => (
                                                  <a
                                                    className="gm-attachment"
                                                    href={gmailAttachmentUrl(message.id, attachment)}
                                                    key={attachment.id}
                                                    rel="noreferrer noopener"
                                                    target="_blank"
                                                    title={attachment.filename}
                                                  >
                                                    {attachment.mime_type.startsWith("image/") ? (
                                                      <Image aria-hidden="true" size={16} />
                                                    ) : (
                                                      <FileText aria-hidden="true" size={16} />
                                                    )}
                                                    <span className="gm-attachment-name">{attachment.filename}</span>
                                                    {attachment.size_bytes != null ? (
                                                      <span className="gm-attachment-size">{formatDriveFileSize(attachment.size_bytes)}</span>
                                                    ) : null}
                                                  </a>
                                                ))}
                                              </div>
                                            </div>
                                          ) : null}
                                        </article>
                                      );
                                    })}
                                  </div>

                                  <div className="gm-reader-actions">
                                    <button className="gm-action-button" onClick={() => startReplyFromGmail("reply")} type="button">
                                      <Reply aria-hidden="true" size={15} />
                                      Reply
                                    </button>
                                    <button className="gm-action-button" onClick={() => startReplyFromGmail("forward")} type="button">
                                      <Forward aria-hidden="true" size={15} />
                                      Forward
                                    </button>
                                  </div>
                                </div>
                              ) : null}
                            </div>
                          ) : (
                            <>
                              <div className="gm-toolbar">
                                <input
                                  aria-label="Select all conversations on this page"
                                  checked={gmailThreads.length > 0 && selectedThreadIds.length === gmailThreads.length}
                                  className="gm-check"
                                  disabled={!gmailThreads.length}
                                  onChange={toggleSelectAllGmailThreads}
                                  title="Select all"
                                  type="checkbox"
                                />
                                <button
                                  aria-label="Refresh"
                                  className="gm-icon-button"
                                  disabled={gmailLoading || gmailLoadingMore}
                                  onClick={refreshGmailThreads}
                                  title="Refresh"
                                  type="button"
                                >
                                  <RotateCw
                                    aria-hidden="true"
                                    className={gmailLoading || gmailLoadingMore ? "gm-spin" : undefined}
                                    size={15}
                                  />
                                </button>
                                {selectedThreadIds.length > 0 ? (
                                  <>
                                    <button
                                      aria-label="Archive selected conversations"
                                      className="gm-icon-button"
                                      disabled={gmailActionBusy}
                                      onClick={() => void runGmailThreadAction(selectedThreadIds, "archive")}
                                      title="Archive"
                                      type="button"
                                    >
                                      <Archive aria-hidden="true" size={15} />
                                    </button>
                                    <button
                                      aria-label="Delete selected conversations"
                                      className="gm-icon-button"
                                      disabled={gmailActionBusy}
                                      onClick={() => void runGmailThreadAction(selectedThreadIds, "trash")}
                                      title="Delete"
                                      type="button"
                                    >
                                      <Trash2 aria-hidden="true" size={15} />
                                    </button>
                                    <button
                                      aria-label="Mark selected as read"
                                      className="gm-icon-button"
                                      disabled={gmailActionBusy}
                                      onClick={() => void runGmailThreadAction(selectedThreadIds, "read")}
                                      title="Mark as read"
                                      type="button"
                                    >
                                      <MailOpen aria-hidden="true" size={15} />
                                    </button>
                                    <button
                                      aria-label="Mark selected as unread"
                                      className="gm-icon-button"
                                      disabled={gmailActionBusy}
                                      onClick={() => void runGmailThreadAction(selectedThreadIds, "unread")}
                                      title="Mark as unread"
                                      type="button"
                                    >
                                      <Mail aria-hidden="true" size={15} />
                                    </button>
                                    <span className="gm-toolbar-note">{selectedThreadIds.length} selected</span>
                                  </>
                                ) : gmailSearchQuery ? (
                                  <span className="gm-toolbar-note">Results for “{gmailSearchQuery}”</span>
                                ) : null}
                                <div className="gm-toolbar-right">
                                  <span className="gm-range">
                                    {gmailThreads.length
                                      ? `${(gmailPageNumber - 1) * GMAIL_PAGE_SIZE + 1}–${(gmailPageNumber - 1) * GMAIL_PAGE_SIZE + gmailThreads.length}`
                                      : "0"}
                                  </span>
                                  <button
                                    aria-label="Newer"
                                    className="gm-icon-button"
                                    disabled={!gmailPageHistory.length || gmailLoadingMore || gmailLoading}
                                    onClick={goToPreviousGmailPage}
                                    title="Newer"
                                    type="button"
                                  >
                                    <ChevronLeft aria-hidden="true" size={16} />
                                  </button>
                                  <button
                                    aria-label="Older"
                                    className="gm-icon-button"
                                    disabled={!gmailNextPageToken || gmailLoadingMore || gmailLoading}
                                    onClick={goToNextGmailPage}
                                    title="Older"
                                    type="button"
                                  >
                                    <ChevronRight aria-hidden="true" size={16} />
                                  </button>
                                </div>
                              </div>

                              {(gmailLoading || gmailLoadingMore) && gmailThreads.length > 0 ? (
                                <div aria-hidden="true" className="gm-progress">
                                  <div className="gm-progress-bar" />
                                </div>
                              ) : null}

                              {gmailLoading && !gmailThreads.length ? (
                                <div className="loading-state">
                                  <div className="loading-line" />
                                  <div className="loading-line short" />
                                  <div className="loading-line" />
                                </div>
                              ) : !gmailThreads.length ? (
                                <div className="chat-empty workspace-empty-state compact-empty-state">
                                  <h3>
                                    {gmailSearchQuery
                                      ? `No results for “${gmailSearchQuery}”`
                                      : `No conversations in ${currentGmailMailboxName}`}
                                  </h3>
                                  <p className="panel-copy">
                                    {gmailSearchQuery
                                      ? "Try different keywords or Gmail operators like from:, subject:, or has:attachment."
                                      : "Switch mailboxes on the left to browse Inbox, Sent, Drafts, and other Gmail folders."}
                                  </p>
                                </div>
                              ) : (
                                <div className="gm-thread-list">
                                  {gmailThreads.map((thread) => {
                                    const senderName = parseSenderParts(thread.sender).name;
                                    const isSelected = selectedThreadIds.includes(thread.id);
                                    return (
                                      <div
                                        className={`gm-row ${thread.unread ? "unread" : "read"} ${isSelected ? "selected" : ""}`}
                                        key={thread.id}
                                      >
                                        <input
                                          aria-label={`Select conversation from ${senderName}`}
                                          checked={isSelected}
                                          className="gm-check"
                                          onChange={() => toggleThreadSelection(thread.id)}
                                          type="checkbox"
                                        />
                                        <button
                                          aria-label={thread.starred ? "Unstar conversation" : "Star conversation"}
                                          className={`gm-star ${thread.starred ? "on" : ""}`}
                                          onClick={() => void toggleThreadStar(thread)}
                                          title={thread.starred ? "Starred" : "Not starred"}
                                          type="button"
                                        >
                                          <Star aria-hidden="true" size={15} />
                                        </button>
                                        <button className="gm-row-main" onClick={() => void openThread(thread.id)} type="button">
                                          <span className="gm-row-sender">
                                            {senderName}
                                            {thread.message_count > 1 ? (
                                              <span className="gm-row-count"> {thread.message_count}</span>
                                            ) : null}
                                          </span>
                                          <span className="gm-row-text">
                                            <span className="gm-row-subject">{thread.subject}</span>
                                            <span className="gm-row-snippet"> — {thread.snippet}</span>
                                          </span>
                                          <span className="gm-row-date">{formatGmailRowDate(thread.date)}</span>
                                        </button>
                                        <div className="gm-row-actions">
                                          <button
                                            aria-label="Archive conversation"
                                            className="gm-icon-button"
                                            disabled={gmailActionBusy}
                                            onClick={() => void runGmailThreadAction([thread.id], "archive")}
                                            title="Archive"
                                            type="button"
                                          >
                                            <Archive aria-hidden="true" size={15} />
                                          </button>
                                          <button
                                            aria-label="Delete conversation"
                                            className="gm-icon-button"
                                            disabled={gmailActionBusy}
                                            onClick={() => void runGmailThreadAction([thread.id], "trash")}
                                            title="Delete"
                                            type="button"
                                          >
                                            <Trash2 aria-hidden="true" size={15} />
                                          </button>
                                          <button
                                            aria-label={thread.unread ? "Mark as read" : "Mark as unread"}
                                            className="gm-icon-button"
                                            disabled={gmailActionBusy}
                                            onClick={() => void runGmailThreadAction([thread.id], thread.unread ? "read" : "unread")}
                                            title={thread.unread ? "Mark as read" : "Mark as unread"}
                                            type="button"
                                          >
                                            {thread.unread ? (
                                              <MailOpen aria-hidden="true" size={15} />
                                            ) : (
                                              <Mail aria-hidden="true" size={15} />
                                            )}
                                          </button>
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                            </>
                          )}
                        </div>
                      </div>
                    </section>
                  ) : activeService === "calendar" ? (
                    <>
                      <section className="service-subpanel calendar-panel">
                        <div className="calendar-panel-header">
                          <div>
                            <p className="eyebrow">Calendar view</p>
                            <div className="calendar-panel-controls">
                              <h3>{calendarRangeLabel}</h3>
                              <span className="gmail-page-chip">{calendarView === "agenda" ? "Agenda" : "Week"}</span>
                            </div>
                          </div>
                          <div className="calendar-view-switcher">
                            <button
                              className={`calendar-view-pill ${calendarView === "agenda" ? "active" : ""}`}
                              onClick={() => setCalendarView("agenda")}
                              type="button"
                            >
                              Agenda
                            </button>
                            <button
                              className={`calendar-view-pill ${calendarView === "week" ? "active" : ""}`}
                              onClick={() => setCalendarView("week")}
                              type="button"
                            >
                              Week
                            </button>
                          </div>
                        </div>

                        <div className="calendar-range-actions">
                          <button
                            className="secondary-button compact-button gmail-page-button"
                            onClick={() => setCalendarAnchorDate((currentValue) => shiftCalendarAnchor(currentValue, -7))}
                            type="button"
                          >
                            Previous span
                          </button>
                          <button
                            className="secondary-button compact-button gmail-page-button"
                            onClick={() => setCalendarAnchorDate((currentValue) => shiftCalendarAnchor(currentValue, 7))}
                            type="button"
                          >
                            Next span
                          </button>
                        </div>

                        {calendarLoading && !calendarEvents.length ? (
                          <div className="loading-state">
                            <div className="loading-line" />
                            <div className="loading-line short" />
                            <div className="loading-line" />
                          </div>
                        ) : !calendarEvents.length ? (
                          <div className="chat-empty workspace-empty-state compact-empty-state">
                            <h3>No events in range</h3>
                            <p className="panel-copy">Try the next or previous span, or switch between agenda and week view.</p>
                          </div>
                        ) : calendarView === "agenda" ? (
                          <div className="calendar-event-list conversation-rail">
                            {calendarEvents.map((event) => (
                              <button
                                className={`calendar-event-row ${activeCalendarEvent?.id === event.id ? "active" : ""}`}
                                key={event.id}
                                onClick={() => void openCalendarEvent(event.id, event.calendar_id)}
                                type="button"
                              >
                                <div className="calendar-event-row-topline">
                                  <strong>{event.title}</strong>
                                  {event.conference_label ? <span className="scope-pill calendar-event-pill">{event.conference_label}</span> : null}
                                </div>
                                <p className="calendar-event-time">{formatCalendarEventDate(event.start, event.end, event.is_all_day, "list")}</p>
                                {event.location ? <p className="calendar-event-meta">{event.location}</p> : null}
                                <p className="calendar-event-meta">{event.attendee_count ? `${event.attendee_count} attendee${event.attendee_count === 1 ? "" : "s"}` : "No attendees"}</p>
                              </button>
                            ))}
                          </div>
                        ) : (
                          <div className="calendar-week-list conversation-rail">
                            {calendarDayGroups.map((dayGroup) => (
                              <section className="calendar-day-group" key={dayGroup.key}>
                                <h4 className="calendar-day-heading">{dayGroup.label}</h4>
                                <div className="calendar-day-events">
                                  {dayGroup.events.map((event) => (
                                    <button
                                      className={`calendar-event-row compact ${activeCalendarEvent?.id === event.id ? "active" : ""}`}
                                      key={event.id}
                                      onClick={() => void openCalendarEvent(event.id, event.calendar_id)}
                                      type="button"
                                    >
                                      <div className="calendar-event-row-topline">
                                        <strong>{event.title}</strong>
                                        {event.conference_label ? <span className="scope-pill calendar-event-pill">{event.conference_label}</span> : null}
                                      </div>
                                      <p className="calendar-event-time">{formatCalendarEventDate(event.start, event.end, event.is_all_day, "list")}</p>
                                    </button>
                                  ))}
                                </div>
                              </section>
                            ))}
                          </div>
                        )}
                      </section>

                      <section className="service-subpanel workspace-reader">
                        <div className="workspace-pane-header">
                          <div>
                            <p className="eyebrow">Event viewer</p>
                            <h3>{activeCalendarEvent?.title ?? "Select a Calendar event"}</h3>
                          </div>
                          <span className="status-chip">
                            {activeCalendarEvent
                              ? activeCalendarEvent.attendee_count
                                ? `${activeCalendarEvent.attendee_count} attendees`
                                : "Event focus"
                              : "Calendar focus"}
                          </span>
                        </div>

                        {calendarDetailLoading && !activeCalendarEvent ? (
                          <div className="loading-state">
                            <div className="loading-line" />
                            <div className="loading-line short" />
                            <div className="loading-line" />
                          </div>
                        ) : activeCalendarEvent ? (
                          <div className="reader-scroll-shell">
                            <div className="calendar-detail-meta">
                              <p>{formatCalendarEventDate(activeCalendarEvent.start, activeCalendarEvent.end, activeCalendarEvent.is_all_day, "detail")}</p>
                              {activeCalendarEvent.location ? <p>{activeCalendarEvent.location}</p> : null}
                              {activeCalendarEvent.status ? <p>Status: {activeCalendarEvent.status}</p> : null}
                            </div>

                            {(activeCalendarEvent.hangout_link || activeCalendarEvent.html_link) ? (
                              <div className="calendar-link-row">
                                {activeCalendarEvent.hangout_link ? (
                                  <a className="secondary-button calendar-link-button" href={activeCalendarEvent.hangout_link} rel="noreferrer noopener" target="_blank">
                                    Open {activeCalendarEvent.conference_label ?? "meeting link"}
                                  </a>
                                ) : null}
                                {activeCalendarEvent.html_link ? (
                                  <a className="secondary-button calendar-link-button" href={activeCalendarEvent.html_link} rel="noreferrer noopener" target="_blank">
                                    Open in Calendar
                                  </a>
                                ) : null}
                              </div>
                            ) : null}

                            {activeCalendarEvent.recurrence.length ? (
                              <section className="calendar-detail-section">
                                <h4>Recurrence</h4>
                                <div className="calendar-attendee-list">
                                  {activeCalendarEvent.recurrence.map((rule) => (
                                    <p className="calendar-description" key={rule}>{rule}</p>
                                  ))}
                                </div>
                              </section>
                            ) : null}

                            {activeCalendarEvent.description ? (
                              <section className="calendar-detail-section">
                                <h4>Description</h4>
                                <p className="calendar-description">{activeCalendarEvent.description}</p>
                              </section>
                            ) : null}

                            <section className="calendar-detail-section">
                              <h4>Attendees</h4>
                              {activeCalendarEvent.attendees.length ? (
                                <div className="calendar-attendee-list">
                                  {activeCalendarEvent.attendees.map((attendee) => (
                                    <div className="calendar-attendee-row" key={`${attendee.email ?? attendee.name ?? "attendee"}-${attendee.response_status ?? "status"}`}>
                                      <div className="calendar-attendee-copy">
                                        <strong className="calendar-attendee-name">{attendee.name ?? attendee.email ?? "Unnamed attendee"}</strong>
                                        {attendee.email ? <span className="calendar-attendee-email">{attendee.email}</span> : null}
                                      </div>
                                      {attendee.response_status ? <span className="scope-pill">{attendee.response_status}</span> : null}
                                    </div>
                                  ))}
                                </div>
                              ) : (
                                <p className="panel-copy">No attendees are attached to this event.</p>
                              )}
                            </section>
                          </div>
                        ) : (
                          <div className="chat-empty workspace-empty-state">
                            <h3>Select an event</h3>
                            <p className="panel-copy">
                              Open a Calendar event to preview its time, attendees, and meeting links here, then ask the assistant about the selected event.
                            </p>
                          </div>
                        )}
                      </section>
                    </>
                  ) : activeService === "drive" ? (
                    <>
                      <section className="service-subpanel dr-shell">
                        {driveCollection !== "home" ? (
                          <div className="dr-topbar">
                            <div className="gm-search" role="search">
                              <Search aria-hidden="true" className="gm-search-icon" size={16} />
                              <input
                                aria-label="Search in Drive"
                                className="gm-search-input"
                                onChange={(event) => setDriveQuery(event.target.value)}
                                placeholder="Search in Drive"
                                type="text"
                                value={driveQuery}
                              />
                              {driveQuery ? (
                                <button
                                  aria-label="Clear search"
                                  className="gm-search-clear"
                                  onClick={() => setDriveQuery("")}
                                  title="Clear search"
                                  type="button"
                                >
                                  <X aria-hidden="true" size={15} />
                                </button>
                              ) : null}
                            </div>
                          </div>
                        ) : null}

                        <div className="dr-body">
                          <nav aria-label="Drive" className="dr-rail">
                            <div className="dr-new-wrap">
                              <button className="dr-new" onClick={() => setDriveNewMenuOpen((open) => !open)} type="button">
                                <Plus aria-hidden="true" size={18} />
                                <span>New</span>
                              </button>
                              {driveNewMenuOpen ? (
                                <>
                                  <button
                                    aria-label="Close menu"
                                    className="dr-menu-backdrop"
                                    onClick={() => setDriveNewMenuOpen(false)}
                                    type="button"
                                  />
                                  <div className="dr-menu dr-new-menu" role="menu">
                                    <button
                                      className="dr-menu-item"
                                      onClick={() => {
                                        setDriveNewMenuOpen(false);
                                        setDriveNewFolderName("Untitled folder");
                                        setDriveNewFolderOpen(true);
                                      }}
                                      type="button"
                                    >
                                      <FolderPlus aria-hidden="true" size={15} />
                                      <span>New folder</span>
                                    </button>
                                    <button
                                      className="dr-menu-item"
                                      onClick={() => {
                                        setDriveNewMenuOpen(false);
                                        driveFileInputRef.current?.click();
                                      }}
                                      type="button"
                                    >
                                      <Upload aria-hidden="true" size={15} />
                                      <span>File upload</span>
                                    </button>
                                    <button className="dr-menu-item" disabled title="Coming soon" type="button">
                                      <Upload aria-hidden="true" size={15} />
                                      <span>Folder upload</span>
                                    </button>
                                  </div>
                                </>
                              ) : null}
                            </div>
                            {DRIVE_COLLECTIONS.map((entry) => {
                              const CollectionIcon = entry.icon;
                              return (
                                <button
                                  className={`dr-rail-item ${driveCollection === entry.id ? "active" : ""}`}
                                  key={entry.id}
                                  onClick={() => changeDriveCollection(entry.id)}
                                  type="button"
                                >
                                  <CollectionIcon aria-hidden="true" size={15} />
                                  <span>{entry.label}</span>
                                </button>
                              );
                            })}
                            {driveAbout?.storage_in_drive != null || driveAbout?.storage_used != null ? (
                              <div className="dr-rail-storage">
                                <div className="dr-storage-head">
                                  <Cloud aria-hidden="true" size={15} />
                                  <span>Storage</span>
                                </div>
                                {/* Workspace pooled accounts have no personal limit, so the
                                    meter shows the user's own Drive usage instead of a bar. */}
                                <p className="dr-storage-text">
                                  {formatDriveFileSize(driveAbout.storage_in_drive ?? driveAbout.storage_used ?? 0)} used in Drive
                                </p>
                              </div>
                            ) : null}
                          </nav>

                          <div className="dr-main">
                            {driveCollection === "home" ? (
                              <div className="dr-home-hero">
                                <h3 className="dr-home-title">Welcome to Drive</h3>
                                <div className="gm-search dr-home-search" role="search">
                                  <Search aria-hidden="true" className="gm-search-icon" size={16} />
                                  <input
                                    aria-label="Search in Drive"
                                    className="gm-search-input"
                                    onChange={(event) => setDriveQuery(event.target.value)}
                                    placeholder="Search in Drive"
                                    type="text"
                                    value={driveQuery}
                                  />
                                  {driveQuery ? (
                                    <button
                                      aria-label="Clear search"
                                      className="gm-search-clear"
                                      onClick={() => setDriveQuery("")}
                                      title="Clear search"
                                      type="button"
                                    >
                                      <X aria-hidden="true" size={15} />
                                    </button>
                                  ) : null}
                                </div>
                              </div>
                            ) : null}
                            <div className="dr-header">
                              {driveCollection === "home" ? (
                                <span />
                              ) : driveCollection === "my-drive" && driveFolderTrail.length === 1 ? (
                                <div className="dr-chip-wrap">
                                  <button
                                    className="dr-title-button"
                                    onClick={() => setDriveTitleMenuOpen((open) => !open)}
                                    type="button"
                                  >
                                    <span>My Drive</span>
                                    <ChevronDown aria-hidden="true" size={16} />
                                  </button>
                                  {driveTitleMenuOpen ? (
                                    <>
                                      <button
                                        aria-label="Close menu"
                                        className="dr-menu-backdrop"
                                        onClick={() => setDriveTitleMenuOpen(false)}
                                        type="button"
                                      />
                                      <div className="dr-menu" role="menu">
                                        <button
                                          className="dr-menu-item"
                                          onClick={() => {
                                            setDriveTitleMenuOpen(false);
                                            setDriveNewFolderName("Untitled folder");
                                            setDriveNewFolderOpen(true);
                                          }}
                                          type="button"
                                        >
                                          <FolderPlus aria-hidden="true" size={15} />
                                          <span>New folder</span>
                                        </button>
                                        <button
                                          className="dr-menu-item"
                                          onClick={() => {
                                            setDriveTitleMenuOpen(false);
                                            driveFileInputRef.current?.click();
                                          }}
                                          type="button"
                                        >
                                          <Upload aria-hidden="true" size={15} />
                                          <span>File upload</span>
                                        </button>
                                        <button className="dr-menu-item" disabled title="Coming soon" type="button">
                                          <Upload aria-hidden="true" size={15} />
                                          <span>Folder upload</span>
                                        </button>
                                      </div>
                                    </>
                                  ) : null}
                                </div>
                              ) : driveCollection === "my-drive" ? (
                                <nav aria-label="Drive folders" className="dr-breadcrumbs">
                                  {driveFolderTrail.map((folder, index) => {
                                    const isLastCrumb = index === driveFolderTrail.length - 1;
                                    return (
                                      <span className="dr-crumb-group" key={`${folder.id ?? "root"}-${index}`}>
                                        <button
                                          className={`dr-crumb ${isLastCrumb ? "active" : ""}`}
                                          onClick={() => jumpToDriveFolder(index)}
                                          type="button"
                                        >
                                          {folder.name}
                                        </button>
                                        {!isLastCrumb ? (
                                          <ChevronRight aria-hidden="true" className="dr-crumb-sep" size={15} />
                                        ) : null}
                                      </span>
                                    );
                                  })}
                                </nav>
                              ) : (
                                <h3 className="dr-collection-title">{driveCollectionLabel}</h3>
                              )}
                              <div className="dr-header-tools">
                                <div aria-label="Layout" className="dr-view-toggle" role="group">
                                  <button
                                    aria-label="List layout"
                                    className={`dr-view-button ${driveView === "list" ? "active" : ""}`}
                                    onClick={() => setDriveView("list")}
                                    title="List layout"
                                    type="button"
                                  >
                                    <List aria-hidden="true" size={15} />
                                  </button>
                                  <button
                                    aria-label="Grid layout"
                                    className={`dr-view-button ${driveView === "grid" ? "active" : ""}`}
                                    onClick={() => setDriveView("grid")}
                                    title="Grid layout"
                                    type="button"
                                  >
                                    <LayoutGrid aria-hidden="true" size={15} />
                                  </button>
                                </div>
                                <button
                                  aria-label="View details"
                                  className={`dr-icon-button ${driveDetailsOpen ? "active" : ""}`}
                                  onClick={() => setDriveDetailsOpen((open) => !open)}
                                  title="View details"
                                  type="button"
                                >
                                  <Info aria-hidden="true" size={16} />
                                </button>
                              </div>
                            </div>

                            {driveBusy ? (
                              <div className="dr-busy">
                                <RotateCw aria-hidden="true" className="gm-spin" size={13} />
                                <span>{driveBusy}</span>
                              </div>
                            ) : null}

                            {selectedDriveFileIds.length > 0 ? (
                              <div className="dr-selection-bar">
                                <button
                                  aria-label="Clear selection"
                                  className="dr-icon-button"
                                  onClick={() => setSelectedDriveFileIds([])}
                                  type="button"
                                >
                                  <X aria-hidden="true" size={15} />
                                </button>
                                <span className="dr-selection-count">{selectedDriveFileIds.length} selected</span>
                                <span className="dr-selection-actions">
                                  <button aria-label="Share" className="dr-icon-button" disabled title="Write support is coming next" type="button">
                                    <UserPlus aria-hidden="true" size={15} />
                                  </button>
                                  {driveSingleSelectedDownload ? (
                                    <a
                                      aria-label="Download"
                                      className="dr-icon-button"
                                      href={driveSingleSelectedDownload}
                                      rel="noreferrer noopener"
                                      target="_blank"
                                      title="Download"
                                    >
                                      <Download aria-hidden="true" size={15} />
                                    </a>
                                  ) : (
                                    <button aria-label="Download" className="dr-icon-button" disabled title="Select a single binary file to download" type="button">
                                      <Download aria-hidden="true" size={15} />
                                    </button>
                                  )}
                                  <button aria-label="Move" className="dr-icon-button" disabled title="Write support is coming next" type="button">
                                    <FolderInput aria-hidden="true" size={15} />
                                  </button>
                                  <button
                                    aria-label="Move to trash"
                                    className="dr-icon-button"
                                    disabled={driveCollection === "trash"}
                                    onClick={() => void handleDriveTrashSelected()}
                                    title="Move to trash"
                                    type="button"
                                  >
                                    <Trash2 aria-hidden="true" size={15} />
                                  </button>
                                  <button
                                    aria-label="Copy link"
                                    className="dr-icon-button"
                                    disabled={!driveSingleSelected?.web_view_link}
                                    onClick={() => {
                                      if (driveSingleSelected?.web_view_link) {
                                        void navigator.clipboard?.writeText(driveSingleSelected.web_view_link);
                                      }
                                    }}
                                    title={driveSingleSelected?.web_view_link ? "Copy link" : "Select a single item to copy its link"}
                                    type="button"
                                  >
                                    <Link2 aria-hidden="true" size={15} />
                                  </button>
                                </span>
                                <span className="dr-selection-hint">shared with the assistant as context</span>
                              </div>
                            ) : (
                              <div className="dr-chips">
                                <div className="dr-chip-wrap">
                                  <button
                                    className={`dr-chip ${driveTypeFilter ? "active" : ""}`}
                                    onClick={() => setDriveTypeMenuOpen((open) => !open)}
                                    type="button"
                                  >
                                    <span>{driveTypeFilterLabel ?? "Type"}</span>
                                    <ChevronDown aria-hidden="true" size={14} />
                                  </button>
                                  {driveTypeMenuOpen ? (
                                    <>
                                      <button
                                        aria-label="Close menu"
                                        className="dr-menu-backdrop"
                                        onClick={() => setDriveTypeMenuOpen(false)}
                                        type="button"
                                      />
                                      <div className="dr-menu" role="menu">
                                        <button
                                          className={`dr-menu-item ${driveTypeFilter === null ? "active" : ""}`}
                                          onClick={() => {
                                            setDriveTypeFilter(null);
                                            setDriveTypeMenuOpen(false);
                                          }}
                                          type="button"
                                        >
                                          <span>All types</span>
                                        </button>
                                        {DRIVE_TYPE_FILTERS.map((entry) => (
                                          <button
                                            className={`dr-menu-item ${driveTypeFilter === entry.id ? "active" : ""}`}
                                            key={entry.id}
                                            onClick={() => {
                                              setDriveTypeFilter(entry.id);
                                              setDriveTypeMenuOpen(false);
                                            }}
                                            type="button"
                                          >
                                            <span>{entry.label}</span>
                                          </button>
                                        ))}
                                      </div>
                                    </>
                                  ) : null}
                                </div>
                                {driveQuery ? <span className="dr-results-note">Results for “{driveQuery}”</span> : null}
                              </div>
                            )}

                            {driveCollection === "trash" ? (
                              <p className="dr-trash-note">Items in the trash are deleted forever after 30 days.</p>
                            ) : null}

                            {driveLoading && !driveFiles.length ? (
                              <div className="loading-state">
                                <div className="loading-line" />
                                <div className="loading-line short" />
                                <div className="loading-line" />
                              </div>
                            ) : !visibleDriveFiles.length && (driveCollection !== "home" || !driveHomeFolders.length) ? (
                              <div className="chat-empty workspace-empty-state compact-empty-state">
                                <h3>Nothing here</h3>
                                <p className="panel-copy">
                                  {driveTypeFilter
                                    ? "No items match the current type filter."
                                    : driveQuery
                                      ? "No results for this search."
                                      : "This view is empty."}
                                </p>
                              </div>
                            ) : driveView === "list" && driveCollection !== "home" ? (
                              <div className="dr-table">
                                <div className="dr-table-head">
                                  <span className="dr-col-check" />
                                  <button className="dr-col-name dr-sort" onClick={() => toggleDriveSort("name")} type="button">
                                    <span>Name</span>
                                    {driveSortKey === "name" ? (
                                      <ArrowUp aria-hidden="true" className={`dr-sort-arrow ${driveSortDir === "desc" ? "desc" : ""}`} size={13} />
                                    ) : null}
                                  </button>
                                  <span className="dr-col-owner">Owner</span>
                                  <button className="dr-col-modified dr-sort" onClick={() => toggleDriveSort("modified")} type="button">
                                    <span>Last modified</span>
                                    {driveSortKey === "modified" ? (
                                      <ArrowUp aria-hidden="true" className={`dr-sort-arrow ${driveSortDir === "desc" ? "desc" : ""}`} size={13} />
                                    ) : null}
                                  </button>
                                  <button className="dr-col-size dr-sort" onClick={() => toggleDriveSort("size")} type="button">
                                    <span>File size</span>
                                    {driveSortKey === "size" ? (
                                      <ArrowUp aria-hidden="true" className={`dr-sort-arrow ${driveSortDir === "desc" ? "desc" : ""}`} size={13} />
                                    ) : null}
                                  </button>
                                  <span className="dr-col-actions" />
                                </div>
                                <div className="dr-table-body">
                                  {visibleDriveFiles.map((file) => (
                                    <div
                                      className={`dr-row ${activeDriveFile?.id === file.id ? "active" : ""} ${selectedDriveFileIds.includes(file.id) ? "selected" : ""}`}
                                      key={file.id}
                                    >
                                      <span className="dr-col-check">
                                        <input
                                          aria-label={`Share ${file.name} with the assistant`}
                                          checked={selectedDriveFileIds.includes(file.id)}
                                          className="gm-check dr-row-check"
                                          onChange={() => toggleDriveSelection(file.id)}
                                          type="checkbox"
                                        />
                                      </span>
                                      <button
                                        className="dr-row-main"
                                        onClick={() => void selectDriveItem(file)}
                                        onDoubleClick={() => openDriveItem(file)}
                                        title={file.name}
                                        type="button"
                                      >
                                        <span className="dr-col-name">
                                          <DriveFileTypeIcon isFolder={file.is_folder} mimeType={file.mime_type} />
                                          <span className="dr-file-name">{file.name}</span>
                                          {file.shared ? <Users aria-hidden="true" className="dr-name-badge" size={13} /> : null}
                                          {file.starred ? <Star aria-hidden="true" className="dr-name-badge" size={13} /> : null}
                                        </span>
                                        <span className="dr-col-owner">
                                          <span
                                            className="dr-owner-avatar"
                                            style={{ background: gmailAvatarColor(file.owner_email ?? file.owner_name ?? "me") }}
                                          >
                                            {(file.owner_name ?? file.owner_email ?? "M").charAt(0).toUpperCase()}
                                          </span>
                                          <span className="dr-owner-name">{file.owner_name ?? file.owner_email ?? "me"}</span>
                                        </span>
                                        <span className="dr-col-modified">{formatDriveTimestamp(file.modified_time)}</span>
                                        <span className="dr-col-size">
                                          {file.is_folder ? "—" : file.size_bytes ? formatDriveFileSize(file.size_bytes) : "—"}
                                        </span>
                                      </button>
                                      <span className="dr-col-actions">
                                        <button
                                          aria-label={`More actions for ${file.name}`}
                                          className="dr-icon-button dr-row-action"
                                          onClick={() => setDriveRowMenuId((current) => (current === file.id ? null : file.id))}
                                          title="More actions"
                                          type="button"
                                        >
                                          <MoreVertical aria-hidden="true" size={15} />
                                        </button>
                                        {renderDriveItemMenu(file)}
                                      </span>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            ) : (
                              <div className="dr-grid">
                                {(driveCollection === "home" ? driveHomeFolders : driveGridFolders).length ? (
                                  <>
                                    <p className="dr-grid-label">{driveCollection === "home" ? "Suggested folders" : "Folders"}</p>
                                    <div className="dr-grid-folders">
                                      {(driveCollection === "home" ? driveHomeFolders : driveGridFolders).map((file) => (
                                        <div
                                          className={`dr-folder-chip ${activeDriveFile?.id === file.id ? "active" : ""}`}
                                          key={file.id}
                                        >
                                          <button
                                            className="dr-folder-chip-main"
                                            onClick={() => void selectDriveItem(file)}
                                            onDoubleClick={() => openDriveItem(file)}
                                            title={file.name}
                                            type="button"
                                          >
                                            <Folder aria-hidden="true" className="dr-icon-folder" size={16} />
                                            <span className="dr-folder-chip-copy">
                                              <span className="dr-file-name">{file.name}</span>
                                              {driveCollection === "home" ? <span className="dr-folder-chip-sub">in My Drive</span> : null}
                                            </span>
                                          </button>
                                          <span className="dr-item-menu-anchor">
                                            <button
                                              aria-label={`More actions for ${file.name}`}
                                              className="dr-icon-button dr-card-action"
                                              onClick={() => setDriveRowMenuId((current) => (current === file.id ? null : file.id))}
                                              title="More actions"
                                              type="button"
                                            >
                                              <MoreVertical aria-hidden="true" size={15} />
                                            </button>
                                            {renderDriveItemMenu(file)}
                                          </span>
                                        </div>
                                      ))}
                                    </div>
                                  </>
                                ) : null}
                                {driveGridFiles.length ? (
                                  <>
                                    <p className="dr-grid-label">{driveCollection === "home" ? "Suggested files" : "Files"}</p>
                                    <div className="dr-grid-files">
                                      {driveGridFiles.map((file) => (
                                        <div
                                          className={`dr-card ${activeDriveFile?.id === file.id ? "active" : ""} ${selectedDriveFileIds.includes(file.id) ? "selected" : ""}`}
                                          key={file.id}
                                        >
                                          <div className="dr-card-head">
                                            <DriveFileTypeIcon isFolder={false} mimeType={file.mime_type} />
                                            <span className="dr-file-name">{file.name}</span>
                                            <span className="dr-item-menu-anchor">
                                              <button
                                                aria-label={`More actions for ${file.name}`}
                                                className="dr-icon-button dr-card-action"
                                                onClick={() => setDriveRowMenuId((current) => (current === file.id ? null : file.id))}
                                                title="More actions"
                                                type="button"
                                              >
                                                <MoreVertical aria-hidden="true" size={15} />
                                              </button>
                                              {renderDriveItemMenu(file)}
                                            </span>
                                          </div>
                                          <input
                                            aria-label={`Share ${file.name} with the assistant`}
                                            checked={selectedDriveFileIds.includes(file.id)}
                                            className="gm-check dr-card-check"
                                            onChange={() => toggleDriveSelection(file.id)}
                                            type="checkbox"
                                          />
                                          <button
                                            className="dr-card-main"
                                            onClick={() => void selectDriveItem(file)}
                                            onDoubleClick={() => openDriveItem(file)}
                                            title={file.name}
                                            type="button"
                                          >
                                            <span className="dr-card-thumb">
                                              {file.thumbnail_link ? (
                                                <img alt="" loading="lazy" src={file.thumbnail_link} />
                                              ) : (
                                                <DriveFileTypeIcon isFolder={false} mimeType={file.mime_type} />
                                              )}
                                            </span>
                                            {driveCollection === "home" ? (
                                              <span className="dr-card-footer">
                                                <span
                                                  className="dr-owner-avatar"
                                                  style={{ background: gmailAvatarColor(file.owner_email ?? file.owner_name ?? "me") }}
                                                >
                                                  {(file.owner_name ?? file.owner_email ?? "M").charAt(0).toUpperCase()}
                                                </span>
                                                <span className="dr-card-footer-text">{formatDriveTimestamp(file.modified_time)}</span>
                                              </span>
                                            ) : null}
                                          </button>
                                        </div>
                                      ))}
                                    </div>
                                  </>
                                ) : null}
                              </div>
                            )}
                          </div>

                          {driveDetailsOpen ? (
                            <aside className="dr-details">
                              {driveDetailLoading && !activeDriveFile ? (
                                <div className="loading-state">
                                  <div className="loading-line" />
                                  <div className="loading-line short" />
                                  <div className="loading-line" />
                                </div>
                              ) : activeDriveFile ? (
                                <>
                                  <div className="dr-details-head">
                                    <DriveFileTypeIcon isFolder={activeDriveFile.is_folder} mimeType={activeDriveFile.mime_type} />
                                    <h3 className="dr-details-name">{activeDriveFile.name}</h3>
                                    <button
                                      aria-label="Close details"
                                      className="dr-icon-button"
                                      onClick={() => setDriveDetailsOpen(false)}
                                      type="button"
                                    >
                                      <X aria-hidden="true" size={15} />
                                    </button>
                                  </div>
                                  <div className="dr-details-tabs" role="tablist">
                                    <button aria-selected="true" className="dr-details-tab active" role="tab" type="button">
                                      Details
                                    </button>
                                    <button
                                      aria-selected="false"
                                      className="dr-details-tab"
                                      disabled
                                      role="tab"
                                      title="Coming later"
                                      type="button"
                                    >
                                      Activity
                                    </button>
                                  </div>
                                  <div className="dr-details-scroll">
                                    {activeDriveFile.preview_link && !activeDriveFile.is_folder ? (
                                      <iframe
                                        className="dr-details-preview"
                                        src={activeDriveFile.preview_link}
                                        title={activeDriveFile.name}
                                      />
                                    ) : activeDriveFile.thumbnail_link ? (
                                      <img
                                        alt={activeDriveFile.name}
                                        className="dr-details-thumb"
                                        src={activeDriveFile.thumbnail_link}
                                      />
                                    ) : null}

                                    <h4 className="dr-details-sub">Who has access</h4>
                                    <div className="dr-details-access">
                                      <div className="dr-access-avatars">
                                        {(activeDriveFile.owners.length
                                          ? activeDriveFile.owners
                                          : [{ display_name: activeDriveFile.owner_name, email: activeDriveFile.owner_email }]
                                        )
                                          .slice(0, 4)
                                          .map((owner, index) => (
                                            <span
                                              className="dr-owner-avatar"
                                              key={`${owner.email ?? owner.display_name ?? index}`}
                                              style={{ background: gmailAvatarColor(owner.email ?? owner.display_name ?? "owner") }}
                                              title={owner.display_name ?? owner.email ?? undefined}
                                            >
                                              {(owner.display_name ?? owner.email ?? "?").charAt(0).toUpperCase()}
                                            </span>
                                          ))}
                                      </div>
                                      <p className="dr-access-text">{activeDriveFile.shared ? "Shared" : "Private to you"}</p>
                                      {activeDriveFile.web_view_link ? (
                                        <a
                                          className="secondary-button calendar-link-button"
                                          href={activeDriveFile.web_view_link}
                                          rel="noreferrer noopener"
                                          target="_blank"
                                        >
                                          Manage access
                                        </a>
                                      ) : null}
                                    </div>

                                    <h4 className="dr-details-sub">File details</h4>
                                    <dl className="dr-details-meta">
                                      <div>
                                        <dt>Type</dt>
                                        <dd>{driveMimeLabel(activeDriveFile.mime_type, activeDriveFile.is_folder)}</dd>
                                      </div>
                                      {activeDriveFile.size_bytes ? (
                                        <div>
                                          <dt>Size</dt>
                                          <dd>{formatDriveFileSize(activeDriveFile.size_bytes)}</dd>
                                        </div>
                                      ) : null}
                                      {activeDriveFile.size_bytes ? (
                                        <div>
                                          <dt>Storage used</dt>
                                          <dd>{formatDriveFileSize(activeDriveFile.size_bytes)}</dd>
                                        </div>
                                      ) : null}
                                      {activeDriveFile.owner_name || activeDriveFile.owner_email ? (
                                        <div>
                                          <dt>Owner</dt>
                                          <dd>{activeDriveFile.owner_name ?? activeDriveFile.owner_email}</dd>
                                        </div>
                                      ) : null}
                                      <div>
                                        <dt>Modified</dt>
                                        <dd>{formatDriveTimestamp(activeDriveFile.modified_time)}</dd>
                                      </div>
                                      {activeDriveFile.created_time ? (
                                        <div>
                                          <dt>Created</dt>
                                          <dd>{formatDriveTimestamp(activeDriveFile.created_time)}</dd>
                                        </div>
                                      ) : null}
                                    </dl>

                                    {activeDriveFile.description ? (
                                      <>
                                        <h4 className="dr-details-sub">Description</h4>
                                        <p className="dr-details-description">{activeDriveFile.description}</p>
                                      </>
                                    ) : null}

                                    <div className="dr-details-actions">
                                      {activeDriveFile.web_view_link ? (
                                        <a
                                          className="secondary-button calendar-link-button"
                                          href={activeDriveFile.web_view_link}
                                          rel="noreferrer noopener"
                                          target="_blank"
                                        >
                                          Open in Drive
                                        </a>
                                      ) : null}
                                      {activeDriveFile.web_content_link ? (
                                        <a
                                          className="secondary-button calendar-link-button"
                                          href={activeDriveFile.web_content_link}
                                          rel="noreferrer noopener"
                                          target="_blank"
                                        >
                                          <Download aria-hidden="true" size={14} />
                                          Download
                                        </a>
                                      ) : null}
                                      {activeDriveFile.export_links["application/pdf"] ? (
                                        <a
                                          className="secondary-button calendar-link-button"
                                          href={activeDriveFile.export_links["application/pdf"]}
                                          rel="noreferrer noopener"
                                          target="_blank"
                                        >
                                          Export PDF
                                        </a>
                                      ) : null}
                                    </div>
                                  </div>
                                </>
                              ) : (
                                <div className="dr-details-empty">
                                  <Info aria-hidden="true" size={22} />
                                  <p>Select an item to see the details</p>
                                </div>
                              )}
                            </aside>
                          ) : null}
                        </div>

                        <input
                          hidden
                          multiple
                          onChange={(event) => void handleDriveUploadChange(event)}
                          ref={driveFileInputRef}
                          type="file"
                        />

                        {driveNewFolderOpen ? (
                          <div
                            className="dr-dialog-overlay"
                            onClick={(event) => {
                              if (event.target === event.currentTarget) {
                                setDriveNewFolderOpen(false);
                              }
                            }}
                          >
                            <div className="dr-dialog" role="dialog" aria-label="New folder">
                              <h3 className="dr-dialog-title">New folder</h3>
                              <input
                                autoFocus
                                className="dr-dialog-input"
                                onChange={(event) => setDriveNewFolderName(event.target.value)}
                                onFocus={(event) => event.target.select()}
                                onKeyDown={(event) => {
                                  if (event.key === "Enter") {
                                    void handleDriveCreateFolder();
                                  } else if (event.key === "Escape") {
                                    setDriveNewFolderOpen(false);
                                  }
                                }}
                                value={driveNewFolderName}
                              />
                              <div className="dr-dialog-actions">
                                <button className="dr-dialog-button" onClick={() => setDriveNewFolderOpen(false)} type="button">
                                  Cancel
                                </button>
                                <button className="dr-dialog-button dr-dialog-primary" onClick={() => void handleDriveCreateFolder()} type="button">
                                  Create
                                </button>
                              </div>
                            </div>
                          </div>
                        ) : null}

                        {drivePreviewFile ? (
                          <div aria-label={`Preview of ${drivePreviewFile.name}`} className="dr-preview-overlay" role="dialog">
                            <div className="dr-preview-topbar">
                              <button
                                aria-label="Close preview"
                                className="dr-preview-button"
                                onClick={() => setDrivePreviewId(null)}
                                title="Close (Esc)"
                                type="button"
                              >
                                <ArrowLeft aria-hidden="true" size={18} />
                              </button>
                              <DriveFileTypeIcon isFolder={false} mimeType={drivePreviewFile.mime_type} />
                              <span className="dr-preview-name">{drivePreviewFile.name}</span>
                              <span className="dr-preview-actions">
                                {activeDriveFile?.id === drivePreviewFile.id && activeDriveFile.web_content_link ? (
                                  <a
                                    aria-label="Download"
                                    className="dr-preview-button"
                                    href={activeDriveFile.web_content_link}
                                    rel="noreferrer noopener"
                                    target="_blank"
                                    title="Download"
                                  >
                                    <Download aria-hidden="true" size={17} />
                                  </a>
                                ) : null}
                                {drivePreviewFile.web_view_link ? (
                                  <a
                                    aria-label="Open in Drive"
                                    className="dr-preview-button"
                                    href={drivePreviewFile.web_view_link}
                                    rel="noreferrer noopener"
                                    target="_blank"
                                    title="Open in Drive"
                                  >
                                    <ExternalLink aria-hidden="true" size={17} />
                                  </a>
                                ) : null}
                              </span>
                            </div>
                            {drivePreviewIndex > 0 ? (
                              <button
                                aria-label="Previous file"
                                className="dr-preview-nav dr-preview-prev"
                                onClick={() => setDrivePreviewId(driveGridFiles[drivePreviewIndex - 1].id)}
                                title="Previous (←)"
                                type="button"
                              >
                                <ChevronLeft aria-hidden="true" size={24} />
                              </button>
                            ) : null}
                            {drivePreviewIndex < driveGridFiles.length - 1 ? (
                              <button
                                aria-label="Next file"
                                className="dr-preview-nav dr-preview-next"
                                onClick={() => setDrivePreviewId(driveGridFiles[drivePreviewIndex + 1].id)}
                                title="Next (→)"
                                type="button"
                              >
                                <ChevronRight aria-hidden="true" size={24} />
                              </button>
                            ) : null}
                            <div
                              className="dr-preview-body"
                              onClick={(event) => {
                                if (event.target === event.currentTarget) {
                                  setDrivePreviewId(null);
                                }
                              }}
                            >
                              {drivePreviewFile.preview_link ? (
                                <iframe
                                  allow="autoplay"
                                  className="dr-preview-frame"
                                  src={drivePreviewFile.preview_link}
                                  title={drivePreviewFile.name}
                                />
                              ) : drivePreviewFile.thumbnail_link ? (
                                <img alt={drivePreviewFile.name} className="dr-preview-image" src={drivePreviewFile.thumbnail_link} />
                              ) : (
                                <div className="dr-preview-missing">
                                  <p>No preview available</p>
                                  {drivePreviewFile.web_view_link ? (
                                    <a
                                      className="secondary-button calendar-link-button"
                                      href={drivePreviewFile.web_view_link}
                                      rel="noreferrer noopener"
                                      target="_blank"
                                    >
                                      Open in Drive
                                    </a>
                                  ) : null}
                                </div>
                              )}
                            </div>
                          </div>
                        ) : null}
                      </section>

                    </>
                  ) : activeService === "classroom" ? (
                    <section className="service-subpanel cl-shell">
                      {clError ? <p className="cl-error">{clError}</p> : null}
                      {clActiveCourse ? (
                        <div className="cl-course">
                          <div className="cl-course-topbar">
                            <button className="cl-back" onClick={closeClassroomCourse} type="button">
                              <ArrowLeft aria-hidden="true" size={15} />
                              <span>Classes</span>
                            </button>
                            {typeof clActiveCourse.alternate_link === "string" ? (
                              <a
                                aria-label="Open in Classroom"
                                className="dr-icon-button"
                                href={clActiveCourse.alternate_link}
                                rel="noreferrer noopener"
                                target="_blank"
                                title="Open in Classroom"
                              >
                                <ExternalLink aria-hidden="true" size={15} />
                              </a>
                            ) : null}
                          </div>

                          <div className="cl-tabs" role="tablist">
                            {(["stream", "classwork", "people"] as const).map((tab) => (
                              <button
                                aria-selected={clTab === tab}
                                className={`cl-tab ${clTab === tab ? "active" : ""}`}
                                key={tab}
                                onClick={() => setClTab(tab)}
                                role="tab"
                                type="button"
                              >
                                {tab === "stream" ? "Stream" : tab === "classwork" ? "Classwork" : "People"}
                              </button>
                            ))}
                          </div>

                          <div className="cl-banner" style={{ background: classroomBannerColor(clActiveCourse.id) }}>
                            <div className="cl-banner-text">
                              <h3 className="cl-banner-name">{String(clActiveCourse.name ?? "Course")}</h3>
                              {typeof clActiveCourse.section === "string" && clActiveCourse.section ? (
                                <p className="cl-banner-sub">{clActiveCourse.section}</p>
                              ) : null}
                              {typeof clActiveCourse.room === "string" && clActiveCourse.room ? (
                                <p className="cl-banner-meta">Room {clActiveCourse.room}</p>
                              ) : null}
                            </div>
                          </div>

                          {clDetailLoading ? (
                            <div className="loading-state">
                              <div className="loading-line" />
                              <div className="loading-line short" />
                              <div className="loading-line" />
                            </div>
                          ) : (
                            <div className="cl-tab-body">
                              {clTab === "stream" ? (
                                <div className="cl-stream-layout">
                                  <aside className="cl-upcoming">
                                    <h4 className="cl-upcoming-title">Upcoming</h4>
                                    {clUpcoming.length ? (
                                      <ul className="cl-upcoming-list">
                                        {clUpcoming.map((work) => (
                                          <li key={work.id}>
                                            <span className="cl-upcoming-name">{work.title}</span>
                                            <span className="cl-upcoming-due">
                                              Due {formatClassroomTimestamp(work.due)}
                                            </span>
                                          </li>
                                        ))}
                                      </ul>
                                    ) : (
                                      <p className="cl-upcoming-empty">Woohoo, no work due soon!</p>
                                    )}
                                    {clCoursework.length ? (
                                      <button
                                        className="cl-upcoming-viewall"
                                        onClick={() => setClTab("classwork")}
                                        type="button"
                                      >
                                        View all
                                      </button>
                                    ) : null}
                                  </aside>

                                  <div className="cl-stream-main">
                                    {clStream.length ? (
                                      clStream.map((post) => {
                                        const author = post.creator_user_id
                                          ? clTeacherById.get(post.creator_user_id)
                                          : undefined;
                                        return (
                                          <article className="cl-post" key={post.id}>
                                            <div className="cl-post-head">
                                              {author?.photo_url ? (
                                                <img alt="" className="cl-avatar" src={author.photo_url} />
                                              ) : (
                                                <span
                                                  className="cl-avatar cl-avatar-fallback"
                                                  style={{ background: gmailAvatarColor(author?.email ?? author?.name ?? "teacher") }}
                                                >
                                                  {(author?.name ?? "T").charAt(0).toUpperCase()}
                                                </span>
                                              )}
                                              <div className="cl-post-byline">
                                                <strong>{author?.name ?? "Teacher"}</strong>
                                                <span className="cl-post-date">
                                                  {formatClassroomTimestamp(post.creation_time)}
                                                </span>
                                              </div>
                                              {post.alternate_link ? (
                                                <a
                                                  aria-label="Open announcement in Classroom"
                                                  className="dr-icon-button cl-post-link"
                                                  href={post.alternate_link}
                                                  rel="noreferrer noopener"
                                                  target="_blank"
                                                  title="Open in Classroom"
                                                >
                                                  <ExternalLink aria-hidden="true" size={14} />
                                                </a>
                                              ) : null}
                                            </div>
                                            {post.text ? <p className="cl-post-text">{post.text}</p> : null}
                                            <ClassroomAttachmentCards attachments={post.attachments} />
                                          </article>
                                        );
                                      })
                                    ) : (
                                      <p className="cl-empty">No announcements yet.</p>
                                    )}
                                  </div>
                                </div>
                              ) : clTab === "classwork" ? (
                                <>
                                  {clGrade.max ? (
                                    <div className="cl-grade-chip">
                                      Grade so far: {clGrade.earned ?? 0} / {clGrade.max}
                                    </div>
                                  ) : null}
                                  {clCoursework.length ? (
                                    clCoursework.map((work) => {
                                      const expanded = clExpandedWorkId === work.id;
                                      const submission = work.submission ?? null;
                                      const graded = submission?.assigned_grade != null;
                                      const stateChip = graded
                                        ? `Graded ${submission?.assigned_grade}${work.max_points ? `/${work.max_points}` : ""}`
                                        : submission?.state === "TURNED_IN"
                                          ? "Turned in"
                                          : submission?.late
                                            ? "Late"
                                            : submission?.state === "RETURNED"
                                              ? "Returned"
                                              : "Assigned";
                                      return (
                                        <div className={`cl-work ${expanded ? "expanded" : ""}`} key={work.id}>
                                          <button
                                            className="cl-work-row"
                                            onClick={() => setClExpandedWorkId(expanded ? null : work.id ?? null)}
                                            type="button"
                                          >
                                            <span className="cl-work-icon">
                                              <ClipboardList aria-hidden="true" size={15} />
                                            </span>
                                            <span className="cl-work-title">{work.title}</span>
                                            <span className={`cl-work-state ${graded || submission?.state === "TURNED_IN" ? "done" : ""}`}>
                                              {stateChip}
                                            </span>
                                            <span className="cl-work-due">
                                              {work.due ? `Due ${formatClassroomTimestamp(work.due)}` : "No due date"}
                                            </span>
                                          </button>
                                          {expanded ? (
                                            <div className="cl-work-detail">
                                              <div className="cl-work-meta">
                                                {work.max_points != null ? (
                                                  <span className="cl-work-pill">{work.max_points} points</span>
                                                ) : null}
                                                {work.due ? (
                                                  <span className="cl-work-pill">
                                                    Due {formatClassroomTimestamp(work.due)}
                                                  </span>
                                                ) : null}
                                                {submission ? (
                                                  <span className={`cl-work-pill ${graded || submission.state === "TURNED_IN" ? "done" : ""}`}>
                                                    {graded
                                                      ? `Grade: ${submission.assigned_grade}${work.max_points ? `/${work.max_points}` : ""}`
                                                      : `Your work: ${submission.state === "TURNED_IN" ? "Turned in" : submission.late ? "Late" : submission.state === "RETURNED" ? "Returned" : "Assigned"}`}
                                                  </span>
                                                ) : null}
                                              </div>
                                              {work.description ? (
                                                <p className="cl-work-desc">{work.description}</p>
                                              ) : null}
                                              <ClassroomAttachmentCards attachments={work.attachments} />
                                              {work.alternate_link ? (
                                                <a
                                                  className="cl-work-openlink"
                                                  href={work.alternate_link}
                                                  rel="noreferrer noopener"
                                                  target="_blank"
                                                >
                                                  <ExternalLink aria-hidden="true" size={13} /> Open in Classroom
                                                </a>
                                              ) : null}
                                            </div>
                                          ) : null}
                                        </div>
                                      );
                                    })
                                  ) : (
                                    <p className="cl-empty">No classwork posted yet.</p>
                                  )}
                                  {clMaterials.length ? (
                                    <>
                                      <h4 className="cl-section-label">Materials</h4>
                                      {clMaterials.map((material) => {
                                        const expanded = clExpandedWorkId === material.id;
                                        const hasDetail = Boolean(
                                          material.description || (material.attachments && material.attachments.length),
                                        );
                                        return (
                                          <div className={`cl-work ${expanded ? "expanded" : ""}`} key={material.id}>
                                            <button
                                              className="cl-work-row"
                                              onClick={() =>
                                                setClExpandedWorkId(expanded ? null : material.id ?? null)
                                              }
                                              type="button"
                                            >
                                              <span className="cl-work-icon">
                                                <BookOpen aria-hidden="true" size={15} />
                                              </span>
                                              <span className="cl-work-title">{material.title}</span>
                                              <span className="cl-work-due">
                                                {formatClassroomTimestamp(material.creation_time)}
                                              </span>
                                            </button>
                                            {expanded && hasDetail ? (
                                              <div className="cl-work-detail">
                                                {material.description ? (
                                                  <p className="cl-work-desc">{material.description}</p>
                                                ) : null}
                                                <ClassroomAttachmentCards attachments={material.attachments} />
                                              </div>
                                            ) : null}
                                          </div>
                                        );
                                      })}
                                    </>
                                  ) : null}
                                </>
                              ) : (
                                <div className="cl-people">
                                  <h4 className="cl-people-heading">Teachers</h4>
                                  {clTeachers.map((person, index) => (
                                    <div className="cl-person" key={person.user_id ?? index}>
                                      {person.photo_url ? (
                                        <img alt="" className="cl-avatar" src={person.photo_url} />
                                      ) : (
                                        <span
                                          className="cl-avatar cl-avatar-fallback"
                                          style={{ background: gmailAvatarColor(person.email ?? person.name ?? "t") }}
                                        >
                                          {(person.name ?? "?").charAt(0).toUpperCase()}
                                        </span>
                                      )}
                                      <span className="cl-person-name">{person.name}</span>
                                      {person.email ? <span className="cl-person-email">{person.email}</span> : null}
                                    </div>
                                  ))}
                                  <h4 className="cl-people-heading">
                                    Classmates <span className="cl-people-count">{clStudents.length}</span>
                                  </h4>
                                  {clStudents.map((person, index) => (
                                    <div className="cl-person" key={person.user_id ?? index}>
                                      {person.photo_url ? (
                                        <img alt="" className="cl-avatar" src={person.photo_url} />
                                      ) : (
                                        <span
                                          className="cl-avatar cl-avatar-fallback"
                                          style={{ background: gmailAvatarColor(person.email ?? person.name ?? "s") }}
                                        >
                                          {(person.name ?? "?").charAt(0).toUpperCase()}
                                        </span>
                                      )}
                                      <span className="cl-person-name">{person.name}</span>
                                      {person.email ? <span className="cl-person-email">{person.email}</span> : null}
                                    </div>
                                  ))}
                                  {clStudents.length <= 1 ? (
                                    <p className="cl-people-note">
                                      Google's Classroom API only returns your own entry from the student
                                      roster for this class, so classmates can't be listed here. Teachers
                                      are always available.
                                    </p>
                                  ) : null}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      ) : (
                        <div className="cl-home">
                          <h3 className="cl-home-title">Classes</h3>
                          {clCoursesLoading && !clCourses.length ? (
                            <div className="loading-state">
                              <div className="loading-line" />
                              <div className="loading-line short" />
                              <div className="loading-line" />
                            </div>
                          ) : clCourses.length ? (
                            <>
                              {clActiveCourses.length ? (
                                <div className="cl-cards">{clActiveCourses.map(renderClassroomCard)}</div>
                              ) : (
                                <p className="cl-empty">No active classes — see archived classes below.</p>
                              )}
                              {clArchivedCourses.length ? (
                                <div className="cl-archived">
                                  <button
                                    className="cl-archived-toggle"
                                    onClick={() => setClShowArchived((value) => !value)}
                                    type="button"
                                  >
                                    <ChevronDown
                                      aria-hidden="true"
                                      className={`cl-archived-caret ${clShowArchived ? "open" : ""}`}
                                      size={16}
                                    />
                                    Archived classes
                                    <span className="cl-people-count">{clArchivedCourses.length}</span>
                                  </button>
                                  {clShowArchived ? (
                                    <div className="cl-cards">{clArchivedCourses.map(renderClassroomCard)}</div>
                                  ) : null}
                                </div>
                              ) : null}
                            </>
                          ) : (
                            <div className="chat-empty workspace-empty-state compact-empty-state">
                              <h3>No classes</h3>
                              <p className="panel-copy">Active Classroom courses will show up here as cards.</p>
                            </div>
                          )}
                        </div>
                      )}
                    </section>
                  ) : activeGenericPanelService ? (
                    <>
                      <section className="service-subpanel drive-panel">
                        <div className="drive-panel-header">
                          <div>
                            <p className="eyebrow">{activeServiceLabel} overview</p>
                            <div className="calendar-panel-controls">
                              <h3>{genericPanelCurrentCollectionLabel}</h3>
                              <span className="gmail-page-chip">{activeServiceLabel}</span>
                            </div>
                          </div>
                          <span className="status-chip">
                            {genericPanel.selectedRowIds.length > 0
                              ? `${genericPanel.selectedRowIds.length} selected`
                              : formatGenericPanelValue(genericPanelStatusColumn, genericPanel.activeItem)
                                ?? `${activeServiceLabel} focus`}
                          </span>
                        </div>

                        <div className="drive-toolbar-row">
                          {genericPanel.collections.length ? (
                            <select
                              className="service-switcher"
                              onChange={(event) => changeGenericPanelCollection(event.target.value)}
                              value={genericPanel.activeCollectionId ?? ""}
                            >
                              {genericPanel.collections.map((collection) => (
                                <option key={collection.id} value={collection.id}>
                                  {collection.label}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <div className="drive-breadcrumbs" aria-label={`${activeServiceLabel} collections`}>
                              <span className="scope-pill">{activeServiceLabel}</span>
                            </div>
                          )}
                          <input
                            className="drive-search-input"
                            onChange={(event) => setGenericPanel((current) => ({ ...current, query: event.target.value }))}
                            placeholder={`Search inside ${genericPanelCurrentCollectionLabel}`}
                            value={genericPanel.query}
                          />
                        </div>

                        {genericPanel.config?.columns.length ? (
                          <div className="reader-message-list compact-selector-list">
                            {genericPanel.config.columns.map((column) => (
                              <span className="scope-pill" key={column.key}>{column.label}</span>
                            ))}
                          </div>
                        ) : null}

                        {genericPanel.loading && !genericPanel.rows.length ? (
                          <div className="loading-state">
                            <div className="loading-line" />
                            <div className="loading-line short" />
                            <div className="loading-line" />
                          </div>
                        ) : !genericPanel.rows.length ? (
                          <div className="chat-empty workspace-empty-state compact-empty-state">
                            <h3>No {activeServiceLabel.toLowerCase()} here</h3>
                            <p className="panel-copy">Try a different collection or clear the current search.</p>
                          </div>
                        ) : (
                          <div className="drive-file-list conversation-rail">
                            {genericPanel.rows.map((item) => {
                              const title = formatGenericPanelValue(genericPanelPrimaryColumn, item)
                                ?? `(untitled ${genericPanelServiceSingular(activeGenericPanelService)})`;
                              const statusLabel = formatGenericPanelValue(genericPanelStatusColumn, item);
                              const rowMeta = genericPanelSecondaryColumns
                                .filter((column) => column.key !== genericPanelStatusColumn?.key)
                                .map((column) => formatGenericPanelValue(column, item))
                                .filter((value): value is string => Boolean(value))
                                .slice(0, 2);
                              const notePreview = activeGenericPanelService === "tasks"
                                ? genericPanelString(item, "notes")
                                : null;

                              return (
                                <div
                                  className={`drive-file-row ${genericPanel.activeItem?.id === item.id ? "active" : ""} ${genericPanel.selectedRowIds.includes(item.id) ? "selected" : ""}`}
                                  key={item.id}
                                >
                                  <input
                                    checked={genericPanel.selectedRowIds.includes(item.id)}
                                    className="thread-checkbox"
                                    onChange={() => toggleGenericPanelSelection(item.id)}
                                    type="checkbox"
                                  />
                                  <button className="drive-file-button" onClick={() => void openGenericPanelItem(item)} type="button">
                                    <div className="drive-file-topline">
                                      <strong>{title}</strong>
                                      {statusLabel ? <span className="scope-pill drive-file-kind">{statusLabel}</span> : null}
                                    </div>
                                    <div className="drive-file-meta">
                                      {rowMeta.length
                                        ? rowMeta.map((value) => <span key={`${item.id}-${value}`}>{value}</span>)
                                        : <span>{genericPanelCurrentCollectionLabel}</span>}
                                    </div>
                                    <p className="drive-file-owner">{notePreview ? truncateText(notePreview, 120) : genericPanelCurrentCollectionLabel}</p>
                                  </button>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </section>

                      <section className="service-subpanel workspace-reader">
                        <div className="workspace-pane-header">
                          <div>
                            <p className="eyebrow">{activeServiceLabel} details</p>
                            <h3>
                              {formatGenericPanelValue(genericPanelPrimaryColumn, genericPanel.activeItem)
                                ?? `Select a ${genericPanelServiceSingular(activeGenericPanelService)}`}
                            </h3>
                          </div>
                          <span className="status-chip">
                            {genericPanel.selectedRowIds.length > 0
                              ? `${genericPanel.selectedRowIds.length} in chat`
                              : formatGenericPanelValue(genericPanelStatusColumn, genericPanel.activeItem) ?? `${activeServiceLabel} focus`}
                          </span>
                        </div>

                        {genericPanel.detailLoading && !genericPanel.activeItem ? (
                          <div className="loading-state">
                            <div className="loading-line" />
                            <div className="loading-line short" />
                            <div className="loading-line" />
                          </div>
                        ) : genericPanel.activeItem ? (
                          genericPanel.config?.detail_renderer === "task" ? (
                            <div className="reader-scroll-shell">
                              <div className="drive-detail-meta">
                                <p>{genericPanelString(genericPanel.activeItem, "tasklist_title") ?? genericPanelCurrentCollectionLabel}</p>
                                <p>Status: {genericPanelString(genericPanel.activeItem, "status") ?? "needsAction"}</p>
                                {genericPanelString(genericPanel.activeItem, "due") ? <p>Due {formatGenericPanelDate(genericPanelString(genericPanel.activeItem, "due"))}</p> : null}
                                {genericPanelString(genericPanel.activeItem, "updated") ? <p>Updated {formatGenericPanelDate(genericPanelString(genericPanel.activeItem, "updated"))}</p> : null}
                                {genericPanelString(genericPanel.activeItem, "completed") ? <p>Completed {formatGenericPanelDate(genericPanelString(genericPanel.activeItem, "completed"))}</p> : null}
                              </div>

                              {(genericPanelString(genericPanel.activeItem, "web_view_link") || genericPanelString(genericPanel.activeItem, "assignment_link")) ? (
                                <div className="calendar-link-row">
                                  {genericPanelString(genericPanel.activeItem, "web_view_link") ? (
                                    <a className="secondary-button calendar-link-button" href={genericPanelString(genericPanel.activeItem, "web_view_link") ?? undefined} rel="noreferrer noopener" target="_blank">
                                      Open in Tasks
                                    </a>
                                  ) : null}
                                  {genericPanelString(genericPanel.activeItem, "assignment_link") ? (
                                    <a className="secondary-button calendar-link-button" href={genericPanelString(genericPanel.activeItem, "assignment_link") ?? undefined} rel="noreferrer noopener" target="_blank">
                                      Open assignment
                                    </a>
                                  ) : null}
                                </div>
                              ) : null}

                              {genericPanelString(genericPanel.activeItem, "notes") ? (
                                <section className="calendar-detail-section">
                                  <h4>Notes</h4>
                                  <p className="calendar-description">{genericPanelString(genericPanel.activeItem, "notes")}</p>
                                </section>
                              ) : null}

                              {genericPanelString(genericPanel.activeItem, "assignment_surface") || genericPanelString(genericPanel.activeItem, "drive_file_id") || genericPanelString(genericPanel.activeItem, "space") ? (
                                <section className="calendar-detail-section">
                                  <h4>Assignment metadata</h4>
                                  <div className="calendar-attendee-list">
                                    {genericPanelString(genericPanel.activeItem, "assignment_surface") ? <p className="calendar-description">Surface: {genericPanelString(genericPanel.activeItem, "assignment_surface")}</p> : null}
                                    {genericPanelString(genericPanel.activeItem, "drive_file_id") ? <p className="calendar-description">Drive file: {genericPanelString(genericPanel.activeItem, "drive_file_id")}</p> : null}
                                    {genericPanelString(genericPanel.activeItem, "space") ? <p className="calendar-description">Space: {genericPanelString(genericPanel.activeItem, "space")}</p> : null}
                                  </div>
                                </section>
                              ) : null}

                              <section className="calendar-detail-section">
                                <h4>State</h4>
                                <div className="calendar-attendee-list">
                                  <div className="calendar-attendee-row">
                                    <div className="calendar-attendee-copy">
                                      <strong className="calendar-attendee-name">Task identity</strong>
                                      <span className="calendar-attendee-email">{genericPanel.activeItem.id}</span>
                                    </div>
                                    <span className="scope-pill">{genericPanelBoolean(genericPanel.activeItem, "deleted") ? "Deleted" : genericPanelBoolean(genericPanel.activeItem, "hidden") ? "Hidden" : "Active"}</span>
                                  </div>
                                </div>
                              </section>
                            </div>
                          ) : genericPanel.config?.detail_renderer === "file" ? (
                            <div className="reader-scroll-shell">
                              <div className="drive-detail-meta">
                                <p>{genericPanelString(genericPanel.activeItem, "mime_label") ?? activeServiceLabel}</p>
                                {genericPanelString(genericPanel.activeItem, "modified") ? <p>Modified {formatGenericPanelDate(genericPanelString(genericPanel.activeItem, "modified"))}</p> : null}
                                {genericPanelString(genericPanel.activeItem, "owner") ? <p>Owner: {genericPanelString(genericPanel.activeItem, "owner")}</p> : null}
                                {genericPanelString(genericPanel.activeItem, "created") ? <p>Created {formatGenericPanelDate(genericPanelString(genericPanel.activeItem, "created"))}</p> : null}
                              </div>

                              {(genericPanelString(genericPanel.activeItem, "web_view_link") || genericPanelString(genericPanel.activeItem, "export_pdf_link")) ? (
                                <div className="calendar-link-row">
                                  {genericPanelString(genericPanel.activeItem, "web_view_link") ? (
                                    <a className="secondary-button calendar-link-button" href={genericPanelString(genericPanel.activeItem, "web_view_link") ?? undefined} rel="noreferrer noopener" target="_blank">
                                      Open in {activeServiceLabel}
                                    </a>
                                  ) : null}
                                  {genericPanelString(genericPanel.activeItem, "export_pdf_link") ? (
                                    <a className="secondary-button calendar-link-button" href={genericPanelString(genericPanel.activeItem, "export_pdf_link") ?? undefined} rel="noreferrer noopener" target="_blank">
                                      Export PDF
                                    </a>
                                  ) : null}
                                </div>
                              ) : null}

                              {genericPanelString(genericPanel.activeItem, "preview_link") ? (
                                <iframe
                                  className="drive-preview-frame"
                                  src={genericPanelString(genericPanel.activeItem, "preview_link") ?? undefined}
                                  title={formatGenericPanelValue(genericPanelPrimaryColumn, genericPanel.activeItem) ?? activeServiceLabel}
                                />
                              ) : genericPanelString(genericPanel.activeItem, "thumbnail_link") ? (
                                <img
                                  alt={formatGenericPanelValue(genericPanelPrimaryColumn, genericPanel.activeItem) ?? activeServiceLabel}
                                  className="drive-preview-image"
                                  src={genericPanelString(genericPanel.activeItem, "thumbnail_link") ?? undefined}
                                />
                              ) : null}

                              {genericPanelString(genericPanel.activeItem, "description") ? (
                                <section className="calendar-detail-section">
                                  <h4>Description</h4>
                                  <p className="calendar-description">{genericPanelString(genericPanel.activeItem, "description")}</p>
                                </section>
                              ) : null}

                              <section className="calendar-detail-section">
                                <h4>Metadata</h4>
                                <div className="calendar-attendee-list">
                                  {genericPanelString(genericPanel.activeItem, "file_extension") ? <p className="calendar-description">Extension: {genericPanelString(genericPanel.activeItem, "file_extension")}</p> : null}
                                  {genericPanelString(genericPanel.activeItem, "drive_id") ? <p className="calendar-description">Drive: {genericPanelString(genericPanel.activeItem, "drive_id")}</p> : null}
                                  {genericPanelBoolean(genericPanel.activeItem, "shared") ? <p className="calendar-description">Shared file</p> : null}
                                  {genericPanelBoolean(genericPanel.activeItem, "starred") ? <p className="calendar-description">Starred</p> : null}
                                </div>
                              </section>
                            </div>
                          ) : genericPanel.config?.detail_renderer === "course" ? (
                            <ClassroomCourseDetail item={genericPanel.activeItem} serviceLabel={activeServiceLabel} />
                          ) : (
                            <div className="reader-scroll-shell">
                              <div className="drive-detail-meta">
                                {genericPanel.config?.columns.map((column) => {
                                  const value = formatGenericPanelValue(column, genericPanel.activeItem);
                                  return value ? <p key={column.key}>{column.label}: {value}</p> : null;
                                })}
                              </div>
                              <section className="calendar-detail-section">
                                <h4>Raw details</h4>
                                <pre className="calendar-description">{JSON.stringify(genericPanel.activeItem, null, 2)}</pre>
                              </section>
                            </div>
                          )
                        ) : (
                          <div className="chat-empty workspace-empty-state">
                            <h3>Select a {genericPanelServiceSingular(activeGenericPanelService)}</h3>
                            <p className="panel-copy">
                              Open a {genericPanelServiceSingular(activeGenericPanelService)} to review its details here, then ask the assistant to work from that selection.
                            </p>
                          </div>
                        )}
                      </section>
                    </>
                  ) : null}
                </div>
              </section>
            </div>
          </section>
        </main>
      </div>
    );
  }

  const landingSystemBanners = (
    <>
      {banner && !dismissedBanners.has(`auth-info:${banner}`) ? (
        <DismissibleBanner className="info-banner" onDismiss={() => dismissBanner(`auth-info:${banner}`)}>
          {banner}
        </DismissibleBanner>
      ) : null}
      {error ? (
        <DismissibleBanner className="error-banner" onDismiss={() => useAuthStore.setState({ error: null })}>
          {error}
        </DismissibleBanner>
      ) : null}
      {healthError ? (
        <DismissibleBanner className="error-banner" onDismiss={() => setHealthError(null)}>
          {healthError}
        </DismissibleBanner>
      ) : null}
      {chatError ? (
        <DismissibleBanner className="error-banner" onDismiss={() => setChatError(null)}>
          {chatError}
        </DismissibleBanner>
      ) : null}
      {status === "loading" ? (
        <div className="loading-state">
          <div className="loading-line" />
          <div className="loading-line short" />
          <div className="loading-line" />
        </div>
      ) : null}
    </>
  );

  return (
    <LandingPage
      authStatusLabel={authStatusLabel}
      oauthConfigured={oauthConfigured}
      onSignIn={startGoogleLogin}
      status={status}
      systemBanners={landingSystemBanners}
    />
  );
}
