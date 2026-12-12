import { useRef, useState } from "react";
import { ArrowLeft, LayoutGrid, Menu, MessageSquare, Plus, RotateCw, Search, SquarePen, Zap } from "lucide-react";

import type { ResolvedTheme, ThemePreference } from "../../theme/theme";
import type { UsageInfo, UserProfile } from "../../types";
import { AccountMenu } from "./AccountMenu";
import { Wordmark } from "./BrandMark";
import { WORKSPACE_SERVICES, type PhoneTab, type SidebarMode, type WorkspaceService } from "./types";
import { ServiceIcon } from "./WorkspaceHeader";

type PhoneTopBarProps = {
  phoneTab: PhoneTab;
  sidebarMode?: SidebarMode;
  hasMessages: boolean;
  chatTitle: string;
  activeService: WorkspaceService;
  activeServiceLabel: string;
  activeActionTitle: string | null;
  actionRefreshing: boolean;
  user: UserProfile;
  inviteOnly?: boolean;
  usage?: UsageInfo | null;
  themePreference: ThemePreference;
  resolvedTheme: ResolvedTheme;
  onSelectTheme: (theme: ThemePreference) => void;
  onOpenDrawer: () => void;
  onNewChat: () => void;
  onNewInvite?: () => void;
  onBackFromAction: () => void;
  onRefreshActions: () => void;
  onFocusGmailSearch: () => void;
  onOpenSettings: () => void;
  onOpenWorkloadRating: () => void;
  onSignOut: () => void;
};

/** 56px phone top bar across Chat, Actions, and Workspace tabs. */
export function PhoneTopBar({
  phoneTab,
  sidebarMode = "chats",
  hasMessages,
  chatTitle,
  activeService,
  activeServiceLabel,
  activeActionTitle,
  actionRefreshing,
  user,
  inviteOnly = false,
  usage = null,
  themePreference,
  resolvedTheme,
  onSelectTheme,
  onOpenDrawer,
  onNewChat,
  onNewInvite,
  onBackFromAction,
  onRefreshActions,
  onFocusGmailSearch,
  onOpenSettings,
  onOpenWorkloadRating,
  onSignOut,
}: PhoneTopBarProps) {
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const avatarButtonRef = useRef<HTMLButtonElement>(null);

  const displayName = user.name?.trim() || usage?.user_id || user.email;
  const userInitial = (displayName.slice(0, 1) || "G").toUpperCase();

  const renderAvatarButton = () => (
    <div className="gw-phone-avatar-wrap">
      <button
        aria-expanded={accountMenuOpen}
        aria-haspopup="menu"
        aria-label="Account and settings"
        className="gw-phone-avatar-btn gw-btn"
        onClick={() => setAccountMenuOpen((open) => !open)}
        ref={avatarButtonRef}
        type="button"
      >
        <span className="gw-phone-avatar-circle">
          {user.picture_url ? (
            <img alt={displayName} className="gw-avatar-img" src={user.picture_url} />
          ) : (
            <span aria-hidden="true">{userInitial}</span>
          )}
        </span>
      </button>
      <AccountMenu
        anchor="phone-top"
        inviteOnly={inviteOnly}
        onClose={() => setAccountMenuOpen(false)}
        onOpenSettings={onOpenSettings}
        onOpenWorkloadRating={onOpenWorkloadRating}
        onSelectTheme={onSelectTheme}
        onSignOut={onSignOut}
        open={accountMenuOpen}
        resolvedTheme={resolvedTheme}
        themePreference={themePreference}
        triggerRef={avatarButtonRef}
        usage={usage}
        user={user}
      />
    </div>
  );

  if (sidebarMode === "invites") {
    return (
      <header className="gw-phone-topbar gw-phone-topbar--bordered">
        <button
          aria-label="Open chats"
          className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
          onClick={onOpenDrawer}
          type="button"
        >
          <Menu aria-hidden="true" size={22} strokeWidth={1.8} />
        </button>
        <h1 className="gw-phone-heading el">Invites</h1>
        <button
          aria-label="New invite"
          className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
          onClick={onNewInvite}
          type="button"
        >
          <Plus aria-hidden="true" size={20} strokeWidth={2} />
        </button>
      </header>
    );
  }

  if (phoneTab === "workspace") {
    return (
      <header className="gw-phone-topbar">
        <button
          aria-label="Open chats"
          className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
          onClick={onOpenDrawer}
          type="button"
        >
          <Menu aria-hidden="true" size={22} strokeWidth={1.8} />
        </button>
        <h1 className="gw-phone-heading el">{activeServiceLabel}</h1>
        {activeService === "gmail" ? (
          <button
            aria-label="Search mail"
            className="gw-phone-icon-btn gw-phone-icon-btn--muted gw-btn gw-btn-ghost sq"
            onClick={onFocusGmailSearch}
            title="Search mail"
            type="button"
          >
            <Search aria-hidden="true" size={20} strokeWidth={2} />
          </button>
        ) : (
          <div className="gw-phone-topbar-spacer" />
        )}
      </header>
    );
  }

  if (phoneTab === "actions") {
    return (
      <header className="gw-phone-topbar">
        {activeActionTitle ? (
          <button
            aria-label="Back to actions"
            className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
            onClick={onBackFromAction}
            type="button"
          >
            <ArrowLeft aria-hidden="true" size={20} strokeWidth={1.8} />
          </button>
        ) : (
          <button
            aria-label="Open chats"
            className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
            onClick={onOpenDrawer}
            type="button"
          >
            <Menu aria-hidden="true" size={22} strokeWidth={1.8} />
          </button>
        )}
        <h1 className="gw-phone-heading el">{activeActionTitle ?? "Actions"}</h1>
        {activeActionTitle ? (
          <div className="gw-phone-topbar-spacer" />
        ) : (
          <button
            aria-label="Refresh actions"
            className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
            disabled={actionRefreshing}
            onClick={onRefreshActions}
            type="button"
          >
            <RotateCw aria-hidden="true" className={actionRefreshing ? "act-spin" : ""} size={19} strokeWidth={1.8} />
          </button>
        )}
      </header>
    );
  }

  return (
    <header className={`gw-phone-topbar ${hasMessages ? "gw-phone-topbar--bordered" : ""}`}>
      <button
        aria-label="Open chats"
        className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
        onClick={onOpenDrawer}
        type="button"
      >
        <Menu aria-hidden="true" size={22} strokeWidth={1.8} />
      </button>

      {hasMessages ? (
        <span className="gw-phone-chat-title el">{chatTitle}</span>
      ) : (
        <Wordmark size="mobile" />
      )}

      {hasMessages ? (
        <button
          aria-label="New chat"
          className="gw-phone-icon-btn gw-btn gw-btn-ghost sq"
          onClick={onNewChat}
          type="button"
        >
          <SquarePen aria-hidden="true" size={20} strokeWidth={1.8} />
        </button>
      ) : (
        renderAvatarButton()
      )}
    </header>
  );
}

