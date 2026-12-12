import type { ChatSessionSummary } from "../../types";

export type SessionGroupLabel = "Today" | "Previous 7 days" | "Earlier";

export type SessionGroup = {
  label: SessionGroupLabel;
  sessions: ChatSessionSummary[];
};

const MS_PER_DAY = 24 * 60 * 60 * 1000;

/** Group conversations into Today, Previous 7 days, and Earlier. */
export function groupSessionsByRecency(
  sessions: ChatSessionSummary[],
  now: Date = new Date(),
): SessionGroup[] {
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const sevenDaysAgo = startOfToday - 7 * MS_PER_DAY;

  const today: ChatSessionSummary[] = [];
  const prev7Days: ChatSessionSummary[] = [];
  const earlier: ChatSessionSummary[] = [];

  for (const session of sessions) {
    const timestamp = Date.parse(session.updated_at || session.created_at);
    if (Number.isNaN(timestamp) || timestamp >= startOfToday) {
      today.push(session);
    } else if (timestamp >= sevenDaysAgo) {
      prev7Days.push(session);
    } else {
      earlier.push(session);
    }
  }

  const groups: SessionGroup[] = [];
  if (today.length > 0) {
    groups.push({ label: "Today", sessions: today });
  }
  if (prev7Days.length > 0) {
    groups.push({ label: "Previous 7 days", sessions: prev7Days });
  }
  if (earlier.length > 0) {
    groups.push({ label: "Earlier", sessions: earlier });
  }
  return groups;
}
