import { useEffect, useRef, useState } from "react";
import DOMPurify from "dompurify";
import {
  Archive,
  ArrowLeft,
  Ban,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  Forward,
  Image,
  Inbox,
  Layers,
  Mail,
  MailOpen,
  Paperclip,
  Pencil,
  Reply,
  RotateCw,
  Search,
  Send,
  Sparkles,
  Star,
  Tag,
  Trash2,
  X,
} from "lucide-react";

import {
  extractDailyLimitResetAt,
  fetchGmailInsight,
  fetchThreadActions,
  fetchGmailThread,
  fetchGmailThreads,
  gmailAttachmentUrl,
  isDailyLimitError,
  modifyGmailThread,
  trashGmailThread,
} from "../../api";
import { type GmailComposeDraft } from "../GmailCompose";
import { ActionDetailPane } from "../actions/ActionDetailPane";
import { GmailInsightBar } from "../actions/GmailInsightBar";
import { ChatNotice } from "../chat/ChatNotice";
import { type WorkspaceService } from "../shell/types";
import {
  selectDailyLimitReached,
  selectWorkspaceAuthStatus,
  useAuthStore,
} from "../../stores/authStore";
import type {
  GmailAttachment,
  GmailThreadDetail,
  GmailThreadSummary,
  ActionItem,
  ActionDraft,
  GmailInsight,
  UpdateActionRequest,
} from "../../types";
import { truncateText, formatDriveFileSize } from "./format";

function formatGmailTimestamp(value: string | null | undefined, mode: "list" | "detail" = "list"): string {
  if (!value) {
    return "";
  }

  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return value;
  }

  return timestamp.toLocaleString(
    [],
    mode === "list"
      ? {
          month: "short",
          day: "numeric",
        }
      : {
          month: "short",
          day: "numeric",
          hour: "numeric",
          minute: "2-digit",
        },
  );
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

const GMAIL_PAGE_SIZE = 50;
const GMAIL_MAILBOXES = [
  { labelId: "INBOX", label: "Inbox" },
  { labelId: "STARRED", label: "Starred" },
  { labelId: "SENT", label: "Sent" },
  { labelId: "DRAFT", label: "Drafts" },
  { labelId: "IMPORTANT", label: "Important" },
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
    return timestamp.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }).toLowerCase();
  }
  if (timestamp.getFullYear() === now.getFullYear()) {
    return timestamp.toLocaleDateString([], { month: "short", day: "numeric" });
  }
  return timestamp.toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" });
}

