import type { ReactNode } from "react";

/**
 * Wraps a banner with a small × button on the right. The parent owns the
 * "is this banner visible?" state — `onDismiss` clears whatever state drives
 * the banner's visibility (an error message, a session-dismissed Set, etc.).
 *
 * Used for both transient banners (errors that should disappear when the
 * user acknowledges them) and persistent ones (the gws-unavailable banner
 * the user already understands and wants out of the way).
 */
type DismissibleBannerProps = {
  className?: string;
  onDismiss: () => void;
  dismissLabel?: string;
  children: ReactNode;
};

export function DismissibleBanner({
  className = "",
  onDismiss,
  dismissLabel = "Dismiss",
  children,
}: DismissibleBannerProps) {
  return (
    <div className={`dismissible-banner ${className}`.trim()}>
      <div className="dismissible-banner-content">{children}</div>
      <button
        aria-label={dismissLabel}
        className="dismissible-banner-close"
        onClick={onDismiss}
        title={dismissLabel}
        type="button"
      >
        ×
      </button>
    </div>
  );
}
