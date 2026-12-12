import type { ImgHTMLAttributes } from "react";
import type { AuthStatus } from "../../types";
import { heroContent } from "./copy";
import { SignInButton } from "./SignInButton";

type LandingHeroProps = {
  inviteOnly?: boolean;
  isPhone: boolean;
  oauthConfigured: boolean;
  onInviteSignUp?: () => void;
  onSignIn: () => void;
  status: AuthStatus;
};

// React 18 emits a dev warning on camelCase `fetchPriority` because it is not in
// React 18's DOM prop map; passing lowercase `fetchpriority` sets the attribute cleanly.
const HIGH_FETCH_PRIORITY = { fetchpriority: "high" } as ImgHTMLAttributes<HTMLImageElement>;

export function LandingHero({
  inviteOnly = false,
  isPhone,
  oauthConfigured,
  onInviteSignUp,
  onSignIn,
  status,
}: LandingHeroProps) {
  const shot = isPhone ? heroContent.phoneShot : heroContent.desktopShot;

  return (
    <section aria-labelledby="lp-hero-title" className="lp-hero is-inview" data-anim-section="">
      <div aria-hidden="true" className="lp-glow lp-hero-glow" />
      <h1 className="lp-hero-title lp-rise" id="lp-hero-title">
        {heroContent.titleStart}
        {!isPhone ? <br /> : " "}
        <span className="lp-accent">{heroContent.titleAccent}</span>
      </h1>
      <p className="lp-hero-body lp-rise">
        {isPhone ? heroContent.phoneBody : heroContent.desktopBody}
      </p>
      <div className="lp-hero-actions lp-rise">
        {inviteOnly ? (
          <button
            className="lp-b lp-bp sq lp-hero-cta"
            onClick={onInviteSignUp ?? onSignIn}
            type="button"
          >
            Sign up with your invite
          </button>
        ) : (
          <SignInButton
            className="lp-hero-cta"
            oauthConfigured={oauthConfigured}
            onSignIn={onSignIn}
            status={status}
          />
        )}
        {!isPhone ? (
          <a className="lp-b lp-bg sq lp-hero-secondary" href="#how">
            {heroContent.secondaryCta}
          </a>
        ) : null}
      </div>

      <div className="lp-hero-stage">
        <img
          alt={heroContent.spark.alt}
          aria-hidden="true"
          className="lp-sway lp-hero-spark"
          height={heroContent.spark.height}
          src={heroContent.spark.src}
          width={heroContent.spark.width}
        />
        {isPhone ? (
          <div className="lp-hero-phone-clip">
            <div className="lp-tilt sq lp-hero-phone-frame">
              <img
                {...HIGH_FETCH_PRIORITY}
                alt={shot.alt}
                className="lp-hero-shot-img"
                height={shot.height}
                src={shot.src}
                width={shot.width}
              />
            </div>
          </div>
        ) : (
          <div className="lp-hero-clip">
            <div className="lp-tilt sq lp-hero-desktop-frame">
              <img
                {...HIGH_FETCH_PRIORITY}
                alt={shot.alt}
                className="lp-hero-shot-img"
                height={shot.height}
                src={shot.src}
                width={shot.width}
              />
            </div>
          </div>
        )}

        {isPhone ? (
          <>
            <div aria-hidden="true" className="lp-fl1 sq lp-chip lp-phone-chip-ok">
              {heroContent.draftChip.badge}
            </div>
            <div aria-hidden="true" className="lp-fl2 sq lp-chip lp-chip-sent lp-phone-chip-sent">
              <CheckIcon size={14} />
              {heroContent.sentChip}
            </div>
          </>
        ) : (
          <>
            <div aria-hidden="true" className="lp-fl1 sq lp-hero-draft-card">
              <div className="lp-hero-draft-head">
                <span className="lp-hero-draft-title">{heroContent.draftChip.title}</span>
                <span className="lp-hero-draft-badge">{heroContent.draftChip.badge}</span>
              </div>
              <div className="lp-hero-draft-quote">{heroContent.draftChip.quote}</div>
              <div className="lp-hero-draft-actions">
                <span className="sq lp-hero-draft-primary">{heroContent.draftChip.primary}</span>
                <span className="sq lp-hero-draft-secondary">{heroContent.draftChip.secondary}</span>
              </div>
            </div>
            <div aria-hidden="true" className="lp-fl2 sq lp-chip lp-chip-sent lp-desktop-chip-sent">
              <CheckIcon size={16} />
              {heroContent.sentChip}
            </div>
            <div aria-hidden="true" className="lp-fl3 sq lp-chip lp-chip-calendar lp-desktop-chip-cal">
              <CalendarIcon />
              {heroContent.checkedChip}
            </div>
          </>
        )}

        <div aria-hidden="true" className="lp-hero-fade" />
      </div>
    </section>
  );
}

function CheckIcon({ size }: { size: number }) {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height={size}
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth={2.4}
      viewBox="0 0 24 24"
      width={size}
    >
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

function CalendarIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height={16}
      stroke="#ff8f5a"
      strokeLinecap="round"
      strokeWidth={1.8}
      viewBox="0 0 24 24"
      width={16}
    >
      <rect height="17" rx="2" width="18" x="3" y="4" />
      <path d="M3 10h18M8 2v4M16 2v4" />
    </svg>
  );
}
