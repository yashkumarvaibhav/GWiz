import {
  buildThreadSelectionItem,
  buildMessageSelectionItem,
  buildCalendarEventSelectionItem,
  buildDriveFileSelectionItem,
} from "./components/panels/selection";
import { WorkspacePanels } from "./components/panels/WorkspacePanels";
import {
  useWorkspacePanels, genericPanelNeedsDriveScope,
  CONTACTS_SCOPE, CONTACTS_READ_SCOPE, CLASSROOM_COURSES_SCOPE, CHAT_SPACES_SCOPE, TASKS_SCOPE,
} from "./components/panels/useWorkspacePanels";
import { useGmailPanel, GmailPanel } from "./components/panels/GmailPanel";
import {
  useCalendarPanel,
  CalendarPanel,
  CALENDAR_HIDDEN_STORAGE_KEY,
} from "./components/panels/CalendarPanel";
import { useDrivePanel, DrivePanel, DRIVE_FULL_SCOPE } from "./components/panels/DrivePanel";
import { flushSync } from "react-dom";
import {
  ChangeEvent,
  CSSProperties,
  FormEvent,
  KeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  UIEvent,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  approveConfirmation,
  cancelConfirmation,
  createSession,
  deleteSession,
  editConfirmation,
  deleteStagedUpload,
  extractDailyLimitResetAt,
  fetchInviteBanner,
  isDailyLimitError,
  stageUpload,
  uploadContentUrl,
  isUploadAvailable,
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
  fetchThreadActions,
} from "./api";
import { GmailCompose } from "./components/GmailCompose";
import { DismissibleBanner } from "./components/DismissibleBanner";
import { AdminInvitesPage } from "./components/invite/AdminInvitesPage";
import { ConnectGoogleScreen } from "./components/invite/ConnectGoogleScreen";
import {
  InviteOnlyGate,
  ResetPasswordScreen,
  SigninScreen,
  SignupStep1Screen,
} from "./components/invite/InviteAuthScreens";
import { InviteStateCard, type InviteStateView } from "./components/invite/InviteStateCard";
import { rememberInviteInviter } from "./components/invite/inviteUtils";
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
import {
  WORKSPACE_SERVICES,
  type PhoneTab,
  type SidebarMode,
  type WorkspaceService,
} from "./components/shell/types";
import { useViewportTier } from "./components/shell/useViewportTier";
import { WorkspaceHeader } from "./components/shell/WorkspaceHeader";
import { useTheme } from "./theme/theme";
import {
  selectDailyLimitReached,
  selectWorkspaceAuthStatus,
  useAuthStore,
} from "./stores/authStore";
import type {
  ChatSessionSummary,
  DriveFileSummary,
  InviteBannerInfo,
  StagedUpload,
  MessageAttachment,
  GmailThreadSummary,
  HealthResponse,
  ResolveConfirmationResponse,
  SessionDetailResponse,
  ViewContext,
  ActionItem,
  ActionDraft,
  ActionScanStatus,
  UpdateActionRequest,
} from "./types";


// Mirror of the server-side per-message attachment caps for instant feedback;
// the POST /messages handler stays the authoritative check.
const MAX_BATCH_FILES = 5;
const MAX_BATCH_BYTES = 100 * 1024 * 1024;

type ScrollTarget = {
  element: Element;
  listenerTarget: Element | Window;
};

const CHAT_BOTTOM_THRESHOLD_PX = 96;

function extractResetTokenFromHash(hash: string): string | null {
  if (!hash.startsWith("#reset=")) {
    return null;
  }
  const raw = hash.slice("#reset=".length).split("&")[0] ?? "";
  try {
    const decoded = decodeURIComponent(raw).trim();
    return decoded || null;
  } catch {
    return raw.trim() || null;
  }
}

