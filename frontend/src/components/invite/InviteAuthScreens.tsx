import { type FormEvent, useEffect, useState } from "react";

import {
  checkResetToken,
  checkUserIdAvailability,
  RequestError,
  signinWithPassword,
  signupWithInvite,
  submitPasswordReset,
} from "../../api";
import type { InviteBannerInfo, SigninResponse } from "../../types";
import { CalendarDays, Eye, EyeOff, Folder, Mail, Moon, Sun } from "lucide-react";
import type { ResolvedTheme } from "../../theme/theme";
import "./auth-entry.css";
import { Wordmark } from "../shell/BrandMark";
import {
  evaluatePasswordStrength,
  extractInviteToken,
  formatIstShortDate,
  formatIstWeekdayDate,
  rememberInviteInviter,
  USER_ID_PATTERN,
} from "./inviteUtils";
import "./invite.css";

type CardShellProps = {
  label: string;
  headerHint?: string;
  headerActionLabel: string;
  onHeaderAction: () => void;
  onGoHome: () => void;
  glow?: boolean;
  children: React.ReactNode;
};

function AuthCardShell({
  label,
  headerHint,
  headerActionLabel,
  onHeaderAction,
  onGoHome,
  glow = false,
  children,
}: CardShellProps) {
  return (
    <div className="inv-page">
      <section aria-label={label} className="inv-card sq">
        {glow ? <div aria-hidden="true" className="inv-card-glow" /> : null}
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
          {headerHint ? <span className="inv-header-hint">{headerHint}</span> : null}
          <button className="inv-header-link" onClick={onHeaderAction} type="button">
            {headerActionLabel}
          </button>
        </header>
        {children}
      </section>
    </div>
  );
}

function PasswordStrengthMeter({ password }: { password: string }) {
  const strength = evaluatePasswordStrength(password);
  const segClass = (idx: number) => {
    if (idx >= strength.score) return "inv-strength-seg";
    return `inv-strength-seg inv-strength-seg--${strength.tone === "idle" ? "ok" : strength.tone}`;
  };
  return (
    <span className="inv-strength-row">
      <span aria-hidden="true" className="inv-strength-segs">
        {[0, 1, 2, 3].map((idx) => (
          <span className={segClass(idx)} key={idx} />
        ))}
      </span>
      <span className="inv-strength-label">{strength.label}</span>
    </span>
  );
}

// ---------------------------------------------------------------------------
// 1. Sign up without an invite ("GWiz is invite-only for now")
// ---------------------------------------------------------------------------

type EntryProps = {
  theme: ResolvedTheme;
  onToggleTheme: () => void;
  onGoHome: () => void;
};

const services = {
  Gmail: [Mail, "#ff928c"],
  Calendar: [CalendarDays, "#9bbfff"],
  Drive: [Folder, "#85e1b8"],
} as const;

const examples = [
  ["Drive", "Roadmap", "Shared by Asha"],
  ["Calendar", "Design review", "Thursday · 3 – 3:30 pm"],
  ["Gmail", "Weekly update", "From Kabir"],
  ["Gmail", "Lunch tomorrow?", "From Isha"],
  ["Gmail", "Re: Design review", "Hi Priya, Thursday at 3 pm works for me. See you then!", true],
  ["Drive", "Review notes", "Updated today"],
  ["Calendar", "Team sync", "Friday · 10 am"],
  ["Drive", "Launch checklist", "Shared by Priya"],
  ["Gmail", "Project timeline", "From Meera"],
] as const;

