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

