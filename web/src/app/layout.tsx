import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "KubePilot AI — Kubernetes intelligence",
  description: "Observability-first Kubernetes resource optimization with policy guardrails.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