export function useGmailPanel({
  activeService,
  formatWorkspaceError,
  setChatActionThreadContext,
}: {
  activeService: WorkspaceService;
  formatWorkspaceError: (error: unknown, fallback: string) => string | null;
  setChatActionThreadContext: (value: null) => void;
}) {
  const status = useAuthStore(selectWorkspaceAuthStatus);
  const [activeThread, setActiveThread] = useState<GmailThreadDetail | null>(null);
  const [gmailInsight, setGmailInsight] = useState<GmailInsight | null>(null);
  const [gmailInsightLoading, setGmailInsightLoading] = useState(false);
  const [threadActions, setThreadActions] = useState<ActionItem[]>([]);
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
        if (useAuthStore.getState().inviteOnly) {
          void useAuthStore.getState().refreshUsage();
        }
      })
      .catch((err) => {
        if (!cancelled) setGmailInsight(null);
        if (isDailyLimitError(err)) {
          useAuthStore.getState().markDailyLimitReached(extractDailyLimitResetAt(err));
        }
      })
      .finally(() => {
        if (!cancelled) setGmailInsightLoading(false);
      });
    fetchThreadActions(threadId)
      .then((items) => {
        if (!cancelled) setThreadActions(items);
        if (useAuthStore.getState().inviteOnly) {
          void useAuthStore.getState().refreshUsage();
        }
      })
      .catch((err) => {
        if (!cancelled) setThreadActions([]);
        if (isDailyLimitError(err)) {
          useAuthStore.getState().markDailyLimitReached(extractDailyLimitResetAt(err));
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeThread?.id]);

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
  // Gmail compose card (docked bottom-right, like Gmail). The nonce keys the
  // component so reopening always starts from the given prefill.
  const [composeDraft, setComposeDraft] = useState<GmailComposeDraft | null>(null);
  const [composeNonce, setComposeNonce] = useState(0);
  const [gmailSnackbar, setGmailSnackbar] = useState<string | null>(null);
  const [gmailActionBusy, setGmailActionBusy] = useState(false);
  const [selectedMessageId, setSelectedMessageId] = useState<string | null>(null);
  const [selectedThreadIds, setSelectedThreadIds] = useState<string[]>([]);
  const [threadLoading, setThreadLoading] = useState(false);
  const [threadMetaExpanded, setThreadMetaExpanded] = useState(false);
  const [expandedMessageIds, setExpandedMessageIds] = useState<string[]>([]);
  const gmailSearchInputRef = useRef<HTMLInputElement | null>(null);
  const threadOpenSeqRef = useRef(0);
  // Stale-while-revalidate plumbing for the Gmail panel: keep the visible
  // rows while a same-mailbox fetch runs, force ?refresh=1 only from the
  // Refresh button, and serve recently opened threads from memory.
  const gmailListKeyRef = useRef("");
  const gmailForceRefreshRef = useRef(false);
  const gmailThreadCacheRef = useRef(new Map<string, { detail: GmailThreadDetail; fetchedAt: number }>());
  // Gmail-style snackbar auto-dismiss ("Message sent", "2 conversations archived", …).
  useEffect(() => {
    if (!gmailSnackbar) {
      return undefined;
    }
    const timer = setTimeout(() => setGmailSnackbar(null), 4000);
    return () => clearTimeout(timer);
  }, [gmailSnackbar]);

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
          setGmailError(formatWorkspaceError(requestError, "Unable to load Gmail threads."));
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
  }, [
    activeService,
    gmailCurrentPageToken,
    gmailLabelId,
    gmailRefreshNonce,
    gmailSearchQuery,
    status,
    formatWorkspaceError,
  ]);

  const showThreadDetail = (detail: GmailThreadDetail) => {
    setChatActionThreadContext(null);
    setSelectedThreadIds([]);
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
        setGmailError(formatWorkspaceError(requestError, "Unable to mark the conversation as read."));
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
      setGmailError(formatWorkspaceError(requestError, "Unable to open the selected Gmail thread."));
    } finally {
      if (threadOpenSeqRef.current === requestSeq) {
        setThreadLoading(false);
      }
    }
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
    setGmailSnackbar(null);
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
        references: [lastMessage.references, lastMessage.rfc_message_id].filter(Boolean).join(" ") || null,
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
      setGmailThreads((rows) => rows.map((row) => (row.id === thread.id ? { ...row, starred: thread.starred } : row)));
      setGmailError(formatWorkspaceError(requestError, "Unable to update the star."));
    }
  };

  const runGmailThreadAction = async (threadIds: string[], action: "archive" | "trash" | "read" | "unread") => {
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
      setGmailError(formatWorkspaceError(requestError, "Unable to update the conversation."));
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
    setChatActionThreadContext(null);
    setSelectedMessageId(null);
    setSelectedThreadIds((currentIds) =>
      currentIds.includes(threadId) ? currentIds.filter((id) => id !== threadId) : [...currentIds, threadId],
    );
  };

  const selectMessageForChat = (messageId: string) => {
    setChatActionThreadContext(null);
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

  const currentGmailMailbox = GMAIL_MAILBOXES.find((mailbox) => mailbox.labelId === gmailLabelId) ?? GMAIL_MAILBOXES[0];
  const currentGmailMailboxName = currentGmailMailbox.label;
  const gmailPageNumber = gmailPageHistory.length + 1;
  return {
    threadActions,
    setThreadActions,
    activeThread,
    gmailInsight,
    gmailInsightLoading,
    gmailError,
    setGmailError,
    gmailLabelId,
    setGmailLabelId,
    gmailSearchDraft,
    setGmailSearchDraft,
    gmailSearchQuery,
    setGmailRefreshNonce,
    gmailPageHistory,
    setGmailPageHistory,
    setGmailCurrentPageToken,
    gmailLoading,
    gmailLoadingMore,
    gmailNextPageToken,
    gmailThreads,
    composeDraft,
    setComposeDraft,
    composeNonce,
    gmailSnackbar,
    gmailActionBusy,
    selectedMessageId,
    selectedThreadIds,
    threadLoading,
    threadMetaExpanded,
    setThreadMetaExpanded,
    expandedMessageIds,
    gmailSearchInputRef,
    openThread,
    changeGmailMailbox,
    submitGmailSearch,
    clearGmailSearch,
    refreshGmailThreads,
    closeGmailThread,
    toggleSelectAllGmailThreads,
    startComposeFromGmail,
    startReplyFromGmail,
    handleComposeSent,
    toggleThreadStar,
    runGmailThreadAction,
    goToNextGmailPage,
    goToPreviousGmailPage,
    toggleThreadSelection,
    selectMessageForChat,
    toggleMessageExpanded,
    currentGmailMailboxName,
    gmailPageNumber,
  };
}

