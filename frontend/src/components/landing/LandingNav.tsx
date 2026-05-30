import { LogIn } from "lucide-react";
import type { AuthStatus } from "../../types";

type LandingNavProps = {
  authStatusLabel: string;
  oauthConfigured: boolean;
  onSignIn: () => void;
  status: AuthStatus;
};

export function LandingNav({ authStatusLabel, oauthConfigured, onSignIn, status }: LandingNavProps) {
  const signInDisabled = !oauthConfigured || status === "loading";
  const signInLabel = oauthConfigured ? "Sign in with Google" : "Sign-in unavailable";

  return (
    <header className="lp-nav">
      <div className="lp-nav-inner">
        <a className="lp-brand" href="#landing-main" aria-label="GWiz home">
          <span className="lp-brand-wordmark">GWiz</span>
        </a>
        <nav className="lp-nav-links" aria-label="Landing sections">
          <a href="#features">Features</a>
          <a href="#use-cases">Use cases</a>
          <a href="#faq">FAQ</a>
        </nav>
        <div className="lp-nav-actions">
          <span className="lp-nav-status">{authStatusLabel}</span>
          <button className="lp-button lp-button-primary lp-nav-cta" disabled={signInDisabled} onClick={onSignIn} type="button">
            <LogIn size={16} aria-hidden="true" />
            {signInLabel}
          </button>
        </div>
      </div>
    </header>
  );
}
