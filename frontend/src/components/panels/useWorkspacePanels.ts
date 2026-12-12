import { useState, useEffect, useRef } from "react";
import type { ChatContextChipInfo } from "../chat/chatHelpers";
import type { ViewContext } from "../../types";
import { WORKSPACE_SERVICES, type WorkspaceService } from "../shell/types";
import type {
  GenericPanelCollection,
  GenericPanelConfig,
  GenericPanelRow,
  ChatSpaceMessagesResponse,
} from "../../types";
import { DRIVE_FULL_SCOPE } from "./DrivePanel";
import {
  setDriveFileTrashed,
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
} from "../../api";
type GenericPanelService = "docs" | "sheets" | "slides" | "people" | "classroom" | "chat" | "tasks";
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
  };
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

export function genericPanelNeedsDriveScope(service: GenericPanelService): boolean {
  return service === "docs" || service === "sheets" || service === "slides";
}

export const EDITOR_SERVICE_META = {
  docs: { label: "Docs", singular: "document", plural: "documents" },
  sheets: { label: "Sheets", singular: "spreadsheet", plural: "spreadsheets" },
  slides: { label: "Slides", singular: "presentation", plural: "presentations" },
} as const;
type EditorService = keyof typeof EDITOR_SERVICE_META;
type TasksBoardColumn = { id: string; label: string; tasks: GenericPanelRow[] };
export function genericPanelStringList(item: GenericPanelRow, key: string): string[] {
  const value = item[key];
  return Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === "string") : [];
}

export function genericPanelString(item: GenericPanelRow, key: string): string | null {
  const value = item[key];
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number") {
    return String(value);
  }
  return null;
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

