import { useState } from "react";
import { CircleAlert, Inbox, Mail, Megaphone, RefreshCw, type LucideIcon } from "lucide-react";

import type { ActionItem, ActionKind, ActionScanStatus } from "../../types";

type ActionSortMode = "urgency" | "newest" | "oldest" | "kind";
const URGENCY_RANK: Record<string, number> = { high: 0, normal: 1, low: 2 };
const tsOf = (i: ActionItem): number => {
  if (i.status === "completed") return Date.parse(i.completed_at ?? i.updated_at) || 0;
  return Number(i.source_last_ts || 0);
};

function sortItems(items: ActionItem[], mode: ActionSortMode): ActionItem[] {
  const arr = [...items];
  if (mode === "newest") arr.sort((a, b) => tsOf(b) - tsOf(a));
  else if (mode === "oldest") arr.sort((a, b) => tsOf(a) - tsOf(b));
  else if (mode === "kind") arr.sort((a, b) => a.kind.localeCompare(b.kind));
  else
    arr.sort(
      (a, b) =>
        (URGENCY_RANK[a.urgency ?? "normal"] ?? 1) - (URGENCY_RANK[b.urgency ?? "normal"] ?? 1) ||
        tsOf(b) - tsOf(a),
    );
  return arr;
}

const SORT_LABELS: { value: ActionSortMode; label: string }[] = [
  { value: "urgency", label: "Urgency" },
  { value: "newest", label: "Newest" },
  { value: "oldest", label: "Oldest" },
  { value: "kind", label: "Type" },
];

function SortSelect({ value, onChange }: { value: ActionSortMode; onChange: (v: ActionSortMode) => void }) {
  return (
    <select
      aria-label="Sort"
      className="act-sort"
      onChange={(event) => onChange(event.target.value as ActionSortMode)}
      value={value}
    >
      {SORT_LABELS.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </select>
  );
}

const KIND_ICON: Record<ActionKind, LucideIcon> = {
  reply_needed: Mail,
  action_needed: CircleAlert,
  announcement: Megaphone,
  bulk_digest: Inbox,
};

const KIND_LABEL: Record<ActionKind, string> = {
  reply_needed: "Reply",
  action_needed: "Action",
  announcement: "FYI",
  bulk_digest: "Digest",
};

function completionClass(item: ActionItem): string {
  if (item.status !== "completed") return "act-pill--pending";
  const reason = item.completion_reason ?? "tackled";
  return `act-pill--${reason}`; // read | tackled | sent | dismissed
}

type PillProps = {
  item: ActionItem;
  active: boolean;
  onSelect: (id: string) => void;
};

function ActionPill({ item, active, onSelect }: PillProps) {
  const Icon = KIND_ICON[item.kind] ?? Mail;
  const urgency = item.urgency ?? "normal";
  return (
    <button
      className={`act-pill ${completionClass(item)} ${active ? "active" : ""}`}
      onClick={() => onSelect(item.id)}
      type="button"
    >
      <span className={`act-pill-dot act-urgency--${urgency}`} aria-hidden="true" />
      <Icon size={15} aria-hidden={true} />
      <span className="act-pill-text">
        <span className="act-pill-title">{item.title}</span>
        {item.summary ? <span className="act-pill-summary">{item.summary}</span> : null}
      </span>
      <span className="act-pill-kind">{KIND_LABEL[item.kind] ?? ""}</span>
    </button>
  );
}

type Props = {
  pending: ActionItem[];
  completed: ActionItem[];
  scan: ActionScanStatus;
  loading: boolean;
  activeId: string | null;
  onSelect: (id: string) => void;
  onRefresh: () => void;
};

export function ActionsListPane({
  pending,
  completed,
  scan,
  loading,
  activeId,
  onSelect,
  onRefresh,
}: Props) {
  const [pendingSort, setPendingSort] = useState<ActionSortMode>("urgency");
  const [completedSort, setCompletedSort] = useState<ActionSortMode>("newest");
  const scanning = scan.status === "running";
  const empty = pending.length === 0 && completed.length === 0;
  return (
    <section className="workspace-chat-panel panel-surface act-list-shell">
      <div className="act-list-header">
        <h3>Actions</h3>
        <button
          aria-label="Refresh actions"
          className="icon-button"
          disabled={loading || scanning}
          onClick={onRefresh}
          title="Refresh"
          type="button"
        >
          <RefreshCw size={16} aria-hidden="true" className={scanning ? "act-spin" : ""} />
        </button>
      </div>

      {scanning ? <p className="act-scan-note">Finding things that need you…</p> : null}
      {scan.status === "error" ? (
        <p className="act-scan-note act-scan-error">Couldn’t refresh{scan.last_error ? `: ${scan.last_error}` : "."}</p>
      ) : null}

      <div className="act-list-scroll">
        {empty && !scanning && scan.status !== "error" ? (
          <p className="act-empty">
            {loading ? "Loading…" : "You’re all caught up — nothing needs you right now."}
          </p>
        ) : null}

        {pending.length > 0 ? (
          <div className="act-group">
            <div className="act-group-head">
              <p className="eyebrow act-group-label">Pending ({pending.length})</p>
              <SortSelect value={pendingSort} onChange={setPendingSort} />
            </div>
            {sortItems(pending, pendingSort).map((item) => (
              <ActionPill key={item.id} item={item} active={item.id === activeId} onSelect={onSelect} />
            ))}
          </div>
        ) : null}

        {completed.length > 0 ? (
          <div className="act-group">
            <div className="act-group-head">
              <p className="eyebrow act-group-label">Completed ({completed.length})</p>
              <SortSelect value={completedSort} onChange={setCompletedSort} />
            </div>
            {sortItems(completed, completedSort).map((item) => (
              <ActionPill key={item.id} item={item} active={item.id === activeId} onSelect={onSelect} />
            ))}
          </div>
        ) : null}
      </div>
    </section>
  );
}