function EntryLayout({
  signup, theme, onToggleTheme, onGoHome, onSwitch, children,
}: EntryProps & {
  signup: boolean;
  onSwitch: () => void;
  children: React.ReactNode;
}) {
  const logo = <div className="logo">g<span>wiz</span></div>;
  return (
    <div className="auth-entry">
      <aside aria-hidden="true">
        {logo}
        <div className="wall">
          {examples.map(([service, title, body, draft]) => {
            const [Icon, color] = services[service];
            return (
              <article key={title} className={draft ? "draft" : undefined}>
                <small><Icon size={21} color={color} />{service}</small>
                <strong>{title}</strong>
                {body}
                {draft && <em>Awaiting approval</em>}
              </article>
            );
          })}
        </div>
        <h2>{signup ? <>From calendar to inbox.<br />One draft to review.</>
          : <>gwiz drafts the reply.<br />You decide when to send.</>}</h2>
      </aside>
      <main>
        <nav>
          {logo}
          <button type="button" onClick={onGoHome}>← Home</button>
          <button type="button" className="theme" aria-label="Switch theme" onClick={onToggleTheme}>
            {theme === "dark" ? <Sun size={21} /> : <Moon size={21} />}
          </button>
        </nav>
        <section>
          <div className="tabs" role="group" aria-label="Account access">
            <button type="button" aria-pressed={!signup} onClick={signup ? onSwitch : undefined}>Sign in</button>
            <button type="button" aria-pressed={signup} onClick={signup ? undefined : onSwitch}>Sign up</button>
          </div>
          {children}
        </section>
        <footer>
          <a href="/privacy">Privacy</a>
          <a href="/terms">Terms</a>
          <a href="mailto:support@trygwiz.live">Support</a>
        </footer>
      </main>
    </div>
  );
}

type InviteOnlyGateProps = EntryProps & {
  onGoSignIn: () => void;
};

export function InviteOnlyGate({ onGoSignIn, ...entry }: InviteOnlyGateProps) {
  const [linkInput, setLinkInput] = useState("");
  const [error, setError] = useState("");

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const token = extractInviteToken(linkInput);
    if (!token) {
      setError("Paste the invite link someone sent you (for example https://trygwiz.live/invite/…).");
      return;
    }
    setError("");
    window.location.assign(`/invite/${encodeURIComponent(token)}`);
  };

  return (
    <EntryLayout {...entry} signup onSwitch={onGoSignIn}>
      <form onSubmit={handleSubmit}>
        <h1>Use your invite</h1>
        <p>gwiz is invite-only for now. Open the link you received or paste it below.</p>
        {error && <div role="alert" id="invite-error">{error}</div>}
        <label htmlFor="invite-link">Invite link</label>
        <input
          id="invite-link"
          aria-invalid={!!error}
          aria-describedby={error ? "invite-error" : undefined}
          onChange={(event) => {
            setLinkInput(event.target.value);
            if (error) setError("");
          }}
          placeholder="https://trygwiz.live/invite/…"
          type="text"
          value={linkInput}
        />
        <button className="primary" type="submit">Continue</button>
        <div className="help">
          No invite? <a href="mailto:support@trygwiz.live">Ask for one</a>
        </div>
      </form>
    </EntryLayout>
  );
}

// ---------------------------------------------------------------------------
// 2. Sign up step 1 ("Create your account")
// ---------------------------------------------------------------------------

type SignupStep1Props = {
  inviteInfo: InviteBannerInfo;
  onGoHome: () => void;
  onGoSignIn: () => void;
  onInviteExpired: () => void;
  onSignedUp: (userId: string) => void;
};

type AvailabilityState =
  | { status: "idle" }
  | { status: "checking" }
  | { status: "available" }
  | { status: "taken" }
  | { status: "invalid"; message: string };