/** Horizontally scrolling app chip strip for the phone Workspace tab. */
export function PhoneAppChips({
  activeService,
  onSelectService,
}: {
  activeService: WorkspaceService;
  onSelectService: (service: WorkspaceService) => void;
}) {
  return (
    <nav aria-label="Apps" className="gw-phone-app-chips">
      {WORKSPACE_SERVICES.map((service) => {
        const isActive = service.id === activeService;
        return (
          <button
            aria-current={isActive ? "page" : undefined}
            className={`gw-phone-app-chip sq ${isActive ? "active" : "gw-btn gw-btn-secondary"}`}
            key={service.id}
            onClick={() => onSelectService(service.id)}
            type="button"
          >
            <ServiceIcon service={service.id} size={16} />
            <span>{service.label}</span>
          </button>
        );
      })}
    </nav>
  );
}

/** 84px bottom tab bar on phone (<768px): Chat, Actions (count), Workspace. */
export function PhoneTabBar({
  phoneTab,
  actionPendingCount,
  onSelectTab,
}: {
  phoneTab: PhoneTab | null;
  actionPendingCount: number;
  onSelectTab: (tab: PhoneTab) => void;
}) {
  return (
    <nav aria-label="Main" className="gw-phone-tabbar">
      <button
        aria-current={phoneTab === "chat" ? "page" : undefined}
        className={`gw-phone-tab ${phoneTab === "chat" ? "active" : ""}`}
        onClick={() => onSelectTab("chat")}
        type="button"
      >
        <MessageSquare aria-hidden="true" size={22} strokeWidth={1.8} />
        <span>Chat</span>
      </button>

      <button
        aria-current={phoneTab === "actions" ? "page" : undefined}
        aria-label={actionPendingCount > 0 ? `Actions, ${actionPendingCount} to do` : "Actions"}
        className={`gw-phone-tab ${phoneTab === "actions" ? "active" : ""}`}
        onClick={() => onSelectTab("actions")}
        type="button"
      >
        <Zap aria-hidden="true" size={22} strokeWidth={1.8} />
        <span>Actions</span>
        {actionPendingCount > 0 ? (
          <span aria-hidden="true" className="gw-phone-tab-badge">
            {actionPendingCount}
          </span>
        ) : null}
      </button>

      <button
        aria-current={phoneTab === "workspace" ? "page" : undefined}
        className={`gw-phone-tab ${phoneTab === "workspace" ? "active" : ""}`}
        onClick={() => onSelectTab("workspace")}
        type="button"
      >
        <LayoutGrid aria-hidden="true" size={22} strokeWidth={1.8} />
        <span>Workspace</span>
      </button>
    </nav>
  );
}
