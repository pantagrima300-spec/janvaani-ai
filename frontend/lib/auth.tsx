"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, getToken, login as apiLogin, logoutRequest, setToken, tokenExpiry } from "./api";
import type { User } from "./types";

interface Ctx {
  user: User | null;
  loading: boolean;
  expired: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}
const AuthCtx = createContext<Ctx | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [expired, setExpired] = useState(false);

  const end = useCallback((becauseExpired: boolean) => { setToken(null); setUser(null); setExpired(becauseExpired); }, []);

  useEffect(() => {
    let alive = true;
    const onUnauth = () => alive && end(true);
    window.addEventListener("jv-unauth", onUnauth);
    if (!getToken()) setLoading(false);
    else api<User>("/auth/me").then((u) => alive && setUser(u)).catch(() => setToken(null)).finally(() => alive && setLoading(false));
    return () => { alive = false; window.removeEventListener("jv-unauth", onUnauth); };
  }, [end]);

  useEffect(() => {
    if (!user) return;
    const exp = tokenExpiry(getToken());
    if (exp === null) return;
    const id = window.setTimeout(() => end(true), Math.max(0, exp - Date.now()));
    return () => window.clearTimeout(id);
  }, [user, end]);

  const login = useCallback(async (email: string, password: string) => {
    await apiLogin(email, password);
    setExpired(false);
    setUser(await api<User>("/auth/me"));
  }, []);
  const logout = useCallback(async () => { await logoutRequest(); end(false); }, [end]);
  const refresh = useCallback(async () => { setUser(await api<User>("/auth/me")); }, []);

  return <AuthCtx.Provider value={{ user, loading, expired, login, logout, refresh }}>{children}</AuthCtx.Provider>;
}

export function useAuth(): Ctx {
  const c = useContext(AuthCtx);
  if (!c) throw new Error("useAuth outside AuthProvider");
  return c;
}
