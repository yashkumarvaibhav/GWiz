import { ChatNotice } from "./chat/ChatNotice";
import { ChangeEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { File as FileIcon, Minus, Paperclip, Send, Trash2, X } from "lucide-react";

import { sendGmailMessage, sendGmailMessageWithAttachments } from "../api";
import "./GmailCompose.css";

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

  const newTitle = minimized && subject.trim() ? subject.trim() : "New message";
  const title = draft.mode === "reply" ? "Reply" : draft.mode === "forward" ? "Forward" : newTitle;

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
    } catch {
      setError("Unable to send the message. Check the recipients and try again.");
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
      className={`gmail-compose-card ${minimized ? "minimized" : ""}`}
      onKeyDown={handleComposeKeyDown}
      role="dialog"
    >
      <header
        aria-expanded={!minimized}
        className="gmail-compose-header"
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
        <span className="gmail-compose-title">{title}</span>
        <div className="gmail-compose-header-actions">
          <button
            aria-label={minimized ? "Expand compose" : "Minimize compose"}
            className="gmail-compose-header-button"
            onClick={(event) => {
              event.stopPropagation();
              setMinimized((currentValue) => !currentValue);
            }}
            title={minimized ? "Expand" : "Minimize"}
            type="button"
          >
            <Minus aria-hidden="true" size={16} />
          </button>
          <button
            aria-label="Close compose"
            className="gmail-compose-header-button"
            onClick={(event) => {
              event.stopPropagation();
              onClose();
            }}
            title="Discard and close"
            type="button"
          >
            <X aria-hidden="true" size={16} />
          </button>
        </div>
      </header>

      {!minimized ? (
        <>
          <div className="gmail-compose-fields">
            <div className="gmail-compose-field-row">
              <span className="gmail-compose-field-label">To</span>
              <input
                aria-label="To recipients"
                className="gmail-compose-field-input"
                onChange={(event) => setTo(event.target.value)}
                placeholder="Recipients"
                ref={toRef}
                type="text"
                value={to}
              />
              <div className="gmail-compose-ccbcc">
                {!showCc ? (
                  <button className="gmail-compose-ccbcc-toggle" onClick={() => setShowCc(true)} type="button">
                    Cc
                  </button>
                ) : null}
                {!showBcc ? (
                  <button className="gmail-compose-ccbcc-toggle" onClick={() => setShowBcc(true)} type="button">
                    Bcc
                  </button>
                ) : null}
              </div>
            </div>
            {showCc ? (
              <div className="gmail-compose-field-row">
                <span className="gmail-compose-field-label">Cc</span>
                <input
                  aria-label="Cc recipients"
                  className="gmail-compose-field-input"
                  onChange={(event) => setCc(event.target.value)}
                  type="text"
                  value={cc}
                />
              </div>
            ) : null}
            {showBcc ? (
              <div className="gmail-compose-field-row">
                <span className="gmail-compose-field-label">Bcc</span>
                <input
                  aria-label="Bcc recipients"
                  className="gmail-compose-field-input"
                  onChange={(event) => setBcc(event.target.value)}
                  type="text"
                  value={bcc}
                />
              </div>
            ) : null}
            <div className="gmail-compose-field-row">
              <span className="gmail-compose-field-label">Subject</span>
              <input
                aria-label="Subject"
                className="gmail-compose-field-input gmail-compose-subject"
                onChange={(event) => setSubject(event.target.value)}
                type="text"
                value={subject}
              />
            </div>
          </div>

          <textarea
            aria-label="Message body"
            className="gmail-compose-body"
            onChange={(event) => setBody(event.target.value)}
            ref={bodyRef}
            value={body}
          />

          {attachments.length ? (
            <div className="gmail-compose-attachments">
              {attachments.map((file, index) => (
                <span className="gmail-compose-attachment-chip" key={`${file.name}-${index}`}>
                  <FileIcon aria-hidden="true" size={15} />
                  <span className="gmail-compose-attachment-name">{file.name}</span>
                  <span className="gmail-compose-attachment-size">{formatAttachmentSize(file.size)}</span>
                  <button
                    aria-label={`Remove ${file.name}`}
                    className="gmail-compose-attachment-remove"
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

          {error ? <ChatNotice notice={{ id: "compose", variant: "error", detail: error, onDismiss: () => setError(null) }} /> : null}

          <footer className="gmail-compose-footer">
            <button aria-keyshortcuts="Control+Enter Meta+Enter" className="gmail-compose-send" disabled={busy} onClick={() => void handleSend()} type="button">
              <Send aria-hidden="true" size={16} />
              {busy ? "Sending…" : "Send"}
            </button>
            <button
              aria-label="Attach files"
              className="gmail-compose-attach"
              disabled={busy}
              onClick={() => fileInputRef.current?.click()}
              title="Attach files"
              type="button"
            >
              <Paperclip aria-hidden="true" size={18} />
            </button>
            <input
              hidden
              multiple
              onChange={handleAttachmentsChange}
              ref={fileInputRef}
              type="file"
            />
            <button
              aria-label="Discard draft"
              className="gmail-compose-discard"
              disabled={busy}
              onClick={onClose}
              title="Discard draft"
              type="button"
            >
              <Trash2 aria-hidden="true" size={17} />
            </button>
          </footer>
        </>
      ) : null}
    </section>
  );
}
