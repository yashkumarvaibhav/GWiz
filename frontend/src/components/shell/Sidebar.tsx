import { type RefObject, type UIEvent, useEffect, useRef, useState } from "react";
import {
  MailPlus,
  MessageSquare,
  MoreHorizontal,
  Plus,
  Search,
  SlidersHorizontal,
  X,
  Zap,
} from "lucide-react";

import type { ResolvedTheme, ThemePreference } from "../../theme/theme";
import type { ChatSessionSummary, UsageInfo, UserProfile } from "../../types";
import { AccountMenu, type AccountMenuAnchor } from "./AccountMenu";
import { AppMark, SplitPanelLeftIcon, Wordmark } from "./BrandMark";
import { groupSessionsByRecency } from "./sessionGroups";
import type { SidebarMode } from "./types";

export type SidebarVariant = "expanded" | "rail" | "overlay" | "phone-drawer";

type SidebarProps = {
  variant: SidebarVariant;
  sidebarMode: SidebarMode;
  actionPendingCount: number;
  sessions: ChatSessionSummary[];
  activeSessionId: string | null;
  sessionSearch: string;
  sessionsLoadingMore: boolean;
  searchInputRef: RefObject<HTMLInputElement>;
  user: UserProfile;
  inviteOnly?: boolean;
  showInvitesNav?: boolean;
  usage?: UsageInfo | null;
  themePreference: ThemePreference;
  resolvedTheme: ResolvedTheme;
  onSelectTheme: (theme: ThemePreference) => void;
  onCollapseOrClose: () => void;
  onExpand: (focusSearch?: boolean) => void;
  onSelectMode: (mode: SidebarMode) => void;
  onSessionSearchChange: (value: string) => void;
  onNewChat: () => void;
  onOpenSession: (id: string) => void;
  onRenameSession: (id: string, title: string) => Promise<void>;
  onDeleteSession: (id: string) => Promise<void>;
  onSessionListScroll: (event: UIEvent<HTMLDivElement>) => void;
  onOpenSettings: () => void;
  onOpenWorkloadRating: () => void;
  onSignOut: () => void;
};

