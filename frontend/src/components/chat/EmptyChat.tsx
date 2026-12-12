import { type ReactNode, useRef, useState } from "react";
import { CalendarDays, Check, ChevronRight, Folder, Mail, Zap } from "lucide-react";

type EmptyChatProps = {
  isPhone: boolean;
  greeting: string;
  actionPendingCount: number;
  urgentActionCount: number;
  dailyLimitReached?: boolean;
  notices?: ReactNode;
  composer?: ReactNode;
  workingIndicator?: ReactNode;
  onOpenActions: () => void;
  onSendPrompt: (prompt: string) => void;
};

type PromptSuggestion = {
  id: string;
  icon: "mail" | "calendar" | "drive";
  title: string;
  phoneTitle: string;
  subtitle: string;
  prompt: string;
};

const PROMPT_SUGGESTIONS: PromptSuggestion[] = [
  {
    id: "unread-mail",
    icon: "mail",
    title: "Catch up on unread mail",
    phoneTitle: "Catch up on this week’s unread mail",
    subtitle: "This week, in a few lines",
    prompt: "show me unread emails from this week",
  },
  {
    id: "plan-thursday",
    icon: "calendar",
    title: "Plan my Thursday",
    phoneTitle: "Find a free hour on Thursday",
    subtitle: "Find a free hour and hold it",
    prompt: "show my calendar this week",
  },
  {
    id: "recent-drive",
    icon: "drive",
    title: "Files I changed recently",
    phoneTitle: "Files I changed recently",
    subtitle: "From Drive, newest first",
    prompt: "show the files I changed recently in Drive",
  },
];

function SuggestionIcon({ kind }: { kind: PromptSuggestion["icon"] }) {
  if (kind === "mail") {
    return <Mail aria-hidden="true" size={18} strokeWidth={1.8} />;
  }
  if (kind === "calendar") {
    return <CalendarDays aria-hidden="true" size={18} strokeWidth={1.8} />;
  }
  return <Folder aria-hidden="true" size={18} strokeWidth={1.8} />;
}

