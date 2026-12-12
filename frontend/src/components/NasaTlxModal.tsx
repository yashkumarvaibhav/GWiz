import { useEffect, useState, type CSSProperties } from "react";
import { X } from "lucide-react";

import { submitNasaTlx } from "../api";
import type { NasaTlxSubmission } from "../types";

type TlxAxisKey =
  | "mental_demand"
  | "physical_demand"
  | "temporal_demand"
  | "performance"
  | "effort"
  | "frustration"
  | "context_switching";

type TlxAxis = {
  key: TlxAxisKey;
  title: string;
  question: string;
  hint?: string;
};

// Official NASA-TLX axis wording (Hart & Staveland) paired with the board's concise labels.
const TLX_AXES: TlxAxis[] = [
  {
    key: "mental_demand",
    title: "Mental effort",
    question: "How mentally demanding was the task?",
  },
  {
    key: "physical_demand",
    title: "Physical effort",
    question: "How physically demanding was the task?",
  },
  {
    key: "temporal_demand",
    title: "Time pressure",
    question: "How hurried or rushed was the pace of the task?",
  },
  {
    key: "performance",
    title: "How well it went",
    question: "How successful were you in accomplishing what you were asked to do? (0 perfect, 100 failure)",
    hint: "0 perfect · 100 failure",
  },
  {
    key: "effort",
    title: "Effort",
    question: "How hard did you have to work to accomplish your level of performance?",
  },
  {
    key: "frustration",
    title: "Frustration",
    question: "How insecure, discouraged, irritated, stressed, and annoyed were you?",
  },
  {
    key: "context_switching",
    title: "Switching apps",
    question: "How often did you switch between this assistant and other tabs or tools during the task?",
  },
];

const DEFAULT_RATING = 50;

function defaultRatings(): Record<TlxAxisKey, number> {
  return {
    mental_demand: DEFAULT_RATING,
    physical_demand: DEFAULT_RATING,
    temporal_demand: DEFAULT_RATING,
    performance: DEFAULT_RATING,
    effort: DEFAULT_RATING,
    frustration: DEFAULT_RATING,
    context_switching: DEFAULT_RATING,
  };
}

type NasaTlxModalProps = {
  open: boolean;
  taskId: string;
  onClose: () => void;
  onSubmitted?: (taskId: string) => void;
};

export function NasaTlxModal({ open, taskId, onClose, onSubmitted }: NasaTlxModalProps) {
  const [ratings, setRatings] = useState<Record<TlxAxisKey, number>>(() => defaultRatings());
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset sliders whenever a new task id opens the modal so previous ratings do not leak.
  useEffect(() => {
    if (open) {
      setRatings(defaultRatings());
      setNotes("");
      setError(null);
      setBusy(false);
    }
  }, [open, taskId]);

  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) {
        event.preventDefault();
        onClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [open, busy, onClose]);

  if (!open) {
    return null;
  }

  const setAxis = (key: TlxAxisKey, value: number) => {
    setRatings((current) => ({ ...current, [key]: value }));
  };

  const handleSubmit = async () => {
    setBusy(true);
    setError(null);
    try {
      const payload: NasaTlxSubmission = {
        task_id: taskId,
        ...ratings,
        notes: notes.trim(),
      };
      await submitNasaTlx(payload);
      onSubmitted?.(taskId);
      onClose();
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to record the workload rating.",
      );
      setBusy(false);
    }
  };

  return (
    <div
      aria-label="NASA-TLX workload rating"
      aria-modal="true"
      className="gw-tlx-overlay"
      role="dialog"
    >
      <div className="gw-tlx-dialog sq">
        <header className="gw-tlx-header">
          <div className="gw-tlx-head-copy">
            <h2 className="gw-tlx-title">How hard was that task?</h2>
            <p className="gw-tlx-subtitle">7 sliders, about 30 seconds. It helps the study.</p>
          </div>
          <button
            aria-label="Dismiss workload rating"
            className="gw-tlx-close gw-btn gw-btn-ghost sq"
            disabled={busy}
            onClick={onClose}
            type="button"
          >
            <X aria-hidden="true" size={18} strokeWidth={2} />
          </button>
        </header>

        <div className="gw-tlx-body">
          <div className="gw-tlx-grid">
            {TLX_AXES.map((axis) => {
              const value = ratings[axis.key];
              const sliderStyle = { "--tlx-pct": `${value}%` } as CSSProperties;
              return (
                <div className="gw-tlx-row" key={axis.key}>
                  <div className="gw-tlx-label-wrap">
                    <span className="gw-tlx-label" title={axis.question}>
                      {axis.title}
                    </span>
                    {axis.hint ? <span className="gw-tlx-hint">{axis.hint}</span> : null}
                  </div>
                  <input
                    aria-label={`${axis.title}: ${axis.question}`}
                    className="gw-tlx-slider"
                    disabled={busy}
                    max={100}
                    min={0}
                    onChange={(event) => setAxis(axis.key, Number(event.target.value))}
                    step={5}
                    style={sliderStyle}
                    type="range"
                    value={value}
                  />
                  <span className="gw-tlx-value">{value}</span>
                </div>
              );
            })}
          </div>

          <label className="gw-tlx-notes">
            <span>Notes (optional)</span>
            <textarea
              className="gw-tlx-notes-input sq"
              disabled={busy}
              onChange={(event) => setNotes(event.target.value)}
              placeholder="Anything that made this task easier or harder?"
              rows={2}
              value={notes}
            />
          </label>

          {error ? (
            <p className="gw-tlx-error" role="alert">
              {error}
            </p>
          ) : null}
        </div>

        <footer className="gw-tlx-footer">
          <button
            className="gw-tlx-skip gw-btn gw-btn-ghost sq"
            disabled={busy}
            onClick={onClose}
            type="button"
          >
            Skip
          </button>
          <button
            className="gw-tlx-submit gw-btn gw-btn-primary sq"
            disabled={busy}
            onClick={() => void handleSubmit()}
            type="button"
          >
            {busy ? "Recording…" : "Submit rating"}
          </button>
        </footer>
      </div>
    </div>
  );
}
