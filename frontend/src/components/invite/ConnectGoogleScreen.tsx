import { startGoogleLogin } from "../../api";
import { Wordmark } from "../shell/BrandMark";
import { readRememberedInviter } from "./inviteUtils";
import "./invite.css";

type ConnectGoogleScreenProps = {
  userId: string;
  justCreated?: boolean;
  inviter?: string | null;
  authError?: string | null;
  onSignOut: () => Promise<void>;
  onConnectGoogle?: () => void;
};

function formatConnectError(authError: string | null | undefined): string | null {
  switch (authError) {
    case "google_account_used":
      return "That Google account is already linked to another GWiz account. Choose a different Google account, or ask the person who invited you.";
    case "invalid_google_account":
      return "We couldn’t verify that Google account. Make sure its email is verified and try again.";
    case "access_denied":
      return "Google access wasn’t granted. Click Connect Google when you’re ready to try again.";
    case "session_expired":
      return "Your sign-in session expired. Sign out and sign in again to continue.";
    default:
      return null;
  }
}

export function ConnectGoogleScreen({
  userId,
  justCreated = false,
  inviter,
  authError,
  onSignOut,
  onConnectGoogle = startGoogleLogin,
}: ConnectGoogleScreenProps) {
  const inviterName = inviter || readRememberedInviter() || "the person who invited you";
  const errorText = formatConnectError(authError);

  return (
    <div className="inv-connect-page">
      <div aria-hidden="true" className="inv-connect-glow" />
      <header className="inv-connect-header">
        <Wordmark size="sidebar" />
        <div className="gw-spacer" />
        <a className="inv-connect-header-link" href="/privacy">
          Privacy
        </a>
        <button
          className="inv-connect-header-link"
          onClick={() => void onSignOut()}
          type="button"
        >
          Sign out
        </button>
      </header>

      <main className="inv-connect-main">
        <div className="inv-connect-left">
          <div className="inv-steps-bar">
            <span className="inv-step-pip active" />
            <span className="inv-step-pip active" />
            <span className="inv-step-label">Step 2 of 2</span>
            <span className="inv-step-ok">
              {justCreated ? `✓ Account ${userId} created` : `✓ Signed in as ${userId}`}
            </span>
          </div>

          <h1 className="inv-connect-h1">
            Connect your <span className="inv-accent">Google</span> account
          </h1>

          <p className="inv-lead">
            GWiz works inside your Gmail, Calendar, Drive and seven more apps. Connect one Google account; it stays linked to {userId}.
          </p>

          <div className="inv-connect-pills">
            <span className="inv-connect-pill sq">A spare Google account is fine</span>
            <span className="inv-connect-pill sq">Disconnect any time in Settings</span>
          </div>

          {errorText ? (
            <div className="inv-alert sq" role="alert">
              {errorText}
            </div>
          ) : null}

          <ol className="inv-connect-steps">
            <li className="inv-connect-step sq">
              <span className="inv-connect-step-num">1</span>
              <span>
                <span className="inv-connect-step-title">Choose the Google account</span>
                <span className="inv-connect-step-desc">
                  Pick the one you want GWiz to work with. You can’t switch it later without asking {inviterName}.
                </span>
              </span>
            </li>
            <li className="inv-connect-step sq">
              <span className="inv-connect-step-num">2</span>
              <span>
                <span className="inv-connect-step-title">Google shows a warning</span>
                <span className="inv-connect-step-desc">
                  GWiz is a preview Google hasn’t reviewed yet. Click <strong>Advanced</strong>, then{" "}
                  <strong>Go to trygwiz.live (unsafe)</strong>.
                </span>
              </span>
            </li>
            <li className="inv-connect-step sq">
              <span className="inv-connect-step-num">3</span>
              <span>
                <span className="inv-connect-step-title">Allow the apps you want</span>
                <span className="inv-connect-step-desc">
                  Tick the boxes for the apps GWiz may use. You can remove access any time.
                </span>
              </span>
            </li>
          </ol>

          <div className="inv-connect-cta-row">
            <button
              className="gw-btn gw-btn-primary sq inv-connect-btn"
              onClick={onConnectGoogle}
              type="button"
            >
              Connect Google
            </button>
            <span className="inv-connect-hint">
              Until you connect, GWiz can’t read or draft anything.
            </span>
          </div>
        </div>

        <div aria-label="Preview of Google's unverified app warning screen" className="inv-connect-right">
          <div className="inv-google-mock sq">
            <div className="inv-google-mock-inner">
              <div className="inv-google-mock-head">
                <span aria-hidden="true" className="inv-google-bang">
                  !
                </span>
                <span className="inv-google-title">Google hasn’t verified this app</span>
              </div>
              <p className="inv-google-copy">
                The app is requesting access to sensitive info in your Google Account. Until the developer verifies this app with Google, you shouldn’t use it.
              </p>
              <div className="inv-google-actions">
                <span className="inv-google-callout inv-google-callout--adv sq">
                  Advanced
                  <span aria-hidden="true" className="inv-google-badge inv-google-badge--left">
                    1
                  </span>
                </span>
                <span className="inv-google-safety-btn">Back to safety</span>
              </div>
              <div className="inv-google-divider">
                Continue only if you understand the risks and trust the developer.
                <br />
                <span className="inv-google-callout inv-google-callout--unsafe sq">
                  Go to trygwiz.live (unsafe)
                  <span aria-hidden="true" className="inv-google-badge inv-google-badge--right">
                    2
                  </span>
                </span>
              </div>
            </div>
          </div>

          <div className="inv-connect-caption sq">
            This is what step 2 looks like. It’s Google’s standard screen for apps in preview.
          </div>
        </div>
      </main>
    </div>
  );
}
