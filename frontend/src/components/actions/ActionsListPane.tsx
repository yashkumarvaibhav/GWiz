import { useEffect, useState } from "react";
import { ArrowUpDown, Check, ChevronDown, CircleAlert, Clock, RotateCw } from "lucide-react";

import type { ActionItem, ActionKind, ActionScanStatus } from "../../types";

import "./ActionsListPane.css";

type ActionSortMode = "urgency" | "newest" | "oldest" | "kind";
const URGENCY_RANK: Record<string, number> = { urgent: 0, high: 0, normal: 1, low: 2 };
const urgencyOf = (item: ActionItem): "high" | "normal" | "low" => {
  if (item.kind === "bulk_digest") return "low";
  if (item.urgency === "urgent" || item.urgency === "high") return "high";
  if (item.urgency === "low") return "low";
  return "normal";
};
const tsOf = (i: ActionItem): number => {
  if (i.status === "completed") return Date.parse(i.completed_at ?? i.updated_at) || 0;
  return Number(i.source_last_ts) || Date.parse(i.source_last_ts ?? "") || 0;
};

function sortItems(items: ActionItem[], mode: ActionSortMode): ActionItem[] {
  const arr = [...items];
  if (mode === "newest") arr.sort((a, b) => tsOf(b) - tsOf(a));
  else if (mode === "oldest") arr.sort((a, b) => tsOf(a) - tsOf(b));
  else if (mode === "kind") arr.sort((a, b) => a.kind.localeCompare(b.kind));
  else
    arr.sort(
      (a, b) =>
        (URGENCY_RANK[urgencyOf(a)] ?? 1) - (URGENCY_RANK[urgencyOf(b)] ?? 1) ||
        tsOf(b) - tsOf(a),
    );
  return arr;
}

const SORT_LABELS: { value: ActionSortMode; label: string }[] = [
  { value: "urgency", label: "Most urgent" },
  { value: "newest", label: "Newest" },
  { value: "oldest", label: "Oldest" },
  { value: "kind", label: "Type" },
];

type Props = {
  pending: ActionItem[];
  completed: ActionItem[];
  scan: ActionScanStatus;
  loading: boolean;
  busy: boolean;
  activeId: string | null;
  inviteOnly?: boolean;
  dailyLimitReached?: boolean;
  dailyLimit?: number | null;
  onSelect: (id: string) => void;
  onRefresh: () => void;
  onClearDigest: (id: string) => void;
};

