import { type RefObject, useEffect, useRef, useState } from "react";
import { Check, ChevronDown, ChevronRight, Gauge, LogOut, Moon, Shield, SlidersHorizontal, Sun } from "lucide-react";

import type { ResolvedTheme, ThemePreference } from "../../theme/theme";
import type { UsageInfo, UserProfile } from "../../types";

export type AccountMenuAnchor = "sidebar" | "rail" | "phone-top" | "drawer";

const THEME_OPTIONS: Array<{ id: ThemePreference; label: string }> = [
  { id: "dark", label: "Dark" },
  { id: "light", label: "Light" },
  { id: "system", label: "Match system" },
];

type AccountMenuProps = {
  open: boolean;
  anchor: AccountMenuAnchor;
  user: UserProfile;
  inviteOnly?: boolean;
  usage?: UsageInfo | null;
  themePreference: ThemePreference;
  resolvedTheme: ResolvedTheme;
  triggerRef: RefObject<HTMLElement>;
  onClose: () => void;
  onSelectTheme: (theme: ThemePreference) => void;
  onOpenSettings: () => void;
  onOpenWorkloadRating: () => void;
  onSignOut: () => void;
};

/** Popover menu anchored to the account row or avatar, with full keyboard navigation. */
export function AccountMenu({
  open,
  anchor,
  user,
  inviteOnly = false,
  usage = null,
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
  const wasOpenRef = useRef(false);
  const focusSubmenuOnOpenRef = useRef(false);
  const [themeChoicesOpen, setThemeChoicesOpen] = useState(false);

  useEffect(() => {
    if (open && !wasOpenRef.current) {
      setThemeChoicesOpen(false);
      focusSubmenuOnOpenRef.current = false;
      const firstItem = menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]');
      firstItem?.focus();
    } else if (!open && wasOpenRef.current) {
      setThemeChoicesOpen(false);
      focusSubmenuOnOpenRef.current = false;
    }
    wasOpenRef.current = open;
  }, [open]);

  useEffect(() => {
    if (!open || !themeChoicesOpen || !focusSubmenuOnOpenRef.current) {
      return;
    }
    focusSubmenuOnOpenRef.current = false;
    const checked =
      menuRef.current?.querySelector<HTMLElement>('[role="menuitemradio"][aria-checked="true"]') ??
      menuRef.current?.querySelector<HTMLElement>('[role="menuitemradio"]');
    checked?.focus();
  }, [open, themeChoicesOpen]);

  useEffect(() => {
    if (!open) {
      return undefined;
    }

    const getMenuItems = (): HTMLElement[] => {
      if (!menuRef.current) {
        return [];
      }
      return Array.from(
        menuRef.current.querySelectorAll<HTMLElement>('[role="menuitem"], [role="menuitemradio"]'),
      );
    };

    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (
        menuRef.current &&
        !menuRef.current.contains(target) &&
        !(triggerRef.current && triggerRef.current.contains(target))
      ) {
        // Leave focus untouched so clicking an outside control keeps its own focus.
        onClose();
      }
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        onClose();
        triggerRef.current?.focus();
        return;
      }

      const items = getMenuItems();
      if (items.length === 0) {
        return;
      }

      const active = document.activeElement as HTMLElement | null;
      const currentIndex = active ? items.indexOf(active) : -1;

      if (event.key === "ArrowDown") {
        event.preventDefault();
        const nextIndex = currentIndex >= 0 ? (currentIndex + 1) % items.length : 0;
        items[nextIndex]?.focus();
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        const prevIndex = currentIndex >= 0 ? (currentIndex - 1 + items.length) % items.length : items.length - 1;
        items[prevIndex]?.focus();
      } else if (event.key === "Home") {
        event.preventDefault();
        items[0]?.focus();
      } else if (event.key === "End") {
        event.preventDefault();
        items[items.length - 1]?.focus();
      } else if (event.key === "ArrowRight" && active?.dataset.themeTrigger === "true") {
        event.preventDefault();
        focusSubmenuOnOpenRef.current = true;
        setThemeChoicesOpen(true);
      } else if (
        event.key === "ArrowLeft" &&
        themeChoicesOpen &&
        (active?.getAttribute("role") === "menuitemradio" || active?.dataset.themeTrigger === "true")
      ) {
        event.preventDefault();
        setThemeChoicesOpen(false);
        menuRef.current?.querySelector<HTMLElement>('[data-theme-trigger="true"]')?.focus();
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, themeChoicesOpen, onClose, triggerRef]);

  if (!open) {
    return null;
  }

  const displayName = user.name?.trim() || usage?.user_id || user.email;
  const headerPrimary = inviteOnly && usage?.user_id ? usage.user_id : displayName;
  const headerSecondary = inviteOnly && usage
    ? user.email
      ? `Google: ${user.email}`
      : "Not connected"
    : user.email;
  const usageFull = Boolean(usage && usage.limit !== null && usage.remaining !== null && usage.remaining <= 0);
  const usagePercent =
    usage && usage.limit && usage.limit > 0
      ? Math.min(100, Math.round((usage.used / usage.limit) * 100))
      : 0;
  const themeStateLabel =
    themePreference === "system"
      ? "System"
      : themePreference === "light"
        ? "Light"
        : "Dark";

  const chooseTheme = (preference: ThemePreference) => {
    onSelectTheme(preference);
    onClose();
    triggerRef.current?.focus();
  };

  return (
    <div
      aria-label="Account"
      className={`gw-account-menu gw-account-menu--${anchor} sq`}
      ref={menuRef}
      role="menu"
    >
      <div className="gw-account-menu-head">
        <div className="gw-account-menu-name el">{headerPrimary}</div>
        <div className="gw-account-menu-email el">{headerSecondary}</div>
      </div>

      {inviteOnly && usage ? (
        <div className="gw-account-meter" data-testid="account-usage-meter">
          <div className="gw-account-meter-row">
            <span>AI requests today</span>
            <span className={`gw-account-meter-count ${usageFull ? "is-full" : ""}`}>
              {usage.limit !== null ? `${usage.used} of ${usage.limit}` : `${usage.used} · No limit`}
            </span>
          </div>
          {usage.limit !== null ? (
            <div aria-hidden="true" className="gw-account-meter-track">
              <span
                className={`gw-account-meter-fill ${usageFull ? "is-full" : ""}`}
                style={{ width: `${usagePercent}%` }}
              />
            </div>
          ) : null}
          <span className="gw-account-meter-hint">
            {usage.limit !== null
              ? "Resets at midnight. Actions checks your 10 newest emails per refresh."
              : "Actions checks your 10 newest emails per refresh."}
          </span>
        </div>
      ) : null}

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

      <button
        aria-expanded={themeChoicesOpen}
        aria-haspopup="menu"
        className="gw-account-menu-item gw-account-menu-theme-trigger gw-btn-ghost sq"
        data-theme-trigger="true"
        onClick={() => setThemeChoicesOpen((expanded) => !expanded)}
        role="menuitem"
        type="button"
      >
        {resolvedTheme === "dark" ? (
          <Sun aria-hidden="true" size={17} strokeWidth={1.8} />
        ) : (
          <Moon aria-hidden="true" size={17} strokeWidth={1.8} />
        )}
        <span>Theme</span>
        <span className="gw-account-menu-value">{themeStateLabel}</span>
        {themeChoicesOpen ? (
          <ChevronDown aria-hidden="true" className="gw-account-menu-chevron" size={15} strokeWidth={2} />
        ) : (
          <ChevronRight aria-hidden="true" className="gw-account-menu-chevron" size={15} strokeWidth={2} />
        )}
      </button>

      {themeChoicesOpen ? (
        <div aria-label="Theme options" className="gw-account-theme-submenu sq" role="group">
          {THEME_OPTIONS.map((option) => {
            const isSelected = themePreference === option.id;
            return (
              <button
                aria-checked={isSelected}
                className={`gw-account-menu-subitem gw-btn-ghost sq ${isSelected ? "active" : ""}`}
                key={option.id}
                onClick={() => chooseTheme(option.id)}
                role="menuitemradio"
                type="button"
              >
                <span className="gw-account-menu-check" aria-hidden="true">
                  {isSelected ? <Check size={14} strokeWidth={2.4} /> : null}
                </span>
                <span>{option.label}</span>
              </button>
            );
          })}
        </div>
      ) : null}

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
