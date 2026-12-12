import { create } from "zustand";

import { fetchAuthConfig, fetchAuthState, fetchUsage, logout, RequestError } from "../api";
import type { AuthMeResponse, AuthStatus, UsageInfo, UserProfile } from "../types";


type AuthStore = {
  status: AuthStatus;
  user: UserProfile | null;
  scopes: string[];
  recommendedScopes: string[];
  inviteOnly: boolean;
  configLoaded: boolean;
  isOperator: boolean;
  accountDisabled: boolean;
  usage: UsageInfo | null;
  error: string | null;
  refresh: () => Promise<void>;
  refreshUsage: () => Promise<UsageInfo | null>;
  markDailyLimitReached: (resetAt?: string) => void;
  signOut: () => Promise<void>;
};

export function selectWorkspaceAuthStatus(state: AuthStore): AuthStatus {
  if (
    state.status === "authenticated" &&
    state.inviteOnly &&
    (state.usage ? !state.usage.connected : !state.user?.email)
  ) {
    return "anonymous";
  }
  return state.status;
}

export function selectDailyLimitReached(state: AuthStore): boolean {
  return Boolean(
    state.inviteOnly &&
    state.usage &&
    state.usage.limit !== null &&
    (state.usage.remaining ?? 0) <= 0,
  );
}


function formatError(error: unknown): string {
  if (error instanceof RequestError && error.status === 401) {
    return "";
  }

  if (error instanceof Error) {
    return error.message;
  }

  return "Unable to reach the backend.";
}


function accountUsage(usage: UsageInfo | null, operator: boolean): UsageInfo | null {
  return operator && usage ? { ...usage, limit: null, remaining: null } : usage;
}

function applyAuthPayload(
  set: (state: Partial<AuthStore>) => void,
  payload: AuthMeResponse,
  inviteOnly: boolean,
  usage: UsageInfo | null,
): void {
  set({
    status: "authenticated",
    user: payload.user,
    scopes: payload.scopes,
    recommendedScopes: payload.recommended_scopes,
    inviteOnly,
    configLoaded: true,
    isOperator: Boolean(payload.is_operator),
    accountDisabled: false,
    usage: accountUsage(usage, Boolean(payload.is_operator)),
    error: null,
  });
}


export const useAuthStore = create<AuthStore>((set, get) => ({
  status: "loading",
  user: null,
  scopes: [],
  recommendedScopes: [],
  inviteOnly: false,
  configLoaded: false,
  isOperator: false,
  accountDisabled: false,
  usage: null,
  error: null,
  refresh: async () => {
    set({ status: "loading", error: null });
    const [configResult, authResult] = await Promise.allSettled([fetchAuthConfig(), fetchAuthState()]);
    let inviteOnly = get().inviteOnly;
    if (configResult.status === "fulfilled") {
      inviteOnly = configResult.value.invite_only;
    }

    if (authResult.status === "fulfilled") {
      const payload = authResult.value;
      const effectiveInviteOnly = payload.invite_only ?? inviteOnly;
      let usage: UsageInfo | null = null;
      if (effectiveInviteOnly) {
        try {
          usage = await fetchUsage();
        } catch {
          usage = null;
        }
      }
      applyAuthPayload(set, payload, effectiveInviteOnly, usage);
      return;
    }

    const disabled =
      authResult.reason instanceof RequestError &&
      authResult.reason.status === 403 &&
      authResult.reason.code === "account_disabled";

    set({
      status: "anonymous",
      user: null,
      scopes: [],
      recommendedScopes: [],
      inviteOnly,
      configLoaded: true,
      isOperator: false,
      accountDisabled: disabled,
      usage: null,
      error: disabled ? "" : formatError(authResult.reason),
    });
  },
  refreshUsage: async () => {
    if (!get().inviteOnly || get().status !== "authenticated") {
      return null;
    }
    try {
      const usage = accountUsage(await fetchUsage(), get().isOperator);
      set({ usage });
      return usage;
    } catch {
      return get().usage;
    }
  },
  markDailyLimitReached: (resetAt?: string) => {
    if (get().isOperator) return;
    const current = get().usage;
    if (current) {
      set({
        usage: {
          ...current,
          used: current.limit ?? current.used,
          remaining: 0,
          reset_at: resetAt ?? current.reset_at,
        },
      });
    }
    void get().refreshUsage();
  },
  signOut: async () => {
    await logout();
    set({
      status: "anonymous",
      user: null,
      scopes: [],
      recommendedScopes: [],
      isOperator: false,
      accountDisabled: false,
      usage: null,
      error: null,
    });
  },
}));
