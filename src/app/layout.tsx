import type { Metadata } from "next";
import Script from "next/script";
import "./globals.css";

export const metadata: Metadata = {
  title: "Mirkorio Data +",
  description: "Turn spreadsheets into clear analysis, useful visualizations, and evidence-based insights.",
  icons: { icon: "/mirkorio-mark.svg" },
};

const themeInitialization = `try {
  const savedMode = window.localStorage.getItem("mirkorio-theme-mode");
  const legacyTheme = window.localStorage.getItem("mirkorio-theme");
  const mode = savedMode === "light" || savedMode === "dark" || savedMode === "system"
    ? savedMode
    : legacyTheme === "light" || legacyTheme === "dark" ? legacyTheme : "system";
  const savedAccent = window.localStorage.getItem("mirkorio-accent");
  const accent = ["forest", "blue", "amber", "violet"].includes(savedAccent || "") ? savedAccent : "forest";
  const systemTheme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.dataset.mode = mode;
  document.documentElement.dataset.theme = mode === "system" ? systemTheme : mode;
  document.documentElement.dataset.accent = accent;
} catch {
  document.documentElement.dataset.mode = "system";
  document.documentElement.dataset.accent = "forest";
  document.documentElement.dataset.theme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body><Script id="theme-initialization" strategy="beforeInteractive" dangerouslySetInnerHTML={{ __html: themeInitialization }} />{children}</body>
    </html>
  );
}