export function SignupStep1Screen({
  inviteInfo,
  onGoHome,
  onGoSignIn,
  onInviteExpired,
  onSignedUp,
}: SignupStep1Props) {
  const [userId, setUserId] = useState("");
  const [password, setPassword] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [confirm, setConfirm] = useState("");
  const [availability, setAvailability] = useState<AvailabilityState>({ status: "idle" });
  const [formError, setFormError] = useState("");
  const [confirmTouched, setConfirmTouched] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const trimmed = userId.trim();
    if (!trimmed) {
      setAvailability({ status: "idle" });
      return undefined;
    }
    if (!USER_ID_PATTERN.test(trimmed)) {
      setAvailability({
        status: "invalid",
        message: "Use 3–32 letters, numbers, dots, underscores or hyphens.",
      });
      return undefined;
    }

    let cancelled = false;
    setAvailability({ status: "checking" });
    const timer = window.setTimeout(() => {
      void checkUserIdAvailability(trimmed)
        .then((res) => {
          if (cancelled) return;
          setAvailability({ status: res.available ? "available" : "taken" });
        })
        .catch((err) => {
          if (cancelled) return;
          if (err instanceof RequestError && err.status === 403) {
            onInviteExpired();
            return;
          }
          setAvailability({ status: "idle" });
        });
    }, 220);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [userId, onInviteExpired]);

  const strength = evaluatePasswordStrength(password);
  const confirmMismatch = confirmTouched && confirm.length > 0 && confirm !== password;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!accepted || busy) return;
    const trimmedUserId = userId.trim();
    if (!USER_ID_PATTERN.test(trimmedUserId)) {
      setAvailability({
        status: "invalid",
        message: "Use 3–32 letters, numbers, dots, underscores or hyphens.",
      });
      return;
    }
    if (availability.status === "taken") {
      setFormError("That user ID is already taken. Choose another.");
      return;
    }
    if (!strength.valid) {
      setFormError(strength.label);
      return;
    }
    if (password !== confirm) {
      setConfirmTouched(true);
      setFormError("Passwords don’t match.");
      return;
    }

    setBusy(true);
    setFormError("");
    try {
      const res = await signupWithInvite(trimmedUserId, password);
      rememberInviteInviter(inviteInfo.inviter);
      onSignedUp(res.user_id);
    } catch (err) {
      if (err instanceof RequestError) {
        if (err.code === "terms_required") {
          setAccepted(false);
          setFormError("Please agree to the Terms and Privacy policy to continue.");
          setBusy(false);
          return;
        }
        if (err.status === 403) {
          onInviteExpired();
          return;
        }
        if (err.status === 409) {
          setAvailability({ status: "taken" });
          setFormError("That user ID is already taken. Choose another.");
          setBusy(false);
          return;
        }
        if (err.status === 422) {
          setFormError(err.message || "Choose a less common password of 10 to 128 characters.");
          setBusy(false);
          return;
        }
        if (err.status === 429) {
          setFormError("Too many attempts. Please wait a minute and try again.");
          setBusy(false);
          return;
        }
      }
      setFormError("Couldn’t create your account right now. Please try again.");
      setBusy(false);
    }
  };

  const weekdayExpiry = formatIstWeekdayDate(inviteInfo.expires_at);
  const shortExpiry = formatIstShortDate(inviteInfo.expires_at);
  const usesText =
    inviteInfo.max_uses === 1 ? "works for one account" : `allows ${inviteInfo.max_uses} accounts`;

  return (
    <AuthCardShell
      glow
      headerActionLabel="Sign in"
      headerHint="Have an account?"
      label="Sign up, step 1"
      onGoHome={onGoHome}
      onHeaderAction={onGoSignIn}
    >
      <form className="inv-card-body" onSubmit={(event) => void handleSubmit(event)}>
        <div className="inv-steps-bar">
          <span className="inv-step-pip active" />
          <span className="inv-step-pip" />
          <span className="inv-step-label">Step 1 of 2</span>
        </div>

        <h1 className="inv-h1">Create your account</h1>

        <div className="inv-invite-chip sq">
          <strong>Invite from {inviteInfo.inviter}</strong>
          <span className="inv-chip-desktop">
            {" "}· valid until {weekdayExpiry} · {usesText}
          </span>
          <span className="inv-chip-phone">
            {" "}· until {shortExpiry}
          </span>
        </div>

        {formError ? (
          <div className="inv-alert sq" role="alert">
            {formError}
          </div>
        ) : null}

        <label className="inv-field">
          User ID
          <input
            aria-label="User ID"
            autoCapitalize="none"
            autoComplete="username"
            autoCorrect="off"
            className={`inv-input sq ${availability.status === "taken" || availability.status === "invalid" ? "invalid" : ""}`}
            disabled={busy}
            maxLength={32}
            onChange={(event) => {
              setUserId(event.target.value);
              if (formError) setFormError("");
            }}
            placeholder="priya.r"
            spellCheck={false}
            type="text"
            value={userId}
          />
          {availability.status === "available" ? (
            <span className="inv-field-msg inv-field-msg--ok">Available</span>
          ) : availability.status === "taken" ? (
            <span className="inv-field-msg inv-field-msg--err">Already taken</span>
          ) : availability.status === "invalid" ? (
            <span className="inv-field-msg inv-field-msg--err">{availability.message}</span>
          ) : availability.status === "checking" ? (
            <span className="inv-field-msg inv-field-msg--muted">Checking…</span>
          ) : null}
        </label>

        <label className="inv-field">
          Password
          <input
            aria-label="Password"
            autoComplete="new-password"
            className={`inv-input sq ${password.length > 0 && !strength.valid ? "invalid" : ""}`}
            disabled={busy}
            maxLength={128}
            onChange={(event) => {
              setPassword(event.target.value);
              if (formError) setFormError("");
            }}
            type="password"
            value={password}
          />
          <PasswordStrengthMeter password={password} />
        </label>

        <label className="inv-field">
          Confirm password
          <input
            aria-label="Confirm password"
            autoComplete="new-password"
            className={`inv-input sq ${confirmMismatch ? "invalid" : ""}`}
            disabled={busy}
            maxLength={128}
            onBlur={() => setConfirmTouched(true)}
            onChange={(event) => {
              setConfirm(event.target.value);
              if (formError) setFormError("");
            }}
            type="password"
            value={confirm}
          />
          {confirmMismatch ? (
            <span className="inv-field-msg inv-field-msg--err">Passwords don’t match.</span>
          ) : null}
        </label>

        <label className="inv-consent">
          <input
            checked={accepted}
            className="sq"
            disabled={busy}
            onChange={(event) => setAccepted(event.target.checked)}
            type="checkbox"
          />
          <span>
            I agree to the <a href="/terms" target="_blank" rel="noopener">Terms</a> and{" "}
            <a href="/privacy" target="_blank" rel="noopener">Privacy policy</a>, including how GWiz uses my Google data
          </span>
        </label>

        <button
          className="gw-btn gw-btn-primary sq inv-submit-btn"
          disabled={busy || !accepted}
          type="submit"
        >
          {busy ? "Creating account…" : "Continue"}
        </button>

        <p className="inv-footnote">
          Next you’ll connect one Google account. It stays linked to this GWiz account.
        </p>
      </form>
    </AuthCardShell>
  );
}