export function ActionsListPane({
  pending,
  completed,
  scan,
  loading,
  busy,
  activeId,
  inviteOnly = false,
  dailyLimitReached = false,
  dailyLimit = null,
  onSelect,
  onRefresh,
  onClearDigest,
}: Props) {
  const [pendingSort, setPendingSort] = useState<ActionSortMode>("urgency");
  const [completedSort, setCompletedSort] = useState<ActionSortMode>("newest");
  const [done, setDone] = useState(false);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const scanning = scan.status === "running";
  const sort = done ? completedSort : pendingSort;
  const setSort = done ? setCompletedSort : setPendingSort;
  const items = sortItems(done ? completed : pending, sort);
  const today = new Date(now).toDateString();
  const recent = done ? [] : sortItems(completed.filter((item) =>
    item.completed_at && new Date(item.completed_at).toDateString() === today
  ), "newest");
  const checked = scan.status === "idle" && scan.finished_at
    ? age(Date.parse(scan.finished_at), now)
    : null;

  function row(item: ActionItem) {
    const actionRow = (
      <ActionRow key={item.id} item={item} active={activeId === item.id} onSelect={onSelect} now={now} />
    );
    if (item.kind !== "bulk_digest" || item.status !== "pending") return actionRow;

    return (
      <div key={item.id} className="actions-digest">
        {actionRow}
        <button
          className="actions-digest-clear"
          type="button"
          disabled={busy}
          onClick={() => onClearDigest(item.id)}
        >
          Clear all
        </button>
      </div>
    );
  }

  return (
    <section className="act-list-shell actions-list" aria-label="Actions list">
      <div className="actions-heading">
        <h1>Actions</h1>
        <button
          type="button"
          aria-label="Refresh actions"
          title={
            inviteOnly
              ? "Check your 10 newest emails for new actions"
              : "Check mail for new actions"
          }
          disabled={loading || scanning || dailyLimitReached}
          onClick={onRefresh}
        >
          <RotateCw size={18} strokeWidth={1.8} aria-hidden="true" className={scanning ? "act-spin" : ""} />
        </button>
      </div>
      {inviteOnly ? (
        <p className="actions-invite-note">Checks your 10 newest emails per refresh.</p>
      ) : null}
      <div className="actions-controls">
        <div role="group" aria-label="Action status">
          <button type="button" aria-pressed={!done} onClick={() => setDone(false)}>
            To do <span>{pending.length}</span>
          </button>
          <button type="button" aria-pressed={done} onClick={() => setDone(true)}>
            Done {completed.length}
          </button>
        </div>
        {checked && <span className="actions-checked"><span>Checked </span>{checked} ago</span>}
        <label className="actions-sort">
          <ArrowUpDown size={18} strokeWidth={1.8} aria-hidden="true" />
          <select aria-label="Sort" value={sort} onChange={(event) => setSort(event.target.value as ActionSortMode)}>
            {SORT_LABELS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
          </select>
          <ChevronDown size={16} strokeWidth={1.8} aria-hidden="true" />
        </label>
      </div>
      <div className="actions-scroll" key={done ? "done" : "todo"}>
        {scanning ? (
          <div role="status" className="actions-progress">Finding things that need you…</div>
        ) : loading ? (
          <div role="status" className="actions-progress">
            Loading actions…
            {!items.length && [1, 2, 3].map((index) => <span key={index} aria-hidden="true" />)}
          </div>
        ) : !done && dailyLimitReached ? (
          <div role="status" className="gw-limit-notice sq">
            <Clock size={18} strokeWidth={1.8} aria-hidden="true" className="gw-limit-notice-icon" />
            <div>
              <div className="gw-limit-notice-title">
                You’ve used today’s {dailyLimit ?? 30} AI requests
              </div>
              <div className="gw-limit-notice-body">
                They reset at midnight (India time). Your mail, calendar and files still work in the panel.
              </div>
            </div>
          </div>
        ) : !done && scan.status === "error" ? (
          <div role="alert" className="actions-error">
            <CircleAlert size={18} strokeWidth={1.8} aria-hidden="true" />
            <div>
              <strong>Couldn't check your mail just now.</strong>
              <button type="button" onClick={onRefresh}>Try again</button>
            </div>
          </div>
        ) : !items.length ? (
          <div role="status" className="actions-empty">
            <svg width="40" height="40" viewBox="0 0 24 24" aria-hidden="true">
              <path fill="var(--accent)" d="M12 0C12.8 6.5 17.5 11.2 24 12 17.5 12.8 12.8 17.5 12 24 11.2 17.5 6.5 12.8 0 12 6.5 11.2 11.2 6.5 12 0Z" />
            </svg>
            <h2>{done ? "Nothing done yet" : "You’re all caught up"}</h2>
            {done ? "Completed actions will appear here." : "Nothing in your mail needs you right now."}
          </div>
        ) : null}
        {items.map(row)}
        {recent.length > 0 && (
          <>
            <h2 className="actions-today">Done today</h2>
            {recent.map(row)}
          </>
        )}
      </div>
    </section>
  );
}

const KIND_LABEL: Record<ActionKind, string> = {
  reply_needed: "Reply",
  action_needed: "To do",
  announcement: "Announcement",
  bulk_digest: "Digest",
};

const REASON = { sent: "Sent", read: "Read", dismissed: "Dismissed", tackled: "Done" };

function age(timestamp: number, now: number) {
  if (!Number.isFinite(timestamp) || timestamp <= 0) return null;
  const minutes = Math.floor((now - timestamp) / 60_000);
  if (minutes < 1) return "<1 min";
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)} h`;
  return `${Math.floor(minutes / 1440)} d`;
}

type RowProps = Pick<Props, "onSelect"> & { item: ActionItem; active: boolean; now: number };

function ActionRow({ item, active, onSelect, now }: RowProps) {
  const done = item.status === "completed";
  const sender = item.context?.sender;
  const name = typeof sender === "string" ? sender.split("<")[0].trim().replace(/^"|"$/g, "") || sender : null;
  const metaTs = Number(item.source_last_ts) || Date.parse(item.source_last_ts ?? "");
  const meta = [KIND_LABEL[item.kind], name, age(metaTs, now)].filter(Boolean);
  const urgency = urgencyOf(item);

  return (
    <button
      type="button"
      className={done ? "actions-completed" : "actions-pending"}
      aria-current={active || undefined}
      data-urgency={urgency}
      onClick={() => onSelect(item.id)}
    >
      {done ? (
        <>
          <Check size={16} strokeWidth={2.2} aria-hidden="true" />
          <span>{item.title}</span>
          <span>{REASON[item.completion_reason ?? "tackled"]}</span>
        </>
      ) : (
        <>
          <span className="actions-title">{item.title}</span>
          <span className="actions-priority">
            {urgency === "high" ? "Urgent" : urgency === "low" ? "Low priority" : "Normal priority"}
          </span>
          {item.summary && <span className="actions-summary">{item.summary}</span>}
          <span className="actions-meta">{meta.join(" · ")}</span>
        </>
      )}
    </button>
  );
}
