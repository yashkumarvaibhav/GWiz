import { ChangeEvent, useCallback, useEffect, useRef, useState } from "react";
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
import { selectWorkspaceAuthStatus, useAuthStore } from "../../stores/authStore";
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
  const status = useAuthStore(selectWorkspaceAuthStatus);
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
  const [driveCollection, setDriveCollection] = useState<DriveCollection>("my-drive");
  const [driveView, setDriveView] = useState<"list" | "grid">("grid");
  const [driveAbout, setDriveAbout] = useState<DriveAbout | null>(null);
  const [drivePreviewId, setDrivePreviewId] = useState<string | null>(null);
  const [driveTitleMenuOpen, setDriveTitleMenuOpen] = useState(false);
  const [driveBusy, setDriveBusy] = useState<string | null>(null);
  const [driveRefreshNonce, setDriveRefreshNonce] = useState(0);
  const [driveNewFolderOpen, setDriveNewFolderOpen] = useState(false);
  const [driveNewFolderName, setDriveNewFolderName] = useState("Untitled folder");
  const driveFileInputRef = useRef<HTMLInputElement | null>(null);
  const [driveSortKey, setDriveSortKey] = useState<"name" | "modified" | "size">("modified");
  const [driveSortDir, setDriveSortDir] = useState<"asc" | "desc">("desc");
  const [driveTypeFilter, setDriveTypeFilter] = useState<string | null>(null);
  const [driveDetailsOpen, setDriveDetailsOpen] = useState(false);
  const [driveNewMenuOpen, setDriveNewMenuOpen] = useState(false);
  const [driveRowMenuId, setDriveRowMenuId] = useState<string | null>(null);
  const [selectedDriveFileIds, setSelectedDriveFileIds] = useState<string[]>([]);
  const [owner, setOwner] = useState("");
  const [week, setWeek] = useState(false);
  const detailRequest = useRef(0);
  const currentDriveFolderId = driveFolderTrail[driveFolderTrail.length - 1]?.id ?? null;

  useEffect(() => {
    let isDisposed = false;
    detailRequest.current++;
    const hasDrivePanelAccess = grantedScopes.includes(DRIVE_FULL_SCOPE);

    if (status !== "authenticated") {
      setActiveDriveFile(null);
      setDriveDetailLoading(false);
      setDriveError(null);
      setDriveFiles([]);
      setDriveFolderTrail([{ id: null, name: "My Drive" }]);
      setOwner("");
      setWeek(false);
      setDriveTypeFilter(null);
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
            setDriveFiles([
              ...rootPayload.files.filter((file) => file.is_folder).slice(0, 10),
              ...recentPayload.files.filter((file) => !file.is_folder),
            ]);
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

  const selectDriveItem = useCallback(
    async (file: DriveFileSummary) => {
      setDriveRowMenuId(null);
      const requestId = ++detailRequest.current;
      setDriveDetailLoading(true);
      try {
        const detail = await fetchDriveFile(file.id);
        if (requestId !== detailRequest.current) return;
        setActiveDriveFile(detail);
        setDriveError(null);
      } catch (requestError) {
        if (requestId !== detailRequest.current) return;
        setDriveError(formatWorkspaceError(requestError, "Unable to open the selected Drive file."));
      } finally {
        if (requestId === detailRequest.current) setDriveDetailLoading(false);
      }
    },
    [formatWorkspaceError],
  );

  const openDriveItem = useCallback(
    (file: DriveFileSummary) => {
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
        setOwner("");
        setWeek(false);
        setDriveTypeFilter(null);
        setDriveQuery("");
        setSelectedDriveFileIds([]);
        return;
      }
      setDrivePreviewId(file.id);
      void selectDriveItem(file);
    },
    [driveCollection, selectDriveItem],
  );

  const changeDriveCollection = (collection: DriveCollection) => {
    setDriveCollection(collection);
    setDriveFolderTrail([{ id: null, name: "My Drive" }]);
    setActiveDriveFile(null);
    setOwner("");
    setWeek(false);
    setDriveTypeFilter(null);
    setDriveQuery("");
    setSelectedDriveFileIds([]);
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
    setOwner("");
    setWeek(false);
    setDriveTypeFilter(null);
    setDriveQuery("");
    setSelectedDriveFileIds([]);
  };

  const toggleDriveSelection = (fileId: string) => {
    const file = driveFiles.find((item) => item.id === fileId);
    if (file && !selectedDriveFileIds.includes(fileId)) void selectDriveItem(file);
    setSelectedDriveFileIds((currentIds) =>
      currentIds.includes(fileId) ? currentIds.filter((id) => id !== fileId) : [...currentIds, fileId],
    );
  };

  const driveCollectionLabel = DRIVE_COLLECTIONS.find((entry) => entry.id === driveCollection)?.label ?? "My Drive";
  const visibleDriveFiles = (() => {
    const monday = new Date();
    monday.setHours(0, 0, 0, 0);
    monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
    const filtered = driveFiles.filter(
      (file) =>
        (!driveTypeFilter || driveTypeGroup(file) === driveTypeFilter) &&
        (!owner || (file.owner_name || file.owner_email) === owner) &&
        (!week || file.is_folder || (file.modified_time && new Date(file.modified_time) >= monday)),
    );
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
  const driveGridFiles = visibleDriveFiles.filter((file) => !file.is_folder);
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
          <button
            type="button"
            className="dr-menu-item"
            onClick={() => {
              void selectDriveItem(file);
              setDriveDetailsOpen(true);
            }}
          >
            <Info size={15} />
            View details
          </button>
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
    if (!drivePreviewFile || activeService !== "drive") {
      return;
    }
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setDrivePreviewId(null);
      } else if (event.key === "ArrowRight" && drivePreviewIndex < driveGridFiles.length - 1) {
        openDriveItem(driveGridFiles[drivePreviewIndex + 1]);
      } else if (event.key === "ArrowLeft" && drivePreviewIndex > 0) {
        openDriveItem(driveGridFiles[drivePreviewIndex - 1]);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drivePreviewFile, drivePreviewIndex, driveGridFiles, activeService, openDriveItem]);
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
    driveNewMenuOpen,
    setDriveNewMenuOpen,
    setDriveRowMenuId,
    selectedDriveFileIds,
    setSelectedDriveFileIds,
    openDriveItem,
    changeDriveCollection,
    handleDriveCreateFolder,
    handleDriveUploadChange,
    handleDriveTrashSelected,
    toggleDriveSort,
    jumpToDriveFolder,
    toggleDriveSelection,
    driveCollectionLabel,
    owner,
    setOwner,
    week,
    setWeek,
    driveRowMenuId,
    visibleDriveFiles,
    driveGridFiles,
    drivePreviewIndex,
    drivePreviewFile,
    driveSingleSelected,
    driveSingleSelectedDownload,
    renderDriveItemMenu,
  };
}