// ---------------------------------------------------------------------------
// 3. Sign in ("Welcome back")
// ---------------------------------------------------------------------------

type SigninScreenProps = EntryProps & {
  initialUserId?: string;
  notice?: string | null;
  bannerError?: string | null;
  onGoSignUp: () => void;
  onSignedIn: (res: SigninResponse) => void;
  onLocked: (userId: string, retryAt: number) => void;
};

export function SigninScreen({
  initialUserId = "",
  notice = null,
  bannerError = null,
  onGoSignUp,
  onSignedIn,
  onLocked,
  ...entry
}: SigninScreenProps) {
  const [userId, setUserId] = useState(initialUserId);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(bannerError);
  const [passwordInvalid, setPasswordInvalid] = useState(false);
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (initialUserId) {
      setUserId(initialUserId);
    }
  }, [initialUserId]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = userId.trim();
    if (!USER_ID_PATTERN.test(trimmed) || !password) {
      setError("Enter your user ID and password.");
      setPasswordInvalid(!password);
      return;
    }

    setBusy(true);
    setError(null);
    setPasswordInvalid(false);
    try {
      const res = await signinWithPassword(trimmed, password);
      onSignedIn(res);
    } catch (err) {
      if (err instanceof RequestError) {
        if (err.status === 401 && err.code === "invalid_credentials") {
          const triesLeft = typeof err.detailData?.tries_left === "number" ? err.detailData.tries_left : null;
          if (triesLeft !== null) {
            setError(
              `That user ID and password don’t match. ${triesLeft} ${triesLeft === 1 ? "try" : "tries"} left before a 15-minute pause.`,
            );
          } else {
            setError("That user ID and password don’t match.");
          }
          setPasswordInvalid(true);
          setBusy(false);
          return;
        }
        if (err.status === 429 && err.code === "locked") {
          const retryAt =
            typeof err.detailData?.retry_at === "number"
              ? err.detailData.retry_at
              : Math.floor(Date.now() / 1000) + 900;
          onLocked(trimmed.toLowerCase(), retryAt);
          return;
        }
        if (err.status === 429) {
          setError("Too many sign-in attempts. Please wait a minute and try again.");
          setBusy(false);
          return;
        }
      }
      setError("Couldn’t sign you in right now. Please try again.");
      setBusy(false);
    }
  };

  return (
    <EntryLayout {...entry} signup={false} onSwitch={onGoSignUp}>
      <form onSubmit={(event) => void handleSubmit(event)}>
        <h1>Welcome back</h1>
        <p>Sign in with your gwiz user ID.</p>
        {notice && <div role="status">{notice}</div>}
        {error && <div role="alert">{error}</div>}

        <label htmlFor="signin-id">User ID</label>
        <input
          id="signin-id"
          autoCapitalize="none"
          autoComplete="username"
          autoCorrect="off"
          disabled={busy}
          maxLength={32}
          onChange={(event) => {
            setUserId(event.target.value);
            if (error) setError(null);
          }}
          spellCheck={false}
          type="text"
          value={userId}
        />

        <label htmlFor="signin-password">Password</label>
        <div className="password">
          <input
            autoComplete="current-password"
            id="signin-password"
            aria-invalid={passwordInvalid}
            disabled={busy}
            maxLength={128}
            onChange={(event) => {
              setPassword(event.target.value);
              if (passwordInvalid) setPasswordInvalid(false);
              if (error) setError(null);
            }}
            type={visible ? "text" : "password"}
            value={password}
          />
          <button
            type="button"
            aria-label={visible ? "Hide password" : "Show password"}
            onClick={() => setVisible(!visible)}
            disabled={busy}
          >
            {visible ? <EyeOff size={21} /> : <Eye size={21} />}
          </button>
        </div>
        <button className="primary" disabled={busy} type="submit">
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <details>
          <summary>Forgot your password?</summary>
          Ask the person who invited you for a reset link.
        </details>
      </form>
    </EntryLayout>
  );
}

