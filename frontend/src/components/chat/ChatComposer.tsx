import type { ChangeEvent, FormEvent, KeyboardEvent, RefObject } from "react";
import { ArrowUp, Paperclip, Plus, RotateCw, X } from "lucide-react";

import type { StagedUpload } from "../../types";
import { ServiceIcon } from "../shell/WorkspaceHeader";
import { VoiceDictation } from "../VoiceDictation";
import { formatAttachmentSize, type ChatContextChipInfo } from "./chatHelpers";

type ChatComposerProps = {
  variant: "empty" | "conversation";
  isPhone: boolean;
  draft: string;
  chatBusy: boolean;
  attachments: StagedUpload[];
  uploadBusy: boolean;
  contextChip: ChatContextChipInfo | null;
  composerRef: RefObject<HTMLTextAreaElement>;
  fileInputRef: RefObject<HTMLInputElement>;
  onDraftChange: (value: string) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => void;
  onFilesChange: (event: ChangeEvent<HTMLInputElement>) => void;
  onRemoveAttachment: (uploadId: string) => void;
  onDictationError: (message: string) => void;
  onDictationTranscript: (text: string, isFinal: boolean) => void;
  onDismissContext: () => void;
};

/** Chat message composer with attachments, voice dictation, and optional active context chip. */
export function ChatComposer({
  variant,
  isPhone,
  draft,
  chatBusy,
  attachments,
  uploadBusy,
  contextChip,
  composerRef,
  fileInputRef,
  onDraftChange,
  onSubmit,
  onKeyDown,
  onFilesChange,
  onRemoveAttachment,
  onDictationError,
  onDictationTranscript,
  onDismissContext,
}: ChatComposerProps) {
  const canSend = !chatBusy && draft.trim().length > 0;
  const placeholder =
    variant === "empty"
      ? isPhone
        ? "Ask GWiz…"
        : "Ask GWiz anything about your Workspace…"
      : "Reply to GWiz…";

  const attachButton = (
    <button
      aria-label="Attach files"
      className="gw-composer-icon-btn gw-btn gw-btn-ghost sq"
      disabled={chatBusy || uploadBusy}
      onClick={() => fileInputRef.current?.click()}
      title="Attach files (staged for the assistant, max 24 h)"
      type="button"
    >
      {isPhone ? (
        <Plus aria-hidden="true" size={20} strokeWidth={1.8} />
      ) : (
        <Paperclip aria-hidden="true" size={18} strokeWidth={1.8} />
      )}
    </button>
  );

  const dictateButton = (
    <VoiceDictation
      className="gw-composer-icon-btn gw-btn gw-btn-ghost sq"
      disabled={chatBusy}
      onError={onDictationError}
      onTranscript={onDictationTranscript}
    />
  );

  const sendButton = (
    <button
      aria-label={chatBusy ? "Working" : "Send message"}
      className={`gw-composer-send gw-btn sq ${canSend ? "gw-btn-primary gw-composer-send--ready" : "gw-composer-send--idle"}`}
      disabled={!canSend}
      title="Send"
      type="submit"
    >
      <ArrowUp aria-hidden="true" size={isPhone ? 20 : 18} strokeWidth={2.2} />
    </button>
  );

  return (
    <div
      className={`gw-composer-wrap gw-composer-wrap--${variant} ${isPhone ? "gw-composer-wrap--phone" : ""}`}
    >
      {contextChip ? (
        <div className="gw-context-row">
          <span className="gw-context-chip sq">
            <span aria-hidden="true" className="gw-context-chip-icon">
              <ServiceIcon service={contextChip.service} size={14} />
            </span>
            <span className="gw-context-chip-label el">Looking at: {contextChip.label}</span>
            <button
              aria-label={contextChip.dismissLabel}
              className="gw-context-chip-dismiss gw-btn gw-btn-ghost"
              onClick={onDismissContext}
              title={contextChip.dismissLabel}
              type="button"
            >
              <X aria-hidden="true" size={12} strokeWidth={2.4} />
            </button>
          </span>
        </div>
      ) : null}

      {attachments.length > 0 || uploadBusy ? (
        <div className="gw-composer-attachments">
          {attachments.map((item) => (
            <span className="gw-composer-attachment-chip sq" key={item.id}>
              <Paperclip aria-hidden="true" size={12} />
              <span className="gw-composer-attachment-name el">{item.filename}</span>
              <span className="gw-composer-attachment-size">{formatAttachmentSize(item.size_bytes)}</span>
              <button
                aria-label={`Remove ${item.filename}`}
                className="gw-composer-attachment-remove gw-btn gw-btn-ghost"
                onClick={() => onRemoveAttachment(item.id)}
                type="button"
              >
                <X aria-hidden="true" size={12} />
              </button>
            </span>
          ))}
          {uploadBusy ? (
            <span className="gw-composer-attachment-chip uploading sq">
              <RotateCw aria-hidden="true" className="gm-spin" size={12} />
              <span>Staging…</span>
            </span>
          ) : null}
        </div>
      ) : null}

      <form
        className={`composer-form gw-composer gw-composer--${variant} ${isPhone ? "gw-composer--phone" : ""} sq`}
        onSubmit={onSubmit}
      >
        <input
          hidden
          multiple
          onChange={onFilesChange}
          ref={fileInputRef}
          type="file"
        />

        {isPhone ? (
          <div className="gw-composer-inline">
            {attachButton}
            <textarea
              aria-label="Message GWiz"
              className="gw-composer-textarea"
              disabled={chatBusy}
              onChange={(event) => onDraftChange(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder={placeholder}
              ref={composerRef}
              rows={1}
              value={draft}
            />
            {dictateButton}
            {sendButton}
          </div>
        ) : variant === "empty" ? (
          <>
            <textarea
              aria-label="Message GWiz"
              className="gw-composer-textarea gw-composer-textarea--empty"
              disabled={chatBusy}
              onChange={(event) => onDraftChange(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder={placeholder}
              ref={composerRef}
              rows={2}
              value={draft}
            />
            <div className="gw-composer-toolbar">
              {attachButton}
              {dictateButton}
              <div className="gw-spacer" />
              {sendButton}
            </div>
          </>
        ) : (
          <div className="gw-composer-inline">
            <textarea
              aria-label="Message GWiz"
              className="gw-composer-textarea"
              disabled={chatBusy}
              onChange={(event) => onDraftChange(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder={placeholder}
              ref={composerRef}
              rows={1}
              value={draft}
            />
            {attachButton}
            {dictateButton}
            {sendButton}
          </div>
        )}
      </form>

      {variant === "conversation" && !isPhone ? (
        <p className="gw-composer-disclaimer">
          GWiz can make mistakes. Read drafts before you approve them.
        </p>
      ) : null}
    </div>
  );
}