export function GmailPanel({
  model,
  actions,
}: {
  actions: {
    threadActions: ActionItem[];
    actionBusy: boolean;
    barUpdate: (id: string, payload: UpdateActionRequest) => Promise<void>;
    barRefine: (id: string, instruction: string) => Promise<string | null>;
    barExecute: (id: string, draft: ActionDraft) => Promise<void>;
  };
  model: ReturnType<typeof useGmailPanel>;
}) {
  const dailyLimitReached = useAuthStore(selectDailyLimitReached);
  const {
    activeThread,
    gmailInsight,
    gmailInsightLoading,
    gmailError,
    setGmailError,
    gmailLabelId,
    gmailSearchDraft,
    setGmailSearchDraft,
    gmailSearchQuery,
    gmailPageHistory,
    gmailLoading,
    gmailLoadingMore,
    gmailNextPageToken,
    gmailThreads,
    gmailActionBusy,
    selectedMessageId,
    selectedThreadIds,
    threadLoading,
    threadMetaExpanded,
    setThreadMetaExpanded,
    expandedMessageIds,
    gmailSearchInputRef,
    openThread,
    changeGmailMailbox,
    submitGmailSearch,
    clearGmailSearch,
    refreshGmailThreads,
    closeGmailThread,
    toggleSelectAllGmailThreads,
    startComposeFromGmail,
    startReplyFromGmail,
    toggleThreadStar,
    runGmailThreadAction,
    goToNextGmailPage,
    goToPreviousGmailPage,
    toggleThreadSelection,
    selectMessageForChat,
    toggleMessageExpanded,
    currentGmailMailboxName,
    gmailPageNumber,
  } = model;
  const { threadActions, actionBusy, barUpdate, barRefine, barExecute } = actions;
  const [more, setMore] = useState(false);
  const [inboxCount, setInboxCount] = useState<number | null>(null);
  useEffect(() => {
    if (gmailLabelId === "INBOX" && !gmailSearchQuery && !gmailLoading && !gmailPageHistory.length) {
      setInboxCount(gmailThreads.filter((thread) => thread.unread).length);
    }
  }, [gmailLabelId, gmailSearchQuery, gmailLoading, gmailPageHistory, gmailThreads]);
  const reading = Boolean(activeThread || threadLoading);
  return (
    <section className="service-subpanel panel-a gm-shell">
      {gmailError && (
        <ChatNotice
          notice={{ id: "gmail", variant: "error", detail: gmailError, onDismiss: () => setGmailError(null) }}
        />
      )}
      {!reading && (
        <>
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
                ref={gmailSearchInputRef}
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
            <button className="gm-compose" onClick={startComposeFromGmail} title="Compose a new email" type="button">
              <Pencil aria-hidden="true" size={15} />
              <span>Compose</span>
            </button>
          </div>

          <nav aria-label="Gmail mailboxes" className="gm-rail">
            {GMAIL_MAILBOXES.map((mailbox, index) => {
              if (index > 3 && !more && mailbox.labelId !== gmailLabelId) return null;
              const MailboxIcon = GMAIL_MAILBOX_ICONS[mailbox.labelId] ?? Inbox;
              const isActiveMailbox = mailbox.labelId === gmailLabelId && !gmailSearchQuery;
              return (
                <button
                  aria-label={mailbox.label}
                  aria-pressed={isActiveMailbox}
                  className={`gm-label ${index === 3 && !more && !isActiveMailbox ? "gm-drafts" : ""} ${isActiveMailbox ? "active" : ""}`}
                  disabled={gmailLoading || gmailLoadingMore}
                  key={`${mailbox.labelId || "all"}-${mailbox.label}`}
                  onClick={() => {
                    setMore(false);
                    changeGmailMailbox(mailbox.labelId);
                  }}
                  type="button"
                >
                  {index > 3 && <MailboxIcon aria-hidden="true" size={15} />}
                  <span>{mailbox.label}</span>
                  {index === 0 && inboxCount !== null && <b>{inboxCount}</b>}
                </button>
              );
            })}
            <button type="button" className="gm-label" aria-expanded={more} onClick={() => setMore(!more)}>
              More <ChevronDown size={14} />
            </button>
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
          </nav>
        </>
      )}
      <div className="gm-body">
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
                  {currentGmailMailboxName}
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
                  </div>

                  <GmailInsightBar insight={gmailInsight} loading={gmailInsightLoading} />

                  <div className="gm-message-list">
                    {activeThread.messages.map((message) => {
                      const senderParts = parseSenderParts(message.sender);
                      const avatarColor = message.label_ids?.includes("SENT") ? "var(--accent-text)" : "var(--info)";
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
                            <span className="gm-avatar gm-avatar-sm" style={{ color: avatarColor }}>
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
                          <header className="gm-message-head">
                            <span className="gm-avatar" style={{ color: avatarColor }}>
                              {senderParts.name.charAt(0).toUpperCase()}
                            </span>
                            <button
                              type="button"
                              className="gm-message-meta"
                              onClick={() => toggleMessageExpanded(message.id)}
                              aria-expanded="true"
                            >
                              <span className="gm-message-topline">
                                <span className="gm-message-sender">
                                  <strong>{senderParts.name}</strong>
                                </span>
                                <span className="gm-message-date">
                                  {message.date && new Date(message.date).toDateString() === new Date().toDateString()
                                    ? "Today, " + formatGmailRowDate(message.date)
                                    : formatGmailRowDate(message.date)}
                                </span>
                              </span>
                              <span className="gm-message-to">
                                to {message.to ?? "me"}
                                {senderParts.email && ` · ${senderParts.email}`}
                              </span>
                            </button>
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
                                      <span className="gm-attachment-size">
                                        {formatDriveFileSize(attachment.size_bytes)}
                                      </span>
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

                  {threadActions.length > 0 ? (
                      <ActionDetailPane
                        key={`bar-${threadActions[0].id}`}
                        variant="bar"
                        item={threadActions[0]}
                        busy={actionBusy}
                        dailyLimitReached={dailyLimitReached}
                      onUpdate={(payload) => {
                        if (threadActions[0]) void barUpdate(threadActions[0].id, payload);
                      }}
                      onRefine={(instruction) =>
                        threadActions[0] ? barRefine(threadActions[0].id, instruction) : Promise.resolve(null)
                      }
                      onExecute={(draft) => {
                        if (threadActions[0]) void barExecute(threadActions[0].id, draft);
                      }}
                    />
                  ) : null}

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
                  <div className="gm-thread-meta">
                    <button
                      className="gm-meta-toggle"
                      onClick={() => setThreadMetaExpanded((currentValue) => !currentValue)}
                      type="button"
                    >
                      <span>
                        {activeThread.message_count} message{activeThread.message_count === 1 ? "" : "s"}
                        {" · "}
                        {activeThread.participants.length} participant
                        {activeThread.participants.length === 1 ? "" : "s"}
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
                </div>
              ) : null}
            </div>
          ) : (
            <>
              {(more ||
                selectedThreadIds.length > 0 ||
                gmailSearchQuery ||
                gmailNextPageToken ||
                gmailPageHistory.length > 0) && (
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
              )}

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
                      : "Try a different mailbox or search all mail."}
                  </p>
                </div>
              ) : (
                <div className="gm-thread-list">
                  {gmailThreads.map((thread, index) => {
                    const senderName = parseSenderParts(thread.sender).name;
                    const isSelected = selectedThreadIds.includes(thread.id);
                    return (
                      <div
                        className={`gm-row ${thread.unread ? "unread" : "read"} ${isSelected ? "selected" : ""}`}
                        key={thread.id}
                      >
                        <label className="gm-select">
                          <span
                            aria-hidden="true"
                            className="gm-avatar"
                            style={{
                              color: ["var(--info)", "var(--accent-text)", "var(--ok)", "var(--muted)", "var(--warn)"][
                                index % 5
                              ],
                            }}
                          >
                            {senderName.charAt(0).toUpperCase()}
                          </span>
                          <input
                            aria-label={`Select conversation from ${senderName}`}
                            checked={isSelected}
                            className="gm-check"
                            onChange={() => toggleThreadSelection(thread.id)}
                            type="checkbox"
                          />
                        </label>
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
                            <span className="gm-row-snippet">{thread.snippet}</span>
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
  );
}
