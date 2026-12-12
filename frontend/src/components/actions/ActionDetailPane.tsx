import { useState } from "react";
import { Check, CircleAlert, CornerUpLeft, RotateCcw, Send, Sparkles } from "lucide-react";

import type { ActionDraft, ActionItem, UpdateActionRequest } from "../../types";

import "./ActionsListPane.css";

type Props = {
  item: ActionItem | null;
  busy: boolean;
  onUpdate: (payload: UpdateActionRequest) => void;
  onRefine: (instruction: string) => Promise<string | null>;
  onExecute: (draft: ActionDraft) => void;
  // "pane" = full detail pane (Actions tab); "bar" = compact bar (Gmail reader).
  variant?: "pane" | "bar";
};

const splitAddrs = (value: string): string[] => value.split(",").map((x) => x.trim()).filter(Boolean);

function contextString(item: ActionItem, key: string): string | null {
  const value = item.context?.[key];
  return typeof value === "string" && value.trim() ? value : null;
}

export function ActionDetailPane({ item, busy, onUpdate, onRefine, onExecute, variant = "pane" }: Props) {
  // Seeded once per item (App keys this component by item.id, so it remounts on
  // selection). User edits persist locally; status reads from the item prop.
  const [to, setTo] = useState((item?.draft?.to ?? []).join(", "));
  const [cc, setCc] = useState((item?.draft?.cc ?? []).join(", "));
  const [body, setBody] = useState(item?.draft?.body ?? item?.ai_draft ?? "");
  const [refineInput, setRefineInput] = useState("");
  const [refining, setRefining] = useState(false);

  if (!item) {
    if (variant === "bar") return null;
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
  const isReply = item.kind === "reply_needed";
  const snippet = contextString(item, "snippet");
  const steps = contextString(item, "suggested_steps");
  const sending = item.exec_status === "executing";
  const sent = item.exec_status === "sent";

  const submitRefine = async () => {
    const instruction = refineInput.trim();
    if (!instruction || refining) return;
    setRefining(true);
    try {
      const newBody = await onRefine(instruction);
      if (newBody != null) setBody(newBody);
      setRefineInput("");
    } catch (err) {
      console.error("Failed to refine reply", err);
    } finally {
      setRefining(false);
    }
  };

  const proceed = () => {
    onExecute({
      to: splitAddrs(to),
      cc: splitAddrs(cc),
      bcc: item.draft?.bcc ?? [],
      subject: item.draft?.subject ?? "",
      body,
      in_reply_to: item.draft?.in_reply_to ?? null,
      references: item.draft?.references ?? null,
    });
  };

  const sendNotice = item.exec_status === "failed" || item.exec_status === "unknown" ? (
    <div role="alert" className="actions-error">
      <CircleAlert size={18} strokeWidth={1.8} aria-hidden="true" />
      <strong>
        {item.exec_status === "failed"
          ? "Couldn't send your reply."
          : "Couldn't confirm the send. Check your Sent folder before retrying."}
      </strong>
    </div>
  ) : null;

  const body_content = (
    <div className="act-detail-body">
      <div className="act-bar">
        {item.summary ? (
          <div className="act-bar-row">
            <span className="act-bar-label">Summary</span>
            <p>{item.summary}</p>
          </div>
        ) : null}
        {isReply || steps ? (
          <div className="act-bar-row">
            <span className="act-bar-label">Suggestion</span>
            <p>{isReply ? "Review and send the reply below." : steps}</p>
          </div>
        ) : null}
      </div>

      {variant === "pane" && snippet ? (
        <div className="act-detail-snippet">
          <p className="eyebrow">From the thread</p>
          <p>{snippet}</p>
        </div>
      ) : null}

      {isReply && !isCompleted ? (
        <div className="act-reply">
          <label className="act-field">
            <span>To</span>
            <input className="act-input" value={to} onChange={(e) => setTo(e.target.value)} placeholder="recipient@example.com" />
          </label>
          <label className="act-field">
            <span>Cc</span>
            <input className="act-input" value={cc} onChange={(e) => setCc(e.target.value)} placeholder="(optional)" />
          </label>
          <textarea aria-label="Reply body" className="act-textarea" rows={variant === "bar" ? 5 : 7} value={body} onChange={(e) => setBody(e.target.value)} />
          <div className="act-refine">
            <Sparkles size={14} aria-hidden="true" />
            <input
              className="act-input"
              onChange={(e) => setRefineInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void submitRefine();
                }
              }}
              placeholder="Tell the assistant how to change this reply…"
              value={refineInput}
            />
            <button
              className="secondary-button compact-button"
              disabled={refining || busy || !refineInput.trim()}
              onClick={() => void submitRefine()}
              type="button"
            >
              {refining ? "…" : "Refine"}
            </button>
          </div>
        </div>
      ) : null}

      {item.kind === "action_needed" && steps && !isCompleted ? (
        <div className="act-detail-steps">
          <p className="eyebrow">Suggested steps</p>
          <p>{steps}</p>
        </div>
      ) : null}

      {isCompleted ? (
        <p className="act-detail-status">
          {item.completion_reason === "sent" ? "Reply sent." : `Marked ${item.completion_reason ?? "done"}.`}
        </p>
      ) : null}
    </div>
  );

  const footer = (
    <footer className="act-detail-actions">
      {isCompleted ? (
        <button className="secondary-button" disabled={busy} onClick={() => onUpdate({ status: "pending" })} type="button">
          <RotateCcw size={15} aria-hidden="true" /> Reopen
        </button>
      ) : isReply ? (
        <>
          <button className="primary-button" disabled={busy || sending} onClick={proceed} type="button">
            <Send size={15} aria-hidden="true" /> {sending ? "Sending…" : sent ? "Sent ✓" : "Proceed (send)"}
          </button>
          <button
            className="secondary-button"
            disabled={busy}
            onClick={() => onUpdate({ status: "completed", completion_reason: "tackled" })}
            type="button"
          >
            Mark tackled
          </button>
        </>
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
  );

  if (variant === "bar") {
    return (
      <div className="gm-action-bar">
        <div className="gm-action-bar-label">
          <CornerUpLeft size={13} aria-hidden="true" /> Suggested action
        </div>
        {sendNotice}
        {body_content}
        {footer}
      </div>
    );
  }

  return (
    <section className="workspace-service panel-surface act-detail-shell">
      <header className="act-detail-head">
        <span className={`act-detail-kind act-kind--${item.kind}`}>{item.kind.replace("_", " ")}</span>
        <h3>{item.title}</h3>
      </header>
      {sendNotice}
      {body_content}
      {footer}
    </section>
  );
}
