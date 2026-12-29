"use client";

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import {
  apiFetch,
  ApiError,
  clearApiCache,
  clearStoredToken,
  getStoredToken,
  UNAUTHORIZED_EVENT,
} from "./api";
import type { TokenResponse, UserOut } from "./types";

interface AuthContextValue {
  user: UserOut | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<UserOut>;
  register: (username: string, email: string, password: string) => Promise<UserOut>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserOut | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    const stored = getStoredToken();
    try {
      const sessionRes = await apiFetch<{ authenticated: boolean; user: UserOut | null }>(
        "/api/auth/session",
        stored ? { token: stored } : undefined
      );
      if (!sessionRes.authenticated || !sessionRes.user) {
        clearStoredToken();
        setToken(null);
        setUser(null);
        return;
      }
      if (stored) {
        setToken(stored);
      } else {
        try {
          const wsRes = await apiFetch<TokenResponse>("/api/auth/ws-token");
          setToken(wsRes.access_token);
        } catch {
          // Cookie session tetap aktif walau pengambilan ws-token gagal
        }
      }
      setUser(sessionRes.user);
    } catch (err) {
      // Fallback sementara bila endpoint /api/auth/session belum aktif di backend
      if (err instanceof ApiError && err.status === 404) {
        try {
          const me = await apiFetch<UserOut>(
            "/api/auth/me",
            stored ? { token: stored } : undefined
          );
          if (stored) {
            setToken(stored);
          } else {
            try {
              const wsRes = await apiFetch<TokenResponse>("/api/auth/ws-token");
              setToken(wsRes.access_token);
            } catch {
              // Cookie session tetap aktif
            }
          }
          setUser(me);
        } catch (meErr) {
          if (meErr instanceof ApiError && meErr.status === 401) {
            clearStoredToken();
            setToken(null);
            setUser(null);
          }
        }
      } else if (err instanceof ApiError && err.status === 401) {
        clearStoredToken();
        setToken(null);
        setUser(null);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    type IdleWindow = Window & {
      requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
      cancelIdleCallback?: (id: number) => void;
    };
    const w = window as IdleWindow;
    if (typeof w.requestIdleCallback === "function") {
      const id = w.requestIdleCallback(() => {
        void refreshUser();
      }, { timeout: 1500 });
      return () => {
        w.cancelIdleCallback?.(id);
      };
    }
    const timer = window.setTimeout(() => {
      void refreshUser();
    }, 0);
    return () => {
      window.clearTimeout(timer);
    };
  }, [refreshUser]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleUnauthorized = () => {
      clearApiCache();
      clearStoredToken();
      setToken(null);
      setUser(null);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, handleUnauthorized);
    return () => {
      window.removeEventListener(UNAUTHORIZED_EVENT, handleUnauthorized);
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await apiFetch<TokenResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: email.trim(), password }),
      token: null,
    });
    // Jangan simpan JWT di localStorage agar aman dari XSS; gunakan HttpOnly cookie + memori React.
    clearApiCache();
    clearStoredToken();
    setToken(res.access_token);
    const me = await apiFetch<UserOut>("/api/auth/me", { token: res.access_token });
    setUser(me);
    return me;
  }, []);

  const register = useCallback(
    async (username: string, email: string, password: string) => {
      await apiFetch<UserOut>("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ username: username.trim(), email: email.trim(), password }),
        token: null,
      });
      return login(email, password);
    },
    [login]
  );

  const logout = useCallback(async () => {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } catch {
      // Tetap bersihkan state klien walau request logout gagal/offline
    }
    clearApiCache();
    clearStoredToken();
    setToken(null);
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, token, loading, login, register, logout, refreshUser }),
    [user, token, loading, login, register, logout, refreshUser]
  );

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