// ---------------------------------------------------------------------------
// 4. Password reset & owner one-time setup (#reset=<token>)
// ---------------------------------------------------------------------------

type ResetPasswordScreenProps = {
  token: string;
  onGoHome: () => void;
  onGoSignIn: (userId?: string, notice?: string) => void;
  onInvalidLink: () => void;
};

export function ResetPasswordScreen({
  token,
  onGoHome,
  onGoSignIn,
  onInvalidLink,
}: ResetPasswordScreenProps) {
  const [checking, setChecking] = useState(true);
  const [needsUserId, setNeedsUserId] = useState(false);
  const [userId, setUserId] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [confirmTouched, setConfirmTouched] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setChecking(true);
    setError("");
    void checkResetToken(token)
      .then((res) => {
        if (cancelled) return;
        setNeedsUserId(res.needs_user_id);
        setChecking(false);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof RequestError && err.status === 400) {
          onInvalidLink();
          return;
        }
        setError("Unable to verify this link. Please try again.");
        setChecking(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token, onInvalidLink]);

  const strength = evaluatePasswordStrength(password);
  const confirmMismatch = confirmTouched && confirm.length > 0 && confirm !== password;
  const userIdInvalid = needsUserId && userId.trim().length > 0 && !USER_ID_PATTERN.test(userId.trim());

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmedUserId = userId.trim();
    if (needsUserId && !USER_ID_PATTERN.test(trimmedUserId)) {
      setError("Choose a user ID of 3–32 letters, numbers, dots, underscores or hyphens.");
      return;
    }
    if (!strength.valid) {
      setError(strength.label);
      return;
    }
    if (password !== confirm) {
      setConfirmTouched(true);
      setError("Passwords don’t match.");
      return;
    }

    setBusy(true);
    setError("");
    try {
      const res = await submitPasswordReset(token, password, needsUserId ? trimmedUserId : undefined);
      onGoSignIn(
        res.user_id,
        needsUserId
          ? "Sign-in saved. Sign in with your user ID and password."
          : "Password updated. Sign in with your new password.",
      );
    } catch (err) {
      if (err instanceof RequestError) {
        if (err.status === 400) {
          onInvalidLink();
          return;
        }
        if (err.status === 409) {
          setError("That user ID is already taken. Choose another.");
          setBusy(false);
          return;
        }
        if (err.status === 422) {
          if (err.message.toLowerCase().includes("user id")) {
            setNeedsUserId(true);
          }
          setError(err.message || "Check your user ID and password.");
          setBusy(false);
          return;
        }
        if (err.status === 429) {
          setError("Too many attempts. Please wait a minute and try again.");
          setBusy(false);
          return;
        }
      }
      setError("Couldn’t save your password right now. Please try again.");
      setBusy(false);
    }
  };

  const title = needsUserId ? "Set up your sign-in" : "Set a new password";

  return (
    <AuthCardShell
      glow
      headerActionLabel="Sign in"
      label={title}
      onGoHome={onGoHome}
      onHeaderAction={() => onGoSignIn()}
    >
      {checking ? (
        <div className="inv-card-body inv-card-body--centered">
          <h1 className="inv-h1">Checking your link…</h1>
          <p className="inv-lead">Hold on a second while we verify your reset link.</p>
        </div>
      ) : (
        <form className="inv-card-body" onSubmit={(event) => void handleSubmit(event)}>
          <h1 className="inv-h1">{title}</h1>

          {needsUserId ? (
            <p className="inv-lead">Choose a user ID and password for your account.</p>
          ) : (
            <p className="inv-lead">Choose a new password. Your other sessions will be signed out.</p>
          )}

          {error ? (
            <div className="inv-alert sq" role="alert">
              {error}
            </div>
          ) : null}

          {needsUserId ? (
            <label className="inv-field">
              User ID
              <input
                aria-label="User ID"
                autoCapitalize="none"
                autoComplete="username"
                autoCorrect="off"
                className={`inv-input sq ${userIdInvalid ? "invalid" : ""}`}
                disabled={busy}
                maxLength={32}
                onChange={(event) => {
                  setUserId(event.target.value);
                  if (error) setError("");
                }}
                placeholder="yash"
                spellCheck={false}
                type="text"
                value={userId}
              />
              {userIdInvalid ? (
                <span className="inv-field-msg inv-field-msg--err">
                  Use 3–32 letters, numbers, dots, underscores or hyphens.
                </span>
              ) : null}
            </label>
          ) : null}

          <label className="inv-field">
            Password
            <input
              aria-label="Password"
              autoComplete="new-password"
              className={`inv-input sq ${password.length > 0 && !strength.valid ? "invalid" : ""}`}
              disabled={busy}
              maxLength={128}
              onChange={(event) => {
                setPassword(event.target.value);
                if (error) setError("");
              }}
              type="password"
              value={password}
            />
            <PasswordStrengthMeter password={password} />
          </label>

          <label className="inv-field">
            Confirm password
            <input
              aria-label="Confirm password"
              autoComplete="new-password"
              className={`inv-input sq ${confirmMismatch ? "invalid" : ""}`}
              disabled={busy}
              maxLength={128}
              onBlur={() => setConfirmTouched(true)}
              onChange={(event) => {
                setConfirm(event.target.value);
                if (error) setError("");
              }}
              type="password"
              value={confirm}
            />
            {confirmMismatch ? (
              <span className="inv-field-msg inv-field-msg--err">Passwords don’t match.</span>
            ) : null}
          </label>

          <button
            className="gw-btn gw-btn-primary sq inv-submit-btn"
            disabled={busy}
            type="submit"
          >
            {busy ? "Saving…" : needsUserId ? "Save sign-in" : "Set new password"}
          </button>
        </form>
      )}
    </AuthCardShell>
  );
}
