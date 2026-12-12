import type { ReactNode } from "react";
import type { AuthStatus } from "../../types";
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
};

export function LandingPage({
  oauthConfigured,
  onSignIn,
  status,
  systemBanners,
}: LandingPageProps) {
  const isPhone = useIsPhone();
  const rootRef = useSectionAnimationPause(isPhone);

  return (
    <div className="lp-page" data-landing-mode={isPhone ? "phone" : "desktop"} ref={rootRef}>
      <a className="lp-skip-link" href="#landing-main">
        Skip to content
      </a>
      <LandingNav
        isPhone={isPhone}
        oauthConfigured={oauthConfigured}
        onSignIn={onSignIn}
        status={status}
      />
      <div className="lp-banner-strip">{systemBanners}</div>
      <main className="lp-main" id="landing-main">
        <LandingHero
          isPhone={isPhone}
          oauthConfigured={oauthConfigured}
          onSignIn={onSignIn}
          status={status}
        />
        <StepsSection isPhone={isPhone} />
        <FeatureRows isPhone={isPhone} />
        <AppsCarousel isPhone={isPhone} />
        {!isPhone ? <PocketSection /> : null}
        <PrivacyBand isPhone={isPhone} />
        <FaqSection isPhone={isPhone} />
        <ClosingCta
          isPhone={isPhone}
          oauthConfigured={oauthConfigured}
          onSignIn={onSignIn}
          status={status}
        />
      </main>
      <LandingFooter isPhone={isPhone} />
    </div>
  );
}
