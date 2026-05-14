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