function fileMeta(file: DriveFileSummary) {
  const type =
    ({ document: "Docs", spreadsheet: "Sheets", presentation: "Slides" } as Record<string, string>)[
      driveTypeGroup(file)
    ] ?? driveMimeLabel(file.mime_type, file.is_folder);
  const date = file.modified_time ? new Date(file.modified_time) : null;
  return date
    ? type +
        " · " +
        (date.toDateString() === new Date().toDateString()
          ? "edited today"
          : date.toLocaleDateString([], { month: "short", day: "numeric" }))
    : type;
}

function FileThumbnail({ file }: { file: DriveFileSummary }) {
  const [failed, setFailed] = useState(false);
  const group = driveTypeGroup(file);
  if (file.thumbnail_link && !failed)
    return (
      <img alt="" loading="lazy" className="files-thumb" src={file.thumbnail_link} onError={() => setFailed(true)} />
    );
  return (
    <span aria-hidden="true" className={`files-thumb ${group}`}>
      {group === "pdf" ? "PDF" : <DriveFileTypeIcon isFolder={false} mimeType={file.mime_type} />}
    </span>
  );
}

export function DrivePanel({ model, onAsk }: { onAsk: () => void; model: ReturnType<typeof useDrivePanel> }) {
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
    driveNewMenuOpen,
    setDriveNewMenuOpen,
    setDriveRowMenuId,
    selectedDriveFileIds,
    setSelectedDriveFileIds,
    openDriveItem,
    changeDriveCollection,
    handleDriveCreateFolder,
    handleDriveUploadChange,
    handleDriveTrashSelected,
    toggleDriveSort,
    jumpToDriveFolder,
    toggleDriveSelection,
    driveCollectionLabel,
    owner,
    setOwner,
    week,
    setWeek,
    driveRowMenuId,
    visibleDriveFiles,
    driveGridFiles,
    drivePreviewIndex,
    drivePreviewFile,
    driveSingleSelected,
    driveSingleSelectedDownload,
    renderDriveItemMenu,
  } = model;
  const [searchOpen, setSearchOpen] = useState(false);
  const menuFile = driveFiles.find((file) => file.id === driveRowMenuId);
  const owners = Array.from(new Set(driveFiles.map((file) => file.owner_name || file.owner_email).filter(Boolean)));
  const limit = driveAbout?.storage_limit;
  const used = driveAbout?.storage_used ?? driveAbout?.storage_in_drive;
  return (
    <>
      <section className="service-subpanel panel-a dr-shell">
        {driveError && (
          <ChatNotice
            notice={{ id: "drive", variant: "error", detail: driveError, onDismiss: () => setDriveError(null) }}
          />
        )}
        <div className="files-head">
          <nav aria-label="Drive" className="files-path">
            {driveFolderTrail.length === 1 && (
              <button
                type="button"
                className="pa-btn"
                aria-expanded={driveTitleMenuOpen}
                onClick={() => setDriveTitleMenuOpen(!driveTitleMenuOpen)}
              >
                {driveCollectionLabel}
                <ChevronDown size={15} />
              </button>
            )}
            {driveTitleMenuOpen && (
              <>
                <button
                  className="dr-menu-backdrop"
                  type="button"
                  aria-label="Close menu"
                  onClick={() => setDriveTitleMenuOpen(false)}
                />
                <div className="dr-menu" role="menu">
                  {DRIVE_COLLECTIONS.map((entry) => (
                    <button
                      type="button"
                      key={entry.id}
                      className="dr-menu-item"
                      onClick={() => changeDriveCollection(entry.id)}
                    >
                      <entry.icon size={16} />
                      {entry.label}
                    </button>
                  ))}
                </div>
              </>
            )}
            {driveFolderTrail.length > 1 && (
              <div
                role="navigation"
                aria-label="Drive folders"
                className="files-crumbs"
                ref={(node) => {
                  if (node && !node.contains(document.activeElement)) node.scrollLeft = node.scrollWidth;
                }}
              >
                {driveFolderTrail.map((folder, index) => (
                  <button
                    key={folder.id ?? "root"}
                    type="button"
                    className="pa-btn"
                    onClick={() => jumpToDriveFolder(index)}
                  >
                    {index === 0 ? (
                      folder.name
                    ) : (
                      <>
                        <ChevronRight size={14} />
                        <span>{folder.name}</span>
                      </>
                    )}
                  </button>
                ))}
              </div>
            )}
          </nav>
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

          <button
            className="pa-btn"
            type="button"
            title="File upload"
            aria-label="File upload"
            onClick={() => driveFileInputRef.current?.click()}
          >
            <Upload size={18} />
          </button>
          <div className="pa-segments" role="group" aria-label="Layout">
            <button
              type="button"
              aria-label="Grid layout"
              aria-pressed={driveView === "grid"}
              onClick={() => setDriveView("grid")}
            >
              <LayoutGrid size={16} />
            </button>
            <button
              type="button"
              aria-label="List layout"
              aria-pressed={driveView === "list"}
              onClick={() => setDriveView("list")}
            >
              <List size={16} />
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
                disabled={!driveSingleSelected?.web_view_link}
                title="Continue in Google Drive"
                onClick={() => {
                  if (driveSingleSelected?.web_view_link)
                    window.open(driveSingleSelected.web_view_link, "_blank", "noopener,noreferrer");
                }}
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
                disabled={!driveSingleSelected?.web_view_link}
                title="Continue in Google Drive"
                onClick={() => {
                  if (driveSingleSelected?.web_view_link)
                    window.open(driveSingleSelected.web_view_link, "_blank", "noopener,noreferrer");
                }}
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
                    if (!navigator.clipboard)
                      setDriveError("Copy isn’t available. Open the file in Drive to copy its link.");
                    else
                      void navigator.clipboard
                        .writeText(driveSingleSelected.web_view_link)
                        .catch(() => setDriveError("Couldn’t copy the link. Try again."));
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
          <div className="files-tools">
            <label className="files-filter">
              <select
                aria-label="Type"
                value={driveTypeFilter ?? ""}
                onChange={(e) => setDriveTypeFilter(e.target.value || null)}
              >
                <option value="">Type</option>
                {DRIVE_TYPE_FILTERS.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.label}
                  </option>
                ))}
              </select>
              <ChevronDown size={14} />
            </label>
            <label className="files-filter">
              <select aria-label="Filter by owner" value={owner} onChange={(e) => setOwner(e.target.value)}>
                <option value="">Owner</option>
                {owners.map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
              <ChevronDown size={14} />
            </label>
            <button type="button" className="pa-btn files-week" aria-pressed={week} onClick={() => setWeek(!week)}>
              This week {week && <X size={14} />}
            </button>
            <button
              type="button"
              className="pa-btn"
              aria-label="Search in Drive"
              aria-expanded={searchOpen}
              onClick={() => setSearchOpen(!searchOpen)}
            >
              <Search size={16} />
            </button>
            <button
              type="button"
              className="pa-btn"
              aria-label="View details"
              title="View details"
              onClick={() => setDriveDetailsOpen(!driveDetailsOpen)}
            >
              <Info size={16} />
            </button>
          </div>
        )}
        {(searchOpen || driveQuery) && (
          <div className="gm-search files-search" role="search">
            <Search size={16} />
            <input
              autoFocus
              className="gm-search-input"
              placeholder="Search in Drive"
              aria-label="Search in Drive"
              value={driveQuery}
              onChange={(event) => setDriveQuery(event.target.value)}
            />
            <button
              aria-label="Clear search"
              className="pa-btn"
              type="button"
              onClick={() => {
                setDriveQuery("");
                setSearchOpen(false);
              }}
            >
              <X size={16} />
            </button>
          </div>
        )}
        {driveCollection === "trash" && (
          <p className="dr-trash-note">Items in the trash are deleted forever after 30 days.</p>
        )}
        <div className="files-scroll">
          {driveView === "list" && (
            <div className="files-sort">
              {(["name", "modified", "size"] as const).map((key, index) => (
                <button key={key} type="button" className="pa-btn" onClick={() => toggleDriveSort(key)}>
                  {["Name", "Last modified", "File size"][index]}
                  {driveSortKey === key && (
                    <ArrowUp size={14} style={{ transform: driveSortDir === "asc" ? undefined : "rotate(180deg)" }} />
                  )}
                </button>
              ))}
            </div>
          )}
          {!visibleDriveFiles.length && (
            <p className="files-empty">{driveLoading ? "Loading files…" : "No files to show here."}</p>
          )}
          <div className={driveView === "list" ? "files-list" : "files-grid"}>
            {visibleDriveFiles.map((file) => {
              const selected = selectedDriveFileIds.includes(file.id);
              const active = activeDriveFile?.id === file.id;
              const tile = driveView === "grid" && !file.is_folder;
              return (
                <div
                  key={file.id}
                  className={`files-item ${tile ? "tile" : ""} ${file.is_folder ? "folder" : ""} ${active || selected ? "chosen" : ""}`}
                >
                  <button
                    type="button"
                    className="files-open"
                    onClick={() => openDriveItem(file)}
                    title={file.name}
                    aria-label={file.name}
                  >
                    {tile ? (
                      <FileThumbnail file={file} />
                    ) : (
                      <DriveFileTypeIcon isFolder={file.is_folder} mimeType={file.mime_type} />
                    )}
                    <span className="files-caption">
                      <span>{file.name}</span>
                      {(!file.is_folder || driveView === "list") && (
                        <small>
                          {fileMeta(file)}
                          {driveView === "list" && file.owner_name && " · " + file.owner_name}
                          {driveView === "list" && file.size_bytes ? " · " + formatDriveFileSize(file.size_bytes) : ""}
                        </small>
                      )}
                    </span>
                  </button>
                  <label className="files-share" title="Share with the assistant">
                    <input
                      type="checkbox"
                      aria-label={`Share ${file.name} with the assistant`}
                      checked={selected}
                      onChange={() => toggleDriveSelection(file.id)}
                    />
                  </label>
                  <button
                    aria-label={`More actions for ${file.name}`}
                    className="pa-btn files-menu"
                    onClick={() => setDriveRowMenuId((current) => (current === file.id ? null : file.id))}
                    type="button"
                  >
                    <MoreVertical size={16} />
                  </button>
                  {tile && active && (
                    <button
                      type="button"
                      className="files-ask"
                      onClick={() => {
                        if (!selected) toggleDriveSelection(file.id);
                        onAsk();
                      }}
                    >
                      <Sparkles size={14} />
                      Ask GWiz
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
        {menuFile && renderDriveItemMenu(menuFile)}
        {used != null && (
          <div className="files-storage">
            {limit && limit > 0 ? (
              <>
                <meter min={0} max={limit} value={used} aria-label="Storage" />
                {formatDriveFileSize(used)} of {formatDriveFileSize(limit)} used
              </>
            ) : (
              <>
                <Cloud size={16} />
                {formatDriveFileSize(used)} used in Drive
              </>
            )}
          </div>
        )}
        <div>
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
                      {activeDriveFile.export_links?.["application/pdf"] ? (
                        <a
                          className="secondary-button calendar-link-button"
                          href={activeDriveFile.export_links?.["application/pdf"]}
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
                  <button
                    type="button"
                    className="pa-btn"
                    aria-label="Close details"
                    onClick={() => setDriveDetailsOpen(false)}
                  >
                    <X size={16} />
                  </button>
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
                aria-label="Folder name"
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
                <button
                  className="dr-preview-button"
                  type="button"
                  aria-label={`Share ${drivePreviewFile.name} with the assistant`}
                  aria-pressed={selectedDriveFileIds.includes(drivePreviewFile.id)}
                  onClick={() => toggleDriveSelection(drivePreviewFile.id)}
                >
                  <Sparkles size={18} />
                </button>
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
                onClick={() => openDriveItem(driveGridFiles[drivePreviewIndex - 1])}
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
                onClick={() => openDriveItem(driveGridFiles[drivePreviewIndex + 1])}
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
