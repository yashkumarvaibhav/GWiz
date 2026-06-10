import { useEffect, useState } from "react";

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
  lowAnchor: string;
  highAnchor: string;
};

// Official NASA-TLX axis wording (Hart & Staveland), plus the study's extra
// context-switching axis from PARTNER_UI_TODO.md. Performance keeps the
// instrument's inverted anchors (0 = perfect, 100 = failure).
const TLX_AXES: TlxAxis[] = [
  {
    key: "mental_demand",
    title: "Mental demand",
    question: "How mentally demanding was the task?",
    lowAnchor: "Very low",
    highAnchor: "Very high",
  },
  {
    key: "physical_demand",
    title: "Physical demand",
    question: "How physically demanding was the task?",
    lowAnchor: "Very low",
    highAnchor: "Very high",
  },
  {
    key: "temporal_demand",
    title: "Temporal demand",
    question: "How hurried or rushed was the pace of the task?",
    lowAnchor: "Very low",
    highAnchor: "Very high",
  },
  {
    key: "performance",
    title: "Performance",
    question: "How successful were you in accomplishing what you were asked to do?",
    lowAnchor: "Perfect",
    highAnchor: "Failure",
  },
  {
    key: "effort",
    title: "Effort",
    question: "How hard did you have to work to accomplish your level of performance?",
    lowAnchor: "Very low",
    highAnchor: "Very high",
  },
  {
    key: "frustration",
    title: "Frustration",
    question: "How insecure, discouraged, irritated, stressed, and annoyed were you?",
    lowAnchor: "Very low",
    highAnchor: "Very high",
  },
  {
    key: "context_switching",
    title: "Context switching",
    question: "How often did you switch between this assistant and other tabs or tools during the task?",
    lowAnchor: "Never",
    highAnchor: "Constantly",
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
  userId: string;
  sessionId: string;
  onClose: () => void;
};

export function NasaTlxModal({ open, taskId, userId, sessionId, onClose }: NasaTlxModalProps) {
  const [ratings, setRatings] = useState<Record<TlxAxisKey, number>>(() => defaultRatings());
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Each prompt is a fresh measurement: reset the sliders whenever a new
  // task id opens the modal so a previous rating never leaks through.
  useEffect(() => {
    if (open) {
      setRatings(defaultRatings());
      setNotes("");
      setError(null);
      setBusy(false);
    }
  }, [open, taskId]);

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
        user_id: userId,
        session_id: sessionId,
        timestamp: new Date().toISOString(),
        ...ratings,
        notes: notes.trim(),
      };
      await submitNasaTlx(payload);
      onClose();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to record the workload rating.");
      setBusy(false);
    }
  };

  return (
    <div aria-label="NASA-TLX workload rating" aria-modal="true" className="settings-overlay tlx-overlay" role="dialog">
      <div className="tlx-modal">
        <header className="tlx-header">
          <div>
            <p className="eyebrow">Research instrument</p>
            <h2>How was the workload for that task?</h2>
            <p className="tlx-subtitle">
              NASA-TLX · slide each scale to where it feels right (0–100). This takes about 30 seconds and helps the study.
            </p>
          </div>
          <button aria-label="Dismiss workload rating" className="settings-close" disabled={busy} onClick={onClose} type="button">
            ×
          </button>
        </header>

        <div className="tlx-body">
          {TLX_AXES.map((axis) => (
            <div className="tlx-scale" key={axis.key}>
              <div className="tlx-scale-heading">
                <strong title={axis.question}>{axis.title}</strong>
                <span className="tlx-scale-value">{ratings[axis.key]}</span>
              </div>
              <p className="tlx-scale-question">{axis.question}</p>
              <input
                aria-label={`${axis.title}: ${axis.question}`}
                className="tlx-slider"
                max={100}
                min={0}
                onChange={(event) => setAxis(axis.key, Number(event.target.value))}
                step={5}
                type="range"
                value={ratings[axis.key]}
              />
              <div className="tlx-anchors">
                <span>{axis.lowAnchor}</span>
                <span>{axis.highAnchor}</span>
              </div>
            </div>
          ))}

          <label className="tlx-notes">
            <span>Notes (optional)</span>
            <textarea
              onChange={(event) => setNotes(event.target.value)}
              placeholder="Anything that made this task easier or harder?"
              rows={2}
              value={notes}
            />
          </label>

          {error ? <p className="tlx-error">{error}</p> : null}
        </div>

        <footer className="tlx-footer">
          <button className="secondary-button" disabled={busy} onClick={onClose} type="button">
            Skip
          </button>
          <button className="primary-button" disabled={busy} onClick={() => void handleSubmit()} type="button">
            {busy ? "Recording…" : "Submit rating"}
          </button>
        </footer>
      </div>
    </div>
  );
}
