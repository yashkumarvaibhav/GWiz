import { Sparkles } from "lucide-react";

export function LandingFooter() {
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

        <div className="lp-footer-bottom">
          <span>GWiz</span>
          <nav aria-label="Footer links">
            <a href="#features">Features</a>
            <a href="#use-cases">Use cases</a>
            <a href="#faq">FAQ</a>
            <a href="/privacy">Privacy Policy</a>
            <a href="/terms">Terms of Service</a>
            <a href="mailto:support@trygwiz.live">Contact</a>
          </nav>
        </div>
      </div>
    </footer>
  );
}
