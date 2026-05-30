import { ArrowDown, LogIn, MousePointer2 } from "lucide-react";
import type { AuthStatus } from "../../types";

type LandingHeroProps = {
  oauthConfigured: boolean;
  onSignIn: () => void;
  status: AuthStatus;
};

export function LandingHero({ oauthConfigured, onSignIn, status }: LandingHeroProps) {
  const signInDisabled = !oauthConfigured || status === "loading";

  return (
    <section className="lp-hero" aria-labelledby="lp-hero-title">
      <div className="lp-hero-inner">
        <div className="lp-hero-copy" data-reveal>
          <h1 id="lp-hero-title">Your Google Workspace, handled.</h1>
          <p className="lp-hero-subhead">
            GWiz drafts emails, plans your calendar, and organizes Drive. Every change waits for your review before it happens.
          </p>
          <div className="lp-hero-actions">
            <button className="lp-button lp-button-primary" disabled={signInDisabled} onClick={onSignIn} type="button">
              <LogIn size={17} aria-hidden="true" />
              {oauthConfigured ? "Continue with Google" : "Sign-in unavailable"}
            </button>
            <a className="lp-button lp-button-secondary" href="#features">
              <ArrowDown size={17} aria-hidden="true" />
              See what GWiz does
            </a>
          </div>
          <p className="lp-hero-note">Authentication stays with Google. Workspace changes stay behind approval.</p>
        </div>
        <div className="lp-hero-visual" data-reveal>
          <div className="lp-hero-illo" aria-hidden="true">
            <span className="lp-hero-illo-top" />
            <MousePointer2 size={220} strokeWidth={1.55} />
          </div>
        </div>
      </div>
    </section>
  );
}
