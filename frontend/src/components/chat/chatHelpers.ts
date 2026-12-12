import { RequestError } from "../../api";
import type {
  ConfirmationPreview,
  MessageAttachment,
  MessageMetadata,
  StoredMessage,
  ToolCallRecord,
} from "../../types";
import type { WorkspaceService } from "../shell/types";

export type ConfirmationAction = "approve" | "edit" | "cancel";

export type ConfirmationDraft = {
  to: string;
  subject: string;
  body: string;
};

export type ChatContextChipInfo = {
  key: string;
  service: WorkspaceService;
  label: string;
  dismissLabel: string;
  clearKind: "selection" | "dismiss";
};

export type WorkingStepItem = {
  id: string;
  label: string;
  status: "done" | "active" | "pending";
};

export type ResultChipInfo = {
  variant: "done" | "unsure";
  text: string;
  actionLabel?: string;
  actionTarget?: "gmail" | "calendar";
  detailsMarkdown?: string;
  wasEdited?: boolean;
};

export type ChatNoticeItem = {
  id: string;
  variant: "reconnect" | "permission" | "busy" | "error" | "offline";
  title?: string;
  detail: string;
  actionLabel?: string;
  actionBusy?: boolean;
  onAction?: () => void;
  dismissLabel?: string;
  onDismiss?: () => void;
  service?: WorkspaceService;
};

export function parseMessageMetadata(value: string | null | undefined): MessageMetadata | null {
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

export function createOptimisticUserMessage(
  content: string,
  attachments: MessageAttachment[] = [],
): StoredMessage {
  const randomId =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

  return {
    id: `optimistic-user-${randomId}`,
    role: "user",
    content,
    view_context_json: attachments.length ? JSON.stringify({ attachments }) : undefined,
    ts: new Date().toISOString(),
  };
}

export function parseViewContextAttachments(value: string | null | undefined): MessageAttachment[] {
  if (!value) {
    return [];
  }
  try {
    const parsed = JSON.parse(value) as { attachments?: unknown };
    if (!parsed || !Array.isArray(parsed.attachments)) {
      return [];
    }
    return parsed.attachments.flatMap((item) => {
      if (!item || typeof item !== "object") {
        return [];
      }
      const record = item as Record<string, unknown>;
      const uploadId = typeof record.upload_id === "string" ? record.upload_id : "";
      if (!uploadId) {
        return [];
      }
      return [
        {
          upload_id: uploadId,
          filename: typeof record.filename === "string" ? record.filename : "attachment",
          mime_type: typeof record.mime_type === "string" ? record.mime_type : undefined,
          size_bytes: typeof record.size_bytes === "number" ? record.size_bytes : null,
        },
      ];
    });
  } catch {
    return [];
  }
}

export function formatAttachmentSize(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || bytes <= 0) {
    return "";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(0)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function messageElementId(messageId: string): string {
  return `message-${messageId}`;
}

export function buildConfirmationDraft(
  preview: ConfirmationPreview | null | undefined,
): ConfirmationDraft {
  return {
    to: (preview?.to ?? []).join(", "),
    subject: preview?.subject ?? preview?.title ?? "",
    body: preview?.body ?? preview?.body_preview ?? "",
  };
}

export function splitRecipients(value: string): string[] {
  return value
    .split(",")
    .map((recipient) => recipient.trim())
    .filter(Boolean);
}

export function editableConfirmationPayload(
  draft: ConfirmationDraft,
  editableFields: string[],
): { to?: string[]; subject?: string; body?: string } {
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

export function formatCalendarWindow(preview: ConfirmationPreview): string {
  if (preview.when_label?.trim()) {
    return preview.when_label.trim();
  }
  if (!preview.start) {
    return "";
  }
  const start = new Date(preview.start);
  if (Number.isNaN(start.getTime())) {
    return preview.start;
  }
  const day = start.toLocaleDateString([], {
    weekday: "long",
    month: "short",
    day: "numeric",
  });
  const startTime = start.toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  });
  if (!preview.end) {
    return `${day} · ${startTime}`;
  }
  const end = new Date(preview.end);
  if (Number.isNaN(end.getTime())) {
    return `${day} · ${startTime}`;
  }
  const endTime = end.toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  });
  return preview.time_zone
    ? `${day} · ${startTime} – ${endTime} (${preview.time_zone})`
    : `${day} · ${startTime} – ${endTime}`;
}

function extractSubjectFromResult(result: unknown): string | null {
  if (!result || typeof result !== "object") {
    return null;
  }
  const obj = result as Record<string, unknown>;
  if (typeof obj.step_label === "string" && obj.step_label.trim()) {
    return obj.step_label.trim();
  }
  if (typeof obj.subject === "string" && obj.subject.trim()) {
    return obj.subject.trim();
  }
  if (typeof obj.title === "string" && obj.title.trim()) {
    return obj.title.trim();
  }
  if (typeof obj.name === "string" && obj.name.trim()) {
    return obj.name.trim();
  }
  const messages = obj.messages;
  if (Array.isArray(messages) && messages.length > 0) {
    const first = messages[0] as Record<string, unknown> | null;
    const payload = first?.payload as Record<string, unknown> | undefined;
    const headers = payload?.headers;
    if (Array.isArray(headers)) {
      const subj = headers.find(
        (h): h is { name: string; value: string } =>
          Boolean(h && typeof h === "object" && (h as Record<string, unknown>).name === "Subject"),
      );
      if (subj?.value?.trim()) {
        return subj.value.trim();
      }
    }
  }
  return null;
}

