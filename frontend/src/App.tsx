import { truncateText, gmailAvatarColor } from "./components/panels/format";
import { useGmailPanel, GmailPanel } from "./components/panels/GmailPanel";
import {
  useCalendarPanel,
  CalendarPanel,
  isSameLocalDay,
  calendarColor,
  calendarChipTextColor,
  formatCalendarClockTime,
  CALENDAR_HIDDEN_STORAGE_KEY,
} from "./components/panels/CalendarPanel";
import { useDrivePanel, DrivePanel, DRIVE_FULL_SCOPE } from "./components/panels/DrivePanel";
import {
  ChangeEvent,
  CSSProperties,
  FormEvent,
  KeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  ReactNode,
  UIEvent,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  AlignLeft,
  ArrowLeft,
  BookOpen,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronRight,
  ClipboardList,
  ExternalLink,
  Eye,
  FileText,
  Film,
  Forward,
  Hash,
  LayoutGrid,
  Link2,
  List,
  Mail,
  MapPin,
  MoreVertical,
  Paperclip,
  Phone,
  Plus,
  Presentation,
  RotateCw,
  Search,
  Send,
  Table2,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";

import {
  approveConfirmation,
  cancelConfirmation,
  createSession,
  deleteSession,
  editConfirmation,
  deleteStagedUpload,
  setDriveFileTrashed,
  stageUpload,
  uploadContentUrl,
  isUploadAvailable,
  createContact,
  createEditorFile,
  createTask,
  createTaskList,
  deleteContact,
  deleteTask,
  fetchChatSpaceMessages,
  sendChatSpaceMessage,
  setTaskCompleted,
  fetchGenericPanelConfig,
  fetchGenericPanelDetail,
  fetchGenericPanelRows,
  fetchGoogleSignInAvailable,
  fetchSystemHealth,
  fetchSession,
  fetchSessions,
  postSessionMessage,
  renameSession,
  RequestError,
  startScopeUpgrade,
  startGoogleLogin,
  submitClarificationAnswer,
  fetchActions,
  updateAction,
  startActionScan,
  fetchScanStatus,
  refineAction,
  executeAction,
  fetchGmailInsight,
  fetchThreadActions,
} from "./api";
import { GmailCompose } from "./components/GmailCompose";
import { DismissibleBanner } from "./components/DismissibleBanner";
import { LandingPage } from "./components/landing/LandingPage";
import { NasaTlxModal } from "./components/NasaTlxModal";
import { SettingsPanel } from "./components/SettingsPanel";
import { ActionsListPane } from "./components/actions/ActionsListPane";
import { ActionDetailPane } from "./components/actions/ActionDetailPane";
import { ApprovalCard } from "./components/chat/ApprovalCard";
import { ChatComposer } from "./components/chat/ChatComposer";
import { ChatNotice } from "./components/chat/ChatNotice";
import { ChatTranscript } from "./components/chat/ChatTranscript";
import { ChatWorkingCard } from "./components/chat/ChatWorkingCard";
import { EmptyChat } from "./components/chat/EmptyChat";
import {
  buildConfirmationDraft,
  createOptimisticUserMessage,
  editableConfirmationPayload,
  isAiBusyError,
  messageElementId,
  parseMessageMetadata,
  splitRecipients,
  type ChatContextChipInfo,
  type ChatNoticeItem,
  type ConfirmationAction,
  type ResultChipInfo,
} from "./components/chat/chatHelpers";
import { ChatHeader } from "./components/shell/ChatHeader";
import { PhoneAppChips, PhoneTabBar, PhoneTopBar } from "./components/shell/PhoneChrome";
import { Sidebar, type SidebarVariant } from "./components/shell/Sidebar";
import { WORKSPACE_SERVICES, type PhoneTab, type WorkspaceService } from "./components/shell/types";
import { useViewportTier } from "./components/shell/useViewportTier";
import { WorkspaceHeader } from "./components/shell/WorkspaceHeader";
import { useTheme } from "./theme/theme";
import { useAuthStore } from "./stores/authStore";
import type {
  CalendarEventDetail,
  ChatSessionSummary,
  ChatSpaceMessagesResponse,
  DriveFileDetail,
  DriveFileSummary,
  StagedUpload,
  MessageAttachment,
  GenericPanelColumn,
  GenericPanelCollection,
  GenericPanelConfig,
  GenericPanelRow,
  GmailThreadDetail,
  GmailThreadMessage,
  GmailThreadSummary,
  HealthResponse,
  ResolveConfirmationResponse,
  SessionDetailResponse,
  ViewContext,
  ActionItem,
  ActionDraft,
  ActionScanStatus,
  GmailInsight,
  UpdateActionRequest,
} from "./types";

// Mirror of the server-side per-message attachment caps for instant feedback;
// the POST /messages handler stays the authoritative check.
const MAX_BATCH_FILES = 5;
const MAX_BATCH_BYTES = 100 * 1024 * 1024;

type GenericPanelService = "docs" | "sheets" | "slides" | "people" | "classroom" | "chat" | "tasks";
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
  return (
    service === "docs" ||
    service === "sheets" ||
    service === "slides" ||
    service === "people" ||
    service === "chat" ||
    service === "tasks"
  );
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

const CLASSROOM_BANNER_COLORS = ["#ff7438", "#c2410c", "#52525b", "#3f3f46", "#27272a", "#71717a"];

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
          <a
            className="secondary-button calendar-link-button"
            href={courseLink}
            rel="noreferrer noopener"
            target="_blank"
          >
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
              const stateLabel = submission?.state ?? work.state ?? "—";
              return (
                <div className="calendar-attendee-row" key={work.id ?? work.title ?? Math.random()}>
                  <div className="calendar-attendee-copy">
                    <strong className="calendar-attendee-name">
                      {work.alternate_link ? (
                        <a href={work.alternate_link} rel="noreferrer noopener" target="_blank">
                          {work.title ?? "Untitled"}
                        </a>
                      ) : (
                        (work.title ?? "Untitled")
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
                  <a className="scope-pill" href={post.alternate_link} rel="noreferrer noopener" target="_blank">
                    Open
                  </a>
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
                      <a href={material.alternate_link} rel="noreferrer noopener" target="_blank">
                        {material.title ?? "Untitled material"}
                      </a>
                    ) : (
                      (material.title ?? "Untitled material")
                    )}
                  </strong>
                  {material.description ? (
                    <span className="calendar-attendee-email">{material.description}</span>
                  ) : null}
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

function buildThreadSelectionItem(
  thread: GmailThreadSummary | GmailThreadDetail,
  detail?: GmailThreadDetail,
): Record<string, unknown> {
  return {
    kind: "gmail.thread",
    id: thread.id,
    subject: detail?.subject ?? thread.subject,
    sender: "sender" in thread ? thread.sender : thread.messages[thread.messages.length - 1]?.sender,
    snippet: detail?.snippet ?? thread.snippet,
    date: "messages" in thread ? thread.messages[thread.messages.length - 1]?.date : thread.date,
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

const EDITOR_SERVICE_META = {
  docs: { label: "Docs", singular: "document", plural: "documents", accent: "#4285f4" },
  sheets: { label: "Sheets", singular: "spreadsheet", plural: "spreadsheets", accent: "#0f9d58" },
  slides: { label: "Slides", singular: "presentation", plural: "presentations", accent: "#f4b400" },
} as const;
type EditorService = keyof typeof EDITOR_SERVICE_META;

function EditorTypeIcon({ service, size = 18 }: { service: EditorService; size?: number }) {
  const Icon = service === "docs" ? FileText : service === "sheets" ? Table2 : Presentation;
  // Real editor product colors: file-type identity, not chrome, so they are
  // exempt from the app palette (same rule as calendar data colors).
  return <Icon aria-hidden="true" size={size} style={{ color: EDITOR_SERVICE_META[service].accent }} />;
}

function initialOf(name: string | null | undefined): string {
  const trimmed = (name ?? "").trim();
  return trimmed ? trimmed.charAt(0).toUpperCase() : "?";
}

type TasksBoardColumn = { id: string; label: string; tasks: GenericPanelRow[] };

function isTaskOverdue(due: string | null): boolean {
  if (!due) {
    return false;
  }
  const parsed = new Date(due);
  if (Number.isNaN(parsed.getTime())) {
    return false;
  }
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return parsed.getTime() < today.getTime();
}

function formatChatDayLabel(value: Date): string {
  const today = new Date();
  if (isSameLocalDay(value, today)) {
    return "Today";
  }
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (isSameLocalDay(value, yesterday)) {
    return "Yesterday";
  }
  return value.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

// Chat message bodies arrive as plain text, so links need to be made clickable
// without a full Markdown renderer (which would reinterpret the text). Only
// http(s) URLs are linked, so no javascript:/data: scheme can reach an href.
const CHAT_URL_PATTERN = /https?:\/\/[^\s]+/g;
const CHAT_URL_EXACT = /^https?:\/\/\S+$/;

function isHttpUrl(value: string): boolean {
  return CHAT_URL_EXACT.test(value);
}

// A matched URL can swallow trailing sentence punctuation or an unbalanced
// closing paren; split those off so they render as text, not part of the link.
function splitUrlTrailing(url: string): [string, string] {
  let end = url.length;
  while (end > 0 && ".,;:!?".includes(url[end - 1])) {
    end -= 1;
  }
  while (end > 0 && url[end - 1] === ")") {
    const slice = url.slice(0, end);
    const opens = (slice.match(/\(/g) || []).length;
    const closes = (slice.match(/\)/g) || []).length;
    if (closes <= opens) break;
    end -= 1;
  }
  return [url.slice(0, end), url.slice(end)];
}

function renderTextWithLinks(text: string): ReactNode {
  const nodes: ReactNode[] = [];
  const pattern = new RegExp(CHAT_URL_PATTERN);
  let lastIndex = 0;
  let linkKey = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const [url, trailing] = splitUrlTrailing(match[0]);
    nodes.push(
      <a className="gc-link" href={url} key={`lnk-${linkKey++}`} rel="noreferrer noopener" target="_blank">
        {url}
      </a>,
    );
    if (trailing) nodes.push(trailing);
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function TasksAddTaskComposer({
  busy,
  onCancel,
  onCreate,
}: {
  busy: boolean;
  onCancel: () => void;
  onCreate: (payload: { title: string; notes: string; due: string }) => void;
}) {
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [due, setDue] = useState("");

  const submit = () => {
    if (!title.trim() || busy) {
      return;
    }
    onCreate({ title: title.trim(), notes: notes.trim(), due });
  };

  return (
    <div className="tk-composer">
      <input
        autoFocus
        className="tk-composer-title"
        onChange={(event) => setTitle(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            submit();
          } else if (event.key === "Escape") {
            onCancel();
          }
        }}
        placeholder="Title"
        value={title}
      />
      <textarea
        className="tk-composer-notes"
        onChange={(event) => setNotes(event.target.value)}
        placeholder="Details"
        rows={2}
        value={notes}
      />
      <div className="tk-composer-row">
        <input
          aria-label="Due date"
          className="tk-composer-date"
          onChange={(event) => setDue(event.target.value)}
          type="date"
          value={due}
        />
        <div className="tk-composer-actions">
          <button className="tk-composer-cancel" onClick={onCancel} type="button">
            Cancel
          </button>
          <button className="tk-composer-save" disabled={busy || !title.trim()} onClick={submit} type="button">
            {busy ? "Adding…" : "Add"}
          </button>
        </div>
      </div>
    </div>
  );
}

function TasksNewListForm({
  busy,
  onCancel,
  onCreate,
}: {
  busy: boolean;
  onCancel: () => void;
  onCreate: (title: string) => void;
}) {
  const [title, setTitle] = useState("");

  const submit = () => {
    if (!title.trim() || busy) {
      return;
    }
    onCreate(title.trim());
  };

  return (
    <div className="tk-newlist-form">
      <input
        autoFocus
        className="tk-newlist-input"
        onChange={(event) => setTitle(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            submit();
          } else if (event.key === "Escape") {
            onCancel();
          }
        }}
        placeholder="Name of new list"
        value={title}
      />
      <button className="tk-composer-cancel" onClick={onCancel} type="button">
        Cancel
      </button>
      <button className="tk-composer-save" disabled={busy || !title.trim()} onClick={submit} type="button">
        {busy ? "Creating…" : "Create"}
      </button>
    </div>
  );
}

function ContactCreateDialog({
  busy,
  onClose,
  onCreate,
}: {
  busy: boolean;
  onClose: () => void;
  onCreate: (payload: { name: string; email: string; phone: string; organization: string }) => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [organization, setOrganization] = useState("");

  const submit = () => {
    if (!name.trim() || busy) {
      return;
    }
    onCreate({
      name: name.trim(),
      email: email.trim(),
      phone: phone.trim(),
      organization: organization.trim(),
    });
  };

  return (
    <div className="ct-dialog-backdrop" onClick={onClose} role="presentation">
      <div
        aria-label="Create contact"
        className="ct-dialog"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            onClose();
          }
        }}
        role="dialog"
      >
        <div className="ct-dialog-head">
          <h3>Create contact</h3>
          <button aria-label="Close" className="icon-button" onClick={onClose} type="button">
            <X aria-hidden="true" size={16} />
          </button>
        </div>
        <label className="ct-field">
          <span>Name</span>
          <input
            autoFocus
            onChange={(event) => setName(event.target.value)}
            placeholder="First and last name"
            value={name}
          />
        </label>
        <label className="ct-field">
          <span>Email</span>
          <input
            onChange={(event) => setEmail(event.target.value)}
            placeholder="name@example.com"
            type="email"
            value={email}
          />
        </label>
        <label className="ct-field">
          <span>Phone</span>
          <input onChange={(event) => setPhone(event.target.value)} placeholder="Phone number" value={phone} />
        </label>
        <label className="ct-field">
          <span>Company</span>
          <input
            onChange={(event) => setOrganization(event.target.value)}
            placeholder="Company or organization"
            value={organization}
          />
        </label>
        <div className="ct-dialog-actions">
          <button className="tk-composer-cancel" onClick={onClose} type="button">
            Cancel
          </button>
          <button className="tk-composer-save" disabled={busy || !name.trim()} onClick={submit} type="button">
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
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

function genericPanelStringList(item: GenericPanelRow, key: string): string[] {
  const value = item[key];
  return Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === "string") : [];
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

const SESSION_PAGE_SIZE = 20;
const GMAIL_MODIFY_SCOPE = "https://www.googleapis.com/auth/gmail.modify";
const CALENDAR_EVENT_SCOPE = "https://www.googleapis.com/auth/calendar.events";
const CALENDAR_SCOPES = [
  CALENDAR_EVENT_SCOPE,
  "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
  "https://www.googleapis.com/auth/calendar.events.freebusy",
];
const CALENDAR_READ_SCOPE = "https://www.googleapis.com/auth/calendar.readonly";
const DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file";
const CONTACTS_SCOPE = "https://www.googleapis.com/auth/contacts";
const CONTACTS_READ_SCOPE = "https://www.googleapis.com/auth/contacts.readonly";
const CLASSROOM_COURSES_SCOPE = "https://www.googleapis.com/auth/classroom.courses.readonly";
const CLASSROOM_TEACHER_SCOPES = [
  "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
  "https://www.googleapis.com/auth/classroom.rosters.readonly",
  "https://www.googleapis.com/auth/classroom.profile.emails",
  "https://www.googleapis.com/auth/classroom.profile.photos",
];
const CHAT_SPACES_SCOPE = "https://www.googleapis.com/auth/chat.spaces.readonly";
const CHAT_SCOPES = [
  CHAT_SPACES_SCOPE,
  "https://www.googleapis.com/auth/chat.memberships.readonly",
  "https://www.googleapis.com/auth/chat.messages.readonly",
  "https://www.googleapis.com/auth/chat.messages.create",
];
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

  // --- Actions tab (feat/actions-tab) ---
  const [sidebarMode, setSidebarMode] = useState<"chats" | "actions">("chats");
  const [actionPending, setActionPending] = useState<ActionItem[]>([]);
  const [actionCompleted, setActionCompleted] = useState<ActionItem[]>([]);
  const [actionScan, setActionScan] = useState<ActionScanStatus>({ status: "idle", found_count: 0 });
  const [actionsLoading, setActionsLoading] = useState(false);
  const [activeActionId, setActiveActionId] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [gmailInsight, setGmailInsight] = useState<GmailInsight | null>(null);
  const [gmailInsightLoading, setGmailInsightLoading] = useState(false);
  const [threadActions, setThreadActions] = useState<ActionItem[]>([]);
  const [chatActionThreadContext, setChatActionThreadContext] = useState<{
    actionId: string;
    threadId: string;
    subject: string;
    sender: string | null;
    snippet: string | null;
  } | null>(null);
  const [pendingComposerFocus, setPendingComposerFocus] = useState(false);
  const actionRefreshSeqRef = useRef(0);

  const loadActions = async (refreshSeq?: number): Promise<boolean> => {
    const res = await fetchActions();
    if (refreshSeq !== undefined && refreshSeq !== actionRefreshSeqRef.current) return false;
    setActionPending(res.pending);
    setActionCompleted(res.completed);
    setActionScan(res.scan);
    return true;
  };

  const refreshActions = async () => {
    const refreshSeq = ++actionRefreshSeqRef.current;
    setActionsLoading(true);
    try {
      // Kick a background scan; stream results in as threads are classified
      // (one at a time, so a busy first scan fills the list progressively).
      let status = await startActionScan();
      if (refreshSeq !== actionRefreshSeqRef.current) return;
      setActionScan(status);
      if (!(await loadActions(refreshSeq))) return;
      let tries = 0;
      while (status.status === "running" && tries < 200) {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        if (refreshSeq !== actionRefreshSeqRef.current) return;
        if (!(await loadActions(refreshSeq))) return;
        status = await fetchScanStatus();
        if (refreshSeq !== actionRefreshSeqRef.current) return;
        setActionScan(status);
        tries += 1;
      }
      await loadActions(refreshSeq);
    } catch (err) {
      if (refreshSeq === actionRefreshSeqRef.current) {
        console.error("Failed to refresh actions", err);
        setActionScan((current) => ({ ...current, status: "error", last_error: null }));
      }
    } finally {
      if (refreshSeq === actionRefreshSeqRef.current) setActionsLoading(false);
    }
  };

  const patchAction = async (actionId: string, payload: UpdateActionRequest) => {
    setActionBusy(true);
    try {
      await updateAction(actionId, payload);
      await loadActions(); // a mark/edit reloads the list — it must NOT trigger a re-scan
    } catch (err) {
      console.error("Failed to update action", err);
    } finally {
      setActionBusy(false);
    }
  };

  const refineActionItem = async (actionId: string, instruction: string): Promise<string | null> => {
    setActionBusy(true);
    try {
      const updated = await refineAction(actionId, instruction);
      await loadActions();
      return updated.ai_draft ?? updated.draft?.body ?? null;
    } catch (err) {
      console.error("Failed to refine reply", err);
      return null;
    } finally {
      setActionBusy(false);
    }
  };

  const applyFallbackExecStatus = (
    items: ActionItem[],
    actionId: string,
    fallbackStatus: "failed" | "unknown" | null,
    onlyIfIdle = true,
  ): ActionItem[] =>
    fallbackStatus
      ? items.map((entry) =>
          entry.id === actionId && (!onlyIfIdle || entry.exec_status === "idle")
            ? { ...entry, exec_status: fallbackStatus }
            : entry,
        )
      : items;

  const executeActionItem = async (actionId: string, draft: ActionDraft) => {
    setActionBusy(true);
    let fallbackStatus: "failed" | "unknown" | null = null;
    try {
      await updateAction(actionId, { draft }); // persist the edited draft, then send it
      try {
        await executeAction(actionId, `${actionId}-${Date.now()}`);
      } catch (execErr) {
        console.error("Failed to send reply", execErr);
        fallbackStatus =
          execErr instanceof RequestError && execErr.status >= 400 && execErr.status < 500 ? "failed" : "unknown";
      }
    } catch (err) {
      console.error("Failed to persist reply draft", err);
      fallbackStatus = "failed";
    } finally {
      try {
        const res = await fetchActions();
        setActionPending(applyFallbackExecStatus(res.pending, actionId, fallbackStatus));
        setActionCompleted(res.completed);
        setActionScan(res.scan);
      } catch (err) {
        console.error("Failed to reload actions", err);
        setActionPending((current) => applyFallbackExecStatus(current, actionId, fallbackStatus, false));
      }
      setActionBusy(false);
    }
  };

  const activeAction =
    actionPending.find((item) => item.id === activeActionId) ??
    actionCompleted.find((item) => item.id === activeActionId) ??
    null;

  useEffect(() => {
    if (sidebarMode === "actions") {
      void refreshActions();
      return () => {
        actionRefreshSeqRef.current += 1;
      };
    }
    actionRefreshSeqRef.current += 1;
    setActionsLoading(false);
    // Load when entering Actions; refreshActions reads current state via setters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sidebarMode]);

  // On opening a Gmail thread: fetch its AI summary (top bar) and the action
  // item(s) for the bottom action bar — deriving one on the fly if the scan
  // never saw the thread.
  const user = useAuthStore((state) => state.user);
  const workspaceUserId = user?.id;
  const [reconnectRequiredFor, setReconnectRequiredFor] = useState<string | null>(null);
  const formatWorkspaceError = useCallback(
    (error: unknown, fallback: string): string | null => {
      if (error instanceof RequestError && error.code === "workspace_reconnect_required" && workspaceUserId) {
        setReconnectRequiredFor(workspaceUserId);
        return null;
      }
      return fallback;
    },
    [workspaceUserId],
  );
  const gmail = useGmailPanel({ activeService, formatWorkspaceError, setChatActionThreadContext });
  const {
    activeThread,
    selectedMessageId,
    selectedThreadIds,
    gmailThreads,
    setGmailLabelId,
    setGmailCurrentPageToken,
    setGmailPageHistory,
    setGmailRefreshNonce,
    gmailSearchInputRef,
    composeDraft,
    composeNonce,
    setComposeDraft,
    handleComposeSent,
    gmailSnackbar,
  } = gmail;
  useEffect(() => {
    if (!activeThread) {
      setGmailInsight(null);
      setThreadActions([]);
      return;
    }
    let cancelled = false;
    const threadId = activeThread.id;
    setGmailInsight(null);
    setThreadActions([]);
    setGmailInsightLoading(true);
    fetchGmailInsight(threadId)
      .then((res) => {
        if (!cancelled) setGmailInsight(res);
      })
      .catch(() => {
        if (!cancelled) setGmailInsight(null);
      })
      .finally(() => {
        if (!cancelled) setGmailInsightLoading(false);
      });
    fetchThreadActions(threadId)
      .then((items) => {
        if (!cancelled) setThreadActions(items);
      })
      .catch(() => {
        if (!cancelled) setThreadActions([]);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeThread?.id]);

  // Handlers for the in-Gmail action bar. They write the SAME action item as the
  // Actions tab (shared state) and refresh both views after acting.
  const refreshThreadActions = async () => {
    if (!activeThread) return;
    try {
      setThreadActions(await fetchThreadActions(activeThread.id));
    } catch (err) {
      console.error("Failed to refresh thread actions", err);
    }
  };

  const barUpdate = async (id: string, payload: UpdateActionRequest) => {
    setActionBusy(true);
    try {
      await updateAction(id, payload);
      await loadActions();
      await refreshThreadActions();
    } catch (err) {
      console.error("Failed to update action", err);
    } finally {
      setActionBusy(false);
    }
  };

  const barRefine = async (id: string, instruction: string): Promise<string | null> => {
    setActionBusy(true);
    try {
      const updated = await refineAction(id, instruction);
      await refreshThreadActions();
      return updated.ai_draft ?? updated.draft?.body ?? null;
    } catch (err) {
      console.error("Failed to refine reply", err);
      return null;
    } finally {
      setActionBusy(false);
    }
  };

  const barExecute = async (id: string, draft: ActionDraft) => {
    setActionBusy(true);
    let fallbackStatus: "failed" | "unknown" | null = null;
    try {
      await updateAction(id, { draft });
      try {
        await executeAction(id, `${id}-${Date.now()}`);
      } catch (execErr) {
        console.error("Failed to send reply", execErr);
        fallbackStatus =
          execErr instanceof RequestError && execErr.status >= 400 && execErr.status < 500 ? "failed" : "unknown";
      }
    } catch (err) {
      console.error("Failed to persist reply draft", err);
      fallbackStatus = "failed";
    } finally {
      if (activeThread) {
        try {
          const items = await fetchThreadActions(activeThread.id);
          setThreadActions(applyFallbackExecStatus(items, id, fallbackStatus));
        } catch (err) {
          console.error("Failed to refresh thread actions", err);
        }
      }
      await loadActions().catch((err) => console.error("Failed to reload actions", err));
      setActionBusy(false);
    }
  };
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
  const [chatBusyNotice, setChatBusyNotice] = useState<{
    isBusyError: boolean;
    retryPrompt?: string;
  } | null>(null);
  const [chatWorkingPrompt, setChatWorkingPrompt] = useState("");
  const [dismissedContextKey, setDismissedContextKey] = useState<string | null>(null);
  const [uncertainResultChip, setUncertainResultChip] = useState<Pick<
    ResultChipInfo,
    "text" | "actionLabel" | "actionTarget"
  > | null>(null);
  const [inlineTlxOffer, setInlineTlxOffer] = useState<{ sessionId: string; taskId: string } | null>(null);
  const [isOffline, setIsOffline] = useState<boolean>(typeof navigator !== "undefined" ? !navigator.onLine : false);
  const chatAbortControllerRef = useRef<AbortController | null>(null);
  const [confirmationBusy, setConfirmationBusy] = useState<ConfirmationAction | null>(null);
  const [destructiveConfirmed, setDestructiveConfirmed] = useState(false);
  const [confirmationDraft, setConfirmationDraft] = useState({ to: "", subject: "", body: "" });
  const viewportTier = useViewportTier();
  const { themePreference, resolvedTheme, setTheme } = useTheme();
  const [conversationsCollapsed, setConversationsCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [tabletSheetOpen, setTabletSheetOpen] = useState(false);
  const [phoneTab, setPhoneTab] = useState<PhoneTab>("chat");
  const [pendingSearchFocus, setPendingSearchFocus] = useState(false);
  const [sessionSearch, setSessionSearch] = useState("");
  const [draft, setDraft] = useState("");
  const [clCourses, setClCourses] = useState<GenericPanelRow[]>([]);
  const [clCoursesLoading, setClCoursesLoading] = useState(false);
  const [clActiveCourse, setClActiveCourse] = useState<GenericPanelRow | null>(null);
  const [clDetailLoading, setClDetailLoading] = useState(false);
  const [clDetailFetchedAt, setClDetailFetchedAt] = useState<string | null>(null);
  const [clTab, setClTab] = useState<"stream" | "classwork" | "people">("stream");
  const [clExpandedWorkId, setClExpandedWorkId] = useState<string | null>(null);
  const [clShowArchived, setClShowArchived] = useState(false);
  const [clError, setClError] = useState<string | null>(null);
  const error = useAuthStore((state) => state.error);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [oauthConfigured, setOauthConfigured] = useState(false);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [accountDeleted] = useState(() => new URLSearchParams(window.location.search).get("account_deleted") === "1");
  // NASA-TLX prompt: set to a task id to open the workload-rating modal.
  const [tlxPrompt, setTlxPrompt] = useState<{ taskId: string } | null>(null);
  const [chatActionsMenuOpen, setChatActionsMenuOpen] = useState(false);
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
  const [genericPanel, setGenericPanel] = useState<GenericPanelState>(() => createEmptyGenericPanelState());
  const [genericPanelRefreshNonce, setGenericPanelRefreshNonce] = useState(0);
  // Docs/Sheets/Slides editor-home shell
  const [editorsSearchDraft, setEditorsSearchDraft] = useState("");
  const [editorsViewMode, setEditorsViewMode] = useState<"grid" | "list">("grid");
  const [editorsOwnerFilter, setEditorsOwnerFilter] = useState<"anyone" | "me" | "others">("anyone");
  const [editorsPreview, setEditorsPreview] = useState<GenericPanelRow | null>(null);
  const [editorsBusy, setEditorsBusy] = useState<string | null>(null);
  const [editorsMenuFor, setEditorsMenuFor] = useState<string | null>(null);
  // Tasks board shell
  const [tasksBoard, setTasksBoard] = useState<TasksBoardColumn[]>([]);
  const [tasksBoardLoading, setTasksBoardLoading] = useState(false);
  const [tasksBoardError, setTasksBoardError] = useState<string | null>(null);
  const [tasksBusy, setTasksBusy] = useState<string | null>(null);
  const [tasksComposerFor, setTasksComposerFor] = useState<string | null>(null);
  const [tasksShowCompleted, setTasksShowCompleted] = useState<Record<string, boolean>>({});
  const [tasksNewListOpen, setTasksNewListOpen] = useState(false);
  const [tasksRefreshNonce, setTasksRefreshNonce] = useState(0);
  const [tasksSearchDraft, setTasksSearchDraft] = useState("");
  // People / Contacts shell
  const [peopleSearchDraft, setPeopleSearchDraft] = useState("");
  const [peopleCreateOpen, setPeopleCreateOpen] = useState(false);
  const [peopleBusy, setPeopleBusy] = useState<string | null>(null);
  const [peopleDeleteArmed, setPeopleDeleteArmed] = useState(false);
  // Chat spaces shell
  const [chatSpaceFeed, setChatSpaceFeed] = useState<ChatSpaceMessagesResponse | null>(null);
  const [chatSpaceLoading, setChatSpaceLoading] = useState(false);
  const [chatSpaceError, setChatSpaceError] = useState<string | null>(null);
  const [chatComposerDraft, setChatComposerDraft] = useState("");
  const [chatSendBusy, setChatSendBusy] = useState(false);
  const [chatSearchDraft, setChatSearchDraft] = useState("");
  const chatFeedScrollRef = useRef<HTMLDivElement | null>(null);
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
  const [servicePaneWidth, setServicePaneWidth] = useState(520);
  const [servicePaneCollapsed, setServicePaneCollapsed] = useState(false);
  const resizeCleanupRef = useRef<(() => void) | null>(null);
  const calendar = useCalendarPanel({
    activeService, formatWorkspaceError, compact: viewportTier === "phone" || viewportTier === "tablet",
    pending: activeSession?.pending_confirmation
  });
  const { activeCalendarEvent, setCalendarRefreshNonce } = calendar;
  const drive = useDrivePanel({ activeService, formatWorkspaceError });
  const { activeDriveFile, selectedDriveFileIds, driveFiles } = drive;
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const workspaceColumnsRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const composerFileInputRef = useRef<HTMLInputElement | null>(null);
  const [composerAttachments, setComposerAttachments] = useState<StagedUpload[]>([]);
  const [composerUploadBusy, setComposerUploadBusy] = useState(false);
  const railSearchRef = useRef<HTMLInputElement | null>(null);
  const workspacePanelRef = useRef<HTMLElement | null>(null);
  const chatHeaderWorkspaceBtnRef = useRef<HTMLButtonElement | null>(null);
  const prevTabletSheetOpenRef = useRef(false);
  const sheetReturnFocusRef = useRef<HTMLElement | null>(null);
  const chatActionsMenuRef = useRef<HTMLDivElement | null>(null);
  const chatActionsTriggerRef = useRef<HTMLButtonElement | null>(null);
  const transcriptBottomAnchorRef = useRef<HTMLDivElement | null>(null);
  const stickToBottomRef = useRef(true);
  const pendingAssistantScrollIdRef = useRef<string | null>(null);
  const suppressNextBottomScrollRef = useRef(false);
  // Assistant messages that arrived during this view of the session get a
  // one-shot reveal animation; history rendered on session load does not.
  const revealMessageIdsRef = useRef(new Set<string>());
  const activeGenericPanelService = isGenericPanelService(activeService) ? activeService : null;

  // Chat-actions (···) menu: close on outside click / Escape, with listeners attached
  // only while the menu is open (avoid leaking document listeners).
  // Clear one-time redirect parameters on first render.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.has("login") || params.has("auth_error") || params.has("account_deleted")) {
      params.delete("login");
      params.delete("auth_error");
      params.delete("account_deleted");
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

  useEffect(() => {
    if (!editorsPreview) {
      return undefined;
    }
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setEditorsPreview(null);
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [editorsPreview]);

  // Reset the chat-options menu when switching conversations.
  useEffect(() => {
    setChatActionsMenuOpen(false);
  }, [activeSession?.session.id]);

  // Close transient drawers/sheets cleanly when crossing viewport breakpoints.
  useEffect(() => {
    setDrawerOpen(false);
    if (viewportTier !== "tablet") {
      setTabletSheetOpen(false);
    }
  }, [viewportTier]);

  // Manage tablet Workspace modal focus transfer, Tab containment, Escape dismissal, and trigger restoration.
  const tabletSheetActive = viewportTier === "tablet" && sidebarMode === "chats" && tabletSheetOpen;
  useEffect(() => {
    const getSheetFocusables = (container: HTMLElement): HTMLElement[] =>
      Array.from(
        container.querySelectorAll<HTMLElement>(
          'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((node) => node.offsetParent !== null || node === document.activeElement);

    if (tabletSheetActive && !prevTabletSheetOpenRef.current) {
      const activeEl = document.activeElement;
      if (
        !sheetReturnFocusRef.current &&
        activeEl instanceof HTMLElement &&
        activeEl !== document.body &&
        activeEl !== document.documentElement
      ) {
        sheetReturnFocusRef.current = activeEl;
      } else if (!sheetReturnFocusRef.current) {
        sheetReturnFocusRef.current = chatHeaderWorkspaceBtnRef.current;
      }
      const panel = workspacePanelRef.current;
      if (panel) {
        const focusables = getSheetFocusables(panel);
        (focusables[0] ?? panel).focus();
      }
    } else if (!tabletSheetActive && prevTabletSheetOpenRef.current) {
      const candidate = sheetReturnFocusRef.current;
      const target =
        (candidate && candidate.isConnected && candidate !== document.body && candidate !== document.documentElement
          ? candidate
          : null) ?? chatHeaderWorkspaceBtnRef.current;
      sheetReturnFocusRef.current = null;
      target?.focus();
    }
    prevTabletSheetOpenRef.current = tabletSheetActive;

    if (!tabletSheetActive) {
      return undefined;
    }

    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (document.querySelector(".gmail-compose-card, .cal-dialog, .cal-popover, .dr-preview-overlay, .dr-dialog")) return;
      if (event.key === "Escape") {
        setTabletSheetOpen(false);
        return;
      }
      if (event.key !== "Tab") {
        return;
      }
      const panel = workspacePanelRef.current;
      if (!panel) {
        return;
      }
      const focusables = getSheetFocusables(panel);
      if (focusables.length === 0) {
        event.preventDefault();
        panel.focus();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement as HTMLElement | null;
      if (!active || !panel.contains(active) || active === panel) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      } else if (event.shiftKey && active === first) {
        event.preventDefault();
        last.focus();
      }
    };

    const handleFocusIn = (event: FocusEvent) => {
      const panel = workspacePanelRef.current;
      if (!panel || !(event.target instanceof Node) || panel.contains(event.target)) {
        return;
      }
      const focusables = getSheetFocusables(panel);
      (focusables[0] ?? panel).focus();
    };

    document.addEventListener("keydown", handleKeyDown);
    document.addEventListener("focusin", handleFocusIn);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("focusin", handleFocusIn);
    };
  }, [tabletSheetActive]);

  // When the rail search icon expands the sidebar or opens the drawer, focus the search input cleanly.
  useEffect(() => {
    if (pendingSearchFocus && (!conversationsCollapsed || drawerOpen) && railSearchRef.current) {
      railSearchRef.current.focus();
      setPendingSearchFocus(false);
    }
  }, [conversationsCollapsed, drawerOpen, pendingSearchFocus]);

  // Focus the chat composer after switching from Actions via "Ask in chat".
  useEffect(() => {
    if (
      pendingComposerFocus &&
      sidebarMode === "chats" &&
      (viewportTier !== "phone" || phoneTab === "chat") &&
      !chatBootstrapping &&
      activeSession &&
      composerRef.current
    ) {
      composerRef.current.focus();
      setPendingComposerFocus(false);
    }
  }, [pendingComposerFocus, sidebarMode, viewportTier, phoneTab, chatBootstrapping, activeSession]);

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

  useEffect(() => {
    const handleOffline = () => setIsOffline(true);
    const handleOnline = () => setIsOffline(false);
    window.addEventListener("offline", handleOffline);
    window.addEventListener("online", handleOnline);
    return () => {
      window.removeEventListener("offline", handleOffline);
      window.removeEventListener("online", handleOnline);
    };
  }, []);

  const greetingHour = new Date().getHours();
  const greetingTime = greetingHour < 12 ? "Good morning" : greetingHour < 18 ? "Good afternoon" : "Good evening";
  const greetingName = (user?.name ?? "").trim().split(/\s+/)[0];
  const greeting = greetingName ? `${greetingTime}, ${greetingName}` : greetingTime;

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (status === "loading") {
      return;
    }
    let isDisposed = false;

    if (status !== "authenticated") {
      setHealth(null);
    }

    void (async () => {
      try {
        if (status === "authenticated") {
          const details = await fetchSystemHealth();
          if (!isDisposed) {
            setHealth(details);
          }
        } else {
          const signInAvailable = await fetchGoogleSignInAvailable();
          if (!isDisposed) {
            setOauthConfigured(signInAvailable);
          }
        }
        if (!isDisposed) {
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
  }, [status, workspaceUserId]);

  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated") {
      chatAbortControllerRef.current?.abort();
      setUncertainResultChip(null);
      setInlineTlxOffer(null);
      setChatBusyNotice(null);
      setActiveSession(null);
      setActiveService("gmail");
      setSessions([]);
      setSessionsHasMore(false);
      setSessionsLoadingMore(false);
      setChatError(null);
      setConfirmationBusy(null);
      setConfirmationDraft({ to: "", subject: "", body: "" });
      setDraft("");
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
          void loadActions().catch(() => {});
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
            ? (sessions.find((session) => session.id === routedSessionId) ?? null)
            : (sessions[0] ?? null);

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
          setChatError(
            requestError instanceof Error ? requestError.message : "Unable to open the selected conversation.",
          );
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
    return () => {
      resizeCleanupRef.current?.();
      resizeCleanupRef.current = null;
    };
  }, []);

  useEffect(() => {
    const clampWidth = () => {
      const container = workspaceColumnsRef.current;
      if (!container || viewportTier !== "desktop" || servicePaneCollapsed) {
        return;
      }
      const conversationWidth = conversationsCollapsed ? 72 : 264;
      const minServiceWidth = 400;
      const maxServiceCap = 720;
      const minChatWidth = 480;
      const maxServiceWidth = Math.min(
        maxServiceCap,
        Math.max(minServiceWidth, container.clientWidth - conversationWidth - minChatWidth),
      );
      setServicePaneWidth((prev) => (prev > maxServiceWidth ? maxServiceWidth : prev));
    };
    clampWidth();
    window.addEventListener("resize", clampWidth);
    return () => window.removeEventListener("resize", clampWidth);
  }, [conversationsCollapsed, servicePaneCollapsed, viewportTier]);

  // Service switch: searches, drafts, menus, and the grounded selection are
  // all per-service, so none of them may leak into the next panel.
  useEffect(() => {
    setEditorsSearchDraft("");
    setEditorsMenuFor(null);
    setEditorsPreview(null);
    setPeopleSearchDraft("");
    setPeopleDeleteArmed(false);
    setPeopleCreateOpen(false);
    setTasksSearchDraft("");
    setTasksComposerFor(null);
    setTasksNewListOpen(false);
    setChatSearchDraft("");
    setChatComposerDraft("");
    setGenericPanel((current) => ({
      ...current,
      query: "",
      activeCollectionId: null,
      activeItem: null,
      activeItemFetchedAt: null,
      selectedRowIds: [],
    }));
  }, [activeService]);

  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated") {
      setGenericPanel(createEmptyGenericPanelState());
      return () => {
        isDisposed = true;
      };
    }

    // Tasks renders a multi-list board; its own effect fetches every list in
    // parallel and mirrors the result into genericPanel for grounding.
    if (!activeGenericPanelService || activeGenericPanelService === "tasks") {
      return () => {
        isDisposed = true;
      };
    }

    const hasGenericPanelAccess =
      activeGenericPanelService === "people"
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
      activeItem: null,
      activeItemFetchedAt: null,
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
            owner:
              genericPanelNeedsDriveScope(activeGenericPanelService) && editorsOwnerFilter !== "anyone"
                ? editorsOwnerFilter
                : undefined,
          }),
        ]);
        const activeCollectionId = listing.active_collection_id ?? null;

        if (!isDisposed) {
          setGenericPanel((current) => ({
            ...current,
            config,
            rows: listing.rows,
            collections: listing.collections,
            activeCollectionId,
            loading: false,
            error: null,
            selectedRowIds: [],
          }));
        }
      } catch (requestError) {
        if (!isDisposed) {
          const panelError = formatWorkspaceError(requestError, `Unable to load ${activeGenericPanelService}.`);
          setGenericPanel((current) => ({
            ...current,
            loading: false,
            error: panelError,
          }));
        }
      } finally {
        if (!isDisposed) {
          setGenericPanel((current) => ({
            ...current,
            loading: false,
          }));
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [
    activeGenericPanelService,
    editorsOwnerFilter,
    genericPanel.activeCollectionId,
    genericPanel.query,
    genericPanelRefreshNonce,
    grantedScopes,
    status,
    formatWorkspaceError,
  ]);

  // Tasks board: fetch every task list in parallel (like the calendar's
  // multi-calendar fetch) and keep genericPanel mirrored so selection
  // grounding and the chat context chip keep working unchanged.
  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated" || activeService !== "tasks") {
      setTasksBoard([]);
      setTasksBoardError(null);
      return () => {
        isDisposed = true;
      };
    }

    if (!grantedScopes.includes(TASKS_SCOPE)) {
      setTasksBoard([]);
      return () => {
        isDisposed = true;
      };
    }

    setTasksBoardLoading(true);
    setGenericPanel((current) => ({
      ...current,
      activeItem: null,
      activeItemFetchedAt: null,
      selectedRowIds: [],
    }));
    const query = genericPanel.query || undefined;

    void (async () => {
      try {
        const [config, firstListing] = await Promise.all([
          fetchGenericPanelConfig("tasks"),
          fetchGenericPanelRows("tasks", { query }),
        ]);
        const collections = firstListing.collections;
        const firstCollectionId = firstListing.active_collection_id ?? collections[0]?.id ?? null;
        const restListings = await Promise.all(
          collections
            .filter((collection) => collection.id !== firstCollectionId)
            .map(async (collection) => ({
              id: collection.id,
              listing: await fetchGenericPanelRows("tasks", { collectionId: collection.id, query }),
            })),
        );
        const columns: TasksBoardColumn[] = collections.map((collection) => ({
          id: collection.id,
          label: collection.label,
          tasks:
            collection.id === firstCollectionId
              ? firstListing.rows
              : (restListings.find((entry) => entry.id === collection.id)?.listing.rows ?? []),
        }));

        if (!isDisposed) {
          setTasksBoard(columns);
          setTasksBoardError(null);
          setGenericPanel((current) => ({
            ...current,
            config,
            rows: columns.flatMap((column) => column.tasks),
            collections,
            activeCollectionId: firstCollectionId,
            loading: false,
            error: null,
          }));
        }
      } catch (requestError) {
        if (!isDisposed) {
          setTasksBoardError(formatWorkspaceError(requestError, "Unable to load Tasks."));
        }
      } finally {
        if (!isDisposed) {
          setTasksBoardLoading(false);
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [activeService, genericPanel.query, grantedScopes, status, tasksRefreshNonce, formatWorkspaceError]);

  // Chat space feed: load history when a space is opened in the chat shell.
  useEffect(() => {
    let isDisposed = false;
    const spaceId = activeService === "chat" ? (genericPanel.activeItem?.id ?? null) : null;

    if (status !== "authenticated" || !spaceId) {
      setChatSpaceFeed(null);
      setChatSpaceError(null);
      return () => {
        isDisposed = true;
      };
    }

    setChatSpaceLoading(true);
    void (async () => {
      try {
        const feed = await fetchChatSpaceMessages(String(spaceId));
        if (!isDisposed) {
          setChatSpaceFeed(feed);
          setChatSpaceError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setChatSpaceFeed(null);
          setChatSpaceError(formatWorkspaceError(requestError, "Unable to load this conversation."));
        }
      } finally {
        if (!isDisposed) {
          setChatSpaceLoading(false);
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [activeService, genericPanel.activeItem?.id, status, formatWorkspaceError]);

  // Keep the chat feed pinned to the latest message, like chat.google.com.
  useEffect(() => {
    const scroller = chatFeedScrollRef.current;
    if (scroller) {
      scroller.scrollTop = scroller.scrollHeight;
    }
  }, [chatSpaceFeed?.space_id, chatSpaceFeed?.messages.length]);

  const pendingConfirmation = activeSession?.pending_confirmation ?? null;
  const confirmationEditableFields = pendingConfirmation?.preview.editable_fields ?? [];
  const isEditableConfirmation = confirmationEditableFields.length > 0;
  const confirmationSupportsRecipients = confirmationEditableFields.includes("to");
  const confirmationSupportsSubject = confirmationEditableFields.includes("subject");
  const confirmationSupportsBody = confirmationEditableFields.includes("body");
  const confirmationRecipients = splitRecipients(confirmationDraft.to);
  const confirmationRequiresBody =
    confirmationSupportsBody && Boolean(pendingConfirmation?.preview.kind.startsWith("gmail"));
  const confirmationCanSubmit =
    !isEditableConfirmation ||
    ((!confirmationSupportsRecipients || confirmationRecipients.length > 0) &&
      (!confirmationSupportsSubject || confirmationDraft.subject.trim().length > 0) &&
      (!confirmationRequiresBody || confirmationDraft.body.trim().length > 0));

  useEffect(() => {
    setConfirmationDraft(buildConfirmationDraft(pendingConfirmation?.preview));
    setDestructiveConfirmed(false);
  }, [pendingConfirmation?.id]);

  useEffect(() => {
    stickToBottomRef.current = true;
    pendingAssistantScrollIdRef.current = null;
    suppressNextBottomScrollRef.current = false;
    revealMessageIdsRef.current = new Set<string>();
    setUncertainResultChip(null);
    setChatBusyNotice(null);
    setInlineTlxOffer(null);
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
  const banner = query.get("auth_error") ? "Google sign-in could not be completed. Please try again." : "";
  const authStatusLabel =
    status === "loading" ? "Checking access" : status === "authenticated" ? "Connected" : "Ready for sign-in";
  const showDevNotices = import.meta.env.DEV;
  const gwsUnavailable = showDevNotices && health?.gws.available === false;
  const gwsConfiguredPath = health?.gws.configured_path ?? "";
  const demoMode = showDevNotices && (health?.demo_mode ?? false);

  const syncSessionSummary = (session: ChatSessionSummary) => {
    setSessions((currentSessions) => {
      const remaining = currentSessions.filter((item) => item.id !== session.id);
      return [session, ...remaining];
    });
  };

  const activateSession = (detail: SessionDetailResponse, historyMode: "push" | "replace" | "none" = "push") => {
    syncSessionSummary(detail.session);
    setActiveSession(detail);
    if (historyMode !== "none") {
      syncSessionPath(detail.session.id, historyMode);
    }
  };

  const applyConfirmationResolution = (response: ResolveConfirmationResponse) => {
    setUncertainResultChip(null);
    setChatBusyNotice(null);
    setInlineTlxOffer(null);
    syncSessionSummary(response.session);
    setActiveSession((currentSession) => {
      if (!currentSession || currentSession.session.id !== response.session.id) {
        return currentSession;
      }

      // Bug 2 follow-up: append the action-receipt assistant messages
      // returned in additional_messages alongside the primary
      // assistant_message. They record what was actually sent (recipient,
      // subject, body, and any edit diff).
      const newMessages = [response.assistant_message, ...(response.additional_messages ?? [])];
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

    if (!response.pending_confirmation && response.confirmation.status !== "denied") {
      if (response.confirmation.preview?.kind?.startsWith("calendar.")) setCalendarRefreshNonce((value) => value + 1);
      setInlineTlxOffer({
        sessionId: response.session.id,
        taskId: `confirmation:${response.confirmation.id}`,
      });
    } else if (response.confirmation.status === "denied") {
      setInlineTlxOffer((current) => (current?.sessionId === response.session.id ? null : current));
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
    setChatActionThreadContext(null);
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
    }
  };

  const deleteSessionById = async (sessionId: string) => {
    try {
      await deleteSession(sessionId);
      const remainingSessions = sessions.filter((session) => session.id !== sessionId);
      setSessions(remainingSessions);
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

  const startNewSession = async (options?: { preserveActionContext?: boolean }) => {
    if (!options?.preserveActionContext) {
      setChatActionThreadContext(null);
    }
    setDraft("");
    setUncertainResultChip(null);
    setInlineTlxOffer(null);
    setChatBusyNotice(null);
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

  const askInChatFromAction = async (item: ActionItem) => {
    const contextSubject =
      typeof item.context?.subject === "string" && item.context.subject.trim() ? item.context.subject.trim() : null;
    const draftSubject = item.draft?.subject?.replace(/^re:\s*/i, "").trim() || null;
    const subject = contextSubject ?? draftSubject ?? item.title;
    const sender =
      typeof item.context?.sender === "string" && item.context.sender.trim() ? item.context.sender.trim() : null;
    const snippet =
      typeof item.context?.snippet === "string" && item.context.snippet.trim() ? item.context.snippet.trim() : null;
    const threadId = item.thread_id || item.source_key;

    setDismissedContextKey(null);
    setChatActionThreadContext({
      actionId: item.id,
      threadId,
      subject,
      sender,
      snippet,
    });
    setSidebarMode("chats");
    setTabletSheetOpen(false);
    if (viewportTier === "phone") {
      setPhoneTab("chat");
    }
    setPendingComposerFocus(true);
    await startNewSession({ preserveActionContext: true });
  };

  useEffect(() => {
    let isDisposed = false;
    if (
      status !== "authenticated" ||
      activeService !== "classroom" ||
      !grantedScopes.includes(CLASSROOM_COURSES_SCOPE)
    ) {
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
          setClError(formatWorkspaceError(requestError, "Unable to load your classes."));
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
  }, [activeService, grantedScopes, status, formatWorkspaceError]);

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
      setClError(formatWorkspaceError(requestError, "Unable to open the course."));
    } finally {
      setClDetailLoading(false);
    }
  };

  const closeClassroomCourse = () => {
    setClActiveCourse(null);
    setClDetailFetchedAt(null);
    setClExpandedWorkId(null);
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
      setGenericPanelError(
        requestError,
        `Unable to open the selected ${genericPanelServiceSingular(activeGenericPanelService)}.`,
      );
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

  const setGenericPanelError = (requestError: unknown, fallback: string) => {
    const panelError = formatWorkspaceError(requestError, fallback);
    setGenericPanel((current) => ({
      ...current,
      error: panelError,
    }));
  };

  const refreshGenericPanel = () => setGenericPanelRefreshNonce((nonce) => nonce + 1);

  // --- Docs/Sheets/Slides handlers -----------------------------------------

  const openEditorsItem = (item: GenericPanelRow) => {
    setEditorsMenuFor(null);
    setEditorsPreview(item);
    void openGenericPanelItem(item);
  };

  const runEditorsCreateBlank = async () => {
    if (!activeGenericPanelService || !(activeGenericPanelService in EDITOR_SERVICE_META)) {
      return;
    }
    const meta = EDITOR_SERVICE_META[activeGenericPanelService as EditorService];
    setEditorsBusy(`Creating ${meta.singular}…`);
    try {
      const created = await createEditorFile(activeGenericPanelService);
      const link = genericPanelString(created.item, "web_view_link");
      if (link) {
        window.open(link, "_blank", "noopener");
      }
      refreshGenericPanel();
    } catch (requestError) {
      setGenericPanelError(requestError, `Unable to create the ${meta.singular}.`);
    } finally {
      setEditorsBusy(null);
    }
  };

  const runEditorsTrash = async (item: GenericPanelRow) => {
    setEditorsMenuFor(null);
    setEditorsBusy("Moving to bin…");
    try {
      await setDriveFileTrashed(item.id, true);
      if (editorsPreview?.id === item.id) {
        setEditorsPreview(null);
      }
      refreshGenericPanel();
    } catch (requestError) {
      setGenericPanelError(requestError, "Unable to move the file to the bin.");
    } finally {
      setEditorsBusy(null);
    }
  };

  const submitEditorsSearch = () => {
    setGenericPanel((current) => ({ ...current, query: editorsSearchDraft.trim() }));
  };

  const clearEditorsSearch = () => {
    setEditorsSearchDraft("");
    setGenericPanel((current) => ({ ...current, query: "" }));
  };

  // --- Tasks handlers -------------------------------------------------------

  const refreshTasksBoard = () => setTasksRefreshNonce((nonce) => nonce + 1);

  const runTaskCreate = async (tasklistId: string, payload: { title: string; notes: string; due: string }) => {
    setTasksBusy("Adding task…");
    try {
      await createTask(tasklistId, payload);
      setTasksComposerFor(null);
      refreshTasksBoard();
    } catch (requestError) {
      setTasksBoardError(formatWorkspaceError(requestError, "Unable to add the task."));
    } finally {
      setTasksBusy(null);
    }
  };

  const runTaskToggle = async (item: GenericPanelRow) => {
    const tasklistId = genericPanelString(item, "tasklist_id");
    if (!tasklistId) {
      return;
    }
    const completed = genericPanelString(item, "status") !== "completed";
    // Flip locally first so the circle answers immediately, like Tasks.
    setTasksBoard((columns) =>
      columns.map((column) =>
        column.id === tasklistId
          ? {
              ...column,
              tasks: column.tasks.map((task) =>
                task.id === item.id ? { ...task, status: completed ? "completed" : "needsAction" } : task,
              ),
            }
          : column,
      ),
    );
    try {
      await setTaskCompleted(tasklistId, item.id, completed);
      refreshTasksBoard();
    } catch (requestError) {
      setTasksBoardError(formatWorkspaceError(requestError, "Unable to update the task."));
      refreshTasksBoard();
    }
  };

  const runTaskDelete = async (item: GenericPanelRow) => {
    const tasklistId = genericPanelString(item, "tasklist_id");
    if (!tasklistId) {
      return;
    }
    setTasksBusy("Deleting task…");
    try {
      await deleteTask(tasklistId, item.id);
      refreshTasksBoard();
    } catch (requestError) {
      setTasksBoardError(formatWorkspaceError(requestError, "Unable to delete the task."));
    } finally {
      setTasksBusy(null);
    }
  };

  const runTaskListCreate = async (title: string) => {
    setTasksBusy("Creating list…");
    try {
      await createTaskList(title);
      setTasksNewListOpen(false);
      refreshTasksBoard();
    } catch (requestError) {
      setTasksBoardError(formatWorkspaceError(requestError, "Unable to create the list."));
    } finally {
      setTasksBusy(null);
    }
  };

  // --- People handlers ------------------------------------------------------

  const runContactCreate = async (payload: { name: string; email: string; phone: string; organization: string }) => {
    setPeopleBusy("Saving contact…");
    try {
      await createContact(payload);
      setPeopleCreateOpen(false);
      refreshGenericPanel();
    } catch (requestError) {
      setGenericPanelError(requestError, "Unable to save the contact.");
    } finally {
      setPeopleBusy(null);
    }
  };

  const runContactDelete = async (item: GenericPanelRow) => {
    if (!peopleDeleteArmed) {
      setPeopleDeleteArmed(true);
      return;
    }
    setPeopleDeleteArmed(false);
    setPeopleBusy("Deleting contact…");
    try {
      await deleteContact(item.id);
      setGenericPanel((current) => ({ ...current, activeItem: null, activeItemFetchedAt: null }));
      refreshGenericPanel();
    } catch (requestError) {
      setGenericPanelError(requestError, "Unable to delete the contact.");
    } finally {
      setPeopleBusy(null);
    }
  };

  const openPersonItem = (person: GenericPanelRow) => {
    setPeopleDeleteArmed(false);
    const resourceName = genericPanelString(person, "resource_name") ?? "";
    if (resourceName.startsWith("people/")) {
      void openGenericPanelItem(person);
      return;
    }
    // "Other contacts" aren't addressable via people.get; the row already
    // carries everything the list view knows, so show it directly.
    setGenericPanel((current) => ({
      ...current,
      activeItem: person,
      activeItemFetchedAt: new Date().toISOString(),
    }));
  };

  const submitPeopleSearch = () => {
    setPeopleDeleteArmed(false);
    setGenericPanel((current) => ({ ...current, query: peopleSearchDraft.trim(), activeItem: null }));
  };

  const clearPeopleSearch = () => {
    setPeopleSearchDraft("");
    setGenericPanel((current) => ({ ...current, query: "" }));
  };

  // --- Chat handlers --------------------------------------------------------

  const openChatSpace = (item: GenericPanelRow) => {
    if (genericPanel.activeItem?.id === item.id) {
      return;
    }
    setChatSpaceFeed(null);
    setChatComposerDraft("");
    // The rail row already carries the full space payload (name, type, uri,
    // history state); the feed endpoint refreshes the rest, so skip the
    // spaces.get round-trip entirely.
    setGenericPanel((current) => ({
      ...current,
      activeItem: item,
      activeItemFetchedAt: new Date().toISOString(),
    }));
  };

  const runChatSend = async () => {
    const spaceId = genericPanel.activeItem?.id;
    const text = chatComposerDraft.trim();
    if (!spaceId || !text || chatSendBusy) {
      return;
    }
    setChatSendBusy(true);
    try {
      const message = await sendChatSpaceMessage(String(spaceId), text);
      setChatComposerDraft("");
      setChatSpaceFeed((feed) => {
        if (!feed) {
          return feed;
        }
        const selfName = feed.members.find((member) => member.is_self)?.display_name ?? null;
        return { ...feed, messages: [...feed.messages, { ...message, sender_name: message.sender_name ?? selfName }] };
      });
    } catch (requestError) {
      setChatSpaceError(formatWorkspaceError(requestError, "Unable to send the message."));
    } finally {
      setChatSendBusy(false);
    }
  };

  const rawContextChip: ChatContextChipInfo | null = (() => {
    if (chatActionThreadContext) {
      return {
        key: `action:${chatActionThreadContext.actionId}:${chatActionThreadContext.threadId}`,
        service: "gmail",
        label: chatActionThreadContext.subject,
        dismissLabel: "Dismiss Gmail context",
        clearKind: "dismiss",
      };
    }

    const readPanelTitle = (item: GenericPanelRow | null | undefined, fallback: string) => {
      if (!item) return fallback;
      const candidate = item.title ?? item.name ?? item.subject;
      return typeof candidate === "string" && candidate.trim() ? candidate.trim() : fallback;
    };

    if (activeService === "classroom") {
      if (!clActiveCourse) return null;
      return {
        key: `classroom:${clActiveCourse.id}`,
        service: "classroom",
        label: readPanelTitle(clActiveCourse, "Classroom course"),
        dismissLabel: "Dismiss Classroom context",
        clearKind: "dismiss",
      };
    }

    if (activeService === "calendar" && activeCalendarEvent) {
      const startDate = activeCalendarEvent.start ? new Date(activeCalendarEvent.start) : null;
      const whenShort =
        startDate && !Number.isNaN(startDate.getTime())
          ? activeCalendarEvent.is_all_day
            ? startDate.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })
            : `${startDate.toLocaleDateString([], { weekday: "short" })} ${startDate.toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
                hour12: false,
              })}`
          : "";
      const calLabel = whenShort ? `${activeCalendarEvent.title} · ${whenShort}` : activeCalendarEvent.title;
      return {
        key: `calendar:${activeCalendarEvent.id}`,
        service: "calendar",
        label: calLabel,
        dismissLabel: "Dismiss Calendar context",
        clearKind: "selection",
      };
    }

    if (activeService === "drive") {
      if (selectedDriveFileIds.length > 0) {
        const files = selectedDriveFileIds
          .map(
            (id) =>
              driveFiles.find((candidate) => candidate.id === id) ??
              (activeDriveFile?.id === id ? activeDriveFile : undefined),
          )
          .filter((item): item is DriveFileSummary => Boolean(item));
        if (files.length > 0) {
          return {
            key: `drive:sel:${selectedDriveFileIds.join(",")}`,
            service: "drive",
            label: files.length === 1 ? files[0].name : `${files.length} Drive files`,
            dismissLabel: "Dismiss Drive selection context",
            clearKind: "selection",
          };
        }
      }
      if (activeDriveFile) {
        return {
          key: `drive:open:${activeDriveFile.id}`,
          service: "drive",
          label: activeDriveFile.name,
          dismissLabel: "Dismiss Drive file context",
          clearKind: "dismiss",
        };
      }
      return null;
    }

    if (activeGenericPanelService) {
      const serviceTitle =
        WORKSPACE_SERVICES.find((service) => service.id === activeGenericPanelService)?.label ?? "Workspace";
      if (genericPanel.selectedRowIds.length > 0) {
        const label =
          genericPanel.selectedRowIds.length === 1
            ? readPanelTitle(
                genericPanel.activeItem?.id === genericPanel.selectedRowIds[0]
                  ? genericPanel.activeItem
                  : genericPanel.rows.find((candidate) => candidate.id === genericPanel.selectedRowIds[0]),
                `Selected ${genericPanelServiceSingular(activeGenericPanelService)}`,
              )
            : `${genericPanel.selectedRowIds.length} ${serviceTitle} items`;
        return {
          key: `panel:${activeGenericPanelService}:sel:${genericPanel.selectedRowIds.join(",")}`,
          service: activeGenericPanelService,
          label,
          dismissLabel: `Dismiss ${serviceTitle} context`,
          clearKind: "selection",
        };
      }
      if (genericPanel.activeItem) {
        return {
          key: `panel:${activeGenericPanelService}:open:${genericPanel.activeItem.id}`,
          service: activeGenericPanelService,
          label: readPanelTitle(
            genericPanel.activeItem,
            `Open ${genericPanelServiceSingular(activeGenericPanelService)}`,
          ),
          dismissLabel: `Dismiss ${serviceTitle} context`,
          clearKind: "dismiss",
        };
      }
      return null;
    }

    if (activeService !== "gmail") return null;
    if (selectedMessageId && activeThread) {
      const hasMessage = activeThread.messages.some((message) => message.id === selectedMessageId);
      if (hasMessage) {
        return {
          key: `gmail:msg:${selectedMessageId}`,
          service: "gmail",
          label: activeThread.subject || "Selected Gmail message",
          dismissLabel: "Dismiss Gmail context",
          clearKind: "selection",
        };
      }
    }

    if (selectedThreadIds.length > 0) {
      const threads = selectedThreadIds
        .map((id) => gmailThreads.find((candidate) => candidate.id === id))
        .filter((item): item is GmailThreadSummary => Boolean(item));
      if (threads.length > 0) {
        return {
          key: `gmail:threads:${selectedThreadIds.join(",")}`,
          service: "gmail",
          label:
            threads.length === 1 ? threads[0].subject || "Selected email thread" : `${threads.length} Gmail threads`,
          dismissLabel: "Dismiss Gmail selection context",
          clearKind: "selection",
        };
      }
    }

    if (activeService === "gmail" && activeThread) {
      return {
        key: `gmail:open:${activeThread.id}`,
        service: "gmail",
        label: activeThread.subject || "Gmail conversation",
        dismissLabel: "Dismiss Gmail context",
        clearKind: "dismiss",
      };
    }
    return null;
  })();

  const contextChip: ChatContextChipInfo | null =
    rawContextChip && dismissedContextKey !== rawContextChip.key ? rawContextChip : null;

  const handleDismissContext = () => {
    if (contextChip) {
      setDismissedContextKey(contextChip.key);
      if (contextChip.key.startsWith("action:")) {
        setChatActionThreadContext(null);
      }
    }
  };

  const buildBaseViewContext = (): ViewContext | null => {
    if (rawContextChip && dismissedContextKey === rawContextChip.key) {
      return null;
    }
    if (chatActionThreadContext) {
      return {
        active_service: "gmail",
        selection: [
          {
            kind: "gmail.thread",
            id: chatActionThreadContext.threadId,
            subject: chatActionThreadContext.subject,
            ...(chatActionThreadContext.sender ? { sender: chatActionThreadContext.sender } : {}),
            ...(chatActionThreadContext.snippet ? { snippet: chatActionThreadContext.snippet } : {}),
          },
        ],
      };
    }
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
    const panelSnapshot =
      activeGenericPanelService === "classroom" && genericPanel.activeItem && genericPanel.activeItemFetchedAt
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

    if (activeService !== "gmail") return null;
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

    if (activeService === "gmail" && activeThread) {
      return { active_service: "gmail", selection: [buildThreadSelectionItem(activeThread, activeThread)] };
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
    if (!files.length || pendingConfirmation) {
      return;
    }
    const currentBytes = composerAttachments.reduce((sum, item) => sum + (item.size_bytes || 0), 0);
    const incomingBytes = files.reduce((sum, file) => sum + file.size, 0);
    if (composerAttachments.length + files.length > MAX_BATCH_FILES) {
      setChatError(`You can attach at most ${MAX_BATCH_FILES} files to a single message.`);
      return;
    }
    if (currentBytes + incomingBytes > MAX_BATCH_BYTES) {
      setChatError(`Attachments on a single message can total at most ${MAX_BATCH_BYTES / (1024 * 1024)} MB.`);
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

  // Open an attachment from the transcript. The tab must be opened
  // synchronously inside the click gesture — opening it after the await would
  // be caught by popup blockers. We then probe availability and either point
  // the tab at the content endpoint (so its security headers govern serving)
  // or close it and show the friendly "not retained" message for an expired
  // file. No "noopener" in the features string (that yields a null handle);
  // we sever opener by hand, and the endpoint is same-origin + CSP sandbox.
  const viewUpload = async (uploadId: string) => {
    const popup = window.open("about:blank", "_blank");
    if (popup) {
      try {
        popup.opener = null;
      } catch {
        // Some browsers disallow reassigning opener; harmless to ignore.
      }
    }
    const available = await isUploadAvailable(uploadId);
    if (!available) {
      popup?.close();
      setChatError("This file is no longer available — uploaded files aren't kept after 24 hours.");
      return;
    }
    const url = uploadContentUrl(uploadId);
    if (popup) {
      popup.location.href = url;
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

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
  const clActiveCourses = clCourses.filter((course) => String(course.state ?? "ACTIVE").toUpperCase() !== "ARCHIVED");
  const clArchivedCourses = clCourses.filter((course) => String(course.state ?? "").toUpperCase() === "ARCHIVED");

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

  const activeServiceLabel = WORKSPACE_SERVICES.find((service) => service.id === activeService)?.label ?? "Workspace";
  const genericPanelCurrentCollectionLabel =
    genericPanel.collections.find((collection) => collection.id === genericPanel.activeCollectionId)?.label ??
    activeServiceLabel;
  const activeEditorService: EditorService | null =
    activeService === "docs" || activeService === "sheets" || activeService === "slides" ? activeService : null;
  const chatDmSpaces =
    activeService === "chat"
      ? genericPanel.rows.filter((row) => genericPanelString(row, "space_type") === "DIRECT_MESSAGE")
      : [];
  const chatGroupSpaces =
    activeService === "chat"
      ? genericPanel.rows.filter((row) => genericPanelString(row, "space_type") !== "DIRECT_MESSAGE")
      : [];
  const chatActiveSpaceName =
    chatSpaceFeed?.display_name ??
    (genericPanel.activeItem ? genericPanelString(genericPanel.activeItem, "display_name") : null) ??
    "Conversation";
  const hasGmailAccess = grantedScopes.includes(GMAIL_MODIFY_SCOPE);
  const canEditCalendar = grantedScopes.includes(CALENDAR_EVENT_SCOPE);
  const hasCalendarAccess = canEditCalendar || grantedScopes.includes(CALENDAR_READ_SCOPE);
  const hasDriveFileAccess = grantedScopes.includes(DRIVE_FILE_SCOPE);
  const hasDriveFullAccess = grantedScopes.includes(DRIVE_FULL_SCOPE);
  const hasPeopleAccess = grantedScopes.includes(CONTACTS_SCOPE) || grantedScopes.includes(CONTACTS_READ_SCOPE);
  const hasClassroomAccess = grantedScopes.includes(CLASSROOM_COURSES_SCOPE);
  const hasClassroomTeacherAccess = CLASSROOM_TEACHER_SCOPES.every((scope) => grantedScopes.includes(scope));
  const missingClassroomTeacherScopes = CLASSROOM_TEACHER_SCOPES.filter((scope) => !grantedScopes.includes(scope));
  const hasChatAccess = grantedScopes.includes(CHAT_SPACES_SCOPE);
  const hasTasksAccess = grantedScopes.includes(TASKS_SCOPE);
  const missingRecommendedScopes = recommendedScopes.filter((scope) => !isScopeGranted(scope, grantedScopes));
  const needsScopeReconnect =
    reconnectRequiredFor === workspaceUserId ||
    (recommendedScopes.length > 0 && grantedScopes.some((scope) => !isScopeGranted(scope, recommendedScopes)));
  const workspaceScopeBannerKey = needsScopeReconnect ? "workspace-reconnect" : "full-workspace-scope";
  const workspaceScopeNotice = needsScopeReconnect
    ? {
        title: "Sign in to Google again",
        detail: "Your Google access expired. Your chats are safe.",
        buttonLabel: "Reconnect Google Workspace",
        scopes: recommendedScopes,
      }
    : missingRecommendedScopes.length > 0
      ? {
          title: "Google Workspace permissions are incomplete",
          detail: "Grant the remaining permissions to use all connected Workspace features.",
          buttonLabel: "Grant remaining Workspace access",
          scopes: missingRecommendedScopes,
        }
      : null;
  const activeServiceScopeNotice =
    activeService === "gmail"
      ? !hasGmailAccess
        ? {
            tone: "missing",
            title: "Gmail access is missing",
            detail: "Grant Gmail access to read, organize, and send mail from GWiz.",
            buttonLabel: "Grant Gmail access",
            scopes: [GMAIL_MODIFY_SCOPE],
          }
        : null
      : activeService === "calendar"
        ? !hasCalendarAccess
          ? {
              tone: "missing",
              title: "Calendar access is missing",
              detail: "Grant access to list your calendars, check availability, and manage events.",
              buttonLabel: "Grant Calendar access",
              scopes: CALENDAR_SCOPES,
            }
          : null
        : activeService === "drive"
          ? !hasDriveFileAccess && !hasDriveFullAccess
            ? {
                tone: "missing",
                title: "Drive access is missing",
                detail:
                  "Grant Drive access to browse files in the panel and use share, move, copy, or search actions from chat.",
                buttonLabel: "Grant Drive access",
                scopes: [DRIVE_FULL_SCOPE],
              }
            : !hasDriveFullAccess
              ? {
                  tone: "advisory",
                  title: "Drive access is limited",
                  detail:
                    "The current Drive scope can work for narrower file access, but broader share, move, copy, and cross-service Drive actions work more reliably with full Drive permission.",
                  buttonLabel: "Grant broader Drive access",
                  scopes: [DRIVE_FULL_SCOPE],
                }
              : null
          : activeGenericPanelService === "tasks"
            ? !hasTasksAccess
              ? {
                  tone: "missing",
                  title: "Tasks access is missing",
                  detail:
                    "Grant Google Tasks access to browse task lists in the panel and use task selections as chat context.",
                  buttonLabel: "Grant Tasks access",
                  scopes: [TASKS_SCOPE],
                }
              : null
            : activeGenericPanelService === "people"
              ? !hasPeopleAccess
                ? {
                    tone: "missing",
                    title: "People access is missing",
                    detail:
                      "Grant Contacts access to browse people in the panel and use those selections as chat context.",
                    buttonLabel: "Grant Contacts access",
                    scopes: [CONTACTS_SCOPE],
                  }
                : null
              : activeGenericPanelService === "classroom"
                ? !hasClassroomAccess
                  ? {
                      tone: "missing",
                      title: "Classroom access is missing",
                      detail:
                        "Grant Classroom access to browse courses in the panel and use those selections as chat context.",
                      buttonLabel: "Grant Classroom access",
                      scopes: [CLASSROOM_COURSES_SCOPE],
                    }
                  : null
                : activeGenericPanelService === "chat"
                  ? !hasChatAccess
                    ? {
                        tone: "missing",
                        title: "Chat access is missing",
                        detail:
                          "Grant Chat spaces access to browse spaces in the panel and use those selections as chat context.",
                        buttonLabel: "Grant Chat access",
                        scopes: CHAT_SCOPES,
                      }
                    : null
                  : activeGenericPanelService &&
                      genericPanelNeedsDriveScope(activeGenericPanelService) &&
                      !hasDriveFullAccess
                    ? {
                        tone: "missing",
                        title: `${activeServiceLabel} access is missing`,
                        detail: `Grant Drive access to browse ${activeServiceLabel.toLowerCase()} files in the panel and use those selections as chat context.`,
                        buttonLabel: "Grant Drive access",
                        scopes: [DRIVE_FULL_SCOPE],
                      }
                    : null;

  // Every service now renders as a single full-width shell
  // (.service-grid.single-shell); the old two-column generic split is gone.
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

  const stopChatTurn = () => {
    chatAbortControllerRef.current?.abort();
  };

  const sendMessage = async (text: string) => {
    const trimmedText = text.trim();
    if (!activeSession || !trimmedText || pendingConfirmation) {
      return;
    }

    chatAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    chatAbortControllerRef.current = abortController;

    const sessionId = activeSession.session.id;
    const optimisticAttachments: MessageAttachment[] = composerAttachments.map((item) => ({
      upload_id: item.id,
      filename: item.filename,
      mime_type: item.mime_type,
      size_bytes: item.size_bytes,
    }));
    const optimisticUserMessage = createOptimisticUserMessage(trimmedText, optimisticAttachments);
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
    setChatWorkingPrompt(trimmedText);
    setChatBusy(true);
    setChatError(null);
    setChatBusyNotice(null);
    setUncertainResultChip(null);

    try {
      const response = await postSessionMessage(sessionId, trimmedText, buildViewContext(), abortController.signal);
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

      const assistantMeta = parseMessageMetadata(response.assistant_message.metadata_json);
      if (response.tool_calls.length > 0 && !response.pending_confirmation && !assistantMeta?._planner_clarification) {
        setInlineTlxOffer({
          sessionId: response.session.id,
          taskId: `turn:${response.assistant_message.id}`,
        });
      }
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
      if (requestError instanceof DOMException && requestError.name === "AbortError") {
        return;
      }
      const busyErr = isAiBusyError(requestError);
      setChatBusyNotice({
        isBusyError: busyErr,
        retryPrompt: busyErr ? trimmedText : undefined,
      });
      setChatError(formatWorkspaceError(requestError, "Unable to send the message."));
    } finally {
      if (chatAbortControllerRef.current === abortController) {
        chatAbortControllerRef.current = null;
      }
      setChatBusy(false);
      setChatWorkingPrompt("");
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
    chatAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    chatAbortControllerRef.current = abortController;

    followTranscriptProgress();
    setChatWorkingPrompt("Continuing with your choice");
    setChatBusy(true);
    setClarificationError(null);
    setChatBusyNotice(null);
    try {
      const response = await submitClarificationAnswer(sessionId, clarificationId, answer, abortController.signal);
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
          messages: [...currentSession.messages, response.user_message, response.assistant_message],
          tool_calls: [...currentSession.tool_calls, ...response.tool_calls],
          pending_confirmation: response.pending_confirmation ?? null,
        };
      });
      revealMessageIdsRef.current.add(response.assistant_message.id);
      const assistantMeta = parseMessageMetadata(response.assistant_message.metadata_json);
      if (response.tool_calls.length > 0 && !response.pending_confirmation && !assistantMeta?._planner_clarification) {
        setInlineTlxOffer({
          sessionId: response.session.id,
          taskId: `turn:${response.assistant_message.id}`,
        });
      }
    } catch (requestError) {
      if (requestError instanceof DOMException && requestError.name === "AbortError") {
        return;
      }
      const message = requestError instanceof Error ? requestError.message : "Unable to submit the answer.";
      setClarificationError({ sessionId, clarificationId, message });
    } finally {
      if (chatAbortControllerRef.current === abortController) {
        chatAbortControllerRef.current = null;
      }
      setChatBusy(false);
      setChatWorkingPrompt("");
    }
  };

  const resolvePendingConfirmation = async (action: ConfirmationAction) => {
    if (!pendingConfirmation) {
      return;
    }

    followTranscriptProgress();
    setConfirmationBusy(action);
    setChatError(null);
    setChatBusyNotice(null);
    setUncertainResultChip(null);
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
      if (action !== "cancel") {
        const isServerOrNetwork = !(requestError instanceof RequestError) || requestError.status >= 500;
        if (isServerOrNetwork) {
          const isMail = pendingConfirmation.preview.kind.startsWith("gmail");
          const isCalendar = pendingConfirmation.preview.kind.startsWith("calendar");
          setUncertainResultChip({
            text: isMail
              ? "Not sure it was sent. Check Sent before retrying."
              : "Not sure it went through. Check before retrying.",
            actionLabel: isMail ? "Check Sent" : isCalendar ? "View in Calendar" : undefined,
            actionTarget: isMail ? "gmail" : isCalendar ? "calendar" : undefined,
          });
        }
      }
      const busyErr = isAiBusyError(requestError);
      setChatBusyNotice({ isBusyError: busyErr });
      setChatError(formatWorkspaceError(requestError, "Unable to resolve the pending confirmation."));
    } finally {
      setConfirmationBusy(null);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pendingConfirmation) {
      return;
    }
    await sendMessage(draft);
  };

  const handleComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) {
      return;
    }

    event.preventDefault();
    if (chatBusy || Boolean(pendingConfirmation) || !draft.trim()) {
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
      setChatError(requestError instanceof Error ? requestError.message : "Unable to load older conversations.");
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

  if (status === "authenticated" && user) {
    const isPhone = viewportTier === "phone";
    const isTablet = viewportTier === "tablet";
    const isLaptop = viewportTier === "laptop";
    const isDesktop = viewportTier === "desktop";
    const effectiveMode = isPhone ? (phoneTab === "actions" ? "actions" : "chats") : sidebarMode;
    const isPhoneActionDetail = isPhone && effectiveMode === "actions" && Boolean(activeActionId && activeAction);
    const hasMessages = Boolean(activeSession && activeSession.messages.length > 0);
    const workspaceVisible = isPhone
      ? phoneTab === "workspace"
      : isTablet
        ? effectiveMode === "chats" && tabletSheetOpen
        : effectiveMode === "chats" && !servicePaneCollapsed;
    const showChatHeaderWorkspaceBtn =
      effectiveMode === "chats" && (isTablet ? !tabletSheetOpen : servicePaneCollapsed);

    const openWorkspace = () => {
      if (isPhone) {
        setPhoneTab("workspace");
      } else if (isTablet) {
        const activeEl = document.activeElement;
        sheetReturnFocusRef.current =
          activeEl instanceof HTMLElement && activeEl !== document.body && activeEl !== document.documentElement
            ? activeEl
            : chatHeaderWorkspaceBtnRef.current;
        setTabletSheetOpen(true);
      } else {
        setServicePaneCollapsed(false);
      }
    };

    const closeOrHideWorkspace = () => {
      if (isTablet) {
        setTabletSheetOpen(false);
      } else {
        setServicePaneCollapsed(true);
      }
    };

    const handleSelectMode = (mode: "chats" | "actions") => {
      setSidebarMode(mode);
      if (mode === "actions") {
        setTabletSheetOpen(false);
      }
      if (isPhone) {
        setPhoneTab(mode === "actions" ? "actions" : "chat");
      }
    };

    const handlePhoneTab = (tab: PhoneTab) => {
      setPhoneTab(tab);
      if (tab === "actions") {
        setSidebarMode("actions");
      } else if (tab === "chat") {
        setSidebarMode("chats");
      }
    };

    const sidebarVariant: SidebarVariant = isDesktop && !conversationsCollapsed ? "expanded" : "rail";
    const showOverlayDrawer = !isPhone && !isDesktop && drawerOpen;
    const showPhoneDrawer = isPhone && drawerOpen;

    const sidebarProps = {
      sidebarMode: effectiveMode,
      actionPendingCount: actionPending.length,
      sessions,
      activeSessionId: activeSession?.session.id ?? null,
      sessionSearch,
      sessionsLoadingMore,
      searchInputRef: railSearchRef,
      user,
      themePreference,
      resolvedTheme,
      onSelectTheme: setTheme,
      onSelectMode: handleSelectMode,
      onSessionSearchChange: setSessionSearch,
      onNewChat: () => {
        setSidebarMode("chats");
        if (isPhone) setPhoneTab("chat");
        void startNewSession();
      },
      onOpenSession: (sessionId: string) => {
        setSidebarMode("chats");
        if (isPhone) setPhoneTab("chat");
        void openSession(sessionId);
      },
      onRenameSession: renameSessionById,
      onDeleteSession: deleteSessionById,
      onSessionListScroll: handleSessionListScroll,
      onOpenSettings: () => setSettingsOpen(true),
      onOpenWorkloadRating: () =>
        setTlxPrompt({ taskId: activeSession ? `manual:${activeSession.session.id}` : "manual" }),
      onSignOut: () => void signOut(),
    };

    const inChatView = effectiveMode === "chats" && (!isPhone || phoneTab === "chat");
    const urgentActionCount = actionPending.filter(
      (item) => item.urgency === "high" || item.urgency === "urgent",
    ).length;

    const handleNavigateWorkspace = (service: "gmail" | "calendar", mode?: "sent") => {
      setActiveService(service);
      if (service === "gmail" && mode === "sent") {
        setGmailLabelId("SENT");
        setGmailCurrentPageToken(null);
        setGmailPageHistory([]);
        setGmailRefreshNonce((current) => current + 1);
      }
      if (isPhone) {
        setPhoneTab("workspace");
      } else if (isTablet) {
        setTabletSheetOpen(true);
      } else {
        setServicePaneCollapsed(false);
      }
    };

    const chatNoticesList: ChatNoticeItem[] = [];
    if (isOffline) {
      chatNoticesList.push({
        id: "offline",
        variant: "offline",
        detail: "Offline. Reconnecting…",
      });
    }
    if (workspaceScopeNotice && !dismissedBanners.has(workspaceScopeBannerKey)) {
      chatNoticesList.push({
        id: workspaceScopeBannerKey,
        variant: needsScopeReconnect ? "reconnect" : "permission",
        title: workspaceScopeNotice.title,
        detail: workspaceScopeNotice.detail,
        actionLabel: workspaceScopeNotice.buttonLabel,
        actionBusy: scopeUpgradeBusy,
        onAction: () => void requestServiceScopeUpgrade(workspaceScopeNotice.scopes),
        dismissLabel: "Dismiss Google Workspace notice",
        onDismiss: () => dismissBanner(workspaceScopeBannerKey),
      });
    }
    if (
      !needsScopeReconnect &&
      activeServiceScopeNotice &&
      !dismissedBanners.has(`active-scope:${activeGenericPanelService ?? ""}`)
    ) {
      chatNoticesList.push({
        id: `active-scope:${activeGenericPanelService ?? ""}`,
        variant: "permission",
        service: activeService,
        title: activeServiceScopeNotice.title,
        detail: activeServiceScopeNotice.detail,
        actionLabel: activeServiceScopeNotice.buttonLabel,
        actionBusy: scopeUpgradeBusy,
        onAction: () => void requestServiceScopeUpgrade(activeServiceScopeNotice.scopes),
        dismissLabel: `Dismiss ${activeServiceLabel} access notice`,
        onDismiss: () => dismissBanner(`active-scope:${activeGenericPanelService ?? ""}`),
      });
    }
    if (
      activeGenericPanelService === "classroom" &&
      hasClassroomAccess &&
      !hasClassroomTeacherAccess &&
      !dismissedBanners.has("classroom-teacher-scope")
    ) {
      chatNoticesList.push({
        id: "classroom-teacher-scope",
        variant: "permission",
        service: "classroom",
        title: "Teaching a course?",
        detail:
          "Grant teacher-level Classroom access to view student rosters, grade submissions, and manage student-facing coursework. Student features keep working without this.",
        actionLabel: "Grant teacher access",
        actionBusy: scopeUpgradeBusy,
        onAction: () => void requestServiceScopeUpgrade(missingClassroomTeacherScopes),
        dismissLabel: "Dismiss Classroom teacher notice",
        onDismiss: () => dismissBanner("classroom-teacher-scope"),
      });
    }
    if (chatError) {
      const isBusy = chatBusyNotice?.isBusyError ?? isAiBusyError(chatError);
      const busyCopyMatchesRate = /rate|quota|exhausted|busy right now|hit its limit/i.test(chatError);
      chatNoticesList.push({
        id: "chat-error",
        variant: isBusy ? "busy" : "error",
        title: isBusy ? "AI service is busy right now" : undefined,
        detail:
          isBusy && busyCopyMatchesRate ? "The model hit its rate limit. Wait a few seconds and try again." : chatError,
        actionLabel: isBusy && chatBusyNotice?.retryPrompt ? "Try again" : undefined,
        onAction:
          isBusy && chatBusyNotice?.retryPrompt
            ? () => {
                const retryText = chatBusyNotice.retryPrompt;
                setChatError(null);
                setChatBusyNotice(null);
                if (retryText) {
                  void sendMessage(retryText);
                }
              }
            : undefined,
        dismissLabel: "Dismiss chat error",
        onDismiss: () => {
          setChatError(null);
          setChatBusyNotice(null);
        },
      });
    }

    const chatNoticeStack = chatNoticesList.length ? (
      <div className="gw-chat-notices">
        {chatNoticesList.map((notice) => (
          <ChatNotice key={notice.id} notice={notice} />
        ))}
      </div>
    ) : null;

    const approvalCardNode = pendingConfirmation ? (
      <ApprovalCard
        busyAction={confirmationBusy}
        canSubmit={confirmationCanSubmit}
        confirmation={pendingConfirmation}
        destructiveConfirmed={destructiveConfirmed}
        draft={confirmationDraft}
        isPhone={isPhone}
        onDestructiveChange={setDestructiveConfirmed}
        onDraftChange={setConfirmationDraft}
        onResolve={(action) => void resolvePendingConfirmation(action)}
        userEmail={user.email}
      />
    ) : null;

    const workingCardNode =
      chatBusy && !pendingConfirmation ? (
        <ChatWorkingCard
          activeService={activeService}
          contextChip={contextChip}
          onStop={stopChatTurn}
          promptText={chatWorkingPrompt}
        />
      ) : null;

    const buildComposer = (variant: "empty" | "conversation") => (
      <ChatComposer
        attachments={composerAttachments}
        blockedByApproval={Boolean(pendingConfirmation)}
        chatBusy={chatBusy}
        composerRef={composerRef}
        contextChip={contextChip}
        draft={draft}
        fileInputRef={composerFileInputRef}
        isPhone={isPhone}
        onDictationError={(message) => setChatError(message)}
        onDictationTranscript={(text, isFinal) => {
          if (!isFinal) return;
          setDraft((current) => (current ? `${current.trimEnd()} ${text}` : text));
        }}
        onDismissContext={handleDismissContext}
        onDraftChange={setDraft}
        onFilesChange={(event) => void handleComposerFilesChange(event)}
        onKeyDown={handleComposerKeyDown}
        onRemoveAttachment={(uploadId) => void removeComposerAttachment(uploadId)}
        onSubmit={handleSubmit}
        uploadBusy={composerUploadBusy}
        variant={variant}
      />
    );

    const startWorkspaceResize = (event: ReactMouseEvent<HTMLDivElement>) => {
      event.preventDefault();
      resizeCleanupRef.current?.();
      const startX = event.clientX;
      const startWidth = servicePaneWidth;

      const computeNextWidth = (clientX: number) => {
        const container = workspaceColumnsRef.current;
        if (!container) {
          return startWidth;
        }
        const conversationWidth = isDesktop && !conversationsCollapsed ? 264 : 72;
        const minServiceWidth = 400;
        const maxServiceCap = 720;
        const minChatWidth = 480;
        const maxServiceWidth = Math.min(
          maxServiceCap,
          Math.max(minServiceWidth, container.clientWidth - conversationWidth - minChatWidth),
        );
        return Math.min(maxServiceWidth, Math.max(minServiceWidth, startWidth + (startX - clientX)));
      };

      const applyWidth = (nextWidth: number) => {
        // Apply DOM width synchronously during pointer drag so layout reflects every move frame.
        if (workspacePanelRef.current) {
          workspacePanelRef.current.style.width = `${nextWidth}px`;
        }
        setServicePaneWidth(nextWidth);
      };

      const handleMouseMove = (moveEvent: MouseEvent) => {
        applyWidth(computeNextWidth(moveEvent.clientX));
      };

      const detachListeners = () => {
        window.removeEventListener("mousemove", handleMouseMove);
        window.removeEventListener("mouseup", handleMouseUp);
        resizeCleanupRef.current = null;
      };

      const handleMouseUp = (upEvent: MouseEvent) => {
        applyWidth(computeNextWidth(upEvent.clientX));
        detachListeners();
      };

      resizeCleanupRef.current = detachListeners;
      window.addEventListener("mousemove", handleMouseMove);
      window.addEventListener("mouseup", handleMouseUp);
    };

    const workspacePanelStyle: CSSProperties | undefined =
      isDesktop && workspaceVisible ? { width: `${servicePaneWidth}px` } : undefined;

    return (
      <div className={`gw-shell ${isPhone ? "gw-shell--phone" : ""}`}>
        <SettingsPanel
          open={settingsOpen}
          onClose={() => setSettingsOpen(false)}
          onAccountDeleted={() => {
            try {
              localStorage.removeItem(CALENDAR_HIDDEN_STORAGE_KEY);
            } catch {
              // Browser storage can be disabled.
            }
            window.location.replace("/?account_deleted=1");
          }}
        />
        <NasaTlxModal
          onClose={() => setTlxPrompt(null)}
          onSubmitted={() => setInlineTlxOffer(null)}
          open={Boolean(tlxPrompt)}
          taskId={tlxPrompt?.taskId ?? ""}
        />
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

        <div className="gw-shell-banners">
          {demoMode ? (
            <div className="demo-mode-banner" role="alert">
              <strong>DEMO MODE</strong>
              <span>
                Workspace data shown for Gmail threads, Calendar events, and Drive files is canned. Disable{" "}
                <code>WORKSPACE_DEMO_MODE</code> in the backend <code>.env</code> to see real data.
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
          {!inChatView && chatError ? (
            <DismissibleBanner
              className="error-banner"
              onDismiss={() => {
                setChatError(null);
                setChatBusyNotice(null);
              }}
            >
              {chatError}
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
          {gwsUnavailable && !dismissedBanners.has("gws-unavailable") ? (
            <DismissibleBanner
              className="info-banner gws-unavailable-banner"
              onDismiss={() => dismissBanner("gws-unavailable")}
            >
              <div className="scope-upgrade-copy">
                <strong>Workspace CLI not detected</strong>
                <p className="panel-copy">
                  The backend looked for the <code>gws</code> binary at <code>{gwsConfiguredPath || "(unset)"}</code>{" "}
                  and did not find it. Without the CLI, all Workspace tool calls (Gmail, Calendar, Drive, etc.) will
                  fail. Install the gws CLI from{" "}
                  <a href="https://github.com/googleworkspace/cli" rel="noreferrer noopener" target="_blank">
                    googleworkspace/cli
                  </a>{" "}
                  and restart the backend, or set <code>GWS_BIN_PATH</code> in your <code>.env</code>.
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
          {!inChatView && workspaceScopeNotice && !dismissedBanners.has(workspaceScopeBannerKey) ? (
            <DismissibleBanner
              className="info-banner scope-upgrade-banner advisory"
              onDismiss={() => dismissBanner(workspaceScopeBannerKey)}
            >
              <div className="scope-upgrade-copy">
                <strong>{workspaceScopeNotice.title}</strong>
                <p className="panel-copy">{workspaceScopeNotice.detail}</p>
              </div>
              <div className="scope-upgrade-actions">
                <button
                  className="primary-button compact-button"
                  disabled={scopeUpgradeBusy}
                  onClick={() => void requestServiceScopeUpgrade(workspaceScopeNotice.scopes)}
                  type="button"
                >
                  {scopeUpgradeBusy ? "Redirecting..." : workspaceScopeNotice.buttonLabel}
                </button>
              </div>
            </DismissibleBanner>
          ) : null}
          {!inChatView &&
          !needsScopeReconnect &&
          activeServiceScopeNotice &&
          !dismissedBanners.has(`active-scope:${activeGenericPanelService ?? ""}`) ? (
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
          {!inChatView &&
          activeGenericPanelService === "classroom" &&
          hasClassroomAccess &&
          !hasClassroomTeacherAccess &&
          !dismissedBanners.has("classroom-teacher-scope") ? (
            <DismissibleBanner
              className="info-banner scope-upgrade-banner advisory"
              onDismiss={() => dismissBanner("classroom-teacher-scope")}
            >
              <div className="scope-upgrade-copy">
                <strong>Teaching a course?</strong>
                <p className="panel-copy">
                  Grant teacher-level Classroom access to view student rosters, grade submissions, and manage
                  student-facing coursework. Student features keep working without this.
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
        </div>

        {isPhone && !isPhoneActionDetail ? (
          <PhoneTopBar
            actionRefreshing={actionsLoading || actionScan.status === "running"}
            activeActionTitle={activeActionId && activeAction ? activeAction.title : null}
            activeService={activeService}
            activeServiceLabel={activeServiceLabel}
            chatTitle={activeSession?.session.title ?? "Conversation"}
            hasMessages={hasMessages}
            onBackFromAction={() => setActiveActionId(null)}
            onFocusGmailSearch={() => {
              if (activeThread) { gmail.closeGmailThread(); requestAnimationFrame(() => gmailSearchInputRef.current?.focus()); return; }
              const input = gmailSearchInputRef.current;
              if (input) {
                input.scrollIntoView({ block: "nearest" });
                input.focus();
              }
            }}
            onNewChat={() => {
              setPhoneTab("chat");
              setSidebarMode("chats");
              void startNewSession();
            }}
            onOpenDrawer={() => setDrawerOpen(true)}
            onOpenSettings={() => setSettingsOpen(true)}
            onOpenWorkloadRating={() =>
              setTlxPrompt({ taskId: activeSession ? `manual:${activeSession.session.id}` : "manual" })
            }
            onRefreshActions={() => void refreshActions()}
            onSelectTheme={setTheme}
            onSignOut={() => void signOut()}
            phoneTab={phoneTab}
            resolvedTheme={resolvedTheme}
            themePreference={themePreference}
            user={user}
          />
        ) : null}

        {isPhone && phoneTab === "workspace" ? (
          <PhoneAppChips activeService={activeService} onSelectService={setActiveService} />
        ) : null}

        <div className="gw-shell-body" ref={workspaceColumnsRef}>
          {!isPhone ? (
            <Sidebar
              {...sidebarProps}
              onCollapseOrClose={() => setConversationsCollapsed(true)}
              onExpand={(focusSearch) => {
                if (isDesktop) {
                  setConversationsCollapsed(false);
                } else {
                  setDrawerOpen(true);
                }
                if (focusSearch) {
                  setPendingSearchFocus(true);
                }
              }}
              variant={sidebarVariant}
            />
          ) : null}

          {showOverlayDrawer || showPhoneDrawer ? (
            <Sidebar
              {...sidebarProps}
              onCollapseOrClose={() => setDrawerOpen(false)}
              onExpand={() => {}}
              variant={showPhoneDrawer ? "phone-drawer" : "overlay"}
            />
          ) : null}

          {effectiveMode === "actions" ? (
            <div className="gw-actions-shell">
              {isPhone && activeActionId && activeAction ? (
                <ActionDetailPane
                  key={activeAction.id}
                  item={activeAction}
                  busy={actionBusy}
                  onBack={() => setActiveActionId(null)}
                  onUpdate={(payload) => {
                    if (activeActionId) void patchAction(activeActionId, payload);
                  }}
                  onRefine={(instruction) =>
                    activeActionId ? refineActionItem(activeActionId, instruction) : Promise.resolve(null)
                  }
                  onExecute={(draft) => {
                    if (activeActionId) void executeActionItem(activeActionId, draft);
                  }}
                />
              ) : (
                <>
                  <ActionsListPane
                    pending={actionPending}
                    completed={actionCompleted}
                    scan={actionScan}
                    loading={actionsLoading}
                    busy={actionBusy}
                    activeId={activeActionId}
                    onSelect={setActiveActionId}
                    onRefresh={() => void refreshActions()}
                    onClearDigest={(id) => void patchAction(id, { status: "completed", completion_reason: "read" })}
                  />
                  {!isPhone ? (
                    <ActionDetailPane
                      key={activeAction?.id ?? "none"}
                      item={activeAction}
                      busy={actionBusy}
                      onAskInChat={activeAction ? () => void askInChatFromAction(activeAction) : undefined}
                      onUpdate={(payload) => {
                        if (activeActionId) void patchAction(activeActionId, payload);
                      }}
                      onRefine={(instruction) =>
                        activeActionId ? refineActionItem(activeActionId, instruction) : Promise.resolve(null)
                      }
                      onExecute={(draft) => {
                        if (activeActionId) void executeActionItem(activeActionId, draft);
                      }}
                    />
                  ) : null}
                </>
              )}
            </div>
          ) : null}

          {effectiveMode === "chats" && (!isPhone || phoneTab === "chat") ? (
            <main className="gw-main">
              {!isPhone ? (
                <ChatHeader
                  chatActionsMenuOpen={chatActionsMenuOpen}
                  chatActionsMenuRef={chatActionsMenuRef}
                  chatActionsTriggerRef={chatActionsTriggerRef}
                  hasMessages={hasMessages}
                  onCancelDelete={() => setSessionDeleteConfirming(false)}
                  onCancelRename={() => {
                    setSessionRenameOpen(false);
                    setSessionTitleDraft(activeSession?.session.title ?? "");
                  }}
                  onConfirmDelete={() => void deleteCurrentSession()}
                  onOpenWorkspace={openWorkspace}
                  onSaveRename={() => void renameCurrentSession()}
                  onStartDelete={() => {
                    setChatActionsMenuOpen(false);
                    setSessionDeleteConfirming(true);
                  }}
                  onStartRename={() => {
                    setChatActionsMenuOpen(false);
                    setSessionTitleDraft(activeSession?.session.title ?? "");
                    setSessionRenameOpen(true);
                  }}
                  onTitleDraftChange={setSessionTitleDraft}
                  onToggleChatActionsMenu={() => setChatActionsMenuOpen((current) => !current)}
                  sessionActionBusy={sessionActionBusy}
                  sessionDeleteConfirming={sessionDeleteConfirming}
                  sessionRenameOpen={sessionRenameOpen}
                  sessionTitleDraft={sessionTitleDraft}
                  showWorkspaceButton={showChatHeaderWorkspaceBtn}
                  title={activeSession?.session.title ?? "Conversation"}
                  workspaceTriggerRef={chatHeaderWorkspaceBtnRef}
                />
              ) : null}

              <section className="gw-chat-pane">
                {chatBootstrapping && !activeSession ? (
                  <div className="gw-chat-loading" aria-busy="true" aria-label="Loading conversation">
                    {chatNoticeStack}
                    <div className="gw-chat-skeleton sq">
                      <div className="gw-chat-skeleton-row">
                        <div className="gw-chat-skeleton-avatar" />
                        <div className="gw-chat-skeleton-lines">
                          <div className="gw-chat-skeleton-line" style={{ width: "68%" }} />
                          <div className="gw-chat-skeleton-line gw-chat-skeleton-line--sub" style={{ width: "42%" }} />
                        </div>
                      </div>
                      <div className="gw-chat-skeleton-row">
                        <div className="gw-chat-skeleton-avatar" />
                        <div className="gw-chat-skeleton-lines">
                          <div className="gw-chat-skeleton-line" style={{ width: "84%" }} />
                          <div className="gw-chat-skeleton-line gw-chat-skeleton-line--sub" style={{ width: "54%" }} />
                        </div>
                      </div>
                      <div className="gw-chat-skeleton-row">
                        <div className="gw-chat-skeleton-avatar" />
                        <div className="gw-chat-skeleton-lines">
                          <div className="gw-chat-skeleton-line" style={{ width: "58%" }} />
                        </div>
                      </div>
                    </div>
                  </div>
                ) : null}

                {!activeSession && !chatBootstrapping && chatNoticeStack ? (
                  <div className="gw-empty-stage">
                    <div className="gw-empty-cluster">{chatNoticeStack}</div>
                  </div>
                ) : null}

                {activeSession ? (
                  activeSession.messages.length ? (
                    <>
                      <ChatTranscript
                        approvalCard={approvalCardNode}
                        bottomAnchorRef={transcriptBottomAnchorRef}
                        chatBusy={chatBusy}
                        clarificationError={clarificationError}
                        copiedMessageId={copiedMessageId}
                        hasPendingConfirmation={Boolean(pendingConfirmation)}
                        inlineTlxOffer={inlineTlxOffer}
                        isPhone={isPhone}
                        messages={activeSession.messages}
                        notices={chatNoticeStack}
                        onClarificationSubmit={handleClarificationSubmit}
                        onCopyMessage={(message) => {
                          void navigator.clipboard?.writeText(message.content);
                          setCopiedMessageId(message.id);
                          window.setTimeout(
                            () => setCopiedMessageId((current) => (current === message.id ? null : current)),
                            1500,
                          );
                        }}
                        onDismissWorkloadOffer={() => setInlineTlxOffer(null)}
                        onNavigateWorkspace={handleNavigateWorkspace}
                        onOpenWorkloadRating={(taskId) => setTlxPrompt({ taskId })}
                        onSendMessage={(prompt) => void sendMessage(prompt)}
                        onViewUpload={(uploadId) => void viewUpload(uploadId)}
                        revealMessageIds={revealMessageIdsRef.current}
                        sessionId={activeSession.session.id}
                        toolCalls={activeSession.tool_calls}
                        uncertainResultChip={uncertainResultChip}
                        workingCard={workingCardNode}
                      />
                      {!isPhone ? buildComposer("conversation") : null}
                    </>
                  ) : (
                    <EmptyChat
                      actionPendingCount={actionPending.length}
                      composer={!isPhone ? buildComposer("empty") : null}
                      greeting={greeting}
                      isPhone={isPhone}
                      notices={chatNoticeStack}
                      onOpenActions={() => handleSelectMode("actions")}
                      onSendPrompt={(prompt) => void sendMessage(prompt)}
                      urgentActionCount={urgentActionCount}
                      workingIndicator={workingCardNode}
                    />
                  )
                ) : null}

                {isPhone && activeSession
                  ? buildComposer(activeSession.messages.length ? "conversation" : "empty")
                  : null}
              </section>
            </main>
          ) : null}

          {isDesktop && effectiveMode === "chats" && !servicePaneCollapsed ? (
            <div
              aria-label="Resize workspace service"
              className="gw-splitter"
              onMouseDown={startWorkspaceResize}
              role="separator"
            />
          ) : null}

          {isTablet && effectiveMode === "chats" && tabletSheetOpen ? (
            <div aria-hidden="true" className="gw-scrim" onClick={() => setTabletSheetOpen(false)} />
          ) : null}

          <section
            aria-label={isTablet && tabletSheetOpen ? "Workspace" : undefined}
            aria-modal={isTablet && tabletSheetOpen ? true : undefined}
            className={`gw-ws-panel ${isLaptop ? "gw-ws-panel--laptop" : ""} ${isTablet ? "gw-ws-panel--sheet sq" : ""}`}
            hidden={!workspaceVisible}
            ref={workspacePanelRef}
            role={isTablet && tabletSheetOpen ? "dialog" : undefined}
            style={workspacePanelStyle}
            tabIndex={isTablet && tabletSheetOpen ? -1 : undefined}
          >
            {!isPhone ? (
              <WorkspaceHeader
                activeService={activeService}
                isSheet={isTablet}
                onCloseOrHide={closeOrHideWorkspace}
                onSelectService={setActiveService}
                variant={isDesktop ? "tabs" : "menu"}
              />
            ) : null}

            <div className="gw-ws-content">
              <div className="service-grid single-shell" style={serviceGridStyle}>
                {activeService === "gmail" ? (
                  <GmailPanel
                    actions={{ threadActions, actionBusy, barUpdate, barRefine, barExecute }}
                    model={gmail}
                    gmailInsight={gmailInsight}
                    gmailInsightLoading={gmailInsightLoading}
                  />
                ) : activeService === "calendar" ? (
                  <CalendarPanel onAsk={(date) => {
                      setDraft(current => [current, `What does my calendar look like on ${date.toLocaleDateString([], { dateStyle: "full" })}?`].filter(Boolean).join("\n"));
                      setTabletSheetOpen(false);
                      setPhoneTab("chat");
                      setPendingComposerFocus(true);
                    }} canEditCalendar={canEditCalendar} model={calendar} />
                ) : activeService === "drive" ? (
                  <DrivePanel onAsk={()=>{
                    setChatActionThreadContext(null);
                    setPhoneTab("chat");
                    setTabletSheetOpen(false);
                    setPendingComposerFocus(true);
                  }} model={drive} />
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
                                                style={{
                                                  background: gmailAvatarColor(
                                                    author?.email ?? author?.name ?? "teacher",
                                                  ),
                                                }}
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
                                          onClick={() => setClExpandedWorkId(expanded ? null : (work.id ?? null))}
                                          type="button"
                                        >
                                          <span className="cl-work-icon">
                                            <ClipboardList aria-hidden="true" size={15} />
                                          </span>
                                          <span className="cl-work-title">{work.title}</span>
                                          <span
                                            className={`cl-work-state ${graded || submission?.state === "TURNED_IN" ? "done" : ""}`}
                                          >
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
                                                <span
                                                  className={`cl-work-pill ${graded || submission.state === "TURNED_IN" ? "done" : ""}`}
                                                >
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
                                            onClick={() => setClExpandedWorkId(expanded ? null : (material.id ?? null))}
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
                                    Google's Classroom API only returns your own entry from the student roster for this
                                    class, so classmates can't be listed here. Teachers are always available.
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
                ) : activeEditorService ? (
                  <section className="service-subpanel ed-shell">
                    <div className="ed-topbar">
                      <div className="ed-brand">
                        <EditorTypeIcon service={activeEditorService} size={22} />
                        <span>{EDITOR_SERVICE_META[activeEditorService].label}</span>
                      </div>
                      <form
                        className="ed-search"
                        onSubmit={(event) => {
                          event.preventDefault();
                          submitEditorsSearch();
                        }}
                        role="search"
                      >
                        <Search aria-hidden="true" className="ed-search-icon" size={16} />
                        <input
                          aria-label={`Search ${EDITOR_SERVICE_META[activeEditorService].plural}`}
                          className="ed-search-input"
                          onChange={(event) => setEditorsSearchDraft(event.target.value)}
                          placeholder={`Search ${EDITOR_SERVICE_META[activeEditorService].plural}`}
                          value={editorsSearchDraft}
                        />
                        {genericPanel.query ? (
                          <button
                            aria-label="Clear search"
                            className="ed-search-clear"
                            onClick={clearEditorsSearch}
                            type="button"
                          >
                            <X aria-hidden="true" size={14} />
                          </button>
                        ) : null}
                      </form>
                      <button
                        aria-label="Refresh"
                        className="icon-button"
                        onClick={refreshGenericPanel}
                        title="Refresh"
                        type="button"
                      >
                        <RotateCw aria-hidden="true" size={16} />
                      </button>
                    </div>

                    {genericPanel.loading && genericPanel.rows.length ? <div className="ed-loading-bar" /> : null}
                    {editorsBusy ? <div className="ed-busy">{editorsBusy}</div> : null}
                    {genericPanel.error ? <div className="ed-error">{genericPanel.error}</div> : null}

                    <div className="ed-scroll" onClick={() => setEditorsMenuFor(null)}>
                      {!genericPanel.query ? (
                        <section className="ed-newbar">
                          <h4 className="ed-newbar-head">
                            Start a new {EDITOR_SERVICE_META[activeEditorService].singular}
                          </h4>
                          <div className="ed-templates">
                            <div className="ed-template">
                              <button
                                className="ed-blank-tile"
                                disabled={Boolean(editorsBusy)}
                                onClick={() => void runEditorsCreateBlank()}
                                title={`Create a blank ${EDITOR_SERVICE_META[activeEditorService].singular}`}
                                type="button"
                              >
                                <Plus
                                  aria-hidden="true"
                                  size={36}
                                  style={{ color: EDITOR_SERVICE_META[activeEditorService].accent }}
                                />
                              </button>
                              <span className="ed-template-caption">
                                Blank {EDITOR_SERVICE_META[activeEditorService].singular}
                              </span>
                            </div>
                          </div>
                        </section>
                      ) : null}

                      <section className="ed-recent">
                        <div className="ed-recent-head">
                          <h4>
                            {genericPanel.query
                              ? `Results for “${genericPanel.query}”`
                              : `Recent ${EDITOR_SERVICE_META[activeEditorService].plural}`}
                          </h4>
                          <div className="ed-recent-tools">
                            <select
                              aria-label="Filter by owner"
                              className="ed-owner-filter"
                              onChange={(event) =>
                                setEditorsOwnerFilter(event.target.value as "anyone" | "me" | "others")
                              }
                              value={editorsOwnerFilter}
                            >
                              <option value="anyone">Owned by anyone</option>
                              <option value="me">Owned by me</option>
                              <option value="others">Not owned by me</option>
                            </select>
                            <button
                              aria-label="Grid view"
                              className={`ed-view-toggle ${editorsViewMode === "grid" ? "active" : ""}`}
                              onClick={() => setEditorsViewMode("grid")}
                              title="Grid view"
                              type="button"
                            >
                              <LayoutGrid aria-hidden="true" size={16} />
                            </button>
                            <button
                              aria-label="List view"
                              className={`ed-view-toggle ${editorsViewMode === "list" ? "active" : ""}`}
                              onClick={() => setEditorsViewMode("list")}
                              title="List view"
                              type="button"
                            >
                              <List aria-hidden="true" size={16} />
                            </button>
                          </div>
                        </div>

                        {genericPanel.loading && !genericPanel.rows.length ? (
                          <div className="loading-state">
                            <div className="loading-line" />
                            <div className="loading-line short" />
                            <div className="loading-line" />
                          </div>
                        ) : !genericPanel.rows.length ? (
                          <div className="ed-empty">
                            <EditorTypeIcon service={activeEditorService} size={40} />
                            <h3>No {EDITOR_SERVICE_META[activeEditorService].plural} found</h3>
                            <p>
                              Create a blank {EDITOR_SERVICE_META[activeEditorService].singular}, or adjust the search
                              and owner filter.
                            </p>
                          </div>
                        ) : editorsViewMode === "grid" ? (
                          <div className="ed-grid">
                            {genericPanel.rows.map((item) => {
                              const title = genericPanelString(item, "title") ?? "Untitled";
                              const owner = genericPanelString(item, "owner");
                              const thumbnail = genericPanelString(item, "thumbnail_link");
                              const webLink = genericPanelString(item, "web_view_link");
                              return (
                                <div
                                  className={`ed-card ${genericPanel.activeItem?.id === item.id ? "active" : ""}`}
                                  key={item.id}
                                >
                                  <button
                                    className="ed-card-main"
                                    onClick={() => openEditorsItem(item)}
                                    title={title}
                                    type="button"
                                  >
                                    <span className="ed-card-thumb">
                                      {thumbnail ? (
                                        <img alt="" loading="lazy" src={thumbnail} />
                                      ) : (
                                        <EditorTypeIcon service={activeEditorService} size={36} />
                                      )}
                                    </span>
                                    <span className="ed-card-meta">
                                      <span className="ed-card-title">{title}</span>
                                      <span className="ed-card-sub">
                                        <EditorTypeIcon service={activeEditorService} size={14} />
                                        <span>
                                          {owner ? `${owner} · ` : ""}
                                          {formatGenericPanelDate(genericPanelString(item, "modified"))}
                                        </span>
                                      </span>
                                    </span>
                                  </button>
                                  <button
                                    aria-label="More actions"
                                    className="ed-card-menu"
                                    onClick={(event) => {
                                      event.stopPropagation();
                                      setEditorsMenuFor(editorsMenuFor === item.id ? null : item.id);
                                    }}
                                    type="button"
                                  >
                                    <MoreVertical aria-hidden="true" size={16} />
                                  </button>
                                  {editorsMenuFor === item.id ? (
                                    <div
                                      className="dr-menu ed-card-dropdown"
                                      onClick={(event) => event.stopPropagation()}
                                    >
                                      <button onClick={() => openEditorsItem(item)} type="button">
                                        <Eye aria-hidden="true" size={14} /> Preview
                                      </button>
                                      {webLink ? (
                                        <a
                                          href={webLink}
                                          onClick={() => setEditorsMenuFor(null)}
                                          rel="noreferrer noopener"
                                          target="_blank"
                                        >
                                          <ExternalLink aria-hidden="true" size={14} /> Open in{" "}
                                          {EDITOR_SERVICE_META[activeEditorService].label}
                                        </a>
                                      ) : null}
                                      <button
                                        className="danger"
                                        onClick={() => void runEditorsTrash(item)}
                                        type="button"
                                      >
                                        <Trash2 aria-hidden="true" size={14} /> Remove
                                      </button>
                                    </div>
                                  ) : null}
                                </div>
                              );
                            })}
                          </div>
                        ) : (
                          <div className="ed-list">
                            <div className="ed-list-head">
                              <span>Name</span>
                              <span>Owner</span>
                              <span>Last modified</span>
                              <span aria-hidden="true" />
                            </div>
                            {genericPanel.rows.map((item) => {
                              const title = genericPanelString(item, "title") ?? "Untitled";
                              const webLink = genericPanelString(item, "web_view_link");
                              return (
                                <div
                                  className={`ed-list-row ${genericPanel.activeItem?.id === item.id ? "active" : ""}`}
                                  key={item.id}
                                >
                                  <button className="ed-list-main" onClick={() => openEditorsItem(item)} type="button">
                                    <span className="ed-list-name">
                                      <EditorTypeIcon service={activeEditorService} size={16} />
                                      <span>{title}</span>
                                    </span>
                                    <span className="ed-list-owner">{genericPanelString(item, "owner") ?? "—"}</span>
                                    <span className="ed-list-modified">
                                      {formatGenericPanelDate(genericPanelString(item, "modified"))}
                                    </span>
                                  </button>
                                  <button
                                    aria-label="More actions"
                                    className="ed-card-menu"
                                    onClick={(event) => {
                                      event.stopPropagation();
                                      setEditorsMenuFor(editorsMenuFor === item.id ? null : item.id);
                                    }}
                                    type="button"
                                  >
                                    <MoreVertical aria-hidden="true" size={16} />
                                  </button>
                                  {editorsMenuFor === item.id ? (
                                    <div
                                      className="dr-menu ed-card-dropdown"
                                      onClick={(event) => event.stopPropagation()}
                                    >
                                      <button onClick={() => openEditorsItem(item)} type="button">
                                        <Eye aria-hidden="true" size={14} /> Preview
                                      </button>
                                      {webLink ? (
                                        <a
                                          href={webLink}
                                          onClick={() => setEditorsMenuFor(null)}
                                          rel="noreferrer noopener"
                                          target="_blank"
                                        >
                                          <ExternalLink aria-hidden="true" size={14} /> Open in{" "}
                                          {EDITOR_SERVICE_META[activeEditorService].label}
                                        </a>
                                      ) : null}
                                      <button
                                        className="danger"
                                        onClick={() => void runEditorsTrash(item)}
                                        type="button"
                                      >
                                        <Trash2 aria-hidden="true" size={14} /> Remove
                                      </button>
                                    </div>
                                  ) : null}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </section>
                    </div>

                    {editorsPreview ? (
                      <div className="ed-preview-backdrop" onClick={() => setEditorsPreview(null)} role="presentation">
                        <div className="ed-preview-top" onClick={(event) => event.stopPropagation()}>
                          <span className="ed-preview-title">
                            <EditorTypeIcon service={activeEditorService} size={18} />
                            <span>{genericPanelString(editorsPreview, "title") ?? "Untitled"}</span>
                          </span>
                          <div className="ed-preview-actions">
                            {genericPanelString(editorsPreview, "web_view_link") ? (
                              <a
                                className="ed-preview-open"
                                href={genericPanelString(editorsPreview, "web_view_link") ?? undefined}
                                rel="noreferrer noopener"
                                target="_blank"
                              >
                                <ExternalLink aria-hidden="true" size={14} /> Open in{" "}
                                {EDITOR_SERVICE_META[activeEditorService].label}
                              </a>
                            ) : null}
                            <button
                              aria-label="Close preview"
                              className="ed-preview-close"
                              onClick={() => setEditorsPreview(null)}
                              type="button"
                            >
                              <X aria-hidden="true" size={18} />
                            </button>
                          </div>
                        </div>
                        {genericPanelString(editorsPreview, "preview_link") ? (
                          <iframe
                            className="ed-preview-frame"
                            onClick={(event) => event.stopPropagation()}
                            src={genericPanelString(editorsPreview, "preview_link") ?? undefined}
                            title={genericPanelString(editorsPreview, "title") ?? "Preview"}
                          />
                        ) : (
                          <div className="ed-preview-missing" onClick={(event) => event.stopPropagation()}>
                            No preview available for this file.
                          </div>
                        )}
                      </div>
                    ) : null}
                  </section>
                ) : activeService === "tasks" ? (
                  <section className="service-subpanel tk-shell">
                    <div className="tk-topbar">
                      <div className="tk-brand">
                        <span className="tk-brand-mark">
                          <Check aria-hidden="true" size={14} />
                        </span>
                        <span>Tasks</span>
                      </div>
                      <form
                        className="tk-search"
                        onSubmit={(event) => {
                          event.preventDefault();
                          setGenericPanel((current) => ({ ...current, query: tasksSearchDraft.trim() }));
                        }}
                        role="search"
                      >
                        <Search aria-hidden="true" className="tk-search-icon" size={16} />
                        <input
                          aria-label="Search tasks"
                          className="tk-search-input"
                          onChange={(event) => setTasksSearchDraft(event.target.value)}
                          placeholder="Search tasks"
                          value={tasksSearchDraft}
                        />
                        {genericPanel.query ? (
                          <button
                            aria-label="Clear search"
                            className="ed-search-clear"
                            onClick={() => {
                              setTasksSearchDraft("");
                              setGenericPanel((current) => ({ ...current, query: "" }));
                            }}
                            type="button"
                          >
                            <X aria-hidden="true" size={14} />
                          </button>
                        ) : null}
                      </form>
                      {tasksNewListOpen ? (
                        <TasksNewListForm
                          busy={Boolean(tasksBusy)}
                          onCancel={() => setTasksNewListOpen(false)}
                          onCreate={(title) => void runTaskListCreate(title)}
                        />
                      ) : (
                        <button className="tk-newlist-button" onClick={() => setTasksNewListOpen(true)} type="button">
                          <Plus aria-hidden="true" size={16} /> New list
                        </button>
                      )}
                      <button
                        aria-label="Refresh"
                        className="icon-button"
                        onClick={refreshTasksBoard}
                        title="Refresh"
                        type="button"
                      >
                        <RotateCw aria-hidden="true" size={16} />
                      </button>
                    </div>

                    {tasksBoardLoading && tasksBoard.length ? <div className="ed-loading-bar" /> : null}
                    {tasksBusy ? <div className="ed-busy">{tasksBusy}</div> : null}
                    {tasksBoardError ? <div className="ed-error">{tasksBoardError}</div> : null}

                    {tasksBoardLoading && !tasksBoard.length ? (
                      <div className="loading-state">
                        <div className="loading-line" />
                        <div className="loading-line short" />
                        <div className="loading-line" />
                      </div>
                    ) : !tasksBoard.length ? (
                      <div className="ed-empty">
                        <h3>No task lists</h3>
                        <p>Create a list to start adding tasks.</p>
                      </div>
                    ) : (
                      <div className="tk-board">
                        {tasksBoard.map((column) => {
                          const activeTasks = column.tasks.filter(
                            (task) => genericPanelString(task, "status") !== "completed",
                          );
                          const completedTasks = column.tasks.filter(
                            (task) => genericPanelString(task, "status") === "completed",
                          );
                          return (
                            <section className="tk-column" key={column.id}>
                              <header className="tk-column-head">
                                <h4>{column.label}</h4>
                                <span className="tk-count">{activeTasks.length}</span>
                              </header>
                              {tasksComposerFor === column.id ? (
                                <TasksAddTaskComposer
                                  busy={Boolean(tasksBusy)}
                                  onCancel={() => setTasksComposerFor(null)}
                                  onCreate={(payload) => void runTaskCreate(column.id, payload)}
                                />
                              ) : (
                                <button className="tk-add" onClick={() => setTasksComposerFor(column.id)} type="button">
                                  <Plus aria-hidden="true" size={16} /> Add a task
                                </button>
                              )}
                              <div className="tk-tasks">
                                {!activeTasks.length && !completedTasks.length ? (
                                  <p className="tk-column-empty">No tasks yet</p>
                                ) : null}
                                {activeTasks.map((task) => {
                                  const due = genericPanelString(task, "due");
                                  const notes = genericPanelString(task, "notes");
                                  const webLink = genericPanelString(task, "web_view_link");
                                  return (
                                    <div
                                      className={`tk-task ${genericPanel.activeItem?.id === task.id ? "active" : ""}`}
                                      key={task.id}
                                    >
                                      <button
                                        aria-label="Mark complete"
                                        className="tk-circle"
                                        onClick={() => void runTaskToggle(task)}
                                        title="Mark complete"
                                        type="button"
                                      >
                                        <Check aria-hidden="true" size={12} />
                                      </button>
                                      <button
                                        className="tk-task-main"
                                        onClick={() => void openGenericPanelItem(task)}
                                        type="button"
                                      >
                                        <span className="tk-task-title">
                                          {genericPanelString(task, "title") ?? "(untitled task)"}
                                        </span>
                                        {notes ? (
                                          <span className="tk-task-notes">{truncateText(notes, 100)}</span>
                                        ) : null}
                                        {due ? (
                                          <span className={`tk-task-due ${isTaskOverdue(due) ? "overdue" : ""}`}>
                                            <CalendarDays aria-hidden="true" size={12} /> {formatGenericPanelDate(due)}
                                          </span>
                                        ) : null}
                                      </button>
                                      <div className="tk-task-actions">
                                        {webLink ? (
                                          <a
                                            aria-label="Open in Google Tasks"
                                            href={webLink}
                                            rel="noreferrer noopener"
                                            target="_blank"
                                            title="Open in Google Tasks"
                                          >
                                            <ExternalLink aria-hidden="true" size={14} />
                                          </a>
                                        ) : null}
                                        <button
                                          aria-label="Delete task"
                                          onClick={() => void runTaskDelete(task)}
                                          title="Delete task"
                                          type="button"
                                        >
                                          <Trash2 aria-hidden="true" size={14} />
                                        </button>
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                              {completedTasks.length ? (
                                <div className="tk-completed">
                                  <button
                                    className="tk-completed-toggle"
                                    onClick={() =>
                                      setTasksShowCompleted((current) => ({
                                        ...current,
                                        [column.id]: !current[column.id],
                                      }))
                                    }
                                    type="button"
                                  >
                                    {tasksShowCompleted[column.id] ? (
                                      <ChevronDown aria-hidden="true" size={14} />
                                    ) : (
                                      <ChevronRight aria-hidden="true" size={14} />
                                    )}
                                    Completed ({completedTasks.length})
                                  </button>
                                  {tasksShowCompleted[column.id]
                                    ? completedTasks.map((task) => (
                                        <div className="tk-task completed" key={task.id}>
                                          <button
                                            aria-label="Mark incomplete"
                                            className="tk-circle done"
                                            onClick={() => void runTaskToggle(task)}
                                            title="Mark incomplete"
                                            type="button"
                                          >
                                            <Check aria-hidden="true" size={12} />
                                          </button>
                                          <button
                                            className="tk-task-main"
                                            onClick={() => void openGenericPanelItem(task)}
                                            type="button"
                                          >
                                            <span className="tk-task-title">
                                              {genericPanelString(task, "title") ?? "(untitled task)"}
                                            </span>
                                          </button>
                                          <div className="tk-task-actions">
                                            <button
                                              aria-label="Delete task"
                                              onClick={() => void runTaskDelete(task)}
                                              title="Delete task"
                                              type="button"
                                            >
                                              <Trash2 aria-hidden="true" size={14} />
                                            </button>
                                          </div>
                                        </div>
                                      ))
                                    : null}
                                </div>
                              ) : null}
                            </section>
                          );
                        })}
                      </div>
                    )}
                  </section>
                ) : activeService === "people" ? (
                  <section className="service-subpanel ct-shell">
                    <div className="ct-topbar">
                      <div className="ct-brand">
                        <Users aria-hidden="true" size={20} />
                        <span>Contacts</span>
                      </div>
                      <form
                        className="ct-search"
                        onSubmit={(event) => {
                          event.preventDefault();
                          submitPeopleSearch();
                        }}
                        role="search"
                      >
                        <Search aria-hidden="true" className="ed-search-icon" size={16} />
                        <input
                          aria-label="Search contacts"
                          className="ed-search-input"
                          onChange={(event) => setPeopleSearchDraft(event.target.value)}
                          placeholder="Search"
                          value={peopleSearchDraft}
                        />
                        {genericPanel.query ? (
                          <button
                            aria-label="Clear search"
                            className="ed-search-clear"
                            onClick={clearPeopleSearch}
                            type="button"
                          >
                            <X aria-hidden="true" size={14} />
                          </button>
                        ) : null}
                      </form>
                      <button
                        aria-label="Refresh"
                        className="icon-button"
                        onClick={refreshGenericPanel}
                        title="Refresh"
                        type="button"
                      >
                        <RotateCw aria-hidden="true" size={16} />
                      </button>
                    </div>

                    {genericPanel.loading && genericPanel.rows.length ? <div className="ed-loading-bar" /> : null}
                    {peopleBusy ? <div className="ed-busy">{peopleBusy}</div> : null}
                    {genericPanel.error ? <div className="ed-error">{genericPanel.error}</div> : null}

                    <div className="ct-body">
                      <aside className="ct-rail">
                        <button className="ct-create" onClick={() => setPeopleCreateOpen(true)} type="button">
                          <UserPlus aria-hidden="true" size={16} /> Create contact
                        </button>
                        <nav aria-label="Contact collections" className="ct-nav">
                          {genericPanel.collections.map((collection) => (
                            <button
                              className={`ct-nav-item ${genericPanel.activeCollectionId === collection.id ? "active" : ""}`}
                              key={collection.id}
                              onClick={() => {
                                setPeopleDeleteArmed(false);
                                changeGenericPanelCollection(collection.id);
                              }}
                              type="button"
                            >
                              <Users aria-hidden="true" size={15} />
                              <span>{collection.label}</span>
                            </button>
                          ))}
                        </nav>
                      </aside>

                      <div className="ct-main">
                        <div className="ct-main-head">
                          <h4>
                            {genericPanel.query
                              ? `Results for “${genericPanel.query}”`
                              : genericPanelCurrentCollectionLabel}
                            {genericPanel.rows.length ? (
                              <span className="ct-count"> ({genericPanel.rows.length})</span>
                            ) : null}
                          </h4>
                        </div>
                        {genericPanel.loading && !genericPanel.rows.length ? (
                          <div className="loading-state">
                            <div className="loading-line" />
                            <div className="loading-line short" />
                            <div className="loading-line" />
                          </div>
                        ) : !genericPanel.rows.length ? (
                          <div className="ed-empty">
                            <Users aria-hidden="true" size={40} />
                            <h3>No contacts here</h3>
                            <p>Try another collection, clear the search, or create a contact.</p>
                          </div>
                        ) : (
                          <div className="ct-table">
                            <div className="ct-table-head">
                              <span aria-hidden="true" />
                              <span>Name</span>
                              <span>Email</span>
                              <span>Phone number</span>
                              <span>Job title &amp; company</span>
                            </div>
                            {genericPanel.rows.map((person) => {
                              const name = genericPanelString(person, "name") ?? "Unnamed contact";
                              const photo = genericPanelString(person, "photo_url");
                              const jobTitle = genericPanelString(person, "job_title");
                              const organization = genericPanelString(person, "organization");
                              const avatarBackground = calendarColor(person.id);
                              return (
                                <button
                                  className={`ct-row ${genericPanel.activeItem?.id === person.id ? "active" : ""}`}
                                  key={person.id}
                                  onClick={() => openPersonItem(person)}
                                  type="button"
                                >
                                  <span
                                    className="ct-avatar"
                                    style={{
                                      background: avatarBackground,
                                      color: calendarChipTextColor(avatarBackground),
                                    }}
                                  >
                                    {photo ? (
                                      <img alt="" loading="lazy" referrerPolicy="no-referrer" src={photo} />
                                    ) : (
                                      initialOf(name)
                                    )}
                                  </span>
                                  <span className="ct-cell ct-cell-name">{name}</span>
                                  <span className="ct-cell">{genericPanelString(person, "email") ?? ""}</span>
                                  <span className="ct-cell">{genericPanelString(person, "phone") ?? ""}</span>
                                  <span className="ct-cell">{[jobTitle, organization].filter(Boolean).join(", ")}</span>
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </div>

                      {genericPanel.activeItem ? (
                        <aside className="ct-detail">
                          <div className="ct-detail-head">
                            {(() => {
                              const detail = genericPanel.activeItem;
                              const name = genericPanelString(detail, "name") ?? "Unnamed contact";
                              const photo = genericPanelString(detail, "photo_url");
                              const avatarBackground = calendarColor(detail.id);
                              return (
                                <>
                                  <span
                                    className="ct-avatar large"
                                    style={{
                                      background: avatarBackground,
                                      color: calendarChipTextColor(avatarBackground),
                                    }}
                                  >
                                    {photo ? (
                                      <img alt="" loading="lazy" referrerPolicy="no-referrer" src={photo} />
                                    ) : (
                                      initialOf(name)
                                    )}
                                  </span>
                                  <div className="ct-detail-id">
                                    <h3>{name}</h3>
                                    {[
                                      genericPanelString(detail, "job_title"),
                                      genericPanelString(detail, "organization"),
                                    ]
                                      .filter(Boolean)
                                      .join(", ") ? (
                                      <p>
                                        {[
                                          genericPanelString(detail, "job_title"),
                                          genericPanelString(detail, "organization"),
                                        ]
                                          .filter(Boolean)
                                          .join(", ")}
                                      </p>
                                    ) : null}
                                  </div>
                                  <button
                                    aria-label="Close details"
                                    className="icon-button"
                                    onClick={() => {
                                      setPeopleDeleteArmed(false);
                                      setGenericPanel((current) => ({
                                        ...current,
                                        activeItem: null,
                                        activeItemFetchedAt: null,
                                      }));
                                    }}
                                    type="button"
                                  >
                                    <X aria-hidden="true" size={16} />
                                  </button>
                                </>
                              );
                            })()}
                          </div>
                          <div className="ct-detail-actions">
                            <a
                              className="ct-detail-open"
                              href={`https://contacts.google.com/person/${encodeURIComponent(genericPanel.activeItem.id)}`}
                              rel="noreferrer noopener"
                              target="_blank"
                            >
                              <ExternalLink aria-hidden="true" size={14} /> Open in Contacts
                            </a>
                            {genericPanel.activeCollectionId === "contacts" ? (
                              <button
                                className={`ct-delete ${peopleDeleteArmed ? "armed" : ""}`}
                                disabled={Boolean(peopleBusy)}
                                onClick={() => void runContactDelete(genericPanel.activeItem!)}
                                type="button"
                              >
                                <Trash2 aria-hidden="true" size={14} />{" "}
                                {peopleDeleteArmed ? "Confirm delete" : "Delete"}
                              </button>
                            ) : null}
                          </div>
                          <section className="ct-detail-card">
                            <h4>Contact details</h4>
                            {genericPanelStringList(genericPanel.activeItem, "emails").map((email) => (
                              <div className="ct-detail-row" key={`email-${email}`}>
                                <Mail aria-hidden="true" size={15} />
                                <a href={`mailto:${email}`}>{email}</a>
                              </div>
                            ))}
                            {genericPanelStringList(genericPanel.activeItem, "phones").map((phone) => (
                              <div className="ct-detail-row" key={`phone-${phone}`}>
                                <Phone aria-hidden="true" size={15} />
                                <span>{phone}</span>
                              </div>
                            ))}
                            {genericPanelStringList(genericPanel.activeItem, "addresses").map((address) => (
                              <div className="ct-detail-row" key={`address-${address}`}>
                                <MapPin aria-hidden="true" size={15} />
                                <span>{address}</span>
                              </div>
                            ))}
                            {genericPanelStringList(genericPanel.activeItem, "urls").map((url) => (
                              <div className="ct-detail-row" key={`url-${url}`}>
                                <Link2 aria-hidden="true" size={15} />
                                <a href={url} rel="noreferrer noopener" target="_blank">
                                  {url}
                                </a>
                              </div>
                            ))}
                            {genericPanelString(genericPanel.activeItem, "biography") ? (
                              <div className="ct-detail-row">
                                <AlignLeft aria-hidden="true" size={15} />
                                <span>{genericPanelString(genericPanel.activeItem, "biography")}</span>
                              </div>
                            ) : null}
                            {!genericPanelStringList(genericPanel.activeItem, "emails").length &&
                            !genericPanelStringList(genericPanel.activeItem, "phones").length &&
                            !genericPanelString(genericPanel.activeItem, "email") ? (
                              <p className="ct-detail-none">No contact details on file.</p>
                            ) : null}
                          </section>
                        </aside>
                      ) : null}
                    </div>

                    {peopleCreateOpen ? (
                      <ContactCreateDialog
                        busy={Boolean(peopleBusy)}
                        onClose={() => setPeopleCreateOpen(false)}
                        onCreate={(payload) => void runContactCreate(payload)}
                      />
                    ) : null}
                  </section>
                ) : activeService === "chat" ? (
                  <section className="service-subpanel gc-shell">
                    <div className="gc-body">
                      <aside className="gc-rail">
                        <div className="gc-rail-head">
                          <form
                            className="gc-search"
                            onSubmit={(event) => {
                              event.preventDefault();
                              setGenericPanel((current) => ({ ...current, query: chatSearchDraft.trim() }));
                            }}
                            role="search"
                          >
                            <Search aria-hidden="true" className="ed-search-icon" size={14} />
                            <input
                              aria-label="Search spaces"
                              onChange={(event) => setChatSearchDraft(event.target.value)}
                              placeholder="Search spaces"
                              value={chatSearchDraft}
                            />
                            {genericPanel.query ? (
                              <button
                                aria-label="Clear search"
                                className="ed-search-clear"
                                onClick={() => {
                                  setChatSearchDraft("");
                                  setGenericPanel((current) => ({ ...current, query: "" }));
                                }}
                                type="button"
                              >
                                <X aria-hidden="true" size={14} />
                              </button>
                            ) : null}
                          </form>
                          <button
                            aria-label="Refresh"
                            className="icon-button"
                            onClick={refreshGenericPanel}
                            title="Refresh"
                            type="button"
                          >
                            <RotateCw aria-hidden="true" size={15} />
                          </button>
                        </div>
                        {genericPanel.error ? <div className="ed-error">{genericPanel.error}</div> : null}
                        {genericPanel.loading && !genericPanel.rows.length ? (
                          <div className="loading-state">
                            <div className="loading-line" />
                            <div className="loading-line short" />
                          </div>
                        ) : (
                          <div className="gc-rail-scroll">
                            <div className="gc-section">
                              <h5>Direct messages</h5>
                              {chatDmSpaces.length ? (
                                chatDmSpaces.map((space) => {
                                  const name = genericPanelString(space, "display_name") ?? "Direct message";
                                  const avatarBackground = calendarColor(space.id);
                                  return (
                                    <button
                                      className={`gc-space ${genericPanel.activeItem?.id === space.id ? "active" : ""}`}
                                      key={space.id}
                                      onClick={() => openChatSpace(space)}
                                      type="button"
                                    >
                                      <span
                                        className="gc-avatar"
                                        style={{
                                          background: avatarBackground,
                                          color: calendarChipTextColor(avatarBackground),
                                        }}
                                      >
                                        {initialOf(name)}
                                      </span>
                                      <span className="gc-space-name">{name}</span>
                                    </button>
                                  );
                                })
                              ) : (
                                <p className="gc-none">No direct messages</p>
                              )}
                            </div>
                            <div className="gc-section">
                              <h5>Spaces</h5>
                              {chatGroupSpaces.length ? (
                                chatGroupSpaces.map((space) => {
                                  const name = genericPanelString(space, "display_name") ?? "Unnamed space";
                                  return (
                                    <button
                                      className={`gc-space ${genericPanel.activeItem?.id === space.id ? "active" : ""}`}
                                      key={space.id}
                                      onClick={() => openChatSpace(space)}
                                      type="button"
                                    >
                                      <span className="gc-avatar space">
                                        <Hash aria-hidden="true" size={13} />
                                      </span>
                                      <span className="gc-space-name">{name}</span>
                                    </button>
                                  );
                                })
                              ) : (
                                <p className="gc-none">No spaces</p>
                              )}
                            </div>
                          </div>
                        )}
                      </aside>

                      <div className="gc-main">
                        {genericPanel.activeItem ? (
                          <>
                            <header className="gc-head">
                              {genericPanelString(genericPanel.activeItem, "space_type") === "DIRECT_MESSAGE" ? (
                                <span
                                  className="gc-avatar"
                                  style={{
                                    background: calendarColor(genericPanel.activeItem.id),
                                    color: calendarChipTextColor(calendarColor(genericPanel.activeItem.id)),
                                  }}
                                >
                                  {initialOf(chatActiveSpaceName)}
                                </span>
                              ) : (
                                <span className="gc-avatar space">
                                  <Hash aria-hidden="true" size={14} />
                                </span>
                              )}
                              <div className="gc-head-copy">
                                <h3>{chatActiveSpaceName}</h3>
                                <p>
                                  {chatSpaceFeed
                                    ? `${chatSpaceFeed.members.length} member${chatSpaceFeed.members.length === 1 ? "" : "s"}`
                                    : genericPanelString(genericPanel.activeItem, "space_type") === "DIRECT_MESSAGE"
                                      ? "Direct message"
                                      : "Space"}
                                  {genericPanelString(genericPanel.activeItem, "history_state") === "HISTORY_ON"
                                    ? " · History is on"
                                    : ""}
                                </p>
                              </div>
                              {genericPanelString(genericPanel.activeItem, "space_uri") ? (
                                <a
                                  aria-label="Open in Google Chat"
                                  className="icon-button"
                                  href={genericPanelString(genericPanel.activeItem, "space_uri") ?? undefined}
                                  rel="noreferrer noopener"
                                  target="_blank"
                                  title="Open in Google Chat"
                                >
                                  <ExternalLink aria-hidden="true" size={16} />
                                </a>
                              ) : null}
                            </header>

                            {chatSpaceError ? <div className="ed-error">{chatSpaceError}</div> : null}

                            <div className="gc-feed" ref={chatFeedScrollRef}>
                              {chatSpaceLoading && !chatSpaceFeed ? (
                                <div className="loading-state">
                                  <div className="loading-line" />
                                  <div className="loading-line short" />
                                  <div className="loading-line" />
                                </div>
                              ) : chatSpaceFeed && chatSpaceFeed.messages.length ? (
                                chatSpaceFeed.messages.map((message, index) => {
                                  const created = message.create_time ? new Date(message.create_time) : null;
                                  const previous = index > 0 ? chatSpaceFeed.messages[index - 1] : null;
                                  const previousCreated = previous?.create_time ? new Date(previous.create_time) : null;
                                  const showDayDivider = Boolean(
                                    created && (!previousCreated || !isSameLocalDay(created, previousCreated)),
                                  );
                                  const compact = Boolean(
                                    previous && previous.sender_id === message.sender_id && !showDayDivider,
                                  );
                                  const senderName = message.sender_name ?? (message.is_self ? "You" : "Member");
                                  const avatarBackground = calendarColor(message.sender_id ?? "member");
                                  return (
                                    <div className="gc-msg-block" key={message.id || `msg-${index}`}>
                                      {showDayDivider && created ? (
                                        <div className="gc-day">
                                          <span>{formatChatDayLabel(created)}</span>
                                        </div>
                                      ) : null}
                                      <div className={`gc-msg ${compact ? "compact" : ""}`}>
                                        {compact ? (
                                          <span aria-hidden="true" className="gc-avatar-spacer" />
                                        ) : (
                                          <span
                                            className="gc-avatar"
                                            style={{
                                              background: avatarBackground,
                                              color: calendarChipTextColor(avatarBackground),
                                            }}
                                          >
                                            {initialOf(senderName)}
                                          </span>
                                        )}
                                        <div className="gc-msg-body">
                                          {!compact ? (
                                            <div className="gc-msg-head">
                                              <strong>{senderName}</strong>
                                              {created ? (
                                                <span className="gc-msg-time">{formatCalendarClockTime(created)}</span>
                                              ) : null}
                                            </div>
                                          ) : null}
                                          {message.is_forwarded ? (
                                            <span className="gc-msg-forwarded">
                                              <Forward aria-hidden="true" size={12} /> Forwarded
                                            </span>
                                          ) : null}
                                          {message.text ? (
                                            <p className="gc-msg-text">{renderTextWithLinks(message.text)}</p>
                                          ) : null}
                                          {message.quoted_text ? (
                                            <p className="gc-msg-quote">{renderTextWithLinks(message.quoted_text)}</p>
                                          ) : null}
                                          {message.attachment_names.length ? (
                                            <div className="gc-msg-attachments">
                                              {message.attachment_names.map((attachmentName, attachmentIndex) => (
                                                <span
                                                  className="gc-msg-attachment"
                                                  key={`${attachmentName}-${attachmentIndex}`}
                                                >
                                                  <Paperclip aria-hidden="true" size={12} /> {attachmentName}
                                                </span>
                                              ))}
                                            </div>
                                          ) : null}
                                          {message.link_labels.length ? (
                                            <div className="gc-msg-attachments">
                                              {message.link_labels.map((linkLabel, linkIndex) =>
                                                isHttpUrl(linkLabel) ? (
                                                  <a
                                                    className="gc-msg-attachment gc-msg-attachment-link"
                                                    href={linkLabel}
                                                    key={`link-${linkLabel}-${linkIndex}`}
                                                    rel="noreferrer noopener"
                                                    target="_blank"
                                                  >
                                                    <Link2 aria-hidden="true" size={12} /> {linkLabel}
                                                  </a>
                                                ) : (
                                                  <span
                                                    className="gc-msg-attachment"
                                                    key={`link-${linkLabel}-${linkIndex}`}
                                                  >
                                                    <Link2 aria-hidden="true" size={12} /> {linkLabel}
                                                  </span>
                                                ),
                                              )}
                                            </div>
                                          ) : null}
                                        </div>
                                      </div>
                                    </div>
                                  );
                                })
                              ) : (
                                <p className="gc-feed-empty">No messages yet — say hello!</p>
                              )}
                            </div>

                            <div className="gc-composer">
                              <input
                                aria-label={`Message ${chatActiveSpaceName}`}
                                className="gc-composer-input"
                                onChange={(event) => setChatComposerDraft(event.target.value)}
                                onKeyDown={(event) => {
                                  if (event.key === "Enter" && !event.shiftKey) {
                                    event.preventDefault();
                                    void runChatSend();
                                  }
                                }}
                                placeholder={`Message ${chatActiveSpaceName}`}
                                value={chatComposerDraft}
                              />
                              <button
                                aria-label="Send message"
                                className="gc-send"
                                disabled={!chatComposerDraft.trim() || chatSendBusy}
                                onClick={() => void runChatSend()}
                                title="Send"
                                type="button"
                              >
                                <Send aria-hidden="true" size={16} />
                              </button>
                            </div>
                          </>
                        ) : (
                          <div className="gc-empty">
                            <Users aria-hidden="true" size={40} />
                            <h3>Select a conversation</h3>
                            <p>Pick a direct message or space on the left to read the history and reply.</p>
                          </div>
                        )}
                      </div>
                    </div>
                  </section>
                ) : null}
              </div>
            </div>
          </section>
        </div>

        {isPhone && !isPhoneActionDetail ? (
          <PhoneTabBar actionPendingCount={actionPending.length} onSelectTab={handlePhoneTab} phoneTab={phoneTab} />
        ) : null}
      </div>
    );
  }

  const landingSystemBanners = (
    <>
      {accountDeleted && status === "anonymous" && !dismissedBanners.has("account-deleted") ? (
        <DismissibleBanner className="info-banner" onDismiss={() => dismissBanner("account-deleted")}>
          Your GWiz account and data were deleted. You are signed out.
        </DismissibleBanner>
      ) : null}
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