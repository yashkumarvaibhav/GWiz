import type { ReactNode } from "react";
import type { AuthStatus, InviteBannerInfo } from "../../types";
import { formatIstWeekdayDate } from "../invite/inviteUtils";
import { AppsCarousel } from "./AppsCarousel";
import { ClosingCta } from "./ClosingCta";
import { FaqSection } from "./FaqSection";
import { FeatureRows } from "./FeatureRows";
import { LandingFooter } from "./LandingFooter";
import { LandingHero } from "./LandingHero";
import { LandingNav } from "./LandingNav";
import { PocketSection } from "./PocketSection";
import { PrivacyBand } from "./PrivacyBand";
import { StepsSection } from "./StepsSection";
import { useIsPhone, useSectionAnimationPause } from "./useLandingHooks";
import "./landing.css";

type LandingPageProps = {
  authStatusLabel: string;
  oauthConfigured: boolean;
  onSignIn: () => void;
  status: AuthStatus;
  systemBanners: ReactNode;
  inviteOnly?: boolean;
  inviteInfo?: InviteBannerInfo | null;
  onInviteSignIn?: () => void;
  onInviteSignUp?: () => void;
};

export function LandingPage({
  oauthConfigured,
  onSignIn,
  status,
  systemBanners,
  inviteOnly = false,
  inviteInfo = null,
  onInviteSignIn,
  onInviteSignUp,
}: LandingPageProps) {
  const isPhone = useIsPhone();
  const rootRef = useSectionAnimationPause(isPhone);
  const handleSignIn = inviteOnly && onInviteSignIn ? onInviteSignIn : onSignIn;
  const handleSignUp = inviteOnly && onInviteSignUp ? onInviteSignUp : onSignIn;

  return (
    <div className="lp-page" data-landing-mode={isPhone ? "phone" : "desktop"} ref={rootRef}>
      <a className="lp-skip-link" href="#landing-main">
        Skip to content
      </a>
      {inviteOnly && inviteInfo ? (
        <div className="lp-invite-banner" role="region" aria-label="Invitation">
          <div className="lp-invite-banner-inner">
            {!isPhone ? (
              <svg aria-hidden="true" height={18} viewBox="0 0 24 24" width={18}>
                <path
                  d="M12 0C12.8 6.5 17.5 11.2 24 12 17.5 12.8 12.8 17.5 12 24 11.2 17.5 6.5 12.8 0 12 6.5 11.2 11.2 6.5 12 0Z"
                  fill="#101012"
                />
              </svg>
            ) : null}
            <span>
              <strong>{inviteInfo.inviter} invited you to try GWiz.</strong>
              {inviteInfo.note.trim() ? ` “${inviteInfo.note.trim()}”` : null}{" "}
              Valid until {formatIstWeekdayDate(inviteInfo.expires_at)}.
            </span>
            {!isPhone ? (
              <>
                <div className="lp-spacer" />
                <button
                  className="lp-b sq lp-invite-banner-cta"
                  onClick={handleSignUp}
                  type="button"
                >
                  Sign up
                </button>
              </>
            ) : null}
          </div>
        </div>
      ) : null}
      <LandingNav
        inviteOnly={inviteOnly}
        isPhone={isPhone}
        oauthConfigured={oauthConfigured}
        onInviteSignUp={handleSignUp}
        onSignIn={handleSignIn}
        status={status}
      />
      <div className="lp-banner-strip">{systemBanners}</div>
      <main className="lp-main" id="landing-main">
        <LandingHero
          inviteOnly={inviteOnly}
          isPhone={isPhone}
          oauthConfigured={oauthConfigured}
          onInviteSignUp={handleSignUp}
          onSignIn={handleSignIn}
          status={status}
        />
        <StepsSection isPhone={isPhone} />
        <FeatureRows isPhone={isPhone} />
        <AppsCarousel isPhone={isPhone} />
        {!isPhone ? <PocketSection /> : null}
        <PrivacyBand isPhone={isPhone} />
        <FaqSection isPhone={isPhone} />
        <ClosingCta
          inviteOnly={inviteOnly}
          isPhone={isPhone}
          oauthConfigured={oauthConfigured}
          onInviteSignUp={handleSignUp}
          onSignIn={handleSignIn}
          status={status}
        />
      </main>
      <LandingFooter isPhone={isPhone} />
    </div>
  );
}
