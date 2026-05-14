import { create } from "zustand";

import { fetchAuthState, logout, RequestError } from "../api";
import type { AuthMeResponse, AuthStatus, UserProfile } from "../types";


type AuthStore = {
  status: AuthStatus;
  user: UserProfile | null;
  scopes: string[];
  recommendedScopes: string[];
  error: string | null;
  refresh: () => Promise<void>;
  signOut: () => Promise<void>;
};


function formatError(error: unknown): string {
  if (error instanceof RequestError && error.status === 401) {
    return "";
  }

  if (error instanceof Error) {
    return error.message;
  }

  return "Unable to reach the backend.";
}


function applyAuthPayload(set: (state: Partial<AuthStore>) => void, payload: AuthMeResponse): void {
  set({
    status: "authenticated",
    user: payload.user,
    scopes: payload.scopes,
    recommendedScopes: payload.recommended_scopes,
    error: null,
  });
}


export const useAuthStore = create<AuthStore>((set) => ({
  status: "loading",
  user: null,
  scopes: [],
  recommendedScopes: [],
  error: null,
  refresh: async () => {
    set({ status: "loading", error: null });
    try {
      const payload = await fetchAuthState();
      applyAuthPayload(set, payload);
    } catch (error) {
      set({
        status: "anonymous",
        user: null,
        scopes: [],
        recommendedScopes: [],
        error: formatError(error),
      });
    }
  },
  signOut: async () => {
    await logout();
    set({
      status: "anonymous",
      user: null,
      scopes: [],
      recommendedScopes: [],
      error: null,
    });
  },
}));
