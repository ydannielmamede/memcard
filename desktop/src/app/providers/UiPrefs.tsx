import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Theme = "dark" | "light";

type UiPrefs = {
  theme: Theme;
  toggleTheme: () => void;
  compact: boolean;
  toggleCompact: () => void;
  applyPrefs: (next: { theme?: Theme; compact?: boolean }) => void;
};

const UiPrefsContext = createContext<UiPrefs | null>(null);

/** Única exceção de persistência (docs): preferência puramente visual de tema em localStorage. */
const THEME_KEY = "memcard.theme";

function readStoredTheme(): Theme {
  try {
    return localStorage.getItem(THEME_KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

export function UiPrefsProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(readStoredTheme);
  const [compact, setCompact] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      /* armazenamento indisponível: preferência não persiste */
    }
  }, [theme]);

  useEffect(() => {
    document.documentElement.dataset.compact = String(compact);
  }, [compact]);

  const toggleTheme = useCallback(() => setTheme((t) => (t === "dark" ? "light" : "dark")), []);
  const toggleCompact = useCallback(() => setCompact((c) => !c), []);
  const applyPrefs = useCallback((next: { theme?: Theme; compact?: boolean }) => {
    if (next.theme === "dark" || next.theme === "light") setTheme(next.theme);
    if (typeof next.compact === "boolean") setCompact(next.compact);
  }, []);

  const value = useMemo(
    () => ({ theme, toggleTheme, compact, toggleCompact, applyPrefs }),
    [theme, toggleTheme, compact, toggleCompact, applyPrefs],
  );
  return <UiPrefsContext.Provider value={value}>{children}</UiPrefsContext.Provider>;
}

export function useOptionalUiPrefs(): UiPrefs | null {
  return useContext(UiPrefsContext);
}

export function useUiPrefs(): UiPrefs {
  const ctx = useContext(UiPrefsContext);
  if (!ctx) throw new Error("useUiPrefs deve ser usado dentro de UiPrefsProvider");
  return ctx;
}
