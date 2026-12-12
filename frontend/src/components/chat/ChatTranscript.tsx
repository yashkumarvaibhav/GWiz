import { type ReactNode, type RefObject, useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy, Gauge, Paperclip } from "lucide-react";

import type { StoredMessage, ToolCallRecord } from "../../types";
import { ClarificationCard } from "../ClarificationCard";
import { MarkdownMessage } from "../MarkdownMessage";
import { StructuredBlocksRenderer } from "../StructuredBlocksRenderer";
import {
  formatAttachmentSize,
  formatToolCallStep,
  messageElementId,
  parseActionReceipt,
  parseMessageMetadata,
  parseViewContextAttachments,
} from "./chatHelpers";

type ChatTranscriptProps = {
  messages: StoredMessage[];
  toolCalls: ToolCallRecord[];
  sessionId: string;
  isPhone: boolean;
  chatBusy: boolean;
  hasPendingConfirmation: boolean;
  copiedMessageId: string | null;
  revealMessageIds: Set<string>;
  clarificationError: {
    sessionId: string;
    clarificationId: string;
    message: string;
  } | null;
  bottomAnchorRef: RefObject<HTMLDivElement>;
  inlineTlxOffer: { sessionId: string; taskId: string } | null;
  notices?: ReactNode;
  workingCard?: ReactNode;
  approvalCard?: ReactNode;
  uncertainResultChip?: { text: string; actionLabel?: string; actionTarget?: "gmail" | "calendar" } | null;
  onCopyMessage: (message: StoredMessage) => void;
  onViewUpload: (uploadId: string) => void;
  onSendMessage: (prompt: string) => void;
  onClarificationSubmit: (
    sessionId: string,
    clarificationId: string,
    answer: { selected_option_ids: string[]; free_text: string | null },
  ) => Promise<void>;
  onOpenWorkloadRating: (taskId: string) => void;
  onDismissWorkloadOffer: () => void;
  onNavigateWorkspace: (service: "gmail" | "calendar", mode?: "sent") => void;
};

