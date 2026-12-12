import { useEffect, useState } from "react";
import { CalendarDays, Check, Mail, Terminal } from "lucide-react";

import type { ConfirmationRecord } from "../../types";
import {
  formatCalendarWindow,
  splitRecipients,
  type ConfirmationAction,
  type ConfirmationDraft,
} from "./chatHelpers";

type ApprovalCardProps = {
  confirmation: ConfirmationRecord;
  draft: ConfirmationDraft;
  userEmail?: string | null;
  isPhone: boolean;
  busyAction: ConfirmationAction | null;
  canSubmit: boolean;
  destructiveConfirmed: boolean;
  onDraftChange: (updater: (current: ConfirmationDraft) => ConfirmationDraft) => void;
  onDestructiveChange: (checked: boolean) => void;
  onResolve: (action: ConfirmationAction) => void;
};

function getCardMeta(confirmation: ConfirmationRecord): {
  category: "email" | "calendar" | "other";
  heading: string;
  primaryLabel: string;
  busyLabel: string;
} {
  const { preview } = confirmation;
  const kind = preview.kind;

  if (kind === "gmail.send") {
    const isReply = Boolean(preview.thread_id || preview.mode === "reply");
    return {
      category: "email",
      heading: isReply ? "Send this reply?" : "Send this email?",
      primaryLabel: isReply ? "Send reply" : "Send email",
      busyLabel: "Sending…",
    };
  }
  if (kind === "gmail.draft") {
    return {
      category: "email",
      heading: "Save this draft?",
      primaryLabel: "Save draft",
      busyLabel: "Saving…",
    };
  }
  if (kind === "calendar.event_invite") {
    return {
      category: "calendar",
      heading: "Add this event?",
      primaryLabel: "Add event",
      busyLabel: "Adding…",
    };
  }
  if (kind === "calendar.event_update") {
    return {
      category: "calendar",
      heading: "Update this event?",
      primaryLabel: "Update event",
      busyLabel: "Updating…",
    };
  }
  if (kind === "calendar.event_cancel") {
    return {
      category: "calendar",
      heading: "Cancel this event?",
      primaryLabel: "Remove event",
      busyLabel: "Removing…",
    };
  }
  if (kind === "gmail.thread_archive") {
    return {
      category: "email",
      heading: "Archive this thread?",
      primaryLabel: "Archive thread",
      busyLabel: "Archiving…",
    };
  }
  if (kind === "gmail.thread_trash") {
    return {
      category: "email",
      heading: "Move thread to trash?",
      primaryLabel: "Move to trash",
      busyLabel: "Moving…",
    };
  }
  if (kind === "gmail.thread_label") {
    return {
      category: "email",
      heading: "Label this thread?",
      primaryLabel: "Apply label",
      busyLabel: "Applying…",
    };
  }
  return {
    category: "other",
    heading: preview.summary || "Approve this action?",
    primaryLabel: "Approve",
    busyLabel: "Approving…",
  };
}

