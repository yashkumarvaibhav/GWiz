import { useState } from "react";
import { Clock, Lock, LogOut, Unlink, UserCheck, UserX } from "lucide-react";

import { deleteAccount } from "../../api";
import { Wordmark } from "../shell/BrandMark";
import { formatLocalTimeFromEpoch, maskEmailAddress } from "./inviteUtils";
import "./invite.css";

export type InviteStateView =
  | { kind: "expired" }
  | { kind: "used" }
  | { kind: "invalid"; reason?: "invite" | "reset" }
  | { kind: "access_ended" }
  | { kind: "wrong_google_account"; email?: string | null; isConnected?: boolean }
  | { kind: "locked"; userId: string; retryAt: number };

type InviteStateCardProps = {
  state: InviteStateView;
  onGoHome: () => void;
  onGoSignIn: () => void;
  onChooseGoogleAccount: () => void;
  onSignOut: () => Promise<void>;
  onAccountDeleted: () => void;
  onBackToApp?: () => void;
};

export function InviteStateCard({
  state,
  onGoHome,
  onGoSignIn,
  onChooseGoogleAccount,
  onSignOut,
  onAccountDeleted,
  onBackToApp,
}: InviteStateCardProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const handleDeleteData = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await deleteAccount("DELETE");
      onAccountDeleted();
    } catch {
      setError("Couldn’t delete your data right now. Try again or email support@trygwiz.live.");
      setBusy(false);
    }
  };

  const handleSignOut = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await onSignOut();
      onGoHome();
    } catch {
      setError("Couldn’t sign out. Try again.");
      setBusy(false);
    }
  };

  const renderBody = () => {
    switch (state.kind) {
      case "expired":
        return (
          <div className="inv-state-body">
            <span className="inv-state-icon inv-state-icon--warn sq">
              <Clock aria-hidden="true" size={26} strokeWidth={1.8} />
            </span>
            <h1 className="inv-state-title">This invite has expired</h1>
            <p className="inv-state-copy">
              Invites last a few days. Ask the person who invited you for a new link.
            </p>
            <div className="inv-state-actions">
              <a
                className="gw-btn gw-btn-secondary sq inv-state-btn"
                href="mailto:support@trygwiz.live"
              >
                Email support@trygwiz.live
              </a>
              <button
                className="gw-btn gw-btn-ghost sq inv-state-btn"
                onClick={onGoHome}
                type="button"
              >
                Back to home
              </button>
            </div>
          </div>
        );

      case "used":
        return (
          <div className="inv-state-body">
            <span className="inv-state-icon inv-state-icon--info sq">
              <UserCheck aria-hidden="true" size={26} strokeWidth={1.8} />
            </span>
            <h1 className="inv-state-title">This invite has already been used</h1>
            <p className="inv-state-copy">
              Each link creates one account. If that was you, sign in with your user ID and password.
            </p>
            <div className="inv-state-actions">
              <button
                className="gw-btn gw-btn-primary sq inv-state-btn"
                onClick={onGoSignIn}
                type="button"
              >
                Sign in
              </button>
              <button
                className="gw-btn gw-btn-ghost sq inv-state-btn"
                onClick={onGoHome}
                type="button"
              >
                Back to home
              </button>
            </div>
          </div>
        );

      case "invalid": {
        const isReset = state.reason === "reset";
        return (
          <div className="inv-state-body">
            <span className="inv-state-icon inv-state-icon--err sq">
              <Unlink aria-hidden="true" size={26} strokeWidth={1.8} />
            </span>
            <h1 className="inv-state-title">
              {isReset ? "This reset link isn’t valid" : "This invite link isn’t valid"}
            </h1>
            <p className="inv-state-copy">
              {isReset
                ? "It may have expired or already been used. Ask for a new reset link."
                : "It may have been cancelled or copied incompletely. Check the link, or ask for a new one."}
            </p>
            <div className="inv-state-actions">
              {isReset ? (
                <button
                  className="gw-btn gw-btn-primary sq inv-state-btn"
                  onClick={onGoSignIn}
                  type="button"
                >
                  Back to sign in
                </button>
              ) : null}
              <button
                className="gw-btn gw-btn-secondary sq inv-state-btn"
                onClick={onGoHome}
                type="button"
              >
                Back to home
              </button>
            </div>
          </div>
        );
      }

      case "access_ended":
        return (
          <div className="inv-state-body">
            <span className="inv-state-icon inv-state-icon--muted sq">
              <LogOut aria-hidden="true" size={26} strokeWidth={1.8} />
            </span>
            <h1 className="inv-state-title">Your access has ended</h1>
            <p className="inv-state-copy">
              Thanks for trying GWiz. You can still delete your data, which also removes GWiz’s access to your Google account.
            </p>
            {error ? (
              <div className="inv-alert sq" role="alert">
                {error}
              </div>
            ) : null}
            <div className="inv-state-actions">
              <button
                className="gw-btn sq inv-state-btn inv-btn-danger-outline"
                disabled={busy}
                onClick={() => void handleDeleteData()}
                type="button"
              >
                {busy ? "Deleting…" : "Delete my data"}
              </button>
              <button
                className="gw-btn gw-btn-ghost sq inv-state-btn"
                disabled={busy}
                onClick={() => void handleSignOut()}
                type="button"
              >
                Sign out
              </button>
            </div>
          </div>
        );

      case "wrong_google_account": {
        const masked = maskEmailAddress(state.email);
        return (
          <div className="inv-state-body">
            <span className="inv-state-icon inv-state-icon--warn sq">
              <UserX aria-hidden="true" size={26} strokeWidth={1.8} />
            </span>
            <h1 className="inv-state-title">That’s a different Google account</h1>
            <p className="inv-state-copy">
              {masked
                ? `This GWiz account is linked to ${masked}. Choose that account to reconnect. To switch accounts, ask the person who invited you.`
                : "This GWiz account is linked to a different Google account. Choose that account to reconnect. To switch accounts, ask the person who invited you."}
            </p>
            <div className="inv-state-actions">
              <button
                className="gw-btn gw-btn-primary sq inv-state-btn"
                onClick={onChooseGoogleAccount}
                type="button"
              >
                {masked ? `Choose ${masked}` : "Choose linked Google account"}
              </button>
              {state.isConnected && onBackToApp ? (
                <button
                  className="gw-btn gw-btn-ghost sq inv-state-btn"
                  onClick={onBackToApp}
                  type="button"
                >
                  Back to GWiz
                </button>
              ) : (
                <button
                  className="gw-btn gw-btn-ghost sq inv-state-btn"
                  onClick={onGoHome}
                  type="button"
                >
                  Back to home
                </button>
              )}
            </div>
          </div>
        );
      }

      case "locked":
        return (
          <div className="inv-state-body">
            <span className="inv-state-icon inv-state-icon--err sq">
              <Lock aria-hidden="true" size={26} strokeWidth={1.8} />
            </span>
            <h1 className="inv-state-title">Too many tries</h1>
            <p className="inv-state-copy">
              For your safety, sign-in for {state.userId} is paused for 15 minutes. If you forgot your password, ask the person who invited you for a reset link.
            </p>
            <div className="inv-state-actions">
              <span className="inv-state-pill sq">
                Try again at {formatLocalTimeFromEpoch(state.retryAt)}
              </span>
              <button
                className="gw-btn gw-btn-ghost sq inv-state-btn"
                onClick={onGoSignIn}
                type="button"
              >
                Back to sign in
              </button>
            </div>
          </div>
        );
    }
  };

  return (
    <div className="inv-page">
      <section aria-live="polite" className="inv-card inv-card--compact sq">
        <header className="inv-card-header">
          <button
            aria-label="GWiz home"
            className="inv-brand-btn"
            onClick={onGoHome}
            type="button"
          >
            <Wordmark size="drawer" />
          </button>
          <div className="gw-spacer" />
          {state.kind !== "access_ended" && state.kind !== "used" ? (
            <button className="inv-header-link" onClick={onGoSignIn} type="button">
              Sign in
            </button>
          ) : null}
        </header>
        {renderBody()}
      </section>
    </div>
  );
}
