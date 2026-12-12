import type { GmailInsight } from "../../types";
import "./GmailInsightBar.css";

type Props = {
  insight: GmailInsight | null;
  loading: boolean;
};

export function GmailInsightBar({ insight, loading }: Props) {
  if (!loading && !insight) return null;
  return (
    <div className="gmail-insight" role="status">
      <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
        <path fill="currentColor" d="M12 0C12.8 6.5 17.5 11.2 24 12 17.5 12.8 12.8 17.5 12 24 11.2 17.5 6.5 12.8 0 12 6.5 11.2 11.2 6.5 12 0Z" />
      </svg>
      <span>{loading ? "Summarizing…" : insight?.summary}</span>
      {!loading && insight?.suggestion ? (
        <span className="gmail-insight__suggestion">Suggested: {insight.suggestion}</span>
      ) : null}
    </div>
  );
}
