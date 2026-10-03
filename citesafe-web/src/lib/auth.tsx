"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, getMe, loginWithGoogle } from "./api";
import { clearSession } from "./session";
import type { User } from "./types";

const TOKEN_KEY = "citesafe.token";

interface AuthState {
  status: "loading" | "guest" | "authed";
  token: string | null;
  user: User | null;
  signIn: (googleCredential: string) => Promise<void>;
  signOut: () => void;
  refreshUser: () => Promise<void>;
  /** Call when an API call answers 401: drops the dead session so the sign-in gate appears. */
  sessionExpired: () => void;
}

const Ctx = createContext<AuthState | null>(null);

function readToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);

  const clear = useCallback(() => {
    try {
      window.localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* storage unavailable */
    }
    setToken(null);
    setUser(null);
    setStatus("guest");
  }, []);

  useEffect(() => {
    Promise.resolve(readToken())
      .then(async (stored) => {
        if (!stored) return setStatus("guest");
        try {
          const u = await getMe(stored);
          setToken(stored);
          setUser(u);
          setStatus("authed");
        } catch (e) {
          // A dead session ends; an unreachable API keeps the token so a refresh can recover.
          if (e instanceof ApiError && e.status === 401) clear();
          else setStatus("guest");
        }
      });
  }, [clear]);

  const signIn = useCallback(async (credential: string) => {
    const { token: t, user: u } = await loginWithGoogle(credential);
    try {
      window.localStorage.setItem(TOKEN_KEY, t);
    } catch {
      /* storage unavailable: the session lasts until reload */
    }
    setToken(t);
    setUser(u);
    setStatus("authed");
  }, []);

  const refreshUser = useCallback(async () => {
    if (!token) return;
    try {
      setUser(await getMe(token));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) clear();
    }
  }, [token, clear]);

  const value = useMemo<AuthState>(
    () => ({ status, token, user, signIn, signOut: () => {
        clearSession();
        clear();
      }, refreshUser, sessionExpired: clear }),
    [status, token, user, signIn, clear, refreshUser],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside <AuthProvider>");
  return v;
}
