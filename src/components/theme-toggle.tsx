"use client";

import { useEffect, useRef, useState } from "react";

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
  const settingsRef = useRef<HTMLDetailsElement>(null);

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

  useEffect(() => {
    function closeOnOutsideClick(event: PointerEvent) {
      if (event.target instanceof Node && !settingsRef.current?.contains(event.target)) {
        if (settingsRef.current) settingsRef.current.open = false;
      }
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape" && settingsRef.current?.open) {
        settingsRef.current.open = false;
        settingsRef.current.querySelector("summary")?.focus();
      }
    }
    document.addEventListener("pointerdown", closeOnOutsideClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsideClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, []);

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
    <details className="appearance-settings" ref={settingsRef}>
      <summary className="button button-secondary appearance-settings-trigger">
        <svg aria-hidden="true" viewBox="0 0 20 20" fill="none">
          <path d="M8.6 2.4h2.8l.5 1.8a6 6 0 0 1 1.3.8l1.8-.5 1.4 2.4-1.3 1.4a6 6 0 0 1 0 1.5l1.3 1.4-1.4 2.4-1.8-.5a6 6 0 0 1-1.3.8l-.5 1.8H8.6l-.5-1.8a6 6 0 0 1-1.3-.8l-1.8.5-1.4-2.4 1.3-1.4a6 6 0 0 1 0-1.5L3.6 6.9 5 4.5l1.8.5a6 6 0 0 1 1.3-.8l.5-1.8Z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
          <circle cx="10" cy="9.8" r="2.2" stroke="currentColor" strokeWidth="1.3" />
        </svg>
        <span>Settings</span><span className="appearance-settings-chevron" aria-hidden="true" />
      </summary>
      <div className="appearance-settings-panel">
        <div className="appearance-settings-heading"><strong>Appearance</strong><span>Personalize your workspace</span></div>
        <fieldset className="theme-mode-control">
          <legend>Theme mode</legend>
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
          <legend>Accent color</legend>
          <div className="accent-heading"><strong>Accent color</strong><span>{accents.find((item) => item.value === accent)?.label}</span></div>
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
        {storageWarning && <span className="appearance-storage-warning" role="status">{storageWarning}</span>}
      </div>
    </details>
  </div>;
}
