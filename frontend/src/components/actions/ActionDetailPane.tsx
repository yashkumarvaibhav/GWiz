import { Check, CornerUpLeft, RotateCcw } from "lucide-react";

import type { ActionItem, UpdateActionRequest } from "../../types";

type Props = {
  item: ActionItem | null;
  busy: boolean;
  onUpdate: (payload: UpdateActionRequest) => void;
};

function contextString(item: ActionItem, key: string): string | null {
  const value = item.context?.[key];
  return typeof value === "string" && value.trim() ? value : null;
}

export function ActionDetailPane({ item, busy, onUpdate }: Props) {
  if (!item) {
    return (
      <section className="workspace-service panel-surface act-detail-shell">
        <div className="act-detail-empty">
          <p>Select an item to see what needs you.</p>
        </div>
      </section>
    );
  }

  const isCompleted = item.status === "completed";
  const isRead = item.kind === "announcement" || item.kind === "bulk_digest";
  const snippet = contextString(item, "snippet");
  const steps = contextString(item, "suggested_steps");
  const draftBody = item.draft?.body || item.ai_draft || "";
  const draftTo = item.draft?.to ?? [];

  return (
    <section className="workspace-service panel-surface act-detail-shell">
      <header className="act-detail-head">
        <span className={`act-detail-kind act-kind--${item.kind}`}>{item.kind.replace("_", " ")}</span>
        <h3>{item.title}</h3>
        {item.summary ? <p className="act-detail-summary">{item.summary}</p> : null}
      </header>

      <div className="act-detail-body">
        {snippet ? (
          <div className="act-detail-snippet">
            <p className="eyebrow">From the thread</p>
            <p>{snippet}</p>
          </div>
        ) : null}

        {item.kind === "action_needed" && steps ? (
          <div className="act-detail-steps">
            <p className="eyebrow">Suggested steps</p>
            <p>{steps}</p>
          </div>
        ) : null}

        {item.kind === "reply_needed" ? (
          <div className="act-detail-draft">
            <p className="eyebrow">Suggested reply{draftTo.length ? ` · to ${draftTo.join(", ")}` : ""}</p>
            <div className="act-draft-preview">{draftBody || "No draft yet."}</div>
            <p className="act-detail-hint">Editing, refining and sending arrive with the next update.</p>
          </div>
        ) : null}

        {isCompleted ? (
          <p className="act-detail-status">
            {item.completion_reason === "sent"
              ? `Reply sent${item.sent_message_id ? "." : "."}`
              : `Marked ${item.completion_reason ?? "done"}.`}
          </p>
        ) : null}
      </div>

      <footer className="act-detail-actions">
        {isCompleted ? (
          <button className="secondary-button" disabled={busy} onClick={() => onUpdate({ status: "pending" })} type="button">
            <RotateCcw size={15} aria-hidden="true" /> Reopen
          </button>
        ) : isRead ? (
          <button
            className="primary-button"
            disabled={busy}
            onClick={() => onUpdate({ status: "completed", completion_reason: "read" })}
            type="button"
          >
            <Check size={15} aria-hidden="true" /> {item.kind === "bulk_digest" ? "Clear all" : "Mark as read"}
          </button>
        ) : (
          <button
            className="primary-button"
            disabled={busy}
            onClick={() => onUpdate({ status: "completed", completion_reason: "tackled" })}
            type="button"
          >
            <CornerUpLeft size={15} aria-hidden="true" /> Mark as tackled
          </button>
        )}
      </footer>
    </section>
  );
}
