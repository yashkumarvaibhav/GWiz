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

