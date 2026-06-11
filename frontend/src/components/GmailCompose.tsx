import { ChangeEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { Minus, Paperclip, Trash2, X } from "lucide-react";

import { sendGmailMessage, sendGmailMessageWithAttachments } from "../api";

const ATTACHMENTS_MAX_TOTAL_BYTES = 15 * 1024 * 1024;

function formatAttachmentSize(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
  if (bytes >= 1024) {
    return `${Math.round(bytes / 1024)} KB`;
  }
  return `${bytes} B`;
}

// Prefill for the docked compose card. Reply/forward carry the thread id and
// RFC headers so Gmail threads the outgoing message correctly.
export type GmailComposeDraft = {
  mode: "new" | "reply" | "forward";
  to: string;
  cc: string;
  bcc: string;
  subject: string;
  body: string;
  threadId?: string | null;
  inReplyTo?: string | null;
  references?: string | null;
};

type GmailComposeProps = {
  draft: GmailComposeDraft;
  onClose: () => void;
  onSent: (info: { threadId: string | null }) => void;
};

function splitAddresses(value: string): string[] {
  return value
    .split(/[,;]/)
    .map((address) => address.trim())
    .filter(Boolean);
}

export function GmailCompose({ draft, onClose, onSent }: GmailComposeProps) {
  const [to, setTo] = useState(draft.to);
  const [cc, setCc] = useState(draft.cc);
  const [bcc, setBcc] = useState(draft.bcc);
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const [showCc, setShowCc] = useState(Boolean(draft.cc));
  const [showBcc, setShowBcc] = useState(Boolean(draft.bcc));
  const [minimized, setMinimized] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attachments, setAttachments] = useState<File[]>([]);
  const toRef = useRef<HTMLInputElement | null>(null);
  const bodyRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleAttachmentsChange = (event: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!picked.length) {
      return;
    }
    const merged = [...attachments, ...picked];
    const total = merged.reduce((sum, file) => sum + file.size, 0);
    if (total > ATTACHMENTS_MAX_TOTAL_BYTES) {
      setError("Attachments exceed the 15 MB total limit.");
      return;
    }
    setError(null);
    setAttachments(merged);
  };

  // Gmail focuses To for a blank compose and the body for replies.
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      if (draft.mode === "reply" && draft.to) {
        bodyRef.current?.focus();
        bodyRef.current?.setSelectionRange(0, 0);
      } else {
        toRef.current?.focus();
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [draft]);

  const title =
    draft.mode === "reply" ? "Reply" : draft.mode === "forward" ? "Forward" : subject.trim() || "New Message";

  const handleSend = async () => {
    if (busy) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const payload = {
        to: splitAddresses(to),
        cc: splitAddresses(cc),
        bcc: splitAddresses(bcc),
        subject: subject.trim(),
        body_text: body.replace(/\s+$/, ""),
        thread_id: draft.threadId ?? null,
        in_reply_to: draft.inReplyTo ?? null,
        references: draft.references ?? null,
      };
      // Attachment bytes go straight from the browser into the send request
      // — the server forwards them to Gmail without storing anything.
      const response = attachments.length
        ? await sendGmailMessageWithAttachments(payload, attachments)
        : await sendGmailMessage(payload);
      onSent({ threadId: response.thread_id ?? draft.threadId ?? null });
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to send the message.");
      setBusy(false);
    }
  };

  const handleComposeKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      void handleSend();
    }
  };

  return (
    <section
      aria-label={title}
      className={`gmc-card ${minimized ? "minimized" : ""}`}
      onKeyDown={handleComposeKeyDown}
      role="dialog"
    >
      <header
        aria-expanded={!minimized}
        className="gmc-header"
        onClick={() => setMinimized((currentValue) => !currentValue)}
        onKeyDown={(event) => {
          // Only when the header itself is focused — Enter on the inner
          // minimize/close buttons already fires their click and bubbles here.
          if (event.target === event.currentTarget && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault();
            setMinimized((currentValue) => !currentValue);
          }
        }}
        role="button"
        tabIndex={0}
      >
        <span className="gmc-title">{title}</span>
        <div className="gmc-header-actions">
          <button
            aria-label={minimized ? "Expand compose" : "Minimize compose"}
            className="gmc-header-button"
            onClick={(event) => {
              event.stopPropagation();
              setMinimized((currentValue) => !currentValue);
            }}
            title={minimized ? "Expand" : "Minimize"}
            type="button"
          >
            <Minus aria-hidden="true" size={14} />
          </button>
          <button
            aria-label="Close compose"
            className="gmc-header-button"
            onClick={(event) => {
              event.stopPropagation();
              onClose();
            }}
            title="Discard and close"
            type="button"
          >
            <X aria-hidden="true" size={14} />
          </button>
        </div>
      </header>

      {!minimized ? (
        <>
          <div className="gmc-fields">
            <div className="gmc-field-row">
              <span className="gmc-field-label">To</span>
              <input
                aria-label="To recipients"
                className="gmc-field-input"
                onChange={(event) => setTo(event.target.value)}
                placeholder="Recipients"
                ref={toRef}
                type="text"
                value={to}
              />
              <div className="gmc-ccbcc">
                {!showCc ? (
                  <button className="gmc-ccbcc-toggle" onClick={() => setShowCc(true)} type="button">
                    Cc
                  </button>
                ) : null}
                {!showBcc ? (
                  <button className="gmc-ccbcc-toggle" onClick={() => setShowBcc(true)} type="button">
                    Bcc
                  </button>
                ) : null}
              </div>
            </div>
            {showCc ? (
              <div className="gmc-field-row">
                <span className="gmc-field-label">Cc</span>
                <input
                  aria-label="Cc recipients"
                  className="gmc-field-input"
                  onChange={(event) => setCc(event.target.value)}
                  type="text"
                  value={cc}
                />
              </div>
            ) : null}
            {showBcc ? (
              <div className="gmc-field-row">
                <span className="gmc-field-label">Bcc</span>
                <input
                  aria-label="Bcc recipients"
                  className="gmc-field-input"
                  onChange={(event) => setBcc(event.target.value)}
                  type="text"
                  value={bcc}
                />
              </div>
            ) : null}
            <div className="gmc-field-row">
              <input
                aria-label="Subject"
                className="gmc-field-input gmc-subject"
                onChange={(event) => setSubject(event.target.value)}
                placeholder="Subject"
                type="text"
                value={subject}
              />
            </div>
          </div>

          <textarea
            aria-label="Message body"
            className="gmc-body"
            onChange={(event) => setBody(event.target.value)}
            ref={bodyRef}
            value={body}
          />

          {attachments.length ? (
            <div className="gmc-attachments">
              {attachments.map((file, index) => (
                <span className="gmc-attachment-chip" key={`${file.name}-${index}`}>
                  <Paperclip aria-hidden="true" size={12} />
                  <span className="gmc-attachment-name">{file.name}</span>
                  <span className="gmc-attachment-size">{formatAttachmentSize(file.size)}</span>
                  <button
                    aria-label={`Remove ${file.name}`}
                    className="gmc-attachment-remove"
                    disabled={busy}
                    onClick={() => setAttachments((current) => current.filter((_, i) => i !== index))}
                    type="button"
                  >
                    <X aria-hidden="true" size={12} />
                  </button>
                </span>
              ))}
            </div>
          ) : null}

          {error ? <p className="gmc-error">{error}</p> : null}

          <footer className="gmc-footer">
            <button className="gmc-send" disabled={busy} onClick={() => void handleSend()} type="button">
              {busy ? "Sending…" : "Send"}
            </button>
            <button
              aria-label="Attach files"
              className="gmc-attach"
              disabled={busy}
              onClick={() => fileInputRef.current?.click()}
              title="Attach files"
              type="button"
            >
              <Paperclip aria-hidden="true" size={16} />
            </button>
            <input
              hidden
              multiple
              onChange={handleAttachmentsChange}
              ref={fileInputRef}
              type="file"
            />
            <span className="gmc-hint">Ctrl+Enter to send</span>
            <button
              aria-label="Discard draft"
              className="gmc-discard"
              disabled={busy}
              onClick={onClose}
              title="Discard draft"
              type="button"
            >
              <Trash2 aria-hidden="true" size={16} />
            </button>
          </footer>
        </>
      ) : null}
    </section>
  );
}
