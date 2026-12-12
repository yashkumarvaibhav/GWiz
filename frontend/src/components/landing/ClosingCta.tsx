import type { AuthStatus } from "../../types";
import { closingContent } from "./copy";
import { SignInButton } from "./SignInButton";

type ClosingCtaProps = {
  isPhone: boolean;
  oauthConfigured: boolean;
  onSignIn: () => void;
  status: AuthStatus;
};

export function ClosingCta({ isPhone, oauthConfigured, onSignIn, status }: ClosingCtaProps) {
  return (
    <section aria-labelledby="lp-closing-title" className="lp-closing" data-anim-section="">
      {!isPhone ? <div aria-hidden="true" className="lp-glow lp-closing-glow" /> : null}
      <img
        alt={closingContent.spark.alt}
        aria-hidden="true"
        className="lp-sway lp-closing-spark"
        height={closingContent.spark.height}
        loading="lazy"
        src={closingContent.spark.src}
        width={closingContent.spark.width}
      />
      <h2 className="lp-h2 lp-closing-title" id="lp-closing-title">
        {closingContent.title}
      </h2>
      <SignInButton
        className="lp-closing-cta"
        oauthConfigured={oauthConfigured}
        onSignIn={onSignIn}
        status={status}
      />
    </section>
  );
}
