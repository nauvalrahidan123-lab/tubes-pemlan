"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  apiFetch,
  ApiError,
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
          // Cookie session tetap aktif walau pengambilan ws-token gagal
        }
      }
      setUser(me);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearStoredToken();
        setToken(null);
        setUser(null);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshUser();
  }, [refreshUser]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleUnauthorized = () => {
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
    clearStoredToken();
    setToken(null);
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider value={{ user, token, loading, login, register, logout, refreshUser }}>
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
