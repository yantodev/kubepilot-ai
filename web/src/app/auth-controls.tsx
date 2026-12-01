"use client";

import { LogIn, LogOut, UserCircle2 } from "lucide-react";
import { useAuth } from "./auth-provider";

export default function AuthControls() {
  const { user, enabled, ready, login, logout } = useAuth();
  if (!enabled) return <span className="auth-local">Local development</span>;
  if (!ready) return <span className="auth-local">Checking session…</span>;
  if (!user) return <button className="auth-button" onClick={() => login()}><LogIn size={14}/> Sign in</button>;
  return <div className="auth-user"><UserCircle2 size={16}/><span>{user.profile.name || user.profile.email || "Signed in"}</span><button className="auth-button" onClick={() => logout()}><LogOut size={13}/> Sign out</button></div>;
}
