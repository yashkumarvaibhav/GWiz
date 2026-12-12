export function truncateText(value: string, limit: number): string {
  const normalized = value.trim();
  if (normalized.length <= limit) {
    return normalized;
  }
  return normalized.slice(0, limit - 3).trimEnd() + "...";
}

export function formatDriveFileSize(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "";
  }

  const units = ["B", "KB", "MB", "GB", "TB"];
  let size = value;
  let unitIndex = 0;
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex += 1;
  }

  const rounded = size >= 10 || unitIndex === 0 ? Math.round(size) : Math.round(size * 10) / 10;
  return `${rounded} ${units[unitIndex]}`;
}

// Avatar tints stay inside the app palette (teal family + inks) instead of
// Gmail's multicolour set, per the panel's "our colors, Gmail looks" rule.
const GMAIL_AVATAR_COLORS = ["#ff7438", "#c2410c", "#3dd68c", "#f5c451", "#9dc2ff", "#52525b"];

export function gmailAvatarColor(value: string): string {
  let hash = 0;
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 31 + value.charCodeAt(index)) | 0;
  }
  return GMAIL_AVATAR_COLORS[Math.abs(hash) % GMAIL_AVATAR_COLORS.length];
}
