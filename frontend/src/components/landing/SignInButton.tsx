import type { AuthStatus } from "../../types";

type SignInButtonProps = {
  className?: string;
  compact?: boolean;
  oauthConfigured: boolean;
  onSignIn: () => void;
  status: AuthStatus;
};

export function SignInButton({
  className = "",
  compact = false,
  oauthConfigured,
  onSignIn,
  status,
}: SignInButtonProps) {
  const checking = status === "loading";
  const unavailable = !checking && !oauthConfigured;
  const label = unavailable
    ? compact
      ? "Unavailable"
      : "Sign-in unavailable"
    : compact
      ? "Sign in"
      : "Sign in with Google";

  return (
    <button
      aria-busy={checking || undefined}
      className={`lp-b lp-bp sq ${className}`.trim()}
      data-checking={checking ? "true" : undefined}
      disabled={checking || !oauthConfigured}
      onClick={onSignIn}
      title={unavailable ? "Google sign-in is unavailable" : undefined}
      type="button"
    >
      {label}
    </button>
  );
}
