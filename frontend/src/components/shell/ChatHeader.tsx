import { type RefObject } from "react";
import { ChevronDown } from "lucide-react";

import { SplitPanelRightIcon } from "./BrandMark";

type ChatHeaderProps = {
  hasMessages: boolean;
  title: string;
  showWorkspaceButton: boolean;
  sessionRenameOpen: boolean;
  sessionDeleteConfirming: boolean;
  sessionTitleDraft: string;
  sessionActionBusy: "delete" | "rename" | null;
  chatActionsMenuOpen: boolean;
  chatActionsMenuRef: RefObject<HTMLDivElement>;
  chatActionsTriggerRef: RefObject<HTMLButtonElement>;
  workspaceTriggerRef?: RefObject<HTMLButtonElement>;
  onOpenWorkspace: () => void;
  onToggleChatActionsMenu: () => void;
  onStartRename: () => void;
  onTitleDraftChange: (value: string) => void;
  onCancelRename: () => void;
  onSaveRename: () => void;
  onStartDelete: () => void;
  onCancelDelete: () => void;
  onConfirmDelete: () => void;
};

/** 64px top bar above the chat area on desktop and tablet viewports. */
export function ChatHeader({
  hasMessages,
  title,
  showWorkspaceButton,
  sessionRenameOpen,
  sessionDeleteConfirming,
  sessionTitleDraft,
  sessionActionBusy,
  chatActionsMenuOpen,
  chatActionsMenuRef,
  chatActionsTriggerRef,
  workspaceTriggerRef,
  onOpenWorkspace,
  onToggleChatActionsMenu,
  onStartRename,
  onTitleDraftChange,
  onCancelRename,
  onSaveRename,
  onStartDelete,
  onCancelDelete,
  onConfirmDelete,
}: ChatHeaderProps) {
  if (!hasMessages && !showWorkspaceButton) {
    return null;
  }

  return (
    <header className="gw-chat-header">
      <div className="gw-chat-header-left">
        {hasMessages ? (
          sessionRenameOpen ? (
            <input
              aria-label="Rename conversation"
              className="gw-chat-title-input sq"
              disabled={sessionActionBusy === "rename"}
              onChange={(event) => onTitleDraftChange(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && sessionTitleDraft.trim()) {
                  event.preventDefault();
                  onSaveRename();
                } else if (event.key === "Escape") {
                  onCancelRename();
                }
              }}
              value={sessionTitleDraft}
            />
          ) : (
            <div className="gw-chat-title-wrap" ref={chatActionsMenuRef}>
              <button
                aria-expanded={chatActionsMenuOpen}
                aria-haspopup="menu"
                aria-label="Conversation options"
                className="gw-chat-title-btn gw-btn gw-btn-ghost sq"
                disabled={Boolean(sessionActionBusy)}
                onClick={onToggleChatActionsMenu}
                onDoubleClick={onStartRename}
                ref={chatActionsTriggerRef}
                title="Conversation options"
                type="button"
              >
                <span className="el">{title}</span>
                <ChevronDown aria-hidden="true" className="gw-chat-title-chevron" size={16} strokeWidth={2} />
              </button>

              {chatActionsMenuOpen ? (
                <div className="gw-popover-menu gw-popover-menu--left sq" role="menu">
                  <button
                    className="gw-popover-menu-item sq"
                    onClick={onStartRename}
                    role="menuitem"
                    type="button"
                  >
                    Rename
                  </button>
                  <button
                    className="gw-popover-menu-item danger sq"
                    onClick={onStartDelete}
                    role="menuitem"
                    type="button"
                  >
                    Delete
                  </button>
                </div>
              ) : null}
            </div>
          )
        ) : null}
      </div>

      <div className="gw-chat-header-right">
        {hasMessages && sessionRenameOpen ? (
          <>
            <button
              className="gw-header-action-btn gw-btn gw-btn-secondary sq"
              disabled={Boolean(sessionActionBusy)}
              onClick={onCancelRename}
              type="button"
            >
              Cancel
            </button>
            <button
              className="gw-header-action-btn gw-btn gw-btn-primary sq"
              disabled={sessionActionBusy === "rename" || !sessionTitleDraft.trim()}
              onClick={onSaveRename}
              type="button"
            >
              {sessionActionBusy === "rename" ? "Saving..." : "Save"}
            </button>
          </>
        ) : hasMessages && sessionDeleteConfirming ? (
          <>
            <button
              className="gw-header-action-btn gw-btn gw-btn-secondary sq"
              disabled={Boolean(sessionActionBusy)}
              onClick={onCancelDelete}
              type="button"
            >
              Keep
            </button>
            <button
              className="gw-header-action-btn gw-btn gw-btn-secondary danger sq"
              disabled={sessionActionBusy === "delete"}
              onClick={onConfirmDelete}
              type="button"
            >
              {sessionActionBusy === "delete" ? "Deleting..." : "Delete"}
            </button>
          </>
        ) : null}

        {showWorkspaceButton ? (
          <button
            className="gw-workspace-show-btn gw-btn gw-btn-secondary sq"
            onClick={onOpenWorkspace}
            ref={workspaceTriggerRef}
            type="button"
          >
            <SplitPanelRightIcon size={17} />
            <span>Workspace</span>
          </button>
        ) : null}
      </div>
    </header>
  );
}