function StepSummary({
  steps,
  isPhone,
}: {
  steps: Array<{ id: string; label: string; failed: boolean }>;
  isPhone: boolean;
}) {
  const [expanded, setExpanded] = useState(!isPhone);

  if (steps.length === 0) {
    return null;
  }

  if (isPhone && !expanded) {
    return (
      <button
        aria-expanded={false}
        className="gw-steps-toggle gw-btn gw-btn-ghost sq"
        onClick={() => setExpanded(true)}
        type="button"
      >
        <Check aria-hidden="true" className="gw-step-icon-done" size={15} strokeWidth={2.4} />
        <span>
          {steps.length} {steps.length === 1 ? "step" : "steps"} done
        </span>
        <ChevronRight aria-hidden="true" size={14} strokeWidth={2} />
      </button>
    );
  }

  return (
    <div className="gw-step-summary">
      {isPhone ? (
        <button
          aria-expanded={true}
          className="gw-steps-toggle gw-btn gw-btn-ghost sq"
          onClick={() => setExpanded(false)}
          type="button"
        >
          <Check aria-hidden="true" className="gw-step-icon-done" size={15} strokeWidth={2.4} />
          <span>
            {steps.length} {steps.length === 1 ? "step" : "steps"} done
          </span>
          <ChevronDown aria-hidden="true" size={14} strokeWidth={2} />
        </button>
      ) : null}

      <div className="gw-step-list">
        {steps.map((step) => (
          <div className="gw-step-row gw-step-row--done" key={step.id}>
            <Check
              aria-hidden="true"
              className={step.failed ? "gw-step-icon-warn" : "gw-step-icon-done"}
              size={16}
              strokeWidth={2.2}
            />
            <span className="gw-step-label">{step.label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function ResultChipRow({
  variant,
  text,
  actionLabel,
  actionTarget,
  detailsMarkdown,
  wasEdited,
  onNavigateWorkspace,
}: {
  variant: "done" | "unsure";
  text: string;
  actionLabel?: string;
  actionTarget?: "gmail" | "calendar";
  detailsMarkdown?: string;
  wasEdited?: boolean;
  onNavigateWorkspace: (service: "gmail" | "calendar", mode?: "sent") => void;
}) {
  const [detailsOpen, setDetailsOpen] = useState(false);

  return (
    <div className="gw-result-chip-block">
      <div
        className={`gw-result-chip gw-result-chip--${variant} sq`}
        role={variant === "unsure" ? "alert" : "status"}
      >
        {variant === "done" ? (
          <Check aria-hidden="true" className="gw-result-chip-icon" size={15} strokeWidth={2.2} />
        ) : null}
        <span className="gw-result-chip-text">{text}</span>
        {actionLabel && actionTarget ? (
          <>
            <span aria-hidden="true" className="gw-result-chip-sep">
              ·
            </span>
            <button
              className="gw-result-chip-link"
              onClick={() =>
                onNavigateWorkspace(actionTarget, actionLabel === "Check Sent" ? "sent" : undefined)
              }
              type="button"
            >
              {actionLabel}
            </button>
          </>
        ) : null}
        {wasEdited && detailsMarkdown ? (
          <>
            <span aria-hidden="true" className="gw-result-chip-sep">
              ·
            </span>
            <button
              aria-expanded={detailsOpen}
              className="gw-result-chip-link"
              onClick={() => setDetailsOpen((open) => !open)}
              type="button"
            >
              {detailsOpen ? "Hide details" : "Details"}
            </button>
          </>
        ) : null}
      </div>

      {detailsOpen && detailsMarkdown ? (
        <div className="gw-result-details sq">
          <MarkdownMessage content={detailsMarkdown} />
        </div>
      ) : null}
    </div>
  );
}

/** Scrollable chat conversation transcript with user bubbles, g-avatar turns, results, and approvals. */
export function ChatTranscript({
  messages,
  toolCalls,
  sessionId,
  isPhone,
  chatBusy,
  hasPendingConfirmation,
  copiedMessageId,
  revealMessageIds,
  clarificationError,
  bottomAnchorRef,
  inlineTlxOffer,
  notices,
  workingCard,
  approvalCard,
  uncertainResultChip,
  onCopyMessage,
  onViewUpload,
  onSendMessage,
  onClarificationSubmit,
  onOpenWorkloadRating,
  onDismissWorkloadOffer,
  onNavigateWorkspace,
}: ChatTranscriptProps) {
  const showInlineOffer =
    inlineTlxOffer !== null &&
    inlineTlxOffer.sessionId === sessionId &&
    !chatBusy &&
    !hasPendingConfirmation;

  return (
    <div className="transcript workspace-transcript gw-transcript">
      <div className={`transcript-inner gw-transcript-inner ${isPhone ? "gw-transcript-inner--phone" : ""}`}>
        {messages.map((message, messageIndex) => {
          const messageToolCalls = toolCalls.filter((tc) => tc.message_id === message.id);
          const metadata = parseMessageMetadata(message.metadata_json);
          const isLastMessage = messageIndex === messages.length - 1;
          const isLastAssistant = message.role === "assistant" && isLastMessage;
          const messageAttachments =
            message.role === "user" ? parseViewContextAttachments(message.view_context_json) : [];

          if (message.role === "user") {
            return (
              <article
                className="gw-turn-user"
                id={messageElementId(message.id)}
                key={message.id}
              >
                <div className="gw-user-bubble sq">
                  <p className="gw-user-text">{message.content}</p>
                </div>
                {messageAttachments.length > 0 ? (
                  <div className="message-attachments">
                    {messageAttachments.map((attachment) => {
                      const sizeLabel = formatAttachmentSize(attachment.size_bytes);
                      return (
                        <button
                          className="message-attachment sq"
                          key={attachment.upload_id}
                          onClick={() => onViewUpload(attachment.upload_id)}
                          title={`View ${attachment.filename}`}
                          type="button"
                        >
                          <Paperclip aria-hidden="true" size={12} />
                          <span className="message-attachment-name">{attachment.filename}</span>
                          {sizeLabel ? (
                            <span className="message-attachment-size">{sizeLabel}</span>
                          ) : null}
                        </button>
                      );
                    })}
                  </div>
                ) : null}
              </article>
            );
          }

          const receipt = parseActionReceipt(message, messageToolCalls);
          if (receipt && metadata?._action_receipt_for_confirmation) {
            return (
              <div
                className={`gw-result-indent ${isPhone ? "gw-result-indent--phone" : ""}`}
                id={messageElementId(message.id)}
                key={message.id}
              >
                <ResultChipRow
                  actionLabel={receipt.actionLabel}
                  actionTarget={receipt.actionTarget}
                  detailsMarkdown={receipt.detailsMarkdown}
                  onNavigateWorkspace={onNavigateWorkspace}
                  text={receipt.text}
                  variant={receipt.variant}
                  wasEdited={receipt.wasEdited}
                />
              </div>
            );
          }

          const promptOptions = metadata?.prompt_options?.options ?? [];
          const originalUserMessage = (() => {
            if (!isLastAssistant) return undefined;
            for (let i = messageIndex - 1; i >= 0; i -= 1) {
              const candidate = messages[i];
              if (!candidate || candidate.role !== "user") continue;
              const candidateMeta = parseMessageMetadata(candidate.metadata_json);
              if (candidateMeta?._clarification_answer_for) {
                continue;
              }
              return candidate;
            }
            return undefined;
          })();
          const refreshText = originalUserMessage
            ? `recheck: ${originalUserMessage.content}`
            : "recheck";
          const clarification = metadata?._planner_clarification;
          const showClarification =
            Boolean(clarification) && isLastAssistant && !hasPendingConfirmation;
          const clarificationErrorMessage =
            clarificationError &&
            clarification &&
            clarificationError.sessionId === sessionId &&
            clarificationError.clarificationId === clarification.clarification_id
              ? clarificationError.message
              : undefined;

          const steps = messageToolCalls.map((tc) => ({
            id: tc.id,
            label: formatToolCallStep(tc),
            failed: tc.exit_code !== 0,
          }));
          const attachApprovalHere = isLastAssistant && Boolean(approvalCard);
          const revealClass = revealMessageIds.has(message.id) ? "message-reveal" : "";

          return (
            <article
              className={`gw-turn-assistant ${revealClass}`}
              id={messageElementId(message.id)}
              key={message.id}
            >
              {!isPhone ? (
                <div aria-hidden="true" className="gw-assistant-avatar sq">
                  <span>g</span>
                </div>
              ) : null}

              <div className="gw-assistant-col">
                <StepSummary isPhone={isPhone} steps={steps} />

                {receipt && receipt.variant === "unsure" ? (
                  <ResultChipRow
                    actionLabel={receipt.actionLabel}
                    actionTarget={receipt.actionTarget}
                    onNavigateWorkspace={onNavigateWorkspace}
                    text={receipt.text}
                    variant="unsure"
                  />
                ) : (
                  <div className="gw-assistant-prose">
                    <MarkdownMessage content={message.content} />
                  </div>
                )}

                <StructuredBlocksRenderer
                  blocks={metadata?.structured_blocks}
                  onRefreshFromSource={
                    isLastAssistant ? () => onSendMessage(refreshText) : undefined
                  }
                  refreshDisabled={chatBusy || hasPendingConfirmation}
                />

                {message.content.trim() && !receipt ? (
                  <div className="gw-message-actions">
                    <button
                      aria-label="Copy message"
                      className="gw-message-action-btn gw-btn gw-btn-ghost sq"
                      onClick={() => onCopyMessage(message)}
                      title="Copy"
                      type="button"
                    >
                      <Copy aria-hidden="true" size={14} />
                      <span>{copiedMessageId === message.id ? "Copied" : "Copy"}</span>
                    </button>
                  </div>
                ) : null}

                {showClarification && clarification ? (
                  <ClarificationCard
                    clarification={clarification}
                    disabled={chatBusy}
                    errorMessage={clarificationErrorMessage}
                    onSubmit={async (answer) => {
                      await onClarificationSubmit(
                        sessionId,
                        clarification.clarification_id,
                        answer,
                      );
                    }}
                  />
                ) : null}

                {isLastAssistant &&
                promptOptions.length > 0 &&
                !hasPendingConfirmation &&
                !showClarification ? (
                  <div className="gw-prompt-option-chips">
                    {promptOptions.map((option) => (
                      <button
                        className="gw-prompt-option-chip gw-btn gw-btn-secondary sq"
                        disabled={chatBusy}
                        key={option.value}
                        onClick={() => onSendMessage(option.value)}
                        type="button"
                      >
                        {option.label}
                      </button>
                    ))}
                  </div>
                ) : null}

                {attachApprovalHere ? approvalCard : null}
              </div>
            </article>
          );
        })}

        {approvalCard &&
        (messages.length === 0 || messages[messages.length - 1]?.role !== "assistant") ? (
          <div className={`gw-result-indent ${isPhone ? "gw-result-indent--phone" : ""}`}>
            {approvalCard}
          </div>
        ) : null}

        {uncertainResultChip ? (
          <div className={`gw-result-indent ${isPhone ? "gw-result-indent--phone" : ""}`}>
            <ResultChipRow
              actionLabel={uncertainResultChip.actionLabel}
              actionTarget={uncertainResultChip.actionTarget}
              onNavigateWorkspace={onNavigateWorkspace}
              text={uncertainResultChip.text}
              variant="unsure"
            />
          </div>
        ) : null}

        {workingCard}

        {notices}

        {showInlineOffer && inlineTlxOffer ? (
          <div className={`gw-result-indent ${isPhone ? "gw-result-indent--phone" : ""}`}>
            <div className="gw-workload-inline sq" role="region" aria-label="Task workload rating">
              <Gauge aria-hidden="true" className="gw-workload-inline-icon" size={16} strokeWidth={1.8} />
              <span className="gw-workload-inline-text">
                How much effort did that take? 30 seconds, for the study.
              </span>
              <div className="gw-workload-inline-actions">
                <button
                  className="gw-workload-rate-btn gw-btn gw-btn-secondary sq"
                  onClick={() => onOpenWorkloadRating(inlineTlxOffer.taskId)}
                  type="button"
                >
                  Rate
                </button>
                <button
                  className="gw-workload-skip-btn gw-btn gw-btn-ghost sq"
                  onClick={onDismissWorkloadOffer}
                  type="button"
                >
                  Not now
                </button>
              </div>
            </div>
          </div>
        ) : null}

        <div aria-hidden="true" className="transcript-bottom-anchor" ref={bottomAnchorRef} />
      </div>
    </div>
  );
}
