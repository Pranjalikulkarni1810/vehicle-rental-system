// Who is logged in. The token lives in localStorage; the profile is loaded from /api/auth/me.
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api, getToken, setToken } from "../api/client";
import type { AuthResponse, User } from "../api/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (res: AuthResponse) => void;
  logout: () => void;
  setUser: (u: User) => void;
}

const Ctx = createContext<AuthState>({ user: null, loading: true, login: () => {}, logout: () => {}, setUser: () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(getToken()));

  useEffect(() => {
    if (!getToken()) return;
    api
      .get<User>("/api/auth/me", undefined, true)
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
  }, []);

  const login = useCallback((res: AuthResponse) => {
    setToken(res.token);
    setUser(res.user);
  }, []);
  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
  }, []);

  return <Ctx.Provider value={{ user, loading, login, logout, setUser }}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  return useContext(Ctx);
}