/** Desktop sidebar, collapsed 72px rail, tablet overlay drawer, and phone left drawer. */
export function Sidebar({
  variant,
  sidebarMode,
  actionPendingCount,
  sessions,
  activeSessionId,
  sessionSearch,
  sessionsLoadingMore,
  searchInputRef,
  user,
  inviteOnly = false,
  showInvitesNav = false,
  usage = null,
  themePreference,
  resolvedTheme,
  onSelectTheme,
  onCollapseOrClose,
  onExpand,
  onSelectMode,
  onSessionSearchChange,
  onNewChat,
  onOpenSession,
  onRenameSession,
  onDeleteSession,
  onSessionListScroll,
  onOpenSettings,
  onOpenWorkloadRating,
  onSignOut,
}: SidebarProps) {
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [rowMenuOpenId, setRowMenuOpenId] = useState<string | null>(null);
  const [rowRenameId, setRowRenameId] = useState<string | null>(null);
  const [rowRenameDraft, setRowRenameDraft] = useState("");
  const [rowDeleteConfirmId, setRowDeleteConfirmId] = useState<string | null>(null);

  const accountTriggerRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    setRowMenuOpenId(null);
    setRowRenameId(null);
    setRowDeleteConfirmId(null);
  }, [activeSessionId]);

  useEffect(() => {
    setAccountMenuOpen(false);
  }, [variant]);

  useEffect(() => {
    if (!rowMenuOpenId) {
      return undefined;
    }
    const handleMouseDown = (event: MouseEvent) => {
      const target = event.target as Element | null;
      if (!target?.closest?.(".gw-session-menu-wrap")) {
        setRowMenuOpenId(null);
        setRowDeleteConfirmId(null);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setRowMenuOpenId(null);
        setRowDeleteConfirmId(null);
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [rowMenuOpenId]);

  const isDrawer = variant === "overlay" || variant === "phone-drawer";
  useEffect(() => {
    if (!isDrawer) {
      return undefined;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !accountMenuOpen && !rowMenuOpenId) {
        onCollapseOrClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [isDrawer, accountMenuOpen, rowMenuOpenId, onCollapseOrClose]);

  const displayName = user.name?.trim() || usage?.user_id || user.email;
  const userInitial = (displayName.slice(0, 1) || "G").toUpperCase();

  const renderAvatar = () =>
    user.picture_url ? (
      <img alt={displayName} className="gw-avatar-img" src={user.picture_url} />
    ) : (
      <span aria-hidden="true" className="gw-avatar-initial">
        {userInitial}
      </span>
    );

  if (variant === "rail") {
    return (
      <nav aria-label="Main" className="gw-rail">
        <AppMark />

        <button
          aria-label="Expand sidebar"
          className="gw-rail-btn gw-btn gw-btn-ghost sq"
          onClick={() => onExpand(false)}
          title="Expand sidebar"
          type="button"
        >
          <SplitPanelLeftIcon size={18} />
        </button>

        <button
          aria-label="New chat"
          className="gw-rail-new gw-btn gw-btn-secondary sq"
          onClick={onNewChat}
          title="New chat"
          type="button"
        >
          <Plus aria-hidden="true" size={18} strokeWidth={1.8} />
        </button>

        <button
          aria-current={sidebarMode === "chats" ? "page" : undefined}
          aria-label="Chat"
          className={`gw-rail-nav-btn gw-btn-ghost sq ${sidebarMode === "chats" ? "active" : ""}`}
          onClick={() => onSelectMode("chats")}
          title="Chat"
          type="button"
        >
          <MessageSquare aria-hidden="true" size={18} strokeWidth={1.8} />
        </button>

        <button
          aria-current={sidebarMode === "actions" ? "page" : undefined}
          aria-label={actionPendingCount > 0 ? `Actions, ${actionPendingCount} to do` : "Actions"}
          className={`gw-rail-nav-btn gw-btn-ghost sq ${sidebarMode === "actions" ? "active" : ""}`}
          onClick={() => onSelectMode("actions")}
          title="Actions"
          type="button"
        >
          <Zap aria-hidden="true" size={18} strokeWidth={1.8} />
          {actionPendingCount > 0 ? (
            <span aria-hidden="true" className="gw-rail-badge">
              {actionPendingCount}
            </span>
          ) : null}
        </button>

        {showInvitesNav ? (
          <button
            aria-current={sidebarMode === "invites" ? "page" : undefined}
            aria-label="Invites"
            className={`gw-rail-nav-btn gw-btn-ghost sq ${sidebarMode === "invites" ? "active" : ""}`}
            onClick={() => onSelectMode("invites")}
            title="Invites"
            type="button"
          >
            <MailPlus aria-hidden="true" size={18} strokeWidth={1.8} />
          </button>
        ) : null}

        <button
          aria-label="Search chats"
          className="gw-rail-nav-btn gw-btn gw-btn-ghost sq"
          onClick={() => onExpand(true)}
          title="Search chats"
          type="button"
        >
          <Search aria-hidden="true" size={18} strokeWidth={1.8} />
        </button>

        <div className="gw-spacer" />

        <div className="gw-rail-account-wrap">
          <button
            aria-expanded={accountMenuOpen}
            aria-haspopup="menu"
            aria-label="Account menu"
            className="gw-rail-avatar gw-btn sq"
            onClick={() => setAccountMenuOpen((open) => !open)}
            ref={accountTriggerRef}
            title={displayName}
            type="button"
          >
            {renderAvatar()}
          </button>
          <AccountMenu
            anchor="rail"
            inviteOnly={inviteOnly}
            onClose={() => setAccountMenuOpen(false)}
            onOpenSettings={onOpenSettings}
            onOpenWorkloadRating={onOpenWorkloadRating}
            onSelectTheme={onSelectTheme}
            onSignOut={onSignOut}
            open={accountMenuOpen}
            resolvedTheme={resolvedTheme}
            themePreference={themePreference}
            triggerRef={accountTriggerRef}
            usage={usage}
            user={user}
          />
        </div>
      </nav>
    );
  }

  const query = sessionSearch.trim().toLowerCase();
  const visibleSessions = query
    ? sessions.filter((session) => (session.title || "Untitled conversation").toLowerCase().includes(query))
    : sessions;
  const groups = groupSessionsByRecency(visibleSessions);

  const isPhoneDrawer = variant === "phone-drawer";
  const menuAnchor: AccountMenuAnchor = isPhoneDrawer ? "drawer" : "sidebar";

  const sidebarContent = (
    <aside
      aria-label={isPhoneDrawer ? "Chats" : "Sidebar"}
      className={`gw-sidebar ${isDrawer ? "gw-sidebar--drawer sq" : ""} ${isPhoneDrawer ? "gw-sidebar--phone-drawer" : ""}`}
    >
      <div className="gw-sidebar-top">
        <Wordmark size={isPhoneDrawer ? "drawer" : "sidebar"} />
        <button
          aria-label={isDrawer ? "Close chats" : "Collapse sidebar"}
          className="gw-sidebar-collapse gw-btn gw-btn-ghost sq"
          onClick={onCollapseOrClose}
          title={isDrawer ? "Close chats" : "Collapse sidebar"}
          type="button"
        >
          {isDrawer ? (
            <X aria-hidden="true" size={20} strokeWidth={1.8} />
          ) : (
            <SplitPanelLeftIcon size={18} />
          )}
        </button>
      </div>

      <button
        className="gw-new-chat gw-btn gw-btn-secondary sq"
        onClick={() => {
          onNewChat();
          if (isDrawer) {
            onCollapseOrClose();
          }
        }}
        type="button"
      >
        <Plus aria-hidden="true" size={18} strokeWidth={1.8} />
        <span>New chat</span>
      </button>

      {!isPhoneDrawer ? (
        <nav aria-label="Main" className="gw-sidebar-nav">
          <button
            aria-current={sidebarMode === "chats" ? "page" : undefined}
            className={`gw-sidebar-nav-item gw-btn-ghost sq ${sidebarMode === "chats" ? "active" : ""}`}
            onClick={() => {
              onSelectMode("chats");
              if (variant === "overlay") {
                onCollapseOrClose();
              }
            }}
            type="button"
          >
            <MessageSquare aria-hidden="true" size={18} strokeWidth={1.8} />
            <span>Chat</span>
          </button>
          <button
            aria-current={sidebarMode === "actions" ? "page" : undefined}
            aria-label={actionPendingCount > 0 ? `Actions, ${actionPendingCount} to do` : "Actions"}
            className={`gw-sidebar-nav-item gw-btn-ghost sq ${sidebarMode === "actions" ? "active" : ""}`}
            onClick={() => {
              onSelectMode("actions");
              if (variant === "overlay") {
                onCollapseOrClose();
              }
            }}
            type="button"
          >
            <Zap aria-hidden="true" size={18} strokeWidth={1.8} />
            <span>Actions</span>
            {actionPendingCount > 0 ? (
              <span aria-hidden="true" className="gw-nav-badge">
                {actionPendingCount}
              </span>
            ) : null}
          </button>
          {showInvitesNav ? (
            <button
              aria-current={sidebarMode === "invites" ? "page" : undefined}
              className={`gw-sidebar-nav-item gw-btn-ghost sq ${sidebarMode === "invites" ? "active" : ""}`}
              onClick={() => {
                onSelectMode("invites");
                if (variant === "overlay") {
                  onCollapseOrClose();
                }
              }}
              type="button"
            >
              <MailPlus aria-hidden="true" size={18} strokeWidth={1.8} />
              <span>Invites</span>
              <span className="inv-sidebar-tag">Operator</span>
            </button>
          ) : null}
        </nav>
      ) : showInvitesNav ? (
        <nav aria-label="Operator" className="gw-sidebar-nav">
          <button
            aria-current={sidebarMode === "invites" ? "page" : undefined}
            className={`gw-sidebar-nav-item gw-btn-ghost sq ${sidebarMode === "invites" ? "active" : ""}`}
            onClick={() => {
              onSelectMode("invites");
              onCollapseOrClose();
            }}
            type="button"
          >
            <MailPlus aria-hidden="true" size={18} strokeWidth={1.8} />
            <span>Invites</span>
            <span className="inv-sidebar-tag">Operator</span>
          </button>
        </nav>
      ) : null}

      <label className="gw-sidebar-search">
        <Search aria-hidden="true" className="gw-sidebar-search-icon" size={16} strokeWidth={2} />
        <input
          aria-label="Search chats"
          className={`gw-sidebar-search-input ${isPhoneDrawer ? "sq" : ""}`}
          onChange={(event) => onSessionSearchChange(event.target.value)}
          placeholder="Search chats"
          ref={searchInputRef}
          type="text"
          value={sessionSearch}
        />
      </label>

      <div className="gw-session-list" onScroll={onSessionListScroll}>
        {groups.length === 0 ? (
          <p className="gw-session-empty">
            {query ? "No conversations match your search." : "No conversations yet."}
          </p>
        ) : (
          groups.map((group) => (
            <div className="gw-session-group" key={group.label}>
              <p className="gw-session-group-label">{group.label}</p>
              {group.sessions.map((session) => {
                const isActive = activeSessionId === session.id;
                const isMenuOpen = rowMenuOpenId === session.id;
                return (
                  <div
                    className={`gw-session-row ${isPhoneDrawer ? "sq" : ""} ${isActive ? "active" : ""} ${isMenuOpen ? "menu-open" : ""}`}
                    key={session.id}
                  >
                    {rowRenameId === session.id ? (
                      <input
                        aria-label="Rename conversation"
                        autoFocus
                        className="gw-session-rename sq"
                        onBlur={() => {
                          const next = rowRenameDraft.trim();
                          if (!next || next === (session.title || "Untitled conversation")) {
                            setRowRenameId(null);
                            return;
                          }
                          setRowRenameId(null);
                          void onRenameSession(session.id, next);
                        }}
                        onChange={(event) => setRowRenameDraft(event.target.value)}
                        onClick={(event) => event.stopPropagation()}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") {
                            event.preventDefault();
                            const next = rowRenameDraft.trim();
                            setRowRenameId(null);
                            if (next) {
                              void onRenameSession(session.id, next);
                            }
                          } else if (event.key === "Escape") {
                            setRowRenameId(null);
                          }
                        }}
                        value={rowRenameDraft}
                      />
                    ) : (
                      <button
                        className={`gw-session-open ${isPhoneDrawer ? "sq" : ""}`}
                        onClick={() => {
                          onOpenSession(session.id);
                          if (isDrawer) {
                            onCollapseOrClose();
                          }
                        }}
                        onDoubleClick={() => {
                          setRowRenameId(session.id);
                          setRowRenameDraft(session.title || "Untitled conversation");
                        }}
                        type="button"
                      >
                        <span className="el">{session.title || "Untitled conversation"}</span>
                      </button>
                    )}

                    <div className="gw-session-menu-wrap">
                      <button
                        aria-expanded={isMenuOpen}
                        aria-haspopup="menu"
                        aria-label="Conversation actions"
                        className="gw-session-menu-btn sq"
                        onClick={() => {
                          setRowMenuOpenId((current) => (current === session.id ? null : session.id));
                          setRowDeleteConfirmId(null);
                        }}
                        title="Conversation actions"
                        type="button"
                      >
                        <MoreHorizontal aria-hidden="true" size={16} strokeWidth={1.8} />
                      </button>

                      {isMenuOpen ? (
                        <div className="gw-popover-menu sq" role="menu">
                          {rowDeleteConfirmId === session.id ? (
                            <button
                              className="gw-popover-menu-item danger sq"
                              onClick={() => {
                                setRowMenuOpenId(null);
                                setRowDeleteConfirmId(null);
                                void onDeleteSession(session.id);
                              }}
                              role="menuitem"
                              type="button"
                            >
                              Confirm delete
                            </button>
                          ) : (
                            <>
                              <button
                                className="gw-popover-menu-item sq"
                                onClick={() => {
                                  setRowMenuOpenId(null);
                                  setRowRenameId(session.id);
                                  setRowRenameDraft(session.title || "Untitled conversation");
                                }}
                                role="menuitem"
                                type="button"
                              >
                                Rename
                              </button>
                              <button
                                className="gw-popover-menu-item danger sq"
                                onClick={() => setRowDeleteConfirmId(session.id)}
                                role="menuitem"
                                type="button"
                              >
                                Delete
                              </button>
                            </>
                          )}
                        </div>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          ))
        )}

        {sessionsLoadingMore ? <p className="gw-session-empty">Loading older conversations...</p> : null}
      </div>

      <div className="gw-sidebar-footer">
        {isPhoneDrawer ? (
          <>
            <button
              aria-expanded={accountMenuOpen}
              aria-haspopup="menu"
              aria-label="Account menu"
              className="gw-account-identity-btn sq"
              onClick={() => setAccountMenuOpen((open) => !open)}
              ref={accountTriggerRef}
              type="button"
            >
              <div className="gw-account-avatar">{renderAvatar()}</div>
              <div className="gw-account-meta">
                <div className="gw-account-name el">{inviteOnly && !showInvitesNav && usage?.user_id ? usage.user_id : displayName}</div>
                <div className="gw-account-email el">{user.email}</div>
              </div>
            </button>
            <button
              aria-label="Settings"
              className="gw-account-more gw-btn gw-btn-ghost sq"
              onClick={() => {
                onCollapseOrClose();
                onOpenSettings();
              }}
              title="Settings"
              type="button"
            >
              <SlidersHorizontal aria-hidden="true" size={20} strokeWidth={1.8} />
            </button>
          </>
        ) : (
          <>
            <div className="gw-account-avatar">{renderAvatar()}</div>
            <div className="gw-account-meta">
              <div className="gw-account-name el">{inviteOnly && !showInvitesNav && usage?.user_id ? usage.user_id : displayName}</div>
              <div className="gw-account-email el">{user.email}</div>
            </div>
            <button
              aria-expanded={accountMenuOpen}
              aria-haspopup="menu"
              aria-label="Account menu"
              className="gw-account-more gw-btn gw-btn-ghost sq"
              onClick={() => setAccountMenuOpen((open) => !open)}
              ref={accountTriggerRef}
              title="Account menu"
              type="button"
            >
              <MoreHorizontal aria-hidden="true" size={18} strokeWidth={1.8} />
            </button>
          </>
        )}

        <AccountMenu
          anchor={menuAnchor}
          inviteOnly={inviteOnly}
          onClose={() => setAccountMenuOpen(false)}
          onOpenSettings={() => {
            if (isDrawer) {
              onCollapseOrClose();
            }
            onOpenSettings();
          }}
          onOpenWorkloadRating={() => {
            if (isDrawer) {
              onCollapseOrClose();
            }
            onOpenWorkloadRating();
          }}
          onSelectTheme={onSelectTheme}
          onSignOut={onSignOut}
          open={accountMenuOpen}
          resolvedTheme={resolvedTheme}
          themePreference={themePreference}
          triggerRef={accountTriggerRef}
          usage={usage}
          user={user}
        />
      </div>
    </aside>
  );

  if (isDrawer) {
    return (
      <div className="gw-drawer-layer">
        <div
          aria-hidden="true"
          className="gw-scrim"
          onClick={onCollapseOrClose}
        />
        {sidebarContent}
      </div>
    );
  }

  return sidebarContent;
}