/** Empty-chat greeting, composer, Actions entry point, and starter suggestions. */
export function EmptyChat({
  isPhone,
  greeting,
  actionPendingCount,
  urgentActionCount,
  dailyLimitReached = false,
  notices,
  composer,
  workingIndicator,
  onOpenActions,
  onSendPrompt,
}: EmptyChatProps) {
  const carouselRef = useRef<HTMLDivElement | null>(null);
  const [activeCardIndex, setActiveCardIndex] = useState(0);

  const actionsTitle =
    actionPendingCount === 0
      ? "You’re all caught up"
      : actionPendingCount === 1
        ? "1 thing needs you"
        : `${actionPendingCount} things need you`;

  const desktopActionsSubtitle =
    actionPendingCount === 0
      ? "Nothing in your mail needs you"
      : "Replies and tasks found in your mail";

  const phoneActionsSubtitle =
    actionPendingCount === 0
      ? "Nothing in your mail needs you"
      : urgentActionCount > 0
        ? `${urgentActionCount} urgent · replies and to-dos from mail`
        : "Replies and to-dos from mail";

  const handleCarouselScroll = () => {
    const node = carouselRef.current;
    if (!node) {
      return;
    }
    const maxScroll = node.scrollWidth - node.clientWidth;
    if (maxScroll <= 0) {
      setActiveCardIndex(0);
      return;
    }
    const ratio = node.scrollLeft / maxScroll;
    const nextIndex = Math.min(
      PROMPT_SUGGESTIONS.length - 1,
      Math.max(0, Math.round(ratio * (PROMPT_SUGGESTIONS.length - 1))),
    );
    setActiveCardIndex(nextIndex);
  };

  const scrollToCard = (index: number) => {
    const node = carouselRef.current;
    if (!node) {
      return;
    }
    const card = node.children.item(index) as HTMLElement | null;
    card?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "start" });
    setActiveCardIndex(index);
  };

  if (isPhone) {
    return (
      <div className="gw-empty-stage gw-empty-stage--phone">
        <div aria-hidden="true" className="gw-empty-glow gw-empty-glow--phone" />

        <div className="gw-empty-phone-header">
          <h1 className="gw-empty-greeting gw-empty-greeting--phone">{greeting}</h1>
          <p className="gw-empty-subtitle gw-empty-subtitle--phone">
            GWiz drafts; nothing is sent until you approve it.
          </p>
        </div>

        {notices ? <div className="gw-empty-phone-notices">{notices}</div> : null}

        <button
          className={`gw-phone-actions-card gw-btn sq ${
            actionPendingCount > 0
              ? "gw-phone-actions-card--pending"
              : "gw-phone-actions-card--zero"
          }`}
          onClick={onOpenActions}
          type="button"
        >
          <span
            aria-hidden="true"
            className={`gw-phone-actions-tile sq ${
              actionPendingCount > 0 ? "gw-phone-actions-tile--pending" : "gw-phone-actions-tile--zero"
            }`}
          >
            {actionPendingCount > 0 ? (
              <Zap size={18} strokeWidth={2} />
            ) : (
              <Check size={18} strokeWidth={2.2} />
            )}
          </span>
          <span className="gw-phone-actions-copy">
            <span className="gw-phone-actions-title">{actionsTitle}</span>
            <span className="gw-phone-actions-subtitle">{phoneActionsSubtitle}</span>
          </span>
          <ChevronRight
            aria-hidden="true"
            className="gw-phone-actions-chevron"
            size={18}
            strokeWidth={2}
          />
        </button>

        {workingIndicator ? <div className="gw-empty-phone-working">{workingIndicator}</div> : null}

        <p className="gw-phone-try-label">Try asking</p>

        <div
          className="gw-phone-cards-strip"
          onScroll={handleCarouselScroll}
          ref={carouselRef}
        >
          {PROMPT_SUGGESTIONS.map((item) => (
            <button
              className="gw-phone-suggestion-card gw-btn sq"
              disabled={dailyLimitReached}
              key={item.id}
              onClick={() => onSendPrompt(item.prompt)}
              type="button"
            >
              <span aria-hidden="true" className="gw-suggestion-icon gw-suggestion-icon--neutral sq">
                <SuggestionIcon kind={item.icon} />
              </span>
              <span className="gw-phone-suggestion-title">{item.phoneTitle}</span>
            </button>
          ))}
        </div>

        <div aria-hidden="true" className="gw-phone-carousel-dots">
          {PROMPT_SUGGESTIONS.map((item, index) => (
            <button
              className={`gw-carousel-dot ${activeCardIndex === index ? "active" : ""}`}
              key={item.id}
              onClick={() => scrollToCard(index)}
              tabIndex={-1}
              type="button"
            />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="gw-empty-stage">
      <div aria-hidden="true" className="gw-empty-glow" />
      <div className="gw-empty-cluster">
        <div className="gw-empty-head">
          <h1 className="gw-empty-greeting">{greeting}</h1>
          <p className="gw-empty-subtitle">
            Ask about your mail, calendar and files. GWiz drafts; nothing is sent until you approve it.
          </p>
        </div>

        {notices}
        {composer}
        {workingIndicator}

        <div className="gw-empty-cards">
          <button
            className="gw-suggestion-card gw-btn sq"
            onClick={onOpenActions}
            type="button"
          >
            <span
              aria-hidden="true"
              className={`gw-suggestion-icon sq ${
                actionPendingCount > 0 ? "gw-suggestion-icon--accent" : "gw-suggestion-icon--ok"
              }`}
            >
              {actionPendingCount > 0 ? (
                <Zap size={18} strokeWidth={1.8} />
              ) : (
                <Check size={18} strokeWidth={2.2} />
              )}
            </span>
            <span className="gw-suggestion-copy">
              <span className="gw-suggestion-title">{actionsTitle}</span>
              <span className="gw-suggestion-subtitle">{desktopActionsSubtitle}</span>
            </span>
          </button>

          {PROMPT_SUGGESTIONS.map((item) => (
            <button
              className="gw-suggestion-card gw-btn sq"
              disabled={dailyLimitReached}
              key={item.id}
              onClick={() => onSendPrompt(item.prompt)}
              type="button"
            >
              <span aria-hidden="true" className="gw-suggestion-icon gw-suggestion-icon--neutral sq">
                <SuggestionIcon kind={item.icon} />
              </span>
              <span className="gw-suggestion-copy">
                <span className="gw-suggestion-title">{item.title}</span>
                <span className="gw-suggestion-subtitle">{item.subtitle}</span>
              </span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
