"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

export type OfficeTheme = "cyan" | "green" | "red" | "purple" | "gold";

export interface OfficeThemeContext {
  theme: OfficeTheme;
  setTheme: (t: OfficeTheme) => void;
  accentColor: string;
  accentColorRgb: string;
}

const THEME_COLORS: Record<OfficeTheme, { hsl: string; rgb: string }> = {
  cyan: { hsl: "hsl(190, 90%, 60%)", rgb: "77, 210, 230" },
  green: { hsl: "hsl(145, 80%, 55%)", rgb: "56, 224, 134" },
  red: { hsl: "hsl(0, 85%, 55%)", rgb: "230, 46, 46" },
  purple: { hsl: "hsl(270, 80%, 60%)", rgb: "153, 61, 235" },
  gold: { hsl: "hsl(45, 90%, 55%)", rgb: "240, 195, 31" },
};

const STORAGE_KEY = "office-theme";

const ThemeCtx = createContext<OfficeThemeContext | undefined>(undefined);

function getInitialTheme(): OfficeTheme {
  if (typeof window === "undefined") return "cyan";
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored && stored in THEME_COLORS) return stored as OfficeTheme;
  } catch {
    // SSR or storage unavailable
  }
  return "cyan";
}

function applyThemeToRoot(theme: OfficeTheme) {
  const { hsl, rgb } = THEME_COLORS[theme];
  const root = document.documentElement;
  root.style.setProperty("--office-accent", hsl);
  root.style.setProperty("--office-accent-rgb", rgb);
  root.style.setProperty("--office-glow", `rgba(${rgb}, 0.4)`);
}

export function OfficeThemeProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [theme, setThemeState] = useState<OfficeTheme>(getInitialTheme);

  const setTheme = useCallback((t: OfficeTheme) => {
    setThemeState(t);
    try {
      localStorage.setItem(STORAGE_KEY, t);
    } catch {
      // storage unavailable
    }
    applyThemeToRoot(t);
  }, []);

  // Apply on mount and when theme changes
  useEffect(() => {
    applyThemeToRoot(theme);
  }, [theme]);

  const value = useMemo<OfficeThemeContext>(
    () => ({
      theme,
      setTheme,
      accentColor: THEME_COLORS[theme].hsl,
      accentColorRgb: THEME_COLORS[theme].rgb,
    }),
    [theme, setTheme],
  );

  return <ThemeCtx.Provider value={value}>{children}</ThemeCtx.Provider>;
}

export function useOfficeTheme(): OfficeThemeContext {
  const ctx = useContext(ThemeCtx);
  if (!ctx) {
    throw new Error("useOfficeTheme must be used within an OfficeThemeProvider");
  }
  return ctx;
}
