import { footerLinks } from "./copy";

type LandingFooterProps = {
  isPhone: boolean;
};

export function LandingFooter({ isPhone }: LandingFooterProps) {
  return (
    <footer className="lp-footer">
      <div className="lp-footer-inner">
        {!isPhone ? (
          <>
            <span className="lp-footer-wordmark">
              g<span className="lp-accent">wiz</span>
            </span>
            <div className="lp-spacer" />
          </>
        ) : null}
        <nav aria-label="Footer links" className="lp-footer-links">
          {footerLinks.map((link) => (
            <a className="lp-nl" href={link.href} key={link.href}>
              {link.label}
            </a>
          ))}
        </nav>
      </div>
    </footer>
  );
}
