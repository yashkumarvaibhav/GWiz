import { useState } from "react";
import type {
  PlannerClarification,
  PlannerClarificationOption,
} from "../types";

// Phase 7 M4.3 — typed clarification card.
// PHASE_7_PLAN_V3 §E. Rendered as a sibling to the assistant message bubble
// when message.metadata._planner_clarification is set. Submits to
// POST /sessions/{sid}/clarifications/{id}/answer.

export type ClarificationCardProps = {
  clarification: PlannerClarification;
  disabled?: boolean;
  errorMessage?: string;
  onSubmit: (answer: {
    selected_option_ids: string[];
    free_text: string | null;
  }) => void | Promise<void>;
};

export function ClarificationCard({
  clarification,
  disabled = false,
  errorMessage,
  onSubmit,
}: ClarificationCardProps) {
  const kind = clarification.kind;
  const options = clarification.options ?? [];
  const questionId = `clarification-${clarification.clarification_id}-question`;
  const optionGroupName = `clarification-${clarification.clarification_id}-options`;
  const maxSelections = kind === "multi_choice"
    ? clarification.validation?.max_selections ?? null
    : null;

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [freeText, setFreeText] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);

  const toggleSingle = (id: string) => {
    setSelectedIds([id]);
    setFreeText("");
  };

  const updateSingleFreeText = (nextValue: string) => {
    setFreeText(nextValue);
    if (nextValue.trim().length > 0) {
      setSelectedIds([]);
    }
  };

  const toggleMulti = (id: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) {
        return prev.filter((existing) => existing !== id);
      }
      if (maxSelections !== null && prev.length >= maxSelections) {
        return prev;
      }
      return [...prev, id];
    });
  };

  const canSubmit = (() => {
    if (disabled || submitting) return false;
    if (kind === "single_choice") {
      const hasSelectedOption = selectedIds.length === 1;
      const hasFreeText = clarification.free_text_allowed && freeText.trim().length > 0;
      return hasSelectedOption !== hasFreeText;
    }
    if (kind === "multi_choice") {
      const min = clarification.validation?.min_selections ?? 1;
      return selectedIds.length >= min && (maxSelections === null || selectedIds.length <= maxSelections);
    }
    if (kind === "free_text") {
      return freeText.trim().length > 0;
    }
    if (kind === "confirm_danger") {
      // The user must click the explicit confirm option to send.
      return selectedIds.includes("confirm");
    }
    return false;
  })();

  const handleSubmit = async () => {
    if (!canSubmit) return;
    setSubmitting(true);
    try {
      await onSubmit({
        selected_option_ids: selectedIds,
        free_text: freeText.trim() || null,
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className={`clarification-card clarification-card--${kind}`}
      role="region"
      aria-labelledby={questionId}
    >
      <div className="clarification-card__header">
        <span className="clarification-card__badge">Clarification</span>
        <p className="clarification-card__question" id={questionId}>
          {clarification.question}
        </p>
        {clarification.secondary ? (
          <p className="clarification-card__secondary">{clarification.secondary}</p>
        ) : null}
      </div>

      {kind === "single_choice" || kind === "confirm_danger" ? (
        <div className="clarification-card__options" role="radiogroup" aria-labelledby={questionId}>
          {options.map((opt) => (
            <OptionRow
              key={opt.id}
              option={opt}
              checked={selectedIds.includes(opt.id)}
              kind="radio"
              name={optionGroupName}
              danger={kind === "confirm_danger" && opt.id === "confirm"}
              disabled={disabled || submitting}
              onChange={() => toggleSingle(opt.id)}
            />
          ))}
          {kind === "single_choice" && clarification.free_text_allowed ? (
            <FreeTextRow
              value={freeText}
              onChange={updateSingleFreeText}
              disabled={disabled || submitting}
              placeholder="Or type your own answer..."
              ariaLabel="Type a different clarification answer"
            />
          ) : null}
        </div>
      ) : null}

      {kind === "multi_choice" ? (
        <div className="clarification-card__options" role="group" aria-labelledby={questionId}>
          {options.map((opt) => {
            const checked = selectedIds.includes(opt.id);
            const maxReached = maxSelections !== null && selectedIds.length >= maxSelections;
            return (
              <OptionRow
                key={opt.id}
                option={opt}
                checked={checked}
                kind="checkbox"
                name={optionGroupName}
                disabled={disabled || submitting || (!checked && maxReached)}
                onChange={() => toggleMulti(opt.id)}
              />
            );
          })}
          {clarification.free_text_allowed ? (
            <FreeTextRow
              value={freeText}
              onChange={setFreeText}
              disabled={disabled || submitting}
              placeholder="Add a note (optional)..."
              ariaLabel="Add clarification note"
            />
          ) : null}
        </div>
      ) : null}

      {kind === "free_text" ? (
        <FreeTextRow
          value={freeText}
          onChange={setFreeText}
          disabled={disabled || submitting}
          placeholder="Type your answer..."
          ariaLabel="Type your clarification answer"
          autoFocus
        />
      ) : null}

      {errorMessage ? (
        <p className="clarification-card__error" role="alert">
          {errorMessage}
        </p>
      ) : null}

      <div className="clarification-card__actions">
        <button
          type="button"
          className={`clarification-card__submit ${
            kind === "confirm_danger" ? "clarification-card__submit--danger" : ""
          }`}
          disabled={!canSubmit}
          onClick={handleSubmit}
        >
          {submitting
            ? "Submitting..."
            : kind === "confirm_danger"
              ? "Confirm"
              : "Submit answer"}
        </button>
      </div>
    </div>
  );
}

function OptionRow({
  option,
  checked,
  kind,
  name,
  danger,
  disabled,
  onChange,
}: {
  option: PlannerClarificationOption;
  checked: boolean;
  kind: "radio" | "checkbox";
  name: string;
  danger?: boolean;
  disabled: boolean;
  onChange: () => void;
}) {
  return (
    <label
      className={`clarification-card__option ${
        danger ? "clarification-card__option--danger" : ""
      }`}
    >
      <input
        type={kind}
        name={name}
        checked={checked}
        onChange={onChange}
        disabled={disabled}
      />
      <span className="clarification-card__option-label">{option.label}</span>
      {option.secondary ? (
        <span className="clarification-card__option-secondary">{option.secondary}</span>
      ) : null}
    </label>
  );
}

function FreeTextRow({
  value,
  onChange,
  disabled,
  placeholder,
  ariaLabel,
  autoFocus,
}: {
  value: string;
  onChange: (next: string) => void;
  disabled: boolean;
  placeholder: string;
  ariaLabel: string;
  autoFocus?: boolean;
}) {
  return (
    <textarea
      className="clarification-card__free-text"
      value={value}
      onChange={(event) => onChange(event.target.value)}
      placeholder={placeholder}
      aria-label={ariaLabel}
      disabled={disabled}
      rows={2}
      autoFocus={autoFocus}
    />
  );
}
