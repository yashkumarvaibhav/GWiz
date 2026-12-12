import { useEffect, useRef, useState, type FocusEvent } from "react";
import { ArrowLeft, Check, CircleAlert, CornerUpLeft, ExternalLink, RotateCcw, Send, Sparkles } from "lucide-react";

import type { ActionDraft, ActionItem, UpdateActionRequest } from "../../types";

import "./ActionsListPane.css";
import "./ActionDetailPane.css";

type Props = {
  item: ActionItem | null;
  busy: boolean;
  dailyLimitReached?: boolean;
  onUpdate: (payload: UpdateActionRequest) => void;
  onRefine: (instruction: string) => Promise<string | null>;
  onExecute: (draft: ActionDraft) => void;
  onAskInChat?: () => void;
  onBack?: () => void;
  // "pane" = full detail pane (Actions tab); "bar" = compact bar (Gmail reader).
  variant?: "pane" | "bar";
};

const splitAddrs = (value: string): string[] => value.split(",").map((x) => x.trim()).filter(Boolean);

function contextString(item: ActionItem, key: string): string | null {
  const value = item.context?.[key];
  return typeof value === "string" && value.trim() ? value : null;
}

function recipientFirstName(item: ActionItem): string | null {
  const sender = contextString(item, "sender");
  if (!sender) return null;
  const cleaned = sender.split("<")[0].trim().replace(/^"|"$/g, "");
  if (!cleaned || cleaned.includes("@")) return null;
  return cleaned.split(/\s+/)[0] || null;
}

const kindLabels = {
  reply_needed: "Reply needed",
  action_needed: "Action needed",
  announcement: "Announcement",
  bulk_digest: "Bulk digest",
};

function messageDate(timestamp: string | null | undefined) {
  if (!timestamp) return null;
  const date = new Date(Number(timestamp) || timestamp);
  if (Number.isNaN(date.getTime())) return null;
  const day = date.toDateString() === new Date().toDateString()
    ? "today"
    : date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  return `${day}, ${date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`;
}

function scrollFieldIntoView(field: HTMLElement) {
  const scroller = field.closest(".gw-detail-scroll");
  if (!(scroller instanceof HTMLElement)) {
    field.scrollIntoView({ block: "center" });
    return;
  }
  const fieldRect = field.getBoundingClientRect();
  const scrollerRect = scroller.getBoundingClientRect();
  if (window.matchMedia("(max-width: 767px)").matches) {
    // The footer is outside the scrollport. Center within the remaining space.
    scroller.scrollTop += fieldRect.top - scrollerRect.top + (fieldRect.height - scroller.clientHeight) / 2;
    return;
  }
  const padding = 12;
  if (fieldRect.top < scrollerRect.top + padding) {
    scroller.scrollTop -= scrollerRect.top + padding - fieldRect.top;
  } else if (fieldRect.bottom > scrollerRect.bottom - padding) {
    scroller.scrollTop += fieldRect.bottom - (scrollerRect.bottom - padding);
  }
}

