import { useState, type KeyboardEvent } from "react";
import { AlertTriangle, Check } from "lucide-react";
import type {
  PlannerClarification,
  PlannerClarificationOption,
} from "../types";

// Phase 7 M4.3 — typed clarification card.
// Rendered as a sibling to the assistant message prose when
// message.metadata._planner_clarification is set. Submits to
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
  const maxSelections =
    kind === "multi_choice" ? clarification.validation?.max_selections ?? null : null;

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
      return (
        selectedIds.length >= min &&
        (maxSelections === null || selectedIds.length <= maxSelections)
      );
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

  const handleFreeTextKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && !event.nativeEvent.isComposing && canSubmit) {
      event.preventDefault();
      void handleSubmit();
    }
  };

  const isDanger = kind === "confirm_danger";

  return (
    <div
      aria-labelledby={questionId}
      className={`gw-clarification-card sq ${isDanger ? "gw-clarification-card--danger" : ""}`}
      role="region"
    >
      <div className="gw-clarification-header">
        {isDanger ? (
          <span className="gw-clarification-danger-badge">
            <AlertTriangle aria-hidden="true" size={14} strokeWidth={2} />
            <span>Confirm action</span>
          </span>
        ) : null}
        <p className="gw-clarification-question" id={questionId}>
          {clarification.question}
        </p>
        {clarification.secondary ? (
          <p className="gw-clarification-secondary">{clarification.secondary}</p>
        ) : null}
      </div>

      {kind === "single_choice" || kind === "confirm_danger" ? (
        <div
          aria-labelledby={questionId}
          className="gw-clarification-options"
          role="radiogroup"
        >
          {options.map((opt) => (
            <OptionRow
              checked={selectedIds.includes(opt.id)}
              danger={isDanger && opt.id === "confirm"}
              disabled={disabled || submitting}
              key={opt.id}
              kind="radio"
              name={optionGroupName}
              onChange={() => toggleSingle(opt.id)}
              option={opt}
            />
          ))}
          {kind === "single_choice" && clarification.free_text_allowed ? (
            <input
              aria-label="Type your own answer"
              className="gw-clarification-free-input sq"
              disabled={disabled || submitting}
              onChange={(event) => updateSingleFreeText(event.target.value)}
              onKeyDown={handleFreeTextKeyDown}
              placeholder="Or type your own answer"
              type="text"
              value={freeText}
            />
          ) : null}
        </div>
      ) : null}

      {kind === "multi_choice" ? (
        <div aria-labelledby={questionId} className="gw-clarification-options" role="group">
          {options.map((opt) => {
            const checked = selectedIds.includes(opt.id);
            const maxReached = maxSelections !== null && selectedIds.length >= maxSelections;
            return (
              <OptionRow
                checked={checked}
                disabled={disabled || submitting || (!checked && maxReached)}
                key={opt.id}
                kind="checkbox"
                name={optionGroupName}
                onChange={() => toggleMulti(opt.id)}
                option={opt}
              />
            );
          })}
          {clarification.free_text_allowed ? (
            <input
              aria-label="Add clarification note"
              className="gw-clarification-free-input sq"
              disabled={disabled || submitting}
              onChange={(event) => setFreeText(event.target.value)}
              onKeyDown={handleFreeTextKeyDown}
              placeholder="Add a note (optional)"
              type="text"
              value={freeText}
            />
          ) : null}
        </div>
      ) : null}

      {kind === "free_text" ? (
        <input
          aria-label="Type your clarification answer"
          autoFocus
          className="gw-clarification-free-input sq"
          disabled={disabled || submitting}
          onChange={(event) => setFreeText(event.target.value)}
          onKeyDown={handleFreeTextKeyDown}
          placeholder="Type your answer"
          type="text"
          value={freeText}
        />
      ) : null}

      {errorMessage ? (
        <p className="gw-clarification-error sq" role="alert">
          {errorMessage}
        </p>
      ) : null}

      <div className="gw-clarification-actions">
        <button
          className={`gw-clarification-submit gw-btn sq ${
            isDanger ? "gw-clarification-submit--danger" : "gw-btn-primary"
          }`}
          disabled={!canSubmit}
          onClick={() => void handleSubmit()}
          type="button"
        >
          {submitting
            ? "Submitting…"
            : isDanger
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
      className={`gw-clarification-option gw-btn sq ${checked ? "selected" : ""} ${
        danger ? "gw-clarification-option--danger" : ""
      } ${disabled ? "disabled" : ""}`}
    >
      <input
        checked={checked}
        className="gw-clarification-native-input"
        disabled={disabled}
        name={name}
        onChange={onChange}
        type={kind}
      />
      <span className="gw-clarification-option-text">
        <span className="gw-clarification-option-label">{option.label}</span>
        {option.secondary ? (
          <span className="gw-clarification-option-secondary"> · {option.secondary}</span>
        ) : null}
      </span>
      {checked ? (
        <Check aria-hidden="true" className="gw-clarification-option-check" size={15} strokeWidth={2.4} />
      ) : null}
    </label>
  );
}
