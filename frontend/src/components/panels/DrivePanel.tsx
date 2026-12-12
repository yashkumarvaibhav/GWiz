import { ChangeEvent, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowUp,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Cloud,
  Download,
  ExternalLink,
  Eye,
  File,
  FileText,
  Film,
  Folder,
  FolderInput,
  FolderPlus,
  HardDrive,
  Home,
  Image,
  Info,
  LayoutGrid,
  Link2,
  List,
  MoreVertical,
  Music,
  Plus,
  Presentation,
  RotateCw,
  Search,
  Sparkles,
  Star,
  Table2,
  Trash2,
  Upload,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import type { DriveCollection } from "../../api";

import {
  createDriveFolder,
  fetchDriveAbout,
  fetchDriveFile,
  fetchDriveFiles,
  setDriveFileTrashed,
  uploadDriveFile,
} from "../../api";
import { ChatNotice } from "../chat/ChatNotice";
import { type WorkspaceService } from "../shell/types";
import { useAuthStore } from "../../stores/authStore";
import type { DriveFileDetail, DriveAbout, DriveFileSummary } from "../../types";
import { gmailAvatarColor, formatDriveFileSize } from "./format";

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

export const DRIVE_FULL_SCOPE = "https://www.googleapis.com/auth/drive";

export function useDrivePanel({
  activeService,
  formatWorkspaceError,
}: {
  activeService: WorkspaceService;
  formatWorkspaceError: (error: unknown, fallback: string) => string | null;
}) {
  const status = useAuthStore((state) => state.status);
  const grantedScopes = useAuthStore((state) => state.scopes);
  const [activeDriveFile, setActiveDriveFile] = useState<DriveFileDetail | null>(null);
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
  const [driveSortKey, setDriveSortKey] = useState<"name" | "modified" | "size">("name");
  const [driveSortDir, setDriveSortDir] = useState<"asc" | "desc">("asc");
  const [driveTypeFilter, setDriveTypeFilter] = useState<string | null>(null);
  const [driveDetailsOpen, setDriveDetailsOpen] = useState(true);
  const [driveTypeMenuOpen, setDriveTypeMenuOpen] = useState(false);
  const [driveNewMenuOpen, setDriveNewMenuOpen] = useState(false);
  const [driveRowMenuId, setDriveRowMenuId] = useState<string | null>(null);
  const [selectedDriveFileIds, setSelectedDriveFileIds] = useState<string[]>([]);
  const currentDriveFolderId = driveFolderTrail[driveFolderTrail.length - 1]?.id ?? null;

  useEffect(() => {
    let isDisposed = false;
    const hasDrivePanelAccess = grantedScopes.includes(DRIVE_FULL_SCOPE);

    if (status !== "authenticated") {
      setActiveDriveFile(null);
      setDriveDetailLoading(false);
      setDriveError(null);
      setDriveFiles([]);
      setDriveFolderTrail([{ id: null, name: "My Drive" }]);
      setDriveQuery("");
      setDriveAbout(null);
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

        const payload = await fetchDriveFiles(
          currentDriveFolderId,
          driveQuery || undefined,
          80,
          undefined,
          driveCollection,
        );
        const preferredFile = payload.files.find((file) => !file.is_folder) ?? payload.files[0] ?? null;
        const detail = preferredFile ? await fetchDriveFile(preferredFile.id) : null;

        if (!isDisposed) {
          setDriveFiles(payload.files);
          setActiveDriveFile(detail);
          setDriveError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setDriveError(formatWorkspaceError(requestError, "Unable to load Drive files."));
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
  }, [
    activeService,
    currentDriveFolderId,
    driveCollection,
    driveQuery,
    driveRefreshNonce,
    grantedScopes,
    status,
    formatWorkspaceError,
  ]);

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
      setDriveError(formatWorkspaceError(requestError, "Unable to open the selected Drive file."));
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
          : [
              { id: null, name: "My Drive" },
              { id: file.id, name: file.name },
            ],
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
      setDriveError(formatWorkspaceError(requestError, "Unable to create the folder."));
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
      setDriveError(formatWorkspaceError(requestError, "Upload failed."));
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
      setDriveError(formatWorkspaceError(requestError, "The trash update failed."));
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
      setDriveError(formatWorkspaceError(requestError, "The trash update failed."));
    } finally {
      setDriveBusy(null);
    }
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
    selectedDriveFileIds.length === 1 ? (driveFiles.find((file) => file.id === selectedDriveFileIds[0]) ?? null) : null;
  const driveSingleSelectedDownload =
    driveSingleSelected && activeDriveFile?.id === driveSingleSelected.id
      ? (activeDriveFile.web_content_link ?? null)
      : null;
  const renderDriveItemMenu = (file: DriveFileSummary) =>
    driveRowMenuId === file.id ? (
      <>
        <button
          aria-label="Close menu"
          className="dr-menu-backdrop"
          onClick={() => setDriveRowMenuId(null)}
          type="button"
        />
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
  return {
    activeDriveFile,
    driveDetailLoading,
    driveError,
    setDriveError,
    driveFiles,
    driveFolderTrail,
    driveLoading,
    driveQuery,
    setDriveQuery,
    driveCollection,
    driveView,
    setDriveView,
    driveAbout,
    driveHomeFolders,
    setDrivePreviewId,
    driveTitleMenuOpen,
    setDriveTitleMenuOpen,
    driveBusy,
    driveNewFolderOpen,
    setDriveNewFolderOpen,
    driveNewFolderName,
    setDriveNewFolderName,
    driveFileInputRef,
    driveSortKey,
    driveSortDir,
    driveTypeFilter,
    setDriveTypeFilter,
    driveDetailsOpen,
    setDriveDetailsOpen,
    driveTypeMenuOpen,
    setDriveTypeMenuOpen,
    driveNewMenuOpen,
    setDriveNewMenuOpen,
    setDriveRowMenuId,
    selectedDriveFileIds,
    setSelectedDriveFileIds,
    selectDriveItem,
    openDriveItem,
    changeDriveCollection,
    handleDriveCreateFolder,
    handleDriveUploadChange,
    handleDriveTrashSelected,
    toggleDriveSort,
    jumpToDriveFolder,
    toggleDriveSelection,
    driveCollectionLabel,
    visibleDriveFiles,
    driveGridFolders,
    driveGridFiles,
    driveTypeFilterLabel,
    drivePreviewIndex,
    drivePreviewFile,
    driveSingleSelected,
    driveSingleSelectedDownload,
    renderDriveItemMenu,
  };
}

export function DrivePanel({ model }: { model: ReturnType<typeof useDrivePanel> }) {
  const {
    activeDriveFile,
    driveDetailLoading,
    driveError,
    setDriveError,
    driveFiles,
    driveFolderTrail,
    driveLoading,
    driveQuery,
    setDriveQuery,
    driveCollection,
    driveView,
    setDriveView,
    driveAbout,
    driveHomeFolders,
    setDrivePreviewId,
    driveTitleMenuOpen,
    setDriveTitleMenuOpen,
    driveBusy,
    driveNewFolderOpen,
    setDriveNewFolderOpen,
    driveNewFolderName,
    setDriveNewFolderName,
    driveFileInputRef,
    driveSortKey,
    driveSortDir,
    driveTypeFilter,
    setDriveTypeFilter,
    driveDetailsOpen,
    setDriveDetailsOpen,
    driveTypeMenuOpen,
    setDriveTypeMenuOpen,
    driveNewMenuOpen,
    setDriveNewMenuOpen,
    setDriveRowMenuId,
    selectedDriveFileIds,
    setSelectedDriveFileIds,
    selectDriveItem,
    openDriveItem,
    changeDriveCollection,
    handleDriveCreateFolder,
    handleDriveUploadChange,
    handleDriveTrashSelected,
    toggleDriveSort,
    jumpToDriveFolder,
    toggleDriveSelection,
    driveCollectionLabel,
    visibleDriveFiles,
    driveGridFolders,
    driveGridFiles,
    driveTypeFilterLabel,
    drivePreviewIndex,
    drivePreviewFile,
    driveSingleSelected,
    driveSingleSelectedDownload,
    renderDriveItemMenu,
  } = model;
  return (
    <>
      <section className="service-subpanel panel-a dr-shell">
        {driveError && (
          <ChatNotice
            notice={{ id: "drive", variant: "error", detail: driveError, onDismiss: () => setDriveError(null) }}
          />
        )}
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
                        {!isLastCrumb ? <ChevronRight aria-hidden="true" className="dr-crumb-sep" size={15} /> : null}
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
                  <button
                    aria-label="Share"
                    className="dr-icon-button"
                    disabled
                    title="Write support is coming next"
                    type="button"
                  >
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
                    <button
                      aria-label="Download"
                      className="dr-icon-button"
                      disabled
                      title="Select a single binary file to download"
                      type="button"
                    >
                      <Download aria-hidden="true" size={15} />
                    </button>
                  )}
                  <button
                    aria-label="Move"
                    className="dr-icon-button"
                    disabled
                    title="Write support is coming next"
                    type="button"
                  >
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
                      <ArrowUp
                        aria-hidden="true"
                        className={`dr-sort-arrow ${driveSortDir === "desc" ? "desc" : ""}`}
                        size={13}
                      />
                    ) : null}
                  </button>
                  <span className="dr-col-owner">Owner</span>
                  <button className="dr-col-modified dr-sort" onClick={() => toggleDriveSort("modified")} type="button">
                    <span>Last modified</span>
                    {driveSortKey === "modified" ? (
                      <ArrowUp
                        aria-hidden="true"
                        className={`dr-sort-arrow ${driveSortDir === "desc" ? "desc" : ""}`}
                        size={13}
                      />
                    ) : null}
                  </button>
                  <button className="dr-col-size dr-sort" onClick={() => toggleDriveSort("size")} type="button">
                    <span>File size</span>
                    {driveSortKey === "size" ? (
                      <ArrowUp
                        aria-hidden="true"
                        className={`dr-sort-arrow ${driveSortDir === "desc" ? "desc" : ""}`}
                        size={13}
                      />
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
                              {driveCollection === "home" ? (
                                <span className="dr-folder-chip-sub">in My Drive</span>
                              ) : null}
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
                <button
                  className="dr-dialog-button dr-dialog-primary"
                  onClick={() => void handleDriveCreateFolder()}
                  type="button"
                >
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
  );
}
