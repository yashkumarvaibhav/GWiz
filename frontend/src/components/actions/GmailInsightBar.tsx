import { Sparkles } from "lucide-react";

import type { GmailInsight } from "../../types";

type Props = {
  insight: GmailInsight | null;
  loading: boolean;
};

export function GmailInsightBar({ insight, loading }: Props) {
  if (loading) {
    return (
      <div className="gm-insight gm-insight--loading">
        <Sparkles size={14} aria-hidden="true" />
        <span>Summarizing…</span>
      </div>
    );
  }
  if (!insight) return null;
  return (
    <div className="gm-insight">
      <div className="gm-insight-row">
        <Sparkles size={14} aria-hidden="true" className="gm-insight-icon" />
        <p className="gm-insight-summary">{insight.summary}</p>
      </div>
      {insight.suggestion ? (
        <p className="gm-insight-suggestion">
          <span>Suggested:</span> {insight.suggestion}
        </p>
      ) : null}
    </div>
  );
}
