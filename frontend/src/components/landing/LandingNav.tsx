import type { AuthStatus } from "../../types";
import { Wordmark } from "../shell/BrandMark";
import { navLinks } from "./copy";
import { SignInButton } from "./SignInButton";

type LandingNavProps = {
  isPhone: boolean;
  oauthConfigured: boolean;
  onSignIn: () => void;
  status: AuthStatus;
};

export function LandingNav({ isPhone, oauthConfigured, onSignIn, status }: LandingNavProps) {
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
        ) : null}
        <SignInButton
          className="lp-nav-cta"
          compact={isPhone}
          oauthConfigured={oauthConfigured}
          onSignIn={onSignIn}
          status={status}
        />
      </div>
    </header>
  );
}