function clearResetHashFromUrl(): void {
  if (!window.location.hash.startsWith("#reset=")) {
    return;
  }
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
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
const CLASSROOM_TEACHER_SCOPES = [
  "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
  "https://www.googleapis.com/auth/classroom.rosters.readonly",
  "https://www.googleapis.com/auth/classroom.profile.emails",
  "https://www.googleapis.com/auth/classroom.profile.photos",
];
const CHAT_SCOPES = [
  CHAT_SPACES_SCOPE,
  "https://www.googleapis.com/auth/chat.memberships.readonly",
  "https://www.googleapis.com/auth/chat.messages.readonly",
  "https://www.googleapis.com/auth/chat.messages.create",
];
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


function isRateLimit(error: unknown): boolean {
  if (error instanceof RequestError && error.status === 429) return true;
  return /rate limit|quota|exhausted|hit its limit/i.test(error instanceof Error ? error.message : String(error));
}

export default function App() {
  const [activeSession, setActiveSession] = useState<SessionDetailResponse | null>(null);
  const [activeService, setActiveService] = useState<WorkspaceService>("gmail");

  // --- Actions & Invites tabs ---
  const [sidebarMode, setSidebarMode] = useState<SidebarMode>("chats");
  const [newInviteTriggerNonce, setNewInviteTriggerNonce] = useState(0);
  const [inviteBanner, setInviteBanner] = useState<InviteBannerInfo | null>(null);
  const [anonView, setAnonView] = useState<"landing" | "signup" | "signin">(() =>
    new URLSearchParams(window.location.search).get("signin") === "1" ? "signin" : "landing",
  );
  const [signinPrefill, setSigninPrefill] = useState<{ userId: string; notice: string | null }>({
    userId: "",
    notice: null,
  });
  const [justCreatedUserId, setJustCreatedUserId] = useState<string | null>(null);
  const [connectAuthError, setConnectAuthError] = useState<string | null>(() => {
    const err = new URLSearchParams(window.location.search).get("auth_error");
    return err && err !== "wrong_google_account" ? err : null;
  });
  const [resetToken, setResetToken] = useState<string | null>(() =>
    extractResetTokenFromHash(window.location.hash),
  );
  const [inviteStateView, setInviteStateView] = useState<InviteStateView | null>(() => {
    const params = new URLSearchParams(window.location.search);
    const inviteFlag = params.get("invite");
    if (inviteFlag === "expired") return { kind: "expired" };
    if (inviteFlag === "used") return { kind: "used" };
    if (inviteFlag === "invalid") return { kind: "invalid", reason: "invite" };
    if (params.get("auth_error") === "wrong_google_account") {
      return { kind: "wrong_google_account" };
    }
    return null;
  });
  const [initialInviteFlag] = useState<string | null>(() =>
    new URLSearchParams(window.location.search).get("invite"),
  );
  const [initialAuthErrorFlag] = useState<string | null>(() =>
    new URLSearchParams(window.location.search).get("auth_error"),
  );
  const [actionPending, setActionPending] = useState<ActionItem[]>([]);
  const [actionCompleted, setActionCompleted] = useState<ActionItem[]>([]);
  const [actionScan, setActionScan] = useState<ActionScanStatus>({ status: "idle", found_count: 0 });
  const [actionsLoading, setActionsLoading] = useState(false);
  const [activeActionId, setActiveActionId] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [chatActionThreadContext, setChatActionThreadContext] = useState<{
    actionId: string;
    threadId: string;
    subject: string;
    sender: string | null;
    snippet: string | null;
  } | null>(null);
  const [pendingComposerFocus, setPendingComposerFocus] = useState(false);
  const actionRefreshSeqRef = useRef(0);

  const syncInviteActionsLimit = async (): Promise<boolean> => {
    const auth = useAuthStore.getState();
    if (!auth.inviteOnly) {
      return false;
    }
    const latestUsage = await auth.refreshUsage();
    const exhausted = Boolean(
      latestUsage && latestUsage.limit !== null && (latestUsage.remaining ?? 0) <= 0,
    );
    if (exhausted) {
      setActionScan((current) => ({ ...current, status: "idle", last_error: null }));
    }
    return exhausted;
  };

  const loadActions = async (refreshSeq?: number): Promise<boolean> => {
    const res = await fetchActions();
    if (refreshSeq !== undefined && refreshSeq !== actionRefreshSeqRef.current) return false;
    setActionPending(res.pending);
    setActionCompleted(res.completed);
    if (useAuthStore.getState().inviteOnly && res.scan.status === "error") {
      const latestUsage = await useAuthStore.getState().refreshUsage();
      if (refreshSeq !== undefined && refreshSeq !== actionRefreshSeqRef.current) return false;
      if (latestUsage && latestUsage.limit !== null && (latestUsage.remaining ?? 0) <= 0) {
        setActionScan({ ...res.scan, status: "idle", last_error: null });
        return true;
      }
    }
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
      if (useAuthStore.getState().inviteOnly) {
        await syncInviteActionsLimit();
      }
    } catch (err) {
      if (refreshSeq === actionRefreshSeqRef.current) {
        if (isDailyLimitError(err)) {
          useAuthStore.getState().markDailyLimitReached(extractDailyLimitResetAt(err));
          setActionScan((current) => ({ ...current, status: "idle", last_error: null }));
          return;
        }
        const exhausted = await syncInviteActionsLimit();
        if (refreshSeq !== actionRefreshSeqRef.current || exhausted) return;
        if (err instanceof RequestError && err.code === "account_disabled") {
          setInviteStateView({ kind: "access_ended" });
          return;
        }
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
      if (useAuthStore.getState().inviteOnly) {
        void useAuthStore.getState().refreshUsage();
      }
      await loadActions();
      return updated.ai_draft ?? updated.draft?.body ?? null;
    } catch (err) {
      if (isDailyLimitError(err)) {
        useAuthStore.getState().markDailyLimitReached(extractDailyLimitResetAt(err));
        return null;
      }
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
          execErr instanceof RequestError && execErr.status >= 400 && execErr.status < 500
            ? "failed"
            : "unknown";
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

  const user = useAuthStore((state) => state.user);
  const workspaceStatus = useAuthStore(selectWorkspaceAuthStatus);

  useEffect(() => {
    if (sidebarMode === "actions" && workspaceStatus === "authenticated") {
      void refreshActions();
      return () => {
        actionRefreshSeqRef.current += 1;
      };
    }
    actionRefreshSeqRef.current += 1;
    setActionsLoading(false);
    // Load when entering Actions; refreshActions reads current state via setters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sidebarMode, workspaceStatus]);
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
    threadActions,
    setThreadActions,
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
      if (useAuthStore.getState().inviteOnly) {
        void useAuthStore.getState().refreshUsage();
      }
      await refreshThreadActions();
      return updated.ai_draft ?? updated.draft?.body ?? null;
    } catch (err) {
      if (isDailyLimitError(err)) {
        useAuthStore.getState().markDailyLimitReached(extractDailyLimitResetAt(err));
        return null;
      }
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
          execErr instanceof RequestError && execErr.status >= 400 && execErr.status < 500
            ? "failed"
            : "unknown";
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
  const creatingSession = useRef(false);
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
    rateLimited: boolean;
    retryPrompt?: string;
  } | null>(null);
  const [chatWorkingPrompt, setChatWorkingPrompt] = useState("");
  const [dismissedContextKey, setDismissedContextKey] = useState<string | null>(null);
  const [uncertainResultChip, setUncertainResultChip] = useState<Pick<
    ResultChipInfo,
    "text" | "actionLabel" | "actionTarget"
  > | null>(null);
  const [inlineTlxOffer, setInlineTlxOffer] = useState<{ sessionId: string; taskId: string } | null>(null);
  const [isOffline, setIsOffline] = useState<boolean>(
    typeof navigator !== "undefined" ? !navigator.onLine : false,
  );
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
  const inviteOnly = useAuthStore((state) => state.inviteOnly);
  const configLoaded = useAuthStore((state) => state.configLoaded);
  const isOperator = useAuthStore((state) => state.isOperator);
  const accountDisabled = useAuthStore((state) => state.accountDisabled);
  const usage = useAuthStore((state) => state.usage);
  const refreshUsage = useAuthStore((state) => state.refreshUsage);
  const markDailyLimitReached = useAuthStore((state) => state.markDailyLimitReached);
  const dailyLimitReached = useAuthStore(selectDailyLimitReached);
  const [servicePaneWidth, setServicePaneWidth] = useState(520);
  const [servicePaneCollapsed, setServicePaneCollapsed] = useState(false);
  const resizeCleanupRef = useRef<(() => void) | null>(null);
  const calendar = useCalendarPanel({
    activeService,
    formatWorkspaceError,
    compact: viewportTier === "phone" || viewportTier === "tablet",
    pending: activeSession?.pending_confirmation,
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
  const panels = useWorkspacePanels(activeService, workspaceStatus, grantedScopes, formatWorkspaceError);
  const { activeGenericPanelService } = panels;

  // Chat-actions (···) menu: close on outside click / Escape, with listeners attached
  // only while the menu is open (avoid leaking document listeners).
  // Clear one-time redirect parameters on first render.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (
      params.has("login") ||
      params.has("auth_error") ||
      params.has("account_deleted") ||
      params.has("invite") ||
      params.has("signin")
    ) {
      params.delete("login");
      params.delete("auth_error");
      params.delete("account_deleted");
      params.delete("invite");
      params.delete("signin");
      const newSearch = params.toString();
      window.history.replaceState(
        null,
        "",
        newSearch ? `${window.location.pathname}?${newSearch}` : window.location.pathname,
      );
    }
  }, []);

  useEffect(() => {
    const handleHashChange = () => {
      const nextToken = extractResetTokenFromHash(window.location.hash);
      if (nextToken) {
        setResetToken(nextToken);
        setInviteStateView(null);
      }
    };
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  useEffect(() => {
    if (!configLoaded || !inviteOnly || status !== "anonymous") {
      return undefined;
    }
    if (
      initialInviteFlag === "used" ||
      initialInviteFlag === "expired" ||
      initialInviteFlag === "invalid"
    ) {
      return undefined;
    }
    let isDisposed = false;
    void fetchInviteBanner()
      .then((info) => {
        if (isDisposed) return;
        setInviteBanner(info);
        if (info?.inviter) {
          rememberInviteInviter(info.inviter);
        }
      })
      .catch(() => {
        if (!isDisposed) {
          setInviteBanner(null);
        }
      });
    return () => {
      isDisposed = true;
    };
  }, [configLoaded, initialInviteFlag, inviteOnly, status]);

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
        (candidate &&
        candidate.isConnected &&
        candidate !== document.body &&
        candidate !== document.documentElement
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
      if (document.querySelector(".gmail-compose-card, .cal-dialog, .cal-popover, .dr-preview-overlay, .dr-dialog, dialog[open]")) return;
      if (event.key === "Escape" && document.querySelector(".pb-preview")) return;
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
      if (document.querySelector("dialog[open]")) return;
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
  const greetingTime =
    greetingHour < 12 ? "Good morning" : greetingHour < 18 ? "Good afternoon" : "Good evening";
  const greetingName = (user?.name ?? "").trim().split(/\s+/)[0];
  const greeting = greetingName ? `${greetingTime}, ${greetingName}` : greetingTime;

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!configLoaded || status === "loading") {
      return;
    }
    let isDisposed = false;

    if (workspaceStatus !== "authenticated") {
      setHealth(null);
    }

    void (async () => {
      try {
        if (workspaceStatus === "authenticated") {
          const details = await fetchSystemHealth();
          if (!isDisposed) {
            setHealth(details);
          }
        } else if (!inviteOnly && status !== "authenticated") {
          const signInAvailable = await fetchGoogleSignInAvailable();
          if (!isDisposed) {
            setOauthConfigured(signInAvailable);
          }
        }
        if (!isDisposed) {
          setHealthError(null);
        }
      } catch (err) {
        if (!isDisposed) {
          if (err instanceof RequestError && err.code === "account_disabled") {
            setInviteStateView({ kind: "access_ended" });
            return;
          }
          setHealthError("Unable to reach the backend.");
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [configLoaded, inviteOnly, status, workspaceStatus, workspaceUserId]);

  useEffect(() => {
    let isDisposed = false;

    if (workspaceStatus !== "authenticated") {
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
      } catch (err) {
        if (!isDisposed) {
          if (err instanceof RequestError && err.code === "account_disabled") {
            setInviteStateView({ kind: "access_ended" });
            return;
          }
          setChatError("Unable to load chat sessions.");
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
  }, [workspaceStatus]);

  useEffect(() => {
    if (workspaceStatus !== "authenticated") {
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
        } catch {
          setChatError("Unable to open the selected conversation.");
        } finally {
          setChatBootstrapping(false);
        }
      })();
    };

    window.addEventListener("popstate", handlePopState);
    return () => {
      window.removeEventListener("popstate", handlePopState);
    };
  }, [activeSession?.session.id, sessions, workspaceStatus]);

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

  const pendingConfirmation = activeSession?.pending_confirmation ?? null;
  const hasPendingConfirmation = Boolean(pendingConfirmation);
  const confirmationEditableFields = pendingConfirmation?.preview.editable_fields ?? [];
  const isEditableConfirmation = confirmationEditableFields.length > 0;
  const confirmationSupportsRecipients = confirmationEditableFields.includes("to");
  const confirmationSupportsSubject = confirmationEditableFields.includes("subject");
  const confirmationSupportsBody = confirmationEditableFields.includes("body");
  const confirmationRecipients = splitRecipients(confirmationDraft.to);
  const confirmationRequiresBody =
    confirmationSupportsBody && Boolean(pendingConfirmation?.preview.kind.startsWith("gmail"));
  const confirmationCanSubmit = !isEditableConfirmation || (
    (!confirmationSupportsRecipients || confirmationRecipients.length > 0) &&
    (!confirmationSupportsSubject || confirmationDraft.subject.trim().length > 0) &&
    (!confirmationRequiresBody || confirmationDraft.body.trim().length > 0)
  );

  useEffect(() => {
    setConfirmationDraft(buildConfirmationDraft(pendingConfirmation?.preview));
    setDestructiveConfirmed(false);
  }, [pendingConfirmation?.id, pendingConfirmation?.preview]);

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
  }, [activeSession?.session.id, activeSession?.messages.length, chatBusy, hasPendingConfirmation]);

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

  const banner = !inviteOnly && initialAuthErrorFlag
    ? "Google sign-in could not be completed. Please try again."
    : "";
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
    } catch {
      setChatError("Unable to rename the conversation.");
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
    } catch {
      setChatError("Unable to delete the conversation.");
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
    } catch {
      setChatError("Unable to open the selected conversation.");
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
    } catch {
      setChatError("Unable to rename the conversation.");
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
    } catch {
      setChatError("Unable to delete the conversation.");
    }
  };

  const startNewSession = async (options?: { preserveActionContext?: boolean }) => {
    creatingSession.current = true;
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
      // Commit the new active session before another click can see the old messages.
      flushSync(() => activateSession(detail));
      setChatError(null);
    } catch {
      setChatError("Unable to start a new conversation.");
    } finally {
      creatingSession.current = false;
      setChatBootstrapping(false);
    }
  };

  const handleNewChat = () => {
    setSidebarMode("chats");
    if (viewportTier === "phone") setPhoneTab("chat");

    if (creatingSession.current || chatBootstrapping) return;
    // A failed startup can still be recovered by starting a conversation.
    if (activeSession ? activeSession.messages.length === 0 : !chatError) return;
    void startNewSession();
  };

  const askInChatFromAction = async (item: ActionItem) => {
    const contextSubject =
      typeof item.context?.subject === "string" && item.context.subject.trim()
        ? item.context.subject.trim()
        : null;
    const draftSubject = item.draft?.subject?.replace(/^re:\s*/i, "").trim() || null;
    const subject = contextSubject ?? draftSubject ?? item.title;
    const sender =
      typeof item.context?.sender === "string" && item.context.sender.trim()
        ? item.context.sender.trim()
        : null;
    const snippet =
      typeof item.context?.snippet === "string" && item.context.snippet.trim()
        ? item.context.snippet.trim()
        : null;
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

    if (panels.contextChip) return panels.contextChip;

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
      const calLabel = whenShort
        ? `${activeCalendarEvent.title} · ${whenShort}`
        : activeCalendarEvent.title;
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
          .map((id) => driveFiles.find((candidate) => candidate.id === id) ?? (activeDriveFile?.id === id ? activeDriveFile : undefined))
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
          label: threads.length === 1 ? (threads[0].subject || "Selected email thread") : `${threads.length} Gmail threads`,
          dismissLabel: "Dismiss Gmail selection context",
          clearKind: "selection",
        };
      }
    }
    if (activeThread) {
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
    if (panels.viewContext) return panels.viewContext;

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
    if (activeThread) return { active_service: "gmail", selection: [buildThreadSelectionItem(activeThread, activeThread)] };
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
    } catch {
      setChatError("Could not stage the attachment.");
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


  const activeServiceLabel = WORKSPACE_SERVICES.find((service) => service.id === activeService)?.label ?? "Workspace";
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
  const needsScopeReconnect = reconnectRequiredFor === workspaceUserId
    || (recommendedScopes.length > 0 && grantedScopes.some((scope) => !isScopeGranted(scope, recommendedScopes)));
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
  const activeServiceScopeNotice = activeService === "gmail"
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
        : activeService === "classroom"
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
                scopes: CHAT_SCOPES,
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
    } catch {
      setChatError("Unable to start the Google access upgrade.");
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
      const response = await postSessionMessage(
        sessionId,
        trimmedText,
        buildViewContext(),
        abortController.signal,
      );
      if (useAuthStore.getState().inviteOnly) {
        void refreshUsage();
      }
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
      if (
        response.tool_calls.length > 0 &&
        !response.pending_confirmation &&
        !assistantMeta?._planner_clarification
      ) {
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
      if (isDailyLimitError(requestError)) {
        markDailyLimitReached(extractDailyLimitResetAt(requestError));
        return;
      }
      if (requestError instanceof RequestError && requestError.code === "account_disabled") {
        setInviteStateView({ kind: "access_ended" });
        return;
      }
      const busyErr = isAiBusyError(requestError);
      setChatBusyNotice({
        isBusyError: busyErr,
        rateLimited: isRateLimit(requestError),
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
      const response = await submitClarificationAnswer(
        sessionId,
        clarificationId,
        answer,
        abortController.signal,
      );
      if (useAuthStore.getState().inviteOnly) {
        void refreshUsage();
      }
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
      const assistantMeta = parseMessageMetadata(response.assistant_message.metadata_json);
      if (
        response.tool_calls.length > 0 &&
        !response.pending_confirmation &&
        !assistantMeta?._planner_clarification
      ) {
        setInlineTlxOffer({
          sessionId: response.session.id,
          taskId: `turn:${response.assistant_message.id}`,
        });
      }
    } catch (requestError) {
      if (requestError instanceof DOMException && requestError.name === "AbortError") {
        return;
      }
      if (isDailyLimitError(requestError)) {
        markDailyLimitReached(extractDailyLimitResetAt(requestError));
        return;
      }
      if (requestError instanceof RequestError && requestError.code === "account_disabled") {
        setInviteStateView({ kind: "access_ended" });
        return;
      }
      const message = requestError instanceof Error
        ? requestError.message
        : "Unable to submit the answer.";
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
      if (useAuthStore.getState().inviteOnly) {
        void refreshUsage();
      }
    } catch (requestError) {
      if (isDailyLimitError(requestError)) {
        markDailyLimitReached(extractDailyLimitResetAt(requestError));
        return;
      }
      if (requestError instanceof RequestError && requestError.code === "account_disabled") {
        setInviteStateView({ kind: "access_ended" });
        return;
      }
      if (action !== "cancel") {
        const isServerOrNetwork =
          !(requestError instanceof RequestError) || requestError.status >= 500;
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
      setChatBusyNotice({ isBusyError: busyErr, rateLimited: isRateLimit(requestError) });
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
    if (workspaceStatus !== "authenticated" || sessionsLoadingMore || !sessionsHasMore) {
      return;
    }

    setSessionsLoadingMore(true);
    try {
      const nextPage = await fetchSessions(SESSION_PAGE_SIZE, sessions.length);
      setSessions((currentSessions) => mergeSessionPages(currentSessions, nextPage));
      setSessionsHasMore(nextPage.length === SESSION_PAGE_SIZE);
    } catch {
      setChatError("Unable to load older conversations.");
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



  const resolvedStateView: InviteStateView | null =
    inviteStateView?.kind === "wrong_google_account"
      ? {
          ...inviteStateView,
          email: inviteStateView.email ?? (user?.email || null),
          isConnected:
            inviteStateView.isConnected ??
            Boolean(inviteOnly && (usage ? usage.connected : Boolean(user?.email))),
        }
      : inviteStateView ?? (inviteOnly && accountDisabled ? { kind: "access_ended" } : null);

  if (configLoaded && inviteOnly) {
    if (resolvedStateView) {
      return (
        <InviteStateCard
          onAccountDeleted={() => {
            try {
              localStorage.removeItem(CALENDAR_HIDDEN_STORAGE_KEY);
            } catch {
              // Browser storage can be disabled.
            }
            window.location.replace("/?account_deleted=1");
          }}
          onBackToApp={() => {
            setInviteStateView(null);
            setConnectAuthError(null);
          }}
          onChooseGoogleAccount={startGoogleLogin}
          onGoHome={() => {
            setInviteStateView(null);
            setConnectAuthError(null);
            setAnonView("landing");
          }}
          onGoSignIn={() => {
            setInviteStateView(null);
            setConnectAuthError(null);
            setAnonView("signin");
          }}
          onSignOut={async () => {
            await signOut();
            setJustCreatedUserId(null);
            setInviteStateView(null);
            setConnectAuthError(null);
            setAnonView("landing");
          }}
          state={resolvedStateView}
        />
      );
    }

    if (resetToken) {
      return (
        <ResetPasswordScreen
          onGoHome={() => {
            clearResetHashFromUrl();
            setResetToken(null);
            setAnonView("landing");
          }}
          onGoSignIn={(nextUserId, notice) => {
            clearResetHashFromUrl();
            setResetToken(null);
            setSigninPrefill({
              userId: nextUserId ?? "",
              notice: notice ?? null,
            });
            setAnonView("signin");
            if (status === "authenticated") {
              void signOut();
            }
          }}
          onInvalidLink={() => {
            clearResetHashFromUrl();
            setResetToken(null);
            setInviteStateView({ kind: "invalid", reason: "reset" });
          }}
          token={resetToken}
        />
      );
    }

    const needsGoogleConnect =
      status === "authenticated" &&
      Boolean(usage ? !usage.connected : !user?.email);

    if (status === "authenticated" && user && needsGoogleConnect) {
      return (
        <ConnectGoogleScreen
          authError={connectAuthError}
          inviter={inviteBanner?.inviter ?? null}
          justCreated={Boolean(justCreatedUserId)}
          onSignOut={async () => {
            await signOut();
            setJustCreatedUserId(null);
            setConnectAuthError(null);
            setAnonView("landing");
          }}
          userId={usage?.user_id || justCreatedUserId || user.id}
        />
      );
    }
  }

  if (status === "authenticated" && user) {
    const isPhone = viewportTier === "phone";
    const isTablet = viewportTier === "tablet";
    const isLaptop = viewportTier === "laptop";
    const isDesktop = viewportTier === "desktop";
    const effectiveMode: SidebarMode =
      sidebarMode === "invites" && inviteOnly && isOperator
        ? "invites"
        : isPhone
          ? (phoneTab === "actions" ? "actions" : "chats")
          : sidebarMode;
    const isPhoneActionDetail = isPhone && effectiveMode === "actions" && Boolean(activeActionId && activeAction);
    const hasMessages = Boolean(activeSession && activeSession.messages.length > 0);
    const workspaceVisible =
      effectiveMode === "chats" &&
      (isPhone ? phoneTab === "workspace" : isTablet ? tabletSheetOpen : !servicePaneCollapsed);
    const showChatHeaderWorkspaceBtn =
      effectiveMode === "chats" && (isTablet ? !tabletSheetOpen : servicePaneCollapsed);

    const openWorkspace = () => {
      if (isPhone) {
        setPhoneTab("workspace");
      } else if (isTablet) {
        const activeEl = document.activeElement;
        sheetReturnFocusRef.current =
          activeEl instanceof HTMLElement &&
          activeEl !== document.body &&
          activeEl !== document.documentElement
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

    const handleSelectMode = (mode: SidebarMode) => {
      setSidebarMode(mode);
      if (mode !== "chats") {
        setTabletSheetOpen(false);
      }
      if (isPhone && mode !== "invites") {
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
      inviteOnly,
      showInvitesNav: inviteOnly && isOperator,
      usage,
      themePreference,
      resolvedTheme,
      onSelectTheme: setTheme,
      onSelectMode: handleSelectMode,
      onSessionSearchChange: setSessionSearch,
      onNewChat: handleNewChat,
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
      !dismissedBanners.has(`active-scope:${activeService}`)
    ) {
      chatNoticesList.push({
        id: `active-scope:${activeService}`,
        variant: "permission",
        service: activeService,
        title: activeServiceScopeNotice.title,
        detail: activeServiceScopeNotice.detail,
        actionLabel: activeServiceScopeNotice.buttonLabel,
        actionBusy: scopeUpgradeBusy,
        onAction: () => void requestServiceScopeUpgrade(activeServiceScopeNotice.scopes),
        dismissLabel: `Dismiss ${activeServiceLabel} access notice`,
        onDismiss: () => dismissBanner(`active-scope:${activeService}`),
      });
    }
    if (
      activeService === "classroom" &&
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
      const busyCopyMatchesRate = chatBusyNotice?.rateLimited ?? isRateLimit(chatError);
      chatNoticesList.push({
        id: "chat-error",
        variant: isBusy ? "busy" : "error",
        title: isBusy ? "AI service is busy right now" : undefined,
        detail:
          isBusy && busyCopyMatchesRate
            ? "The model hit its rate limit. Wait a few seconds and try again."
            : chatError,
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

    const panelNotice = workspaceVisible && (activeGenericPanelService || activeService === "classroom")
      ? chatNoticesList.find(item => item.service === activeService)
      : undefined;
    const chatNotices = chatNoticesList.filter(item => item !== panelNotice);
    const chatNoticeStack = chatNotices.length ? (
      <div className="gw-chat-notices">
        {chatNotices.map((notice) => (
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

    const workingCardNode = chatBusy && !pendingConfirmation ? (
      <ChatWorkingCard
        activeService={activeService}
        contextChip={contextChip}
        onStop={stopChatTurn}
        promptText={chatWorkingPrompt}
      />
    ) : null;

    const buildComposer = (variant: "empty" | "conversation") => (
      <ChatComposer
        aiRemaining={usage?.remaining ?? null}
        aiUsed={usage?.used ?? null}
        attachments={composerAttachments}
        blockedByApproval={Boolean(pendingConfirmation)}
        chatBusy={chatBusy}
        composerRef={composerRef}
        contextChip={contextChip}
        dailyLimit={usage?.limit ?? null}
        dailyLimitReached={dailyLimitReached}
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
        return Math.min(
          maxServiceWidth,
          Math.max(minServiceWidth, startWidth + (startX - clientX)),
        );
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
          theme={themePreference}
          onTheme={setTheme}
          name={user?.name ?? ""}
          email={user?.email ?? ""}
          userId={usage?.user_id ?? user?.id}
          inviteOnly={inviteOnly}
          onReconnect={() => startScopeUpgrade(recommendedScopes)}
          onSignOut={signOut}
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
                Workspace data shown for Gmail threads, Calendar events, and Drive files is canned. Disable <code>WORKSPACE_DEMO_MODE</code> in the backend <code>.env</code> to see real data.
              </span>
            </div>
          ) : null}
          {inviteOnly && connectAuthError ? (
            <DismissibleBanner className="error-banner" onDismiss={() => setConnectAuthError(null)}>
              {connectAuthError === "google_account_used"
                ? "That Google account is already linked to another GWiz account."
                : connectAuthError === "access_denied"
                  ? "Google access was not granted."
                  : "Google connection could not be completed. Please try again."}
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
          {gwsUnavailable && !dismissedBanners.has("gws-unavailable") ? (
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
          {!inChatView && effectiveMode !== "invites" && workspaceScopeNotice && !dismissedBanners.has(workspaceScopeBannerKey) ? (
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
          {!activeGenericPanelService && activeService !== "classroom" && effectiveMode !== "invites" && !inChatView && !needsScopeReconnect && activeServiceScopeNotice && !dismissedBanners.has(`active-scope:${activeService}`) ? (
            <DismissibleBanner
              className={`info-banner scope-upgrade-banner ${activeServiceScopeNotice.tone === "advisory" ? "advisory" : "missing"}`}
              onDismiss={() => dismissBanner(`active-scope:${activeService}`)}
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
        </div>

        {isPhone && !isPhoneActionDetail ? (
          <PhoneTopBar
            actionRefreshing={actionsLoading || actionScan.status === "running"}
            activeActionTitle={activeActionId && activeAction ? activeAction.title : null}
            activeService={activeService}
            activeServiceLabel={activeServiceLabel}
            chatTitle={activeSession?.session.title ?? "Conversation"}
            hasMessages={hasMessages}
            inviteOnly={inviteOnly}
            onBackFromAction={() => setActiveActionId(null)}
            onFocusGmailSearch={() => {
              if (activeThread) {
                gmail.closeGmailThread();
                requestAnimationFrame(() => gmailSearchInputRef.current?.focus());
                return;
              }
              const input = gmailSearchInputRef.current;
              if (input) {
                input.scrollIntoView({ block: "nearest" });
                input.focus();
              }
            }}
            onNewChat={handleNewChat}
            onNewInvite={() => setNewInviteTriggerNonce((current) => current + 1)}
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
            sidebarMode={effectiveMode}
            themePreference={themePreference}
            usage={usage}
            user={user}
          />
        ) : null}

        {isPhone && effectiveMode === "chats" && phoneTab === "workspace" ? (
          <PhoneAppChips
            activeService={activeService}
            onSelectService={setActiveService}
          />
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

          {effectiveMode === "invites" ? (
            <AdminInvitesPage
              dailyLimit={usage?.limit ?? 30}
              newInviteTriggerNonce={newInviteTriggerNonce}
            />
          ) : null}

          {effectiveMode === "actions" ? (
            <div className="gw-actions-shell">
              {isPhone && activeActionId && activeAction ? (
                <ActionDetailPane
                  key={activeAction.id}
                  item={activeAction}
                  busy={actionBusy}
                  dailyLimitReached={dailyLimitReached}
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
                    inviteOnly={inviteOnly}
                    dailyLimitReached={dailyLimitReached}
                    dailyLimit={usage?.limit ?? null}
                    onSelect={setActiveActionId}
                    onRefresh={() => void refreshActions()}
                    onClearDigest={(id) => void patchAction(id, { status: "completed", completion_reason: "read" })}
                  />
                  {!isPhone ? (
                    <ActionDetailPane
                      key={activeAction?.id ?? "none"}
                      item={activeAction}
                      busy={actionBusy}
                      dailyLimitReached={dailyLimitReached}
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
                      dailyLimitReached={dailyLimitReached}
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
            <div
              aria-hidden="true"
              className="gw-scrim"
              onClick={() => setTabletSheetOpen(false)}
            />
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
              <div
                className="service-grid single-shell"
                style={serviceGridStyle}
              >
                  {activeService === "gmail" ? (
                    <GmailPanel
                      actions={{ threadActions, actionBusy, barUpdate, barRefine, barExecute }}
                      model={gmail}
                    />
                  ) : activeService === "calendar" ? (
                    <CalendarPanel
                      onAsk={(date) => {
                        const prompt = `What does my calendar look like on ${date.toLocaleDateString([], { dateStyle: "full" })}?`;
                        setDraft((current) => [current, prompt].filter(Boolean).join("\n"));
                        setTabletSheetOpen(false);
                        setPhoneTab("chat");
                        setPendingComposerFocus(true);
                      }}
                      canEditCalendar={canEditCalendar}
                      model={calendar}
                    />
                  ) : activeService === "drive" ? (
                    <DrivePanel
                      onAsk={() => {
                        setChatActionThreadContext(null);
                        setDismissedContextKey(null);
                        setPhoneTab("chat");
                        setTabletSheetOpen(false);
                        setPendingComposerFocus(true);
                      }}
                      model={drive}
                    />
                  ) : (
                    <WorkspacePanels
                      model={panels}
                      service={activeService}
                      notice={panelNotice}
                      onAsk={(prompt) => {
                        setChatActionThreadContext(null);
                        setDismissedContextKey(null);
                        setPhoneTab("chat");
                        setTabletSheetOpen(false);
                        setPendingComposerFocus(true);
                        setDraft(current => current || prompt);
                      }}
                    />
                  )}
                </div>
              </div>
          </section>
        </div>

        {isPhone && !isPhoneActionDetail ? (
          <PhoneTabBar
            actionPendingCount={actionPending.length}
            onSelectTab={handlePhoneTab}
            phoneTab={effectiveMode === "invites" ? null : phoneTab}
          />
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

  if (!configLoaded) {
    return (
      <div className="inv-page">
        <div className="loading-state">
          <div className="loading-line" />
          <div className="loading-line short" />
          <div className="loading-line" />
        </div>
      </div>
    );
  }

  if (inviteOnly) {
    if (anonView === "signup") {
      if (inviteBanner) {
        return (
          <SignupStep1Screen
            inviteInfo={inviteBanner}
            onGoHome={() => setAnonView("landing")}
            onGoSignIn={() => {
              setSigninPrefill({ userId: "", notice: null });
              setAnonView("signin");
            }}
            onInviteExpired={() => {
              setInviteBanner(null);
              setAnonView("landing");
              setInviteStateView({ kind: "expired" });
            }}
            onSignedUp={(uid) => {
              setJustCreatedUserId(uid);
              setAnonView("landing");
              void refresh();
            }}
          />
        );
      }
      return (
        <InviteOnlyGate
          theme={resolvedTheme}
          onToggleTheme={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
          onGoHome={() => setAnonView("landing")}
          onGoSignIn={() => {
            setSigninPrefill({ userId: "", notice: null });
            setAnonView("signin");
          }}
        />
      );
    }

    if (anonView === "signin") {
      return (
        <SigninScreen
          theme={resolvedTheme}
          onToggleTheme={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
          initialUserId={signinPrefill.userId}
          notice={signinPrefill.notice}
          onGoHome={() => setAnonView("landing")}
          onGoSignUp={() => setAnonView("signup")}
          onLocked={(uid, retryAt) => setInviteStateView({ kind: "locked", userId: uid, retryAt })}
          onSignedIn={(res) => {
            if (res.disabled) {
              setInviteStateView({ kind: "access_ended" });
              return;
            }
            setJustCreatedUserId(null);
            setSigninPrefill({ userId: "", notice: null });
            setAnonView("landing");
            void refresh();
          }}
        />
      );
    }

    return (
      <LandingPage
        authStatusLabel={authStatusLabel}
        inviteInfo={inviteBanner}
        inviteOnly={true}
        oauthConfigured={oauthConfigured}
        onInviteSignIn={() => {
          setSigninPrefill({ userId: "", notice: null });
          setAnonView("signin");
        }}
        onInviteSignUp={() => setAnonView("signup")}
        onSignIn={() => setAnonView("signin")}
        status={status}
        systemBanners={landingSystemBanners}
      />
    );
  }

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
