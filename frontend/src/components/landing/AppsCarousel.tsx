import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { appsSectionContent, type DesktopAppCard, type PhoneAppCard } from "./copy";

type AppsCarouselProps = {
  isPhone: boolean;
};

type DragSession = {
  startX: number;
  startScrollLeft: number;
};

export function AppsCarousel({ isPhone }: AppsCarouselProps) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<DragSession | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  useEffect(() => {
    if (!isDragging) {
      return undefined;
    }

    const handlePointerMove = (event: PointerEvent) => {
      const track = trackRef.current;
      const drag = dragRef.current;
      if (!track || !drag) {
        return;
      }
      track.scrollLeft = drag.startScrollLeft - (event.clientX - drag.startX);
    };

    const stopDragging = () => {
      dragRef.current = null;
      setIsDragging(false);
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", stopDragging);
    window.addEventListener("pointercancel", stopDragging);

    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", stopDragging);
      window.removeEventListener("pointercancel", stopDragging);
    };
  }, [isDragging]);

  const handlePointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.pointerType !== "mouse" || event.button !== 0) {
      return;
    }
    const track = trackRef.current;
    if (!track) {
      return;
    }
    dragRef.current = {
      startX: event.clientX,
      startScrollLeft: track.scrollLeft,
    };
    setIsDragging(true);
  };

  const scrollStep = (direction: -1 | 1) => {
    const track = trackRef.current;
    if (!track) {
      return;
    }
    const cards = Array.from(track.querySelectorAll<HTMLElement>("[data-carousel-card]"));
    if (!cards.length) {
      return;
    }
    const paddingLeft = Number.parseFloat(getComputedStyle(track).paddingLeft) || 0;
    const maxScrollLeft = Math.max(0, track.scrollWidth - track.clientWidth);
    const positions = cards.map((card) => Math.min(maxScrollLeft, Math.max(0, card.offsetLeft - paddingLeft)));
    const current = track.scrollLeft;
    const reducedMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const behavior: ScrollBehavior = reducedMotion ? "auto" : "smooth";

    if (direction === 1) {
      const nextPos = positions.find((pos) => pos > current + 8) ?? maxScrollLeft;
      track.scrollTo({ left: nextPos, behavior });
      return;
    }

    const prevPos = [...positions].reverse().find((pos) => pos < current - 8) ?? 0;
    track.scrollTo({ left: prevPos, behavior });
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const track = trackRef.current;
    if (!track) {
      return;
    }
    const reducedMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const behavior: ScrollBehavior = reducedMotion ? "auto" : "smooth";

    if (event.key === "ArrowRight") {
      event.preventDefault();
      scrollStep(1);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      scrollStep(-1);
    } else if (event.key === "Home") {
      event.preventDefault();
      track.scrollTo({ left: 0, behavior });
    } else if (event.key === "End") {
      event.preventDefault();
      track.scrollTo({ left: track.scrollWidth, behavior });
    }
  };

  return (
    <section aria-labelledby="lp-apps-title" className="lp-apps" id="apps">
      <div className="lp-apps-head">
        <h2 className="lp-h2 lp-apps-title" id="lp-apps-title">
          {appsSectionContent.title}
        </h2>
        {!isPhone ? <p className="lp-apps-subtitle">{appsSectionContent.subtitle}</p> : null}
      </div>

      <div
        aria-label={appsSectionContent.title}
        aria-roledescription="carousel"
        className={`lp-car${isDragging ? " is-dragging" : ""}`}
        onKeyDown={handleKeyDown}
        onPointerDown={handlePointerDown}
        ref={trackRef}
        role="region"
        tabIndex={0}
      >
        {isPhone
          ? appsSectionContent.phoneCards.map((card) => <PhoneCard card={card} key={card.id} />)
          : appsSectionContent.desktopCards.map((card) => <DesktopCard card={card} key={card.id} />)}
        <div aria-hidden="true" className="lp-car-end" />
      </div>
    </section>
  );
}

function DesktopCard({ card }: { card: DesktopAppCard }) {
  if (card.kind === "screenshot") {
    return (
      <article className="lp-b lp-card sq lp-car-card lp-car-card--wide" data-carousel-card="">
        <div className="lp-car-shot-box">
          <img
            alt={card.image.alt}
            className="lp-car-shot-panel"
            draggable={false}
            height={card.image.height}
            loading="lazy"
            src={card.image.src}
            width={card.image.width}
          />
        </div>
        <div className="lp-car-meta">
          <h3 className="lp-car-card-title">{card.title}</h3>
          <p className="lp-car-card-body">{card.body}</p>
        </div>
      </article>
    );
  }

  return (
    <article className="lp-b lp-card sq lp-car-card lp-car-card--tall" data-carousel-card="">
      {card.kind === "docs" ? (
        <div aria-hidden="true" className="sq lp-car-art-docs">
          <span className="lp-doc-line lp-doc-line--head" />
          <span className="lp-doc-line lp-doc-line--92" />
          <span className="lp-doc-line lp-doc-line--86" />
          <span className="lp-doc-line lp-doc-line--90" />
          <span className="lp-doc-line lp-doc-line--70" />
        </div>
      ) : null}

      {card.kind === "classroom" ? (
        <div aria-hidden="true" className="sq lp-car-art-classroom">
          <span className="lp-classroom-course">Operating Systems</span>
          <span className="lp-classroom-due">Assignment 3 due Friday</span>
        </div>
      ) : null}

      {card.kind === "tasks" ? (
        <div aria-hidden="true" className="lp-car-art-tasks">
          <div className="lp-task-row">
            <span className="lp-task-circle" />
            <span className="lp-task-text">Submit OS assignment 3</span>
            <span className="lp-task-pill">Fri</span>
          </div>
          <div className="lp-task-row">
            <span className="lp-task-circle" />
            <span className="lp-task-text">Register for the Adobe talk</span>
          </div>
          <div className="lp-task-row lp-task-row--done">
            <span className="lp-task-circle lp-task-circle--done" />
            <span className="lp-task-text lp-task-text--done">Return the library book</span>
          </div>
        </div>
      ) : null}

      <div>
        <h3 className="lp-car-card-title">{card.title}</h3>
        <p className="lp-car-card-body">{card.body}</p>
      </div>
    </article>
  );
}

function PhoneCard({ card }: { card: PhoneAppCard }) {
  if (card.kind === "more") {
    return (
      <article className="sq lp-car-phone-card lp-car-phone-card--more" data-carousel-card="">
        <h3 className="lp-car-phone-title">{card.title}</h3>
        <p className="lp-car-phone-body">{card.body}</p>
      </article>
    );
  }

  return (
    <article className="sq lp-car-phone-card" data-carousel-card="">
      <div className="lp-car-phone-shot-box">
        <img
          alt={card.image.alt}
          className={card.crop === "phone" ? "lp-car-phone-img-full" : "lp-car-phone-img-panel"}
          draggable={false}
          height={card.image.height}
          loading="lazy"
          src={card.image.src}
          width={card.image.width}
        />
      </div>
      <div className="lp-car-phone-meta">
        <h3 className="lp-car-phone-title">{card.title}</h3>
        <p className="lp-car-phone-body">{card.body}</p>
      </div>
    </article>
  );
}