function buildGenericPanelSelectionItem(
  service: GenericPanelService,
  item: GenericPanelRow,
): Record<string, unknown> {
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
export const CONTACTS_SCOPE = "https://www.googleapis.com/auth/contacts";
export const CONTACTS_READ_SCOPE = "https://www.googleapis.com/auth/contacts.readonly";
export const CLASSROOM_COURSES_SCOPE = "https://www.googleapis.com/auth/classroom.courses.readonly";
export const CHAT_SPACES_SCOPE = "https://www.googleapis.com/auth/chat.spaces.readonly";
export const TASKS_SCOPE = "https://www.googleapis.com/auth/tasks";

export function useWorkspacePanels(
  activeService: WorkspaceService,
  status: string,
  grantedScopes: string[],
  formatWorkspaceError: (error: unknown, fallback: string) => string | null,
) {
  const detailRequest = useRef(0);
  const [clCourses, setClCourses] = useState<GenericPanelRow[]>([]);
  const [clCoursesLoading, setClCoursesLoading] = useState(false);
  const [clActiveCourse, setClActiveCourse] = useState<GenericPanelRow | null>(null);
  const [clDetailLoading, setClDetailLoading] = useState(false);
  const [clDetailFetchedAt, setClDetailFetchedAt] = useState<string | null>(null);
  const [clTab, setClTab] = useState<"stream" | "classwork" | "people" | "grades">("stream");
  const [clExpandedWorkId, setClExpandedWorkId] = useState<string | null>(null);
  const [clShowArchived, setClShowArchived] = useState(false);
  const [clError, setClError] = useState<string | null>(null);
  const [genericPanel, setGenericPanel] = useState<GenericPanelState>(() => createEmptyGenericPanelState());
  const [genericPanelRefreshNonce, setGenericPanelRefreshNonce] = useState(0);
  // Docs/Sheets/Slides editor-home shell
  const [editorsSearchDraft, setEditorsSearchDraft] = useState("");
  const [editorsViewMode, setEditorsViewMode] = useState<"grid" | "list">("grid");
  const [editorsOwnerFilter, setEditorsOwnerFilter] = useState<"anyone" | "me" | "others">("anyone");
  const [editorsPreview, setEditorsPreview] = useState<GenericPanelRow | null>(null);
  const [editorsBusy, setEditorsBusy] = useState<string | null>(null);
  const [editorsMenuFor, setEditorsMenuFor] = useState<string | null>(null);
  const [taskListId, setTaskListId] = useState("");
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
  const activeGenericPanelService = isGenericPanelService(activeService) ? activeService : null;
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
  // Service switch: searches, drafts, menus, and the grounded selection are
  // all per-service, so none of them may leak into the next panel.
  useEffect(() => {
    detailRequest.current++;
    setClActiveCourse(null);
    setClDetailFetchedAt(null);
    setClDetailLoading(false);
    setClError(null);
    setEditorsViewMode(activeService === "docs" ? "list" : "grid");
    setEditorsOwnerFilter("anyone");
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
    setGenericPanel(createEmptyGenericPanelState());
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

    detailRequest.current++;
    setGenericPanel((current) => ({
      ...current,
      loading: true,
      activeItem: null,
      error: null,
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
    const request = ++detailRequest.current;
    setClActiveCourse(course);
    setClTab("stream");
    setClExpandedWorkId(null);
    setClDetailFetchedAt(null);
    setClDetailLoading(true);
    try {
      const payload = await fetchGenericPanelDetail("classroom", course.id);
      if (request !== detailRequest.current) return;
      setClActiveCourse(payload.item);
      setClDetailFetchedAt(new Date().toISOString());
      setClError(null);
    } catch (requestError) {
      if (request === detailRequest.current)
        setClError(formatWorkspaceError(requestError, "Unable to open the course."));
    } finally {
      if (request === detailRequest.current) setClDetailLoading(false);
    }
  };

  const closeClassroomCourse = () => {
    detailRequest.current++;
    setClActiveCourse(null);
    setClDetailFetchedAt(null);
    setClExpandedWorkId(null);
  };

  const openGenericPanelItem = async (item: GenericPanelRow) => {
    if (!activeGenericPanelService) {
      return;
    }

    const request = ++detailRequest.current;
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
      activeItem: item,
      detailLoading: true,
    }));
    try {
      const detail = await fetchGenericPanelDetail(activeGenericPanelService, item.id, { collectionId });
      if (request !== detailRequest.current) return;
      setGenericPanel((current) => ({
        ...current,
        activeItem: detail.item,
        error: null,
      }));
    } catch (requestError) {
      if (request === detailRequest.current)
        setGenericPanelError(
          requestError,
          `Unable to open the selected ${genericPanelServiceSingular(activeGenericPanelService)}.`,
        );
    } finally {
      if (request === detailRequest.current)
        setGenericPanel((current) => ({
          ...current,
          detailLoading: false,
        }));
    }
  };

  const changeGenericPanelCollection = (nextCollectionId: string) => {
    if (nextCollectionId === genericPanel.activeCollectionId) {
      return;
    }

    setPeopleDeleteArmed(false);
    setGenericPanel((current) => ({
      ...current,
      activeCollectionId: nextCollectionId,
      activeItem: null,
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
      clearIfSelected(item.id);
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
    setTasksBoardError(null);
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
      setTasksBoard((columns) =>
        columns.map((col) =>
          col.id !== tasklistId
            ? col
            : { ...col, tasks: col.tasks.map((task) => (task.id === item.id ? item : task)) },
        ),
      );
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
      clearIfSelected(item.id);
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
      const created = await createTaskList(title);
      setTaskListId(created.id);
      setTasksNewListOpen(false);
      refreshTasksBoard();
    } catch (requestError) {
      setTasksBoardError(formatWorkspaceError(requestError, "Unable to create the list."));
    } finally {
      setTasksBusy(null);
    }
  };

  // --- People handlers ------------------------------------------------------

  const runContactCreate = async (payload: {
    name: string;
    email: string;
    phone: string;
    organization: string;
  }) => {
    setGenericPanel((current) => ({ ...current, error: null }));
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
      setGenericPanel((current) => ({ ...current, activeItem: null }));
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
    detailRequest.current++;
    // "Other contacts" aren't addressable via people.get; the row already
    // carries everything the list view knows, so show it directly.
    setGenericPanel((current) => ({
      ...current,
      activeItem: person,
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
    }));
  };

  const runChatSend = async () => {
    const spaceId = genericPanel.activeItem?.id;
    const text = chatComposerDraft.trim();
    if (!spaceId || !text || chatSendBusy) {
      return;
    }
    const request = detailRequest.current;
    setChatSpaceError(null);
    setChatSendBusy(true);
    try {
      const message = await sendChatSpaceMessage(String(spaceId), text);
      if (request !== detailRequest.current) return;
      setChatComposerDraft("");
      setChatSpaceFeed((feed) => {
        if (!feed || feed.space_id !== spaceId) {
          return feed;
        }
        const selfName = feed.members.find((member) => member.is_self)?.display_name ?? null;
        return {
          ...feed,
          messages: [...feed.messages, { ...message, sender_name: message.sender_name ?? selfName }],
        };
      });
    } catch (requestError) {
      if (request === detailRequest.current)
        setChatSpaceError(formatWorkspaceError(requestError, "Unable to send the message."));
    } finally {
      setChatSendBusy(false);
    }
  };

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

  function clearIfSelected(id: string) {
    setGenericPanel((current) => (current.activeItem?.id === id ? { ...current, activeItem: null } : current));
  }
  function closeItem() {
    detailRequest.current++;
    setGenericPanel((current) => ({
      ...current,
      activeItem: null,
      detailLoading: false,
    }));
  }
  // Keep the chip and submitted selection tied to the same row. Only a
  // freshly fetched Classroom detail can supply a course snapshot.
  const service = activeService === "classroom" ? activeService : activeGenericPanelService;
  const item = activeService === "classroom" ? clActiveCourse : genericPanel.activeItem;
  const label = WORKSPACE_SERVICES.find((entry) => entry.id === service)?.label;
  const contextChip: ChatContextChipInfo | null =
    service && item
      ? {
          key: service === "classroom" ? "classroom:" + item.id : "panel:" + service + ":open:" + item.id,
          service,
          label:
            genericPanelString(item, "title") ||
            genericPanelString(item, "name") ||
            genericPanelString(item, "display_name") ||
            "Open " + genericPanelServiceSingular(service),
          dismissLabel: "Dismiss " + label + " context",
          clearKind: "dismiss",
        }
      : null;
  const viewContext: ViewContext | null =
    service && item
      ? {
          active_service: service,
          selection: [buildGenericPanelSelectionItem(service, item)],
          ...(service === "classroom" && clDetailFetchedAt
            ? { panel_snapshot: { service, fetched_at: clDetailFetchedAt, payload: item } }
            : {}),
        }
      : null;
  return {
    contextChip,
    viewContext,
    activeGenericPanelService,
    genericPanel,
    setGenericPanel,
    closeItem,
    refreshGenericPanel,
    openGenericPanelItem,
    changeGenericPanelCollection,
    clActiveCourse,
    clCourses,
    clCoursesLoading,
    clDetailLoading,
    clTab,
    setClTab,
    clExpandedWorkId,
    setClExpandedWorkId,
    clShowArchived,
    setClShowArchived,
    clError,
    openClassroomCourse,
    closeClassroomCourse,
    activeEditorService,
    editorsSearchDraft,
    setEditorsSearchDraft,
    editorsViewMode,
    setEditorsViewMode,
    editorsOwnerFilter,
    setEditorsOwnerFilter,
    editorsPreview,
    setEditorsPreview,
    editorsBusy,
    editorsMenuFor,
    setEditorsMenuFor,
    openEditorsItem,
    runEditorsCreateBlank,
    runEditorsTrash,
    submitEditorsSearch,
    clearEditorsSearch,
    taskListId,
    setTaskListId,
    tasksBoard,
    tasksBoardLoading,
    tasksBoardError,
    tasksBusy,
    tasksComposerFor,
    setTasksComposerFor,
    tasksShowCompleted,
    setTasksShowCompleted,
    tasksNewListOpen,
    setTasksNewListOpen,
    tasksSearchDraft,
    setTasksSearchDraft,
    refreshTasksBoard,
    runTaskCreate,
    runTaskToggle,
    runTaskDelete,
    runTaskListCreate,
    peopleSearchDraft,
    setPeopleSearchDraft,
    peopleCreateOpen,
    setPeopleCreateOpen,
    peopleBusy,
    peopleDeleteArmed,
    runContactCreate,
    runContactDelete,
    openPersonItem,
    submitPeopleSearch,
    clearPeopleSearch,
    chatSpaceFeed,
    chatSpaceLoading,
    chatSpaceError,
    chatComposerDraft,
    setChatComposerDraft,
    chatSendBusy,
    chatSearchDraft,
    setChatSearchDraft,
    chatFeedScrollRef,
    openChatSpace,
    runChatSend,
    chatDmSpaces,
    chatGroupSpaces,
    chatActiveSpaceName,
  };
}
export type PanelModel = ReturnType<typeof useWorkspacePanels>;