export function formatToolCallStep(toolCall: ToolCallRecord): string {
  const resultObj =
    toolCall.result_json && typeof toolCall.result_json === "object"
      ? (toolCall.result_json as Record<string, unknown>)
      : null;

  if (resultObj && typeof resultObj.step_label === "string" && resultObj.step_label.trim()) {
    return resultObj.step_label.trim();
  }

  const labelFromResult = extractSubjectFromResult(toolCall.result_json);
  const argvJoined = toolCall.argv.join(" ").toLowerCase();

  if (toolCall.tool === "panel_snapshot") {
    return "Read the open workspace item";
  }
  if (toolCall.tool === "present_table") {
    return labelFromResult ? `Formatted “${labelFromResult}”` : "Organized table results";
  }
  if (toolCall.tool === "drive_upload_staged") {
    return labelFromResult ? `Uploaded “${labelFromResult}” to Drive` : "Uploaded attachment to Drive";
  }
  if (toolCall.tool === "read_staged_attachment") {
    return labelFromResult ? `Read attachment “${labelFromResult}”` : "Read attached file";
  }
  if (toolCall.tool === "remember") {
    return "Saved memory note";
  }
  if (toolCall.tool === "gws_help" || toolCall.tool === "gws_schema") {
    return "Checked Workspace command format";
  }

  if (argvJoined.includes("gmail")) {
    if (argvJoined.includes("threads get") || argvJoined.includes("messages get")) {
      return labelFromResult ? `Read “${labelFromResult}”` : "Read Gmail thread";
    }
    if (argvJoined.includes("threads list") || argvJoined.includes("messages list")) {
      return "Searched Gmail";
    }
    if (argvJoined.includes("send")) {
      return "Sent Gmail message";
    }
    if (argvJoined.includes("draft")) {
      return "Created Gmail draft";
    }
    if (argvJoined.includes("modify") || argvJoined.includes("trash")) {
      return "Updated Gmail thread";
    }
    return "Checked Gmail";
  }

  if (argvJoined.includes("calendar")) {
    if (argvJoined.includes("freebusy")) {
      return "Checked calendar availability";
    }
    if (argvJoined.includes("events list")) {
      return "Checked your calendar";
    }
    if (argvJoined.includes("events insert")) {
      return labelFromResult ? `Prepared “${labelFromResult}”` : "Added calendar event";
    }
    if (argvJoined.includes("events patch")) {
      return "Updated calendar event";
    }
    if (argvJoined.includes("events delete")) {
      return "Removed calendar event";
    }
    return "Checked Calendar";
  }

  if (argvJoined.includes("drive")) {
    if (argvJoined.includes("files list")) {
      return "Checked recent Drive files";
    }
    if (argvJoined.includes("files get")) {
      return labelFromResult ? `Opened “${labelFromResult}”` : "Read Drive file";
    }
    return "Checked Drive";
  }

  if (argvJoined.includes("tasks")) {
    return "Checked Google Tasks";
  }
  if (argvJoined.includes("classroom")) {
    return "Checked Classroom";
  }
  if (argvJoined.includes("people")) {
    return "Looked up Contacts";
  }
  if (argvJoined.includes("chat")) {
    return "Checked Google Chat";
  }

  return toolCall.exit_code === 0
    ? `Ran ${toolCall.tool.replace(/_/g, " ")}`
    : `Attempted ${toolCall.tool.replace(/_/g, " ")}`;
}

function extractReceiptBullet(content: string, field: string): string | null {
  const escaped = field.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = content.match(new RegExp(`^-\\s*\\*\\*${escaped}:\\*\\*\\s*(.+)$`, "m"));
  return match?.[1]?.trim() ?? null;
}

