"use client";

import { useAuth } from "../../auth-provider";

export default function AuthCallback() {
  const { ready } = useAuth();
  return <main className="auth-callback">{ready ? "Sign-in complete. Redirecting…" : "Completing secure sign-in…"}</main>;
}
