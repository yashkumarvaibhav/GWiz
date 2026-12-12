export type WorkspaceService =
  | "gmail"
  | "calendar"
  | "drive"
  | "docs"
  | "sheets"
  | "slides"
  | "people"
  | "classroom"
  | "chat"
  | "tasks";

export type WorkspaceServiceMeta = {
  id: WorkspaceService;
  label: string;
};

export const WORKSPACE_SERVICES: readonly WorkspaceServiceMeta[] = [
  { id: "gmail", label: "Gmail" },
  { id: "calendar", label: "Calendar" },
  { id: "drive", label: "Drive" },
  { id: "docs", label: "Docs" },
  { id: "sheets", label: "Sheets" },
  { id: "slides", label: "Slides" },
  { id: "people", label: "Contacts" },
  { id: "classroom", label: "Classroom" },
  { id: "chat", label: "Google Chat" },
  { id: "tasks", label: "Tasks" },
];

export type ViewportTier = "desktop" | "laptop" | "tablet" | "phone";
export type SidebarMode = "chats" | "actions" | "invites";
export type PhoneTab = "chat" | "actions" | "workspace";
