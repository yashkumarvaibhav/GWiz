import { AlertCircle, Clock, GraduationCap, Info, RotateCw, X } from "lucide-react";

import type { ChatNoticeItem } from "./chatHelpers";
import { ServiceIcon } from "../shell/WorkspaceHeader";

type ChatNoticeProps = {
  notice: ChatNoticeItem;
};

/** Unified chat notice banner supporting reconnect, missing permission, AI busy, generic errors, and offline states. */
export function ChatNotice({ notice }: ChatNoticeProps) {
  if (notice.variant === "offline") {
    return (
      <div className="gw-notice gw-notice--offline sq" role="status">
        <span aria-hidden="true" className="gw-notice-dot" />
        <span className="gw-notice-offline-text">{notice.detail || "Offline. Reconnecting…"}</span>
      </div>
    );
  }

  const isAlert = notice.variant === "busy" || notice.variant === "error";

  const renderIcon = () => {
    if (notice.variant === "reconnect") {
      return <RotateCw aria-hidden="true" size={18} strokeWidth={1.8} />;
    }
    if (notice.variant === "permission") {
      if (notice.service === "classroom") {
        return <GraduationCap aria-hidden="true" size={18} strokeWidth={1.8} />;
      }
      if (notice.service) {
        return <ServiceIcon service={notice.service} size={18} />;
      }
      return <Info aria-hidden="true" size={18} strokeWidth={1.8} />;
    }
    if (notice.variant === "busy") {
      return <Clock aria-hidden="true" size={18} strokeWidth={1.8} />;
    }
    return <AlertCircle aria-hidden="true" size={18} strokeWidth={1.8} />;
  };

  return (
    <div
      className={`gw-notice gw-notice--${notice.variant} sq`}
      role={isAlert ? "alert" : "status"}
    >
      <span className="gw-notice-icon">{renderIcon()}</span>
      <div className="gw-notice-body">
        <div className="gw-notice-copy">
          {notice.title ? <div className="gw-notice-title">{notice.title}</div> : null}
          <div className="gw-notice-detail">{notice.detail}</div>
        </div>
        {notice.actionLabel && notice.onAction ? (
          <button
            className={`gw-notice-action gw-btn sq ${
              notice.variant === "reconnect" ? "gw-notice-action--warn" : "gw-btn-secondary"
            }`}
            disabled={notice.actionBusy}
            onClick={notice.onAction}
            type="button"
          >
            {notice.actionLabel}
          </button>
        ) : null}
      </div>
      {notice.onDismiss ? (
        <button
          aria-label={notice.dismissLabel ?? "Dismiss"}
          className="gw-notice-dismiss gw-btn gw-btn-ghost sq"
          onClick={notice.onDismiss}
          title={notice.dismissLabel ?? "Dismiss"}
          type="button"
        >
          <X aria-hidden="true" size={14} strokeWidth={2.2} />
        </button>
      ) : null}
    </div>
  );
}
