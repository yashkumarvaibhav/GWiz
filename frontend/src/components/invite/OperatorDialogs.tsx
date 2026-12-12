import { useEffect, useRef, useState } from "react";
import { Check, Minus, Plus, X } from "lucide-react";

import { createOperatorInvite, RequestError } from "../../api";
import type { OperatorCreateInviteResponse, OperatorPersonItem } from "../../types";
import "./invite.css";

function useDialogModal(dialogRef: React.RefObject<HTMLDialogElement>, open: boolean) {
  useEffect(() => {
    const el = dialogRef.current;
    if (!open || !el) return undefined;
    if (!el.open) {
      el.showModal();
    }
    return () => {
      if (el.open) {
        el.close();
      }
    };
  }, [dialogRef, open]);
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function recipientLabelFromInvite(label: string): string {
  const firstSegment = label.split(/\s+[—–-]\s+/)[0]?.trim();
  if (firstSegment && firstSegment.length <= 28 && !firstSegment.includes(" ")) {
    return firstSegment;
  }
  return "";
}

// ---------------------------------------------------------------------------
// 1. New invite dialog
// ---------------------------------------------------------------------------

type NewInviteDialogProps = {
  open: boolean;
  googleAccountsUsed: number;
  onClose: () => void;
  onCreated: (res: OperatorCreateInviteResponse, label: string) => void;
};

export function NewInviteDialog({
  open,
  googleAccountsUsed,
  onClose,
  onCreated,
}: NewInviteDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const [days, setDays] = useState<3 | 7 | 14>(7);
  const [maxUses, setMaxUses] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useDialogModal(dialogRef, open);

  useEffect(() => {
    if (open) {
      setLabel("");
      setNote("");
      setDays(7);
      setMaxUses(1);
      setBusy(false);
      setError("");
    }
  }, [open]);

  if (!open) return null;

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmedLabel = label.trim();
    if (!trimmedLabel) {
      setError("Enter who this invite is for.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const res = await createOperatorInvite({
        label: trimmedLabel,
        note: note.trim(),
        days,
        max_uses: maxUses,
      });
      onCreated(res, trimmedLabel);
    } catch (err) {
      if (err instanceof RequestError) {
        setError(err.message || "Couldn’t create the invite.");
      } else {
        setError("Couldn’t create the invite right now.");
      }
      setBusy(false);
    }
  };

  return (
    <dialog
      aria-label="New invite"
      className="inv-dialog sq"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onClose();
      }}
      ref={dialogRef}
    >
      <form className="inv-dialog-body" onSubmit={(event) => void handleSubmit(event)}>
        <div className="inv-dialog-head">
          <h2 className="inv-dialog-title">New invite</h2>
          <button
            aria-label="Close"
            className="gw-btn gw-btn-ghost sq inv-dialog-close"
            disabled={busy}
            onClick={onClose}
            type="button"
          >
            <X aria-hidden="true" size={18} strokeWidth={2} />
          </button>
        </div>

        {error ? (
          <div className="inv-alert sq" role="alert">
            {error}
          </div>
        ) : null}

        <label className="inv-dialog-field">
          Who is it for?
          <input
            aria-label="Who is it for?"
            autoFocus
            className="inv-dialog-input sq"
            disabled={busy}
            maxLength={160}
            onChange={(event) => {
              setLabel(event.target.value);
              if (error) setError("");
            }}
            placeholder="Priya — Northwind interview"
            type="text"
            value={label}
          />
          <span className="inv-field-msg inv-field-msg--muted">Only you see this label.</span>
        </label>

        <label className="inv-dialog-field">
          <span>
            Note on their sign-up page <span className="inv-dialog-opt">(optional)</span>
          </span>
          <textarea
            aria-label="Note on their sign-up page"
            className="inv-dialog-textarea sq"
            disabled={busy}
            maxLength={280}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Hi Priya, here’s the demo I mentioned."
            rows={2}
            value={note}
          />
        </label>

        <div className="inv-dialog-grid2">
          <div className="inv-dialog-field">
            <span>Expires after</span>
            <div aria-label="Expires after" className="inv-segmented sq" role="group">
              {([3, 7, 14] as const).map((option) => (
                <button
                  aria-pressed={days === option}
                  className={`inv-segmented-btn sq ${days === option ? "active" : ""}`}
                  disabled={busy}
                  key={option}
                  onClick={() => setDays(option)}
                  type="button"
                >
                  {option} days
                </button>
              ))}
            </div>
          </div>

          <div className="inv-dialog-field">
            <span>Accounts allowed</span>
            <div className="inv-stepper sq">
              <button
                aria-label="Fewer"
                className="gw-btn gw-btn-ghost sq inv-stepper-btn"
                disabled={busy || maxUses <= 1}
                onClick={() => setMaxUses((count) => Math.max(1, count - 1))}
                type="button"
              >
                <Minus aria-hidden="true" size={16} strokeWidth={2} />
              </button>
              <span className="inv-stepper-val">{maxUses}</span>
              <button
                aria-label="More"
                className="gw-btn gw-btn-ghost sq inv-stepper-btn"
                disabled={busy || maxUses >= 20}
                onClick={() => setMaxUses((count) => Math.min(20, count + 1))}
                type="button"
              >
                <Plus aria-hidden="true" size={16} strokeWidth={2} />
              </button>
            </div>
          </div>
        </div>

        <p className="inv-dialog-note">
          {googleAccountsUsed} of 100 Google accounts used so far. Each account that signs up uses one.
        </p>

        <div className="inv-dialog-actions">
          <button
            className="gw-btn gw-btn-ghost sq inv-dialog-btn"
            disabled={busy}
            onClick={onClose}
            type="button"
          >
            Cancel
          </button>
          <button
            className="gw-btn gw-btn-primary sq inv-dialog-btn"
            disabled={busy}
            type="submit"
          >
            {busy ? "Creating…" : "Create invite"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

// ---------------------------------------------------------------------------
// 2. Invite created / ready dialog
// ---------------------------------------------------------------------------

type InviteReadyDialogProps = {
  open: boolean;
  label: string;
  result: OperatorCreateInviteResponse | null;
  onClose: () => void;
};

export function InviteReadyDialog({ open, label, result, onClose }: InviteReadyDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [emailText, setEmailText] = useState("");
  const [copiedKind, setCopiedKind] = useState<"link" | "email" | null>(null);

  useDialogModal(dialogRef, open);

  useEffect(() => {
    if (result) {
      setEmailText(result.email_text);
      setCopiedKind(null);
    }
  }, [result]);

  if (!open || !result) return null;

  const recipientName = recipientLabelFromInvite(label);
  const heading = recipientName ? `Invite ready for ${recipientName}` : "Invite ready";

  const handleCopy = async (kind: "link" | "email", value: string) => {
    if (await copyText(value)) {
      setCopiedKind(kind);
      window.setTimeout(() => setCopiedKind((cur) => (cur === kind ? null : cur)), 1600);
    }
  };

  return (
    <dialog
      aria-label="Invite created"
      className="inv-dialog inv-dialog--wide sq"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      ref={dialogRef}
    >
      <div className="inv-dialog-body">
        <div className="inv-dialog-head">
          <span aria-hidden="true" className="inv-dialog-check">
            <Check size={16} strokeWidth={2.4} />
          </span>
          <h2 className="inv-dialog-title">{heading}</h2>
        </div>

        <label className="inv-dialog-field">
          Link
          <span className="inv-inline-row">
            <input
              aria-label="Invite link"
              className="inv-dialog-input sq"
              readOnly
              type="text"
              value={result.link}
            />
            <button
              className="gw-btn gw-btn-primary sq inv-dialog-btn"
              onClick={() => void handleCopy("link", result.link)}
              type="button"
            >
              {copiedKind === "link" ? "Copied" : "Copy link"}
            </button>
          </span>
        </label>

        <label className="inv-dialog-field">
          Email text, ready to paste
          <textarea
            aria-label="Email text"
            className="inv-dialog-textarea sq"
            onChange={(event) => setEmailText(event.target.value)}
            rows={8}
            value={emailText}
          />
        </label>

        <div className="inv-dialog-actions">
          <button
            className="gw-btn gw-btn-secondary sq inv-dialog-btn"
            onClick={() => void handleCopy("email", emailText)}
            type="button"
          >
            {copiedKind === "email" ? "Copied email text" : "Copy email text"}
          </button>
          <button
            className="gw-btn gw-btn-ghost sq inv-dialog-btn"
            onClick={onClose}
            type="button"
          >
            Done
          </button>
        </div>
      </div>
    </dialog>
  );
}

// ---------------------------------------------------------------------------
// 3. Reset password link dialog
// ---------------------------------------------------------------------------

type ResetLinkDialogProps = {
  open: boolean;
  userId: string;
  link: string;
  onClose: () => void;
};

export function ResetLinkDialog({ open, userId, link, onClose }: ResetLinkDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [copied, setCopied] = useState(false);

  useDialogModal(dialogRef, open);

  useEffect(() => {
    setCopied(false);
  }, [link, open]);

  if (!open) return null;

  const handleCopy = async () => {
    if (await copyText(link)) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    }
  };

  return (
    <dialog
      aria-label="Password reset link"
      className="inv-dialog inv-dialog--narrow sq"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      ref={dialogRef}
    >
      <div className="inv-dialog-body">
        <div className="inv-dialog-head">
          <h2 className="inv-dialog-title inv-dialog-title--sm">Reset link for {userId}</h2>
          <button
            aria-label="Close"
            className="gw-btn gw-btn-ghost sq inv-dialog-close"
            onClick={onClose}
            type="button"
          >
            <X aria-hidden="true" size={18} strokeWidth={2} />
          </button>
        </div>

        <p className="inv-dialog-copy">
          Send this link to {userId} yourself. It works once, for 24 hours, and signs out their other sessions.
        </p>

        <span className="inv-inline-row">
          <input
            aria-label="Reset link"
            className="inv-dialog-input sq"
            readOnly
            type="text"
            value={link}
          />
          <button
            className="gw-btn gw-btn-primary sq inv-dialog-btn"
            onClick={() => void handleCopy()}
            type="button"
          >
            {copied ? "Copied" : "Copy link"}
          </button>
        </span>

        <div className="inv-dialog-actions">
          <button
            className="gw-btn gw-btn-ghost sq inv-dialog-btn"
            onClick={onClose}
            type="button"
          >
            Done
          </button>
        </div>
      </div>
    </dialog>
  );
}

