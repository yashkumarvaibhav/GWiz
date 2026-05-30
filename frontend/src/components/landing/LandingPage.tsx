import { LogIn } from "lucide-react";
import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import type { AuthStatus, HealthResponse } from "../../types";
import { FaqAccordion } from "./FaqAccordion";
import { FeatureTabs } from "./FeatureTabs";
import { HowItWorks } from "./HowItWorks";
import { LandingFooter, type LandingSetupCard } from "./LandingFooter";
import { LandingHero } from "./LandingHero";
import { LandingNav } from "./LandingNav";
import { servicePills } from "./copy";
import { TrustSection } from "./TrustSection";
import { UseCaseGrid } from "./UseCaseGrid";
import "./landing.css";

type LandingPageProps = {
  authStatusLabel: string;
  gwsAvailable: boolean;
  gwsConfiguredPath: string;
  gwsVersion: string | null;
  health: HealthResponse | null;
  oauthConfigured: boolean;
  onSignIn: () => void;
  setupCards: readonly LandingSetupCard[];
  status: AuthStatus;
  systemBanners: ReactNode;
};

function useLandingReveal() {
  const pageRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const page = pageRef.current;
    if (!page || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return undefined;
    }

    const revealItems = Array.from(page.querySelectorAll<HTMLElement>("[data-reveal]"));
    if (!revealItems.length) {
      return undefined;
    }

    page.classList.add("reveal-ready");
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { rootMargin: "0px 0px -12% 0px", threshold: 0.16 },
    );

    revealItems.forEach((item) => observer.observe(item));
    return () => {
      observer.disconnect();
      page.classList.remove("reveal-ready");
    };
  }, []);

  return pageRef;
}

export function LandingPage({
  authStatusLabel,
  gwsAvailable,
  gwsConfiguredPath,
  gwsVersion,
  health,
  oauthConfigured,
  onSignIn,
  setupCards,
  status,
  systemBanners,
}: LandingPageProps) {
  const pageRef = useLandingReveal();
  const signInDisabled = !oauthConfigured || status === "loading";

  return (
    <div className="page-shell lp-page" ref={pageRef}>
      <a className="lp-skip-link" href="#landing-main">Skip to content</a>
      <LandingNav authStatusLabel={authStatusLabel} oauthConfigured={oauthConfigured} onSignIn={onSignIn} status={status} />
      <div className="lp-banner-strip">{systemBanners}</div>
      <main className="lp-main" id="landing-main">
        <LandingHero oauthConfigured={oauthConfigured} onSignIn={onSignIn} status={status} />

        <section className="lp-service-strip" aria-label="Supported Google Workspace services">
          <div className="lp-section-inner">
            <p>Works across your Google Workspace</p>
            <div className="lp-service-pills">
              {servicePills.map((service) => (
                <span key={service}>{service}</span>
              ))}
            </div>
          </div>
        </section>

        <FeatureTabs />
        <UseCaseGrid />
        <HowItWorks />
        <TrustSection />
        <FaqAccordion />

        <section className="lp-final-cta" aria-labelledby="lp-final-title">
          <div className="lp-section-inner" data-reveal>
            <p className="lp-eyebrow">Ready when you are</p>
            <h2 id="lp-final-title">Connect your Workspace and keep every action reviewable.</h2>
            <button className="lp-button lp-button-primary" disabled={signInDisabled} onClick={onSignIn} type="button">
              <LogIn size={17} aria-hidden="true" />
              {oauthConfigured ? "Continue with Google" : "Sign-in unavailable"}
            </button>
            <p>Google sign-in controls access. You approve Workspace changes before they run.</p>
          </div>
        </section>
      </main>
      <LandingFooter
        authStatusLabel={authStatusLabel}
        gwsAvailable={gwsAvailable}
        gwsConfiguredPath={gwsConfiguredPath}
        gwsVersion={gwsVersion}
        health={health}
        oauthConfigured={oauthConfigured}
        setupCards={setupCards}
      />
    </div>
  );
}