export function ActionDetailPane({
  item,
  busy,
  dailyLimitReached = false,
  onUpdate,
  onRefine,
  onExecute,
  onAskInChat,
  onBack,
  variant = "pane",
}: Props) {
  // Seeded once per item (App keys this component by item.id, so it remounts on
  // selection). User edits persist locally; status reads from the item prop.
  const [to, setTo] = useState((item?.draft?.to ?? []).join(", "));
  const [cc, setCc] = useState((item?.draft?.cc ?? []).join(", "));
  const [body, setBody] = useState(item?.draft?.body ?? item?.ai_draft ?? "");
  const [refineInput, setRefineInput] = useState("");
  const [refining, setRefining] = useState(false);
  const paneRef = useRef<HTMLElement | null>(null);

  // The parent persists the draft before executing and refreshing the item.
  const [sendRequested, setSendRequested] = useState(false);
  useEffect(() => {
    if (!busy) setSendRequested(false);
  }, [busy]);

  const isPhonePane = Boolean(onBack);
  useEffect(() => {
    const pane = paneRef.current;
    const scroller = pane?.querySelector(".gw-detail-scroll");
    if (!pane || !scroller) return;

    const revealEditor = () => {
      const field = document.activeElement;
      if ((field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) && scroller.contains(field)) {
        scrollFieldIntoView(field);
      }
    };
    const viewport = window.visualViewport;
    const fitViewport = () => {
      // A software keyboard can shrink only the visual viewport, leaving 100dvh unchanged.
      if (isPhonePane && viewport) pane.style.maxHeight = `${viewport.height}px`;
      revealEditor();
    };

    // Measure again after flex layout settles, before the resized pane paints.
    const observer = new ResizeObserver(revealEditor);
    observer.observe(scroller);
    fitViewport();
    viewport?.addEventListener("resize", fitViewport);
    return () => {
      observer.disconnect();
      viewport?.removeEventListener("resize", fitViewport);
      pane.style.removeProperty("max-height");
    };
  }, [variant, item?.id, isPhonePane]);

  if (!item) {
    if (variant === "bar") return null;
    return (
      <section className="act-detail-shell gw-detail">
        <div className="gw-detail-empty">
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
  const inFlight = sending || (sendRequested && busy);
  const unsure = item.exec_status === "unknown";
  const locked = busy || refining || inFlight;
  const gmailUrl = item.thread_id
    ? `https://mail.google.com/mail/#all/${encodeURIComponent(item.thread_id)}`
    : "https://mail.google.com/mail/#sent";
  const firstName = recipientFirstName(item);
  const sentLabel = firstName ? `Sent to ${firstName}` : "Reply sent";

  const submitRefine = async () => {
    const instruction = refineInput.trim();
    if (!instruction || refining || busy) return;
    setRefining(true);
    try {
      const newBody = await onRefine(instruction);
      if (newBody != null) {
        setBody(newBody);
        setRefineInput("");
      }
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

  const triggerSend = () => {
    if (locked || unsure) return;
    setSendRequested(true);
    proceed();
  };

  const keepFieldInView = (event: FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    scrollFieldIntoView(event.currentTarget);
  };

  const statusContent = inFlight ? (
    <div role="status" className="gw-detail-status-line">Sending reply…</div>
  ) : sent || item.completion_reason === "sent" ? (
    <div role="status" className="gw-detail-pill gw-detail-pill--sent sq">
      <Check size={15} strokeWidth={2.2} aria-hidden="true" />
      <span>{sentLabel}</span>
      <span aria-hidden="true">·</span>
      <a className="gw-detail-status-link" href={gmailUrl} target="_blank" rel="noopener noreferrer">
        View in Gmail
      </a>
    </div>
  ) : unsure ? (
    <div role="status" className="gw-detail-pill gw-detail-pill--unsure sq">
      Not sure it was sent. Check Sent before retrying.
    </div>
  ) : item.exec_status === "failed" ? (
    <div role="alert" className="gw-detail-alert sq">
      <CircleAlert size={18} strokeWidth={1.8} aria-hidden="true" />
      <div className="gw-detail-alert-body">
        <strong>Couldn&apos;t send your reply.</strong>
        <button
          type="button"
          className="gw-detail-retry gw-btn gw-btn-secondary sq"
          disabled={locked}
          onClick={triggerSend}
        >
          Try again
        </button>
      </div>
    </div>
  ) : isCompleted ? (
    <div role="status" className="gw-detail-status-line">
      {item.completion_reason === "read" ? "Marked as read." : "Marked done."}
    </div>
  ) : null;

  if (variant === "pane") {
    const sender = contextString(item, "sender");
    const subject = contextString(item, "subject") ?? item.draft?.subject.replace(/^re:\s*/i, "");
    const metadata = [sender, subject && subject !== item.title && `“${subject}”`, messageDate(item.source_last_ts)]
      .filter(Boolean).join(" · ");
    const canReply = isReply && !isCompleted && !sent;
    const canAskInChat = Boolean(onAskInChat && !isCompleted && item.kind !== "bulk_digest");
    const kind = <span className={`gw-detail-kind kind-${item.kind}`}>{kindLabels[item.kind]}</span>;
    const thread = item.source === "gmail" && item.thread_id ? (
      <a className="gw-detail-thread gw-btn gw-btn-secondary sq" href={gmailUrl}
        target="_blank" rel="noopener noreferrer" aria-label="Open thread in Gmail">
        <ExternalLink size={16} strokeWidth={1.8} aria-hidden="true" /><span>Open thread</span>
      </a>
    ) : null;

    return (
      <section className="act-detail-shell gw-detail" aria-label="Action detail" ref={paneRef}>
        <header className={onBack ? "gw-detail-header--phone" : undefined}>
          {onBack ? (
            <>
              <button
                type="button"
                className="gw-detail-back gw-btn gw-btn-ghost sq"
                aria-label="Back to actions"
                onClick={onBack}
              >
                <ArrowLeft size={20} strokeWidth={2} aria-hidden="true" />
                <span>Actions</span>
              </button>
              <div className="gw-spacer" />
              {thread}
            </>
          ) : (
            <>
              {kind}
              {thread}
            </>
          )}
        </header>
        <div className="gw-detail-scroll">
          <div className="gw-detail-heading">
            {onBack ? kind : null}
            <h2>{item.title}</h2>
            {metadata && <p>{metadata}</p>}
          </div>
          {item.summary && <p>{item.summary}</p>}
          {snippet && <blockquote className="sq">“{snippet}”</blockquote>}
          {!isReply && steps && !isCompleted && (
            <div><h3>Suggested steps</h3><p>{steps}</p></div>
          )}
          {canReply && (
            <div className="gw-detail-reply">
              <h3>Suggested reply</h3>
              <div className="gw-detail-editor sq">
                <label>
                  <span>To</span>
                  <input value={to} disabled={locked} onChange={(e) => setTo(e.target.value)}
                    onFocus={keepFieldInView} placeholder="recipient@example.com" />
                </label>
                <label>
                  <span>Cc</span>
                  <input value={cc} disabled={locked} onChange={(e) => setCc(e.target.value)}
                    onFocus={keepFieldInView} placeholder="Optional" />
                </label>
                <textarea aria-label="Reply body" rows={7} value={body} disabled={locked}
                  onChange={(e) => setBody(e.target.value)} onFocus={keepFieldInView} />
              </div>
              <form className="gw-detail-rewrite sq" onSubmit={(event) => {
                event.preventDefault();
                void submitRefine();
              }}>
                <Sparkles size={16} strokeWidth={1.8} aria-hidden="true" />
                <input aria-label="Change the reply" disabled={locked || dailyLimitReached} value={refineInput}
                  onChange={(e) => setRefineInput(e.target.value)} onFocus={keepFieldInView}
                  placeholder={dailyLimitReached ? "AI limit reached until midnight" : "Tell GWiz how to change it…"} />
                <button type="submit" className="gw-btn gw-btn-secondary sq" disabled={locked || dailyLimitReached || !refineInput.trim()}>
                  {refining ? "Rewriting…" : "Rewrite"}
                </button>
              </form>
            </div>
          )}
        </div>
        <div className="gw-detail-status">
          {statusContent}
        </div>
        <footer>
          {isCompleted ? (
            <button className="gw-btn gw-btn-secondary sq" type="button" disabled={locked} onClick={() => onUpdate({ status: "pending" })}>
              <RotateCcw size={16} aria-hidden="true" /> Reopen
            </button>
          ) : (
            <button className="gw-detail-done gw-btn gw-btn-ghost sq" type="button" disabled={locked}
              onClick={() => onUpdate({ status: "completed", completion_reason: isRead ? "read" : "tackled" })}>
              <Check size={16} aria-hidden="true" /> {item.kind === "bulk_digest" ? "Clear all" : "Mark done"}
            </button>
          )}
          {canAskInChat && (
            <button
              className="gw-detail-ask gw-btn gw-btn-secondary sq"
              type="button"
              disabled={locked}
              onClick={onAskInChat}
            >
              Ask in chat
            </button>
          )}
          {canReply && (
            <button className="gw-detail-send gw-btn gw-btn-primary sq" type="button" disabled={locked || unsure}
              onClick={triggerSend}>
              <Send size={16} aria-hidden="true" /> {inFlight ? "Sending…" : "Send reply"}
            </button>
          )}
        </footer>
      </section>
    );
  }

  const barNotice = (inFlight || sent || item.completion_reason === "sent" || unsure || item.exec_status === "failed") ? (
    <div className="gw-bar-status">{statusContent}</div>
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

      {isReply && !isCompleted && !sent ? (
        <div className="act-reply">
          <label className="act-field">
            <span>To</span>
            <input className="act-input" value={to} disabled={locked} onChange={(e) => setTo(e.target.value)} placeholder="recipient@example.com" />
          </label>
          <label className="act-field">
            <span>Cc</span>
            <input className="act-input" value={cc} disabled={locked} onChange={(e) => setCc(e.target.value)} placeholder="(optional)" />
          </label>
          <textarea aria-label="Reply body" className="act-textarea" rows={5} value={body} disabled={locked} onChange={(e) => setBody(e.target.value)} />
          <div className="act-refine">
            <Sparkles size={14} aria-hidden="true" />
            <input
              className="act-input"
              disabled={locked || dailyLimitReached}
              onChange={(e) => setRefineInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void submitRefine();
                }
              }}
              placeholder={dailyLimitReached ? "AI limit reached until midnight" : "Tell the assistant how to change this reply…"}
              value={refineInput}
            />
            <button
              className="secondary-button compact-button"
              disabled={locked || dailyLimitReached || !refineInput.trim()}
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

      {isCompleted && !sent && item.completion_reason !== "sent" ? (
        <p className="act-detail-status">
          {item.completion_reason === "read" ? "Marked as read." : "Marked done."}
        </p>
      ) : null}
    </div>
  );

  const footer = (
    <footer className="act-detail-actions">
      {isCompleted ? (
        <button className="secondary-button" disabled={locked} onClick={() => onUpdate({ status: "pending" })} type="button">
          <RotateCcw size={15} aria-hidden="true" /> Reopen
        </button>
      ) : isReply ? (
        <>
          <button className="primary-button" disabled={locked || unsure} onClick={triggerSend} type="button">
            <Send size={15} aria-hidden="true" /> {inFlight ? "Sending…" : "Send reply"}
          </button>
          <button
            className="secondary-button"
            disabled={locked}
            onClick={() => onUpdate({ status: "completed", completion_reason: "tackled" })}
            type="button"
          >
            Mark done
          </button>
        </>
      ) : isRead ? (
        <button
          className="primary-button"
          disabled={locked}
          onClick={() => onUpdate({ status: "completed", completion_reason: "read" })}
          type="button"
        >
          <Check size={15} aria-hidden="true" /> {item.kind === "bulk_digest" ? "Clear all" : "Mark as read"}
        </button>
      ) : (
        <button
          className="primary-button"
          disabled={locked}
          onClick={() => onUpdate({ status: "completed", completion_reason: "tackled" })}
          type="button"
        >
          <CornerUpLeft size={15} aria-hidden="true" /> Mark done
        </button>
      )}
    </footer>
  );

  return (
    <div className="gm-action-bar">
      <div className="gm-action-bar-label">
        <CornerUpLeft size={13} aria-hidden="true" /> Suggested action
      </div>
      {barNotice}
      {body_content}
      {footer}
    </div>
  );
}