/** Inline approval card for email, calendar, and Workspace write confirmations. */
export function ApprovalCard({
  confirmation,
  draft,
  userEmail,
  isPhone,
  busyAction,
  canSubmit,
  destructiveConfirmed,
  onDraftChange,
  onDestructiveChange,
  onResolve,
}: ApprovalCardProps) {
  const { preview } = confirmation;
  const editableFields = preview.editable_fields ?? [];
  const isEditable = editableFields.length > 0;
  const supportsRecipients = editableFields.includes("to");
  const supportsSubject = editableFields.includes("subject");
  const supportsBody = editableFields.includes("body");
  const recipients = splitRecipients(draft.to);
  const recipientOptions = preview.recipient_options ?? [];
  const needsRecipientInput = supportsRecipients && recipients.length === 0;

  const [isEditing, setIsEditing] = useState(() => isEditable && needsRecipientInput);

  useEffect(() => {
    const initialNeedsInput =
      (confirmation.preview.editable_fields ?? []).includes("to") &&
      (confirmation.preview.to ?? []).length === 0;
    setIsEditing(initialNeedsInput);
  }, [confirmation.id, confirmation.preview.editable_fields, confirmation.preview.to]);

  const meta = getCardMeta(confirmation);
  const whenText = formatCalendarWindow(preview);
  const isDisabled = Boolean(busyAction);
  const primaryDisabled =
    isDisabled ||
    !canSubmit ||
    (confirmation.risk_class === "destructive" && !destructiveConfirmed);

  const renderIcon = () => {
    if (meta.category === "calendar") {
      return <CalendarDays aria-hidden="true" size={16} strokeWidth={1.8} />;
    }
    if (meta.category === "email") {
      return <Mail aria-hidden="true" size={16} strokeWidth={1.8} />;
    }
    return <Terminal aria-hidden="true" size={16} strokeWidth={1.8} />;
  };

  const renderRecipientMatches = () => {
    if (!supportsRecipients || recipientOptions.length === 0) {
      return null;
    }
    return (
      <div className="gw-approval-field">
        <span className="gw-approval-field-label">Matches</span>
        <div className="gw-approval-matches">
          {recipientOptions.map((option) => (
            <button
              className={`gw-approval-match-btn gw-btn sq ${draft.to === option.email ? "active" : ""}`}
              disabled={isDisabled}
              key={option.email}
              onClick={() =>
                onDraftChange((current) => ({ ...current, to: option.email }))
              }
              type="button"
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>
    );
  };

  const renderEditForm = () => (
    <div className="gw-approval-edit-grid">
      {renderRecipientMatches()}

      {supportsRecipients ? (
        <label className="gw-approval-field">
          <span className="gw-approval-field-label">
            {meta.category === "calendar" ? "Guests" : "To"}
          </span>
          <input
            className="gw-approval-input sq"
            disabled={isDisabled}
            onChange={(event) =>
              onDraftChange((current) => ({ ...current, to: event.target.value }))
            }
            placeholder={
              recipientOptions.length > 0
                ? "Choose a match above or enter an email"
                : "Enter email address"
            }
            type="text"
            value={draft.to}
          />
        </label>
      ) : null}

      {supportsSubject ? (
        <label className="gw-approval-field">
          <span className="gw-approval-field-label">
            {meta.category === "calendar" ? "Event title" : "Subject"}
          </span>
          <input
            className="gw-approval-input sq"
            disabled={isDisabled}
            onChange={(event) =>
              onDraftChange((current) => ({ ...current, subject: event.target.value }))
            }
            type="text"
            value={draft.subject}
          />
        </label>
      ) : null}

      {meta.category === "calendar" && whenText ? (
        <div className="gw-approval-calendar-time">{whenText}</div>
      ) : null}

      {supportsBody ? (
        <label className="gw-approval-field">
          <span className="gw-approval-field-label">
            {meta.category === "calendar" ? "Description" : "Body"}
          </span>
          <textarea
            className="gw-approval-textarea sq"
            disabled={isDisabled}
            onChange={(event) =>
              onDraftChange((current) => ({ ...current, body: event.target.value }))
            }
            rows={meta.category === "calendar" ? 3 : 5}
            value={draft.body}
          />
        </label>
      ) : null}
    </div>
  );

  const renderReviewBody = () => {
    if (meta.category === "calendar") {
      const calendarName =
        preview.calendar_id && preview.calendar_id !== "primary"
          ? preview.calendar_id
          : "Personal";
      return (
        <div className="gw-approval-calendar-review">
          <div className="gw-approval-calendar-head">
            <span className="gw-approval-calendar-title">
              {draft.subject || preview.summary}
            </span>
            {whenText ? <span className="gw-approval-calendar-time">{whenText}</span> : null}
          </div>

          <div className="gw-approval-chips">
            <span className="gw-approval-chip">Calendar: {calendarName}</span>
            <span className="gw-approval-chip">
              {recipients.length > 0 ? `Guests: ${recipients.join(", ")}` : "No guests"}
            </span>
            {preview.location ? (
              <span className="gw-approval-chip">{preview.location}</span>
            ) : null}
            {preview.availability_checked ? (
              <span className="gw-approval-chip gw-approval-chip--ok">
                <Check aria-hidden="true" size={13} strokeWidth={2.4} />
                No clashes
              </span>
            ) : preview.availability_required ? (
              <span className="gw-approval-chip">Checks availability on add</span>
            ) : null}
          </div>

          {draft.body.trim() ? (
            <div className="gw-approval-body-box sq">{draft.body}</div>
          ) : null}
        </div>
      );
    }

    if (meta.category === "email" && (supportsRecipients || supportsSubject || supportsBody)) {
      const isReply = Boolean(preview.thread_id || preview.mode === "reply");
      return (
        <div className="gw-approval-email-review">
          <div className={`gw-approval-meta-grid ${isPhone ? "gw-approval-meta-grid--phone" : ""}`}>
            <span className="gw-approval-meta-key">To</span>
            <span className="gw-approval-meta-val">
              {recipients.length > 0 ? (
                <span className="gw-approval-recipient-list">
                  {recipients.map((addr) => (
                    <span className="gw-approval-recipient-pill" key={addr}>
                      {addr}
                    </span>
                  ))}
                </span>
              ) : (
                <span className="gw-approval-missing">
                  {preview.recipient_hint || "Recipient needed"}
                </span>
              )}
            </span>

            <span className="gw-approval-meta-key">Subject</span>
            <span className="gw-approval-meta-val gw-approval-subject">{draft.subject}</span>
          </div>

          {draft.body.trim() ? (
            <div className="gw-approval-body-box sq">{draft.body}</div>
          ) : null}

          {userEmail && preview.kind === "gmail.send" ? (
            <p className="gw-approval-footnote">
              {isReply ? `Replies in the same thread, from ${userEmail}` : `Sends from ${userEmail}`}
            </p>
          ) : null}
        </div>
      );
    }

    return (
      <div className="gw-approval-generic">
        <p className="gw-approval-generic-summary">{preview.summary}</p>
        {preview.subject ? <p className="gw-approval-meta-line">{preview.subject}</p> : null}
        {preview.label_name ? (
          <p className="gw-approval-meta-line">Label: {preview.label_name}</p>
        ) : null}
        {confirmation.argv.length > 0 ? (
          <details className="gw-approval-raw">
            <summary>Command details</summary>
            <pre>{confirmation.argv.join(" ")}</pre>
          </details>
        ) : null}
      </div>
    );
  };

  const primaryBtn = (
    <button
      className="gw-approval-primary gw-btn gw-btn-primary sq"
      disabled={primaryDisabled}
      onClick={() => onResolve("approve")}
      type="button"
    >
      <Check aria-hidden="true" size={16} strokeWidth={2.2} />
      <span>{busyAction === "approve" ? meta.busyLabel : meta.primaryLabel}</span>
    </button>
  );

  const editBtn = isEditable ? (
    <button
      className="gw-approval-edit gw-btn gw-btn-secondary sq"
      disabled={isDisabled}
      onClick={() => setIsEditing((current) => !current)}
      type="button"
    >
      {isEditing ? "Preview" : "Edit"}
    </button>
  ) : null;

  const cancelBtn = (
    <button
      className="gw-approval-cancel gw-btn gw-btn-ghost sq"
      disabled={isDisabled}
      onClick={() => onResolve("cancel")}
      type="button"
    >
      {busyAction === "cancel" ? "Cancelling…" : "Cancel"}
    </button>
  );

  return (
    <aside
      aria-label={meta.heading}
      className={`gw-approval-card sq ${isPhone ? "gw-approval-card--phone" : ""}`}
    >
      <div className="gw-approval-header">
        {!isPhone ? (
          <span aria-hidden="true" className="gw-approval-icon sq">
            {renderIcon()}
          </span>
        ) : null}
        <h3 className="gw-approval-title">{meta.heading}</h3>
        <span className="gw-approval-badge">Needs your OK</span>
      </div>

      {isEditable && isEditing ? renderEditForm() : renderReviewBody()}

      {confirmation.risk_class === "destructive" ? (
        <label className="gw-approval-destructive">
          <input
            checked={destructiveConfirmed}
            disabled={isDisabled}
            onChange={(event) => onDestructiveChange(event.target.checked)}
            type="checkbox"
          />
          <span>I understand this will move the selected Gmail thread to trash.</span>
        </label>
      ) : null}

      {isPhone ? (
        <div className="gw-approval-actions gw-approval-actions--phone">
          {primaryBtn}
          <div className={`gw-approval-actions-row ${!editBtn ? "single" : ""}`}>
            {editBtn}
            {cancelBtn}
          </div>
        </div>
      ) : (
        <div className="gw-approval-actions">
          {primaryBtn}
          {editBtn}
          {cancelBtn}
        </div>
      )}
    </aside>
  );
}
