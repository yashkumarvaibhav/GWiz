import { useEffect, useState } from "react";
import { Check } from "lucide-react";

import { buildWorkingSteps, type ChatContextChipInfo } from "./chatHelpers";
import type { WorkspaceService } from "../shell/types";

type ChatWorkingCardProps = {
  activeService: WorkspaceService;
  contextChip: ChatContextChipInfo | null;
  promptText: string;
  onStop: () => void;
};

/** In-progress assistant card with done/active/pending steps and a Stop action. */
export function ChatWorkingCard({
  activeService,
  contextChip,
  promptText,
  onStop,
}: ChatWorkingCardProps) {
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  useEffect(() => {
    setElapsedSeconds(0);
    const timer = window.setInterval(() => {
      setElapsedSeconds((current) => current + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [promptText]);

  const steps = buildWorkingSteps(activeService, contextChip, elapsedSeconds, promptText);

  return (
    <div className="gw-working-card sq" role="status" aria-live="polite">
      <div aria-hidden="true" className="gw-assistant-avatar sq">
        <span>g</span>
      </div>
      <div className="gw-working-content">
        <span className="visually-hidden">GWiz is working</span>
        <div className="gw-step-list">
          {steps.map((step) => (
            <div className={`gw-step-row gw-step-row--${step.status}`} key={step.id}>
              {step.status === "done" ? (
                <Check aria-hidden="true" className="gw-step-icon-done" size={16} strokeWidth={2.2} />
              ) : step.status === "active" ? (
                <svg
                  aria-hidden="true"
                  className="gw-step-icon-active"
                  fill="none"
                  height={16}
                  stroke="currentColor"
                  strokeLinecap="round"
                  strokeWidth={2.4}
                  viewBox="0 0 24 24"
                  width={16}
                >
                  <path d="M12 3a9 9 0 1 0 9 9" />
                </svg>
              ) : (
                <span aria-hidden="true" className="gw-step-icon-pending" />
              )}
              <span className="gw-step-label">{step.label}</span>
            </div>
          ))}
        </div>

        <button className="gw-stop-btn gw-btn gw-btn-ghost sq" onClick={onStop} type="button">
          Stop
        </button>
      </div>
    </div>
  );
}
