import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { isTauriRuntime } from "../../services/tauriClient";

export type Theme = "dark" | "light";
export type ThemeMode = "system" | "dark" | "light";

type UiPrefs = {
  theme: Theme;
  themeMode: ThemeMode;
  followsSystem: boolean;
  setThemeMode: (mode: ThemeMode) => void;
  toggleTheme: () => void;
  compact: boolean;
  toggleCompact: () => void;
  applyPrefs: (next: { theme?: ThemeMode; compact?: boolean }) => void;
};

const UiPrefsContext = createContext<UiPrefs | null>(null);

function detectSystemTheme(): Theme {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return "dark";
  }
  try {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  } catch {
    return "dark";
  }
}

function readStoredThemeMode(): ThemeMode {
  if (typeof window === "undefined") return "dark";
  try {
    const raw = window.localStorage.getItem("memcard.theme");
    if (raw === "dark" || raw === "light" || raw === "system") return raw;
  } catch {
    /* ignore storage errors */
  }
  return isTauriRuntime() ? "system" : "dark";
}

function readStoredCompact(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem("memcard.compact") === "true";
  } catch {
    return false;
  }
}

export function UiPrefsProvider({ children }: { children: ReactNode }) {
  const [themeMode, setThemeModeState] = useState<ThemeMode>(readStoredThemeMode);
  const [systemTheme, setSystemTheme] = useState<Theme>(detectSystemTheme);
  const [compact, setCompact] = useState<boolean>(readStoredCompact);

  const followsSystem = themeMode === "system";
  const theme: Theme = themeMode === "system" ? systemTheme : themeMode;

  useEffect(() => {
    if (!followsSystem) return;
    setSystemTheme(detectSystemTheme());
    let media: MediaQueryList | null = null;
    const onMediaChange = (event: MediaQueryListEvent) => {
      setSystemTheme(event.matches ? "light" : "dark");
    };
    if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
      try {
        media = window.matchMedia("(prefers-color-scheme: light)");
        media.addEventListener("change", onMediaChange);
      } catch {
        media = null;
      }
    }

    let unlistenTauri: (() => void) | undefined;
    let active = true;
    if (isTauriRuntime()) {
      void import("@tauri-apps/api/window")
        .then(async ({ getCurrentWindow }) => {
          const win = getCurrentWindow();
          try {
            const current = await win.theme();
            if (active && (current === "light" || current === "dark")) {
              setSystemTheme(current);
            }
          } catch {
            /* fallback silencioso para prefers-color-scheme */
          }
          try {
            const fn = await win.onThemeChanged(({ payload }) => {
              if (active) setSystemTheme(payload === "light" ? "light" : "dark");
            });
            if (active) {
              unlistenTauri = fn;
            } else {
              fn();
            }
          } catch {
            /* fallback silencioso para prefers-color-scheme */
          }
        })
        .catch(() => {
          /* módulo de janela indisponível */
        });
    }

    return () => {
      active = false;
      if (media) media.removeEventListener("change", onMediaChange);
      if (unlistenTauri) unlistenTauri();
    };
  }, [followsSystem]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    document.documentElement.dataset.compact = String(compact);
  }, [compact]);

  const setThemeMode = useCallback((mode: ThemeMode) => {
    setThemeModeState(mode);
    try {
      window.localStorage.setItem("memcard.theme", mode);
    } catch {
      /* ignore */
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setThemeModeState((prev) => {
      const current = prev === "system" ? detectSystemTheme() : prev;
      const next: Theme = current === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem("memcard.theme", next);
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const toggleCompact = useCallback(() => {
    setCompact((c) => {
      const next = !c;
      try {
        window.localStorage.setItem("memcard.compact", String(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const applyPrefs = useCallback((next: { theme?: ThemeMode; compact?: boolean }) => {
    if (next.theme === "dark" || next.theme === "light" || next.theme === "system") {
      setThemeModeState(next.theme);
    }
    if (typeof next.compact === "boolean") setCompact(next.compact);
  }, []);

  const value = useMemo(
    () => ({
      theme,
      themeMode,
      followsSystem,
      setThemeMode,
      toggleTheme,
      compact,
      toggleCompact,
      applyPrefs,
    }),
    [theme, themeMode, followsSystem, setThemeMode, toggleTheme, compact, toggleCompact, applyPrefs],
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
