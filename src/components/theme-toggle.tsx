"use client";

import { useEffect, useState } from "react";

type ThemeMode = "system" | "light" | "dark";
type Accent = "forest" | "blue" | "amber" | "violet";

const accents: Array<{ value: Accent; label: string }> = [
  { value: "forest", label: "Forest" },
  { value: "blue", label: "Blue" },
  { value: "amber", label: "Amber" },
  { value: "violet", label: "Violet" },
];

function resolveTheme(mode: ThemeMode): "light" | "dark" {
  if (mode !== "system") return mode;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function parseAccent(value: string): Accent {
  return accents.find((item) => item.value === value)?.value ?? "forest";
}

function applyPreferences(mode: ThemeMode, accent: Accent) {
  document.documentElement.dataset.mode = mode;
  document.documentElement.dataset.theme = resolveTheme(mode);
  document.documentElement.dataset.accent = accent;
}

export default function ThemeToggle() {
  const [mode, setMode] = useState<ThemeMode>("system");
  const [accent, setAccent] = useState<Accent>("forest");
  const [storageWarning, setStorageWarning] = useState("");

  useEffect(() => {
    let savedMode: ThemeMode = "system";
    let savedAccent: Accent = "forest";
    try {
      const modeValue = window.localStorage.getItem("mirkorio-theme-mode");
      const legacyTheme = window.localStorage.getItem("mirkorio-theme");
      if (modeValue === "system" || modeValue === "light" || modeValue === "dark") savedMode = modeValue;
      else if (legacyTheme === "light" || legacyTheme === "dark") savedMode = legacyTheme;
      const accentValue = window.localStorage.getItem("mirkorio-accent");
      if (accentValue) savedAccent = parseAccent(accentValue);
    } catch {
      setStorageWarning("Theme preferences could not be loaded from this browser.");
    }
    setMode(savedMode);
    setAccent(savedAccent);
    applyPreferences(savedMode, savedAccent);
  }, []);

  useEffect(() => {
    if (mode !== "system") return;
    const preference = window.matchMedia("(prefers-color-scheme: dark)");
    const updateSystemTheme = () => applyPreferences("system", accent);
    preference.addEventListener("change", updateSystemTheme);
    return () => preference.removeEventListener("change", updateSystemTheme);
  }, [accent, mode]);

  function updatePreferences(nextMode: ThemeMode, nextAccent: Accent) {
    setMode(nextMode);
    setAccent(nextAccent);
    applyPreferences(nextMode, nextAccent);
    setStorageWarning("");
    try {
      window.localStorage.setItem("mirkorio-theme-mode", nextMode);
      window.localStorage.setItem("mirkorio-accent", nextAccent);
      window.localStorage.removeItem("mirkorio-theme");
    } catch {
      setStorageWarning("Your theme changed for this visit, but this browser could not save the preference.");
    }
  }

  return <div className="theme-control">
    <fieldset className="theme-mode-control">
      <legend>Appearance</legend>
      <div className="theme-mode-options">
        {([
          { value: "system" as ThemeMode, label: "System", icon: "A" },
          { value: "light" as ThemeMode, label: "Light", icon: "L" },
          { value: "dark" as ThemeMode, label: "Dark", icon: "D" },
        ]).map((item) => (
          <button
            className="theme-mode-button"
            type="button"
            key={item.value}
            aria-label={`${item.label} theme`}
            aria-pressed={mode === item.value}
            title={`${item.label} theme`}
            onClick={() => updatePreferences(item.value, accent)}
          >
            <span className="theme-mode-icon" aria-hidden="true">{item.icon}</span>
            <span className="theme-mode-label">{item.label}</span>
          </button>
        ))}
      </div>
    </fieldset>
    <fieldset className="accent-control">
      <legend>Accent</legend>
      <div className="accent-options">
        {accents.map((item) => (
          <button
            className={`accent-swatch accent-swatch-${item.value}`}
            type="button"
            key={item.value}
            aria-label={`${item.label} accent`}
            aria-pressed={accent === item.value}
            title={`${item.label} accent`}
            onClick={() => updatePreferences(mode, item.value)}
          />
        ))}
      </div>
    </fieldset>
    {storageWarning && <span className="visually-hidden" role="status">{storageWarning}</span>}
  </div>;
}
