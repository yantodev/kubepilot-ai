"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useThemePreference } from "./theme-provider";

export default function ThemeToggle() {
  const { preference, setPreference } = useThemePreference();
  const next = preference === "system" ? "dark" : preference === "dark" ? "light" : "system";
  const Icon = preference === "system" ? Monitor : preference === "dark" ? Moon : Sun;
  const label = preference === "system" ? "System appearance" : preference === "dark" ? "Dark appearance" : "Light appearance";
  return (
    <button className="icon-button theme-toggle" aria-label={label} title={label}
      onClick={() => setPreference(next)}>
      <Icon size={17} />
    </button>
  );
}