// ---------------------------------------------------------------------------
// 4. Disable person confirmation dialog
// ---------------------------------------------------------------------------

type DisablePersonDialogProps = {
  person: OperatorPersonItem | null;
  busy: boolean;
  error: string;
  onCancel: () => void;
  onConfirm: () => void;
};

export function DisablePersonDialog({
  person,
  busy,
  error,
  onCancel,
  onConfirm,
}: DisablePersonDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useDialogModal(dialogRef, Boolean(person));

  if (!person) return null;

  const displayTarget = person.user_id || person.email || "this person";

  return (
    <dialog
      aria-label="Disable person"
      className="inv-dialog inv-dialog--narrow sq"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onCancel();
      }}
      ref={dialogRef}
    >
      <div className="inv-dialog-body">
        <h2 className="inv-dialog-title inv-dialog-title--sm">Disable {displayTarget}?</h2>
        <p className="inv-dialog-copy">
          They’ll be signed out and see “Your access has ended”. Their data stays until they delete it or you enable them again.
        </p>
        {error ? (
          <div className="inv-alert sq" role="alert">
            {error}
          </div>
        ) : null}
        <div className="inv-dialog-actions">
          <button
            className="gw-btn gw-btn-ghost sq inv-dialog-btn"
            disabled={busy}
            onClick={onCancel}
            type="button"
          >
            Cancel
          </button>
          <button
            className="gw-btn sq inv-dialog-btn inv-btn-danger-outline"
            disabled={busy}
            onClick={onConfirm}
            type="button"
          >
            {busy ? "Disabling…" : "Disable"}
          </button>
        </div>
      </div>
    </dialog>
  );
}
