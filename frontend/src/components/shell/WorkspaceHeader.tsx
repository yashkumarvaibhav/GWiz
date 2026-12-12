import { useEffect, useRef, useState } from "react";
import {
  CalendarDays,
  ChevronDown,
  FileText,
  Folder,
  GraduationCap,
  Mail,
  MessageSquare,
  Presentation,
  SquareCheck,
  Table2,
  Users,
  X,
} from "lucide-react";

import { SplitPanelRightIcon } from "./BrandMark";
import { WORKSPACE_SERVICES, type WorkspaceService } from "./types";

export function ServiceIcon({ service, size = 17 }: { service: WorkspaceService; size?: number }) {
  switch (service) {
    case "gmail":
      return <Mail aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "calendar":
      return <CalendarDays aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "drive":
      return <Folder aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "docs":
      return <FileText aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "sheets":
      return <Table2 aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "slides":
      return <Presentation aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "people":
      return <Users aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "classroom":
      return <GraduationCap aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "chat":
      return <MessageSquare aria-hidden="true" size={size} strokeWidth={1.8} />;
    case "tasks":
      return <SquareCheck aria-hidden="true" size={size} strokeWidth={1.8} />;
  }
}

type WorkspaceHeaderProps = {
  variant: "tabs" | "menu";
  isSheet?: boolean;
  activeService: WorkspaceService;
  onSelectService: (service: WorkspaceService) => void;
  onCloseOrHide: () => void;
};

/** 64px Workspace panel header: icon tabs at >=1280, single app menu at 768-1279. */
export function WorkspaceHeader({
  variant,
  isSheet = false,
  activeService,
  onSelectService,
  onCloseOrHide,
}: WorkspaceHeaderProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuWrapRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    setMenuOpen(false);
  }, [variant, activeService]);

  useEffect(() => {
    if (!menuOpen) {
      return undefined;
    }
    const handlePointerDown = (event: MouseEvent) => {
      if (menuWrapRef.current && !menuWrapRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopImmediatePropagation();
        setMenuOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [menuOpen]);

  const activeLabel = WORKSPACE_SERVICES.find((item) => item.id === activeService)?.label ?? "Workspace";

  return (
    <div className="gw-ws-header">
      {variant === "tabs" ? (
        <div aria-label="Workspace apps" className="gw-ws-tabs" role="tablist">
          {WORKSPACE_SERVICES.map((service) => {
            const isActive = service.id === activeService;
            return (
              <button
                aria-label={service.label}
                aria-selected={isActive}
                className={`gw-ws-tab sq ${isActive ? "active" : "gw-btn-ghost"}`}
                key={service.id}
                onClick={() => onSelectService(service.id)}
                onFocus={(event) => {
                  event.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" });
                }}
                role="tab"
                title={service.label}
                type="button"
              >
                <ServiceIcon service={service.id} size={17} />
                {isActive ? <span>{service.label}</span> : null}
              </button>
            );
          })}
        </div>
      ) : (
        <div className="gw-ws-menu-wrap" ref={menuWrapRef}>
          <button
            aria-expanded={menuOpen}
            aria-haspopup="menu"
            className="gw-ws-menu-trigger gw-btn gw-btn-secondary sq"
            onClick={() => setMenuOpen((open) => !open)}
            ref={triggerRef}
            type="button"
          >
            <ServiceIcon service={activeService} size={17} />
            <span>{activeLabel}</span>
            <ChevronDown aria-hidden="true" className="gw-ws-menu-chevron" size={14} strokeWidth={2} />
          </button>

          {menuOpen ? (
            <div aria-label="Workspace apps" className="gw-popover-menu gw-popover-menu--left gw-ws-apps-menu sq" role="menu">
              {WORKSPACE_SERVICES.map((service) => {
                const isActive = service.id === activeService;
                return (
                  <button
                    aria-checked={isActive}
                    className={`gw-popover-menu-item gw-ws-apps-menu-item sq ${isActive ? "active" : ""}`}
                    key={service.id}
                    onClick={() => {
                      onSelectService(service.id);
                      setMenuOpen(false);
                      triggerRef.current?.focus();
                    }}
                    role="menuitemradio"
                    type="button"
                  >
                    <ServiceIcon service={service.id} size={16} />
                    <span>{service.label}</span>
                  </button>
                );
              })}
            </div>
          ) : null}
        </div>
      )}

      <div className="gw-spacer" />

      <button
        aria-label={isSheet ? "Close workspace" : "Hide workspace panel"}
        className="gw-ws-close-btn gw-btn gw-btn-ghost sq"
        onClick={onCloseOrHide}
        title={isSheet ? "Close workspace" : "Hide workspace panel"}
        type="button"
      >
        {isSheet ? (
          <X aria-hidden="true" size={18} strokeWidth={2} />
        ) : (
          <SplitPanelRightIcon size={18} />
        )}
      </button>
    </div>
  );
}
