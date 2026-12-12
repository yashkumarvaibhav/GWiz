import type { AuthStatus } from "../../types";
import { Wordmark } from "../shell/BrandMark";
import { navLinks } from "./copy";
import { SignInButton } from "./SignInButton";

type LandingNavProps = {
  inviteOnly?: boolean;
  isPhone: boolean;
  oauthConfigured: boolean;
  onInviteSignUp?: () => void;
  onSignIn: () => void;
  status: AuthStatus;
};

export function LandingNav({
  inviteOnly = false,
  isPhone,
  oauthConfigured,
  onInviteSignUp,
  onSignIn,
  status,
}: LandingNavProps) {
  return (
    <header className="lp-header">
      <div className="lp-header-inner">
        <a aria-label="GWiz home" className="lp-brand" href="#landing-main">
          <Wordmark size={isPhone ? "drawer" : "sidebar"} />
        </a>
        {!isPhone ? (
          <>
            <nav aria-label="Sections" className="lp-nav">
              {navLinks.map((link) => (
                <a className="lp-nl" href={link.href} key={link.href}>
                  {link.label}
                </a>
              ))}
            </nav>
            <div className="lp-spacer" />
          </>
        ) : inviteOnly ? (
          <div className="lp-spacer" />
        ) : null}
        {inviteOnly ? (
          <div className="lp-nav-auth">
            <button className="lp-nl lp-nav-signin" onClick={onSignIn} type="button">
              Sign in
            </button>
            <button
              className="lp-b lp-bp sq lp-nav-cta"
              onClick={onInviteSignUp ?? onSignIn}
              type="button"
            >
              Sign up
            </button>
          </div>
        ) : (
          <SignInButton
            className="lp-nav-cta"
            compact={isPhone}
            oauthConfigured={oauthConfigured}
            onSignIn={onSignIn}
            status={status}
          />
        )}
      </div>
    </header>
  );
}