export function parseActionReceipt(
  message: StoredMessage,
  toolCalls: ToolCallRecord[],
): ResultChipInfo | null {
  const metadata = parseMessageMetadata(message.metadata_json);
  const isReceipt = Boolean(metadata?._action_receipt_for_confirmation);
  const hasFailedMutation = toolCalls.some(
    (tc) =>
      tc.exit_code !== 0 &&
      (tc.argv.join(" ").includes("send") ||
        tc.argv.join(" ").includes("insert") ||
        tc.argv.join(" ").includes("patch") ||
        tc.argv.join(" ").includes("delete")),
  );

  if (
    hasFailedMutation ||
    message.content.includes("failed to execute") ||
    message.content.startsWith("Not sure it ")
  ) {
    const isMail =
      message.content.toLowerCase().includes("email") ||
      message.content.toLowerCase().includes("sent") ||
      toolCalls.some((tc) => tc.argv.join(" ").toLowerCase().includes("gmail"));
    return {
      variant: "unsure",
      text: isMail
        ? "Not sure it was sent. Check Sent before retrying."
        : "Not sure it went through. Check before retrying.",
      actionLabel: isMail ? "Check Sent" : undefined,
      actionTarget: isMail ? "gmail" : undefined,
    };
  }

  if (!isReceipt) {
    return null;
  }

  const content = message.content;
  const wasEdited = metadata?._action_receipt_decision === "edited_and_approved";
  const to = extractReceiptBullet(content, "To");
  const title = extractReceiptBullet(content, "Title");
  const when = extractReceiptBullet(content, "When");

  if (content.includes("Sent email") || content.includes("Drafted email")) {
    const isDraft = content.includes("Drafted email");
    const target = to ? to.split(",")[0]?.trim() : "";
    const verb = isDraft ? "Draft saved" : "Sent";
    const text = target ? `${verb} to ${target}` : isDraft ? "Email draft saved" : "Email sent";
    return {
      variant: "done",
      text,
      actionLabel: "View in Gmail",
      actionTarget: "gmail",
      detailsMarkdown: content,
      wasEdited,
    };
  }

  if (
    content.includes("Sent calendar invite") ||
    content.includes("Updated calendar event") ||
    content.includes("Cancelled calendar event")
  ) {
    const verb = content.includes("Cancelled")
      ? "Cancelled"
      : content.includes("Updated")
        ? "Updated"
        : "Added";
    const parts = [title ? `${verb} “${title}”` : `${verb} calendar event`, when].filter(Boolean);
    return {
      variant: "done",
      text: parts.join(", "),
      actionLabel: "View in Calendar",
      actionTarget: "calendar",
      detailsMarkdown: content,
      wasEdited,
    };
  }

  const firstLine = content.split("\n")[0]?.replace(/\*\*/g, "").replace(/\*.*?\*/g, "").replace(/:$/, "").trim();
  return {
    variant: "done",
    text: firstLine || "Action completed",
    detailsMarkdown: content,
    wasEdited,
  };
}

export function isAiBusyError(error: unknown): boolean {
  if (error instanceof RequestError) {
    if (error.status === 429 || error.status === 503) {
      return true;
    }
    if (error.code && /rate|quota|busy|limit|exhausted/i.test(error.code)) {
      return true;
    }
  }
  const message = error instanceof Error ? error.message : typeof error === "string" ? error : "";
  return /rate limit|quota|resource_exhausted|busy right now|hit its limit|no model with quota/i.test(
    message,
  );
}

const SERVICE_WORK_LABELS: Record<WorkspaceService, string> = {
  gmail: "Checking Gmail…",
  calendar: "Checking your calendar…",
  drive: "Checking Drive files…",
  docs: "Reading Docs…",
  sheets: "Reading Sheets…",
  slides: "Reading Slides…",
  people: "Checking Contacts…",
  classroom: "Checking Classroom…",
  chat: "Checking Google Chat…",
  tasks: "Checking Google Tasks…",
};

export function buildWorkingSteps(
  activeService: WorkspaceService,
  contextChip: ChatContextChipInfo | null,
  elapsedSeconds: number,
  promptText: string,
): WorkingStepItem[] {
  const lower = promptText.toLowerCase();
  const inferredService: WorkspaceService =
    lower.includes("calendar") || lower.includes("schedule") || lower.includes("thursday") || lower.includes("meeting")
      ? "calendar"
      : lower.includes("drive") || lower.includes("file") || lower.includes("doc")
        ? "drive"
        : lower.includes("mail") || lower.includes("email") || lower.includes("reply") || lower.includes("inbox")
          ? "gmail"
          : activeService;

  const firstLabel = contextChip
    ? `Read “${contextChip.label}”`
    : inferredService === "calendar"
      ? "Checked calendar context"
      : inferredService === "drive"
        ? "Checked Drive context"
        : "Read your request";

  const secondLabel = SERVICE_WORK_LABELS[inferredService] ?? "Checking Workspace…";
  const thirdLabel =
    lower.includes("reply") || lower.includes("draft") || lower.includes("send") || lower.includes("email")
      ? "Draft the reply"
      : lower.includes("calendar") || lower.includes("event") || lower.includes("schedule")
        ? "Prepare the answer"
        : "Write the summary";

  if (elapsedSeconds < 2) {
    return [
      { id: "step-1", label: firstLabel, status: "active" },
      { id: "step-2", label: secondLabel, status: "pending" },
      { id: "step-3", label: thirdLabel, status: "pending" },
    ];
  }

  return [
    { id: "step-1", label: firstLabel, status: "done" },
    { id: "step-2", label: secondLabel, status: "active" },
    { id: "step-3", label: thirdLabel, status: "pending" },
  ];
}
