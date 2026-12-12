import { type RefObject, useEffect, useRef } from "react";
import { Gauge, LogOut, Moon, Shield, SlidersHorizontal, Sun } from "lucide-react";

import type { ResolvedTheme, ThemePreference } from "../../theme/theme";
import type { UserProfile } from "../../types";

export type AccountMenuAnchor = "sidebar" | "rail" | "phone-top" | "drawer";

type AccountMenuProps = {
  open: boolean;
  anchor: AccountMenuAnchor;
  user: UserProfile;
  themePreference: ThemePreference;
  resolvedTheme: ResolvedTheme;
  triggerRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  onSelectTheme: (theme: ThemePreference) => void;
  onOpenSettings: () => void;
  onOpenWorkloadRating: () => void;
  onSignOut: () => void;
};

/** Popover menu anchored to the account row or avatar. */
export function AccountMenu({
  open,
  anchor,
  user,
  themePreference,
  resolvedTheme,
  triggerRef,
  onClose,
  onSelectTheme,
  onOpenSettings,
  onOpenWorkloadRating,
  onSignOut,
}: AccountMenuProps) {
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (
        menuRef.current &&
        !menuRef.current.contains(target) &&
        !(triggerRef.current && triggerRef.current.contains(target))
      ) {
        onClose();
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopImmediatePropagation();
        onClose();
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, onClose, triggerRef]);

  if (!open) {
    return null;
  }

  const displayName = user.name?.trim() || user.email;
  const nextExplicitTheme: ThemePreference = resolvedTheme === "dark" ? "light" : "dark";
  const themeToggleLabel = resolvedTheme === "dark" ? "Light theme" : "Dark theme";
  const isSystemTheme = themePreference === "system";

  return (
    <div
      aria-label="Account"
      className={`gw-account-menu gw-account-menu--${anchor} sq`}
      ref={menuRef}
      role="menu"
    >
      <div className="gw-account-menu-head">
        <div className="gw-account-menu-name el">{displayName}</div>
        <div className="gw-account-menu-email el">{user.email}</div>
      </div>

      <button
        className="gw-account-menu-item gw-btn-ghost sq"
        onClick={() => {
          onClose();
          onOpenSettings();
        }}
        role="menuitem"
        type="button"
      >
        <SlidersHorizontal aria-hidden="true" size={17} strokeWidth={1.8} />
        <span>Settings</span>
      </button>

      <button
        className="gw-account-menu-item gw-btn-ghost sq"
        onClick={() => {
          onClose();
          onOpenWorkloadRating();
        }}
        role="menuitem"
        type="button"
      >
        <Gauge aria-hidden="true" size={17} strokeWidth={1.8} />
        <span>Rate my last task</span>
      </button>

      <div className="gw-account-menu-theme-row">
        <button
          className="gw-account-menu-item gw-account-menu-theme-btn gw-btn-ghost sq"
          onClick={() => {
            onSelectTheme(nextExplicitTheme);
            onClose();
          }}
          role="menuitem"
          type="button"
        >
          {resolvedTheme === "dark" ? (
            <Sun aria-hidden="true" size={17} strokeWidth={1.8} />
          ) : (
            <Moon aria-hidden="true" size={17} strokeWidth={1.8} />
          )}
          <span>{themeToggleLabel}</span>
        </button>
        <button
          aria-checked={isSystemTheme}
          aria-label="Match system"
          className={`gw-account-menu-system sq ${isSystemTheme ? "active" : ""}`}
          onClick={() => {
            onSelectTheme("system");
            onClose();
          }}
          role="menuitemcheckbox"
          title="Match system appearance"
          type="button"
        >
          System
        </button>
      </div>

      <a
        className="gw-account-menu-item gw-btn-ghost sq"
        href="/privacy"
        onClick={() => onClose()}
        role="menuitem"
      >
        <Shield aria-hidden="true" size={17} strokeWidth={1.8} />
        <span>Privacy and terms</span>
      </a>

      <div className="gw-account-menu-divider" role="separator" />

      <button
        className="gw-account-menu-item gw-btn-ghost sq"
        onClick={() => {
          onClose();
          onSignOut();
        }}
        role="menuitem"
        type="button"
      >
        <LogOut aria-hidden="true" size={17} strokeWidth={1.8} />
        <span>Sign out</span>
      </button>
    </div>
  );
}
