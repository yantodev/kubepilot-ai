"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { User, UserManager, WebStorageStateStore } from "oidc-client-ts";

type AuthValue = {
  user: User | null;
  enabled: boolean;
  ready: boolean;
  login: () => Promise<void>;
  logout: () => Promise<void>;
  apiFetch: (url: string, init?: RequestInit) => Promise<Response>;
};
const AuthContext = createContext<AuthValue | null>(null);

const authority = process.env.NEXT_PUBLIC_OIDC_AUTHORITY || "";
const clientId = process.env.NEXT_PUBLIC_OIDC_CLIENT_ID || "";
const scope = process.env.NEXT_PUBLIC_OIDC_SCOPE || "openid profile email";
const enabled = Boolean(authority && clientId);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [manager, setManager] = useState<UserManager | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!enabled) { setReady(true); return; }
    const redirectUri = process.env.NEXT_PUBLIC_OIDC_REDIRECT_URI || `${window.location.origin}/auth/callback`;
    const instance = new UserManager({
      authority, client_id: clientId, redirect_uri: redirectUri,
      post_logout_redirect_uri: window.location.origin,
      response_type: "code", scope,
      userStore: new WebStorageStateStore({ store: window.sessionStorage }),
      response_mode: "query",
    });
    setManager(instance);
    let mounted = true;
    (async () => {
      try {
        if (window.location.pathname === "/auth/callback") {
          await instance.signinRedirectCallback();
          window.location.replace("/");
          return;
        }
        const current = await instance.getUser();
        if (mounted) setUser(current && !current.expired ? current : null);
      } catch {
        if (mounted) setUser(null);
      } finally {
        if (mounted) setReady(true);
      }
    })();
    const onUserLoaded = (next: User) => setUser(next);
    const onUserUnloaded = () => setUser(null);
    instance.events.addUserLoaded(onUserLoaded);
    instance.events.addUserUnloaded(onUserUnloaded);
    return () => {
      mounted = false;
      instance.events.removeUserLoaded(onUserLoaded);
      instance.events.removeUserUnloaded(onUserUnloaded);
    };
  }, []);

  const value = useMemo<AuthValue>(() => ({
    user, enabled, ready,
    login: async () => { if (manager) await manager.signinRedirect(); },
    logout: async () => { if (manager) await manager.signoutRedirect(); },
    apiFetch: async (url, init = {}) => {
      const headers = new Headers(init.headers);
      if (user?.access_token) headers.set("Authorization", `Bearer ${user.access_token}`);
      return fetch(url, { ...init, headers, cache: "no-store" });
    },
  }), [manager, user, ready]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
