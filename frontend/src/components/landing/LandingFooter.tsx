import { Sparkles } from "lucide-react";
import type { HealthResponse } from "../../types";

export type LandingSetupTone = "ready" | "pending" | "advisory";

export type LandingSetupCard = {
  detail: string;
  label: string;
  state: string;
  tone: LandingSetupTone;
};

type LandingFooterProps = {
  authStatusLabel: string;
  gwsAvailable: boolean;
  gwsConfiguredPath: string;
  gwsVersion: string | null;
  health: HealthResponse | null;
  oauthConfigured: boolean;
  setupCards: readonly LandingSetupCard[];
};

function FooterSetupCard({ detail, label, state, tone }: LandingSetupCard) {
  return (
    <article className={`setup-card ${tone}`}>
      <div className="setup-card-header">
        <strong>{label}</strong>
        <span className="setup-state">{state}</span>
      </div>
      <p className="panel-copy">{detail}</p>
    </article>
  );
}

export function LandingFooter({
  authStatusLabel,
  gwsAvailable,
  gwsConfiguredPath,
  gwsVersion,
  health,
  oauthConfigured,
  setupCards,
}: LandingFooterProps) {
  return (
    <footer className="lp-footer">
      <div className="lp-section-inner">
        <div className="lp-footer-top">
          <div className="lp-footer-brand">
            <span className="lp-brand-mark">
              <Sparkles size={22} aria-hidden="true" />
            </span>
            <div>
              <strong>GWiz</strong>
              <p>A Google Workspace assistant. Built at IIIT Delhi.</p>
            </div>
          </div>
          <img alt="Indraprastha Institute of Information Technology Delhi" className="lp-footer-logo" src="/iiitd-logo.png" />
        </div>

        <div className="lp-footer-status" aria-label="Live system status">
          <span className={`inline-status ${health?.status === "ok" ? "good" : "pending"}`}>
            Platform {health?.status === "ok" ? "online" : "checking"}
          </span>
          <span className={`inline-status ${oauthConfigured ? "good" : "pending"}`}>
            Identity {oauthConfigured ? "ready" : authStatusLabel.toLowerCase()}
          </span>
          <span
            className={`inline-status ${gwsAvailable ? "good" : "pending"}`}
            title={gwsVersion ? `Detected ${gwsVersion} at ${gwsConfiguredPath}` : `gws not found at ${gwsConfiguredPath || "(unset)"}`}
          >
            Automation {gwsAvailable ? (gwsVersion ?? "ready") : "pending"}
          </span>
        </div>

        <div className="lp-system-status">
          <div className="lp-section-heading">
            <p className="lp-eyebrow">System status</p>
            <h2>Platform readiness</h2>
            <p>{health ? "Core services are online and ready for local operation." : "Checking platform health..."}</p>
          </div>
          <div className="setup-grid lp-setup-grid">
            {setupCards.map((item) => (
              <FooterSetupCard detail={item.detail} key={item.label} label={item.label} state={item.state} tone={item.tone} />
            ))}
          </div>
        </div>

        <div className="lp-footer-bottom">
          <span>GWiz</span>
          <nav aria-label="Footer links">
            <a href="#features">Features</a>
            <a href="#use-cases">Use cases</a>
            <a href="#faq">FAQ</a>
          </nav>
        </div>
      </div>
    </footer>
  );
}
