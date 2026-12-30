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
export type TextScale = "100" | "112" | "125";

type UiPrefs = {
  theme: Theme;
  themeMode: ThemeMode;
  followsSystem: boolean;
  setThemeMode: (mode: ThemeMode) => void;
  toggleTheme: () => void;
  textScale: TextScale;
  setTextScale: (scale: TextScale) => void;
  compact: boolean;
  toggleCompact: () => void;
  reducedMotion: boolean;
  toggleReducedMotion: () => void;
  setReducedMotion: (next: boolean) => void;
  sidebarCollapsed: boolean;
  isAutoCollapsed: boolean;
  toggleSidebarCollapsed: () => void;
  setSidebarCollapsed: (next: boolean) => void;
  applyPrefs: (next: { theme?: ThemeMode; compact?: boolean; reducedMotion?: boolean }) => void;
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

function readStoredTextScale(): TextScale {
  if (typeof window === "undefined") return "100";
  try {
    const raw = window.localStorage.getItem("memcard.textScale");
    if (raw === "100" || raw === "112" || raw === "125") return raw;
  } catch {
    /* ignore */
  }
  return "100";
}

function readStoredCompact(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem("memcard.compact") === "true";
  } catch {
    return false;
  }
}

function readStoredReducedMotion(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem("memcard.reducedMotion") === "true";
  } catch {
    return false;
  }
}

function readStoredSidebarCollapsed(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem("memcard.sidebarCollapsed") === "true";
  } catch {
    return false;
  }
}

function detectNarrowViewport(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  try {
    return window.matchMedia("(max-width: 899px)").matches;
  } catch {
    return false;
  }
}

function pulseThemeTransition() {
  if (typeof document === "undefined" || typeof window === "undefined") return;
  if (document.documentElement.dataset.reducedMotion === "true") return;
  const root = document.documentElement;
  root.dataset.themeTransition = "true";
  window.setTimeout(() => {
    delete root.dataset.themeTransition;
  }, 260);
}

export function UiPrefsProvider({ children }: { children: ReactNode }) {
  const [themeMode, setThemeModeState] = useState<ThemeMode>(readStoredThemeMode);
  const [textScale, setTextScaleState] = useState<TextScale>(readStoredTextScale);
  const [systemTheme, setSystemTheme] = useState<Theme>(detectSystemTheme);
  const [compact, setCompact] = useState<boolean>(readStoredCompact);
  const [reducedMotion, setReducedMotionState] = useState<boolean>(readStoredReducedMotion);
  const [manualCollapsed, setManualCollapsed] = useState<boolean>(readStoredSidebarCollapsed);
  const [isAutoCollapsed, setIsAutoCollapsed] = useState<boolean>(detectNarrowViewport);
  const sidebarCollapsed = isAutoCollapsed || manualCollapsed;

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    let media: MediaQueryList | null = null;
    try {
      media = window.matchMedia("(max-width: 899px)");
      const onChange = (event: MediaQueryListEvent) => setIsAutoCollapsed(event.matches);
      setIsAutoCollapsed(media.matches);
      media.addEventListener("change", onChange);
      return () => media?.removeEventListener("change", onChange);
    } catch {
      return undefined;
    }
  }, []);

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
    document.documentElement.dataset.textScale = textScale;
  }, [textScale]);

  useEffect(() => {
    document.documentElement.dataset.compact = String(compact);
  }, [compact]);

  useEffect(() => {
    document.documentElement.dataset.reducedMotion = String(reducedMotion);
  }, [reducedMotion]);

  const setThemeMode = useCallback((mode: ThemeMode) => {
    pulseThemeTransition();
    setThemeModeState(mode);
    try {
      window.localStorage.setItem("memcard.theme", mode);
    } catch {
      /* ignore */
    }
  }, []);

  const setTextScale = useCallback((scale: TextScale) => {
    setTextScaleState(scale);
    try {
      window.localStorage.setItem("memcard.textScale", scale);
    } catch {
      /* ignore */
    }
  }, []);

  const toggleTheme = useCallback(() => {
    pulseThemeTransition();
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

  const setReducedMotion = useCallback((next: boolean) => {
    setReducedMotionState(next);
    try {
      window.localStorage.setItem("memcard.reducedMotion", String(next));
    } catch {
      /* ignore */
    }
  }, []);

  const toggleReducedMotion = useCallback(() => {
    setReducedMotionState((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("memcard.reducedMotion", String(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const setSidebarCollapsed = useCallback((next: boolean) => {
    setManualCollapsed(next);
    try {
      window.localStorage.setItem("memcard.sidebarCollapsed", String(next));
    } catch {
      /* ignore */
    }
  }, []);

  const toggleSidebarCollapsed = useCallback(() => {
    setManualCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("memcard.sidebarCollapsed", String(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const applyPrefs = useCallback(
    (next: { theme?: ThemeMode; compact?: boolean; reducedMotion?: boolean }) => {
      if (next.theme === "dark" || next.theme === "light" || next.theme === "system") {
        setThemeModeState(next.theme);
      }
      if (typeof next.compact === "boolean") setCompact(next.compact);
      if (typeof next.reducedMotion === "boolean") setReducedMotionState(next.reducedMotion);
    },
    [],
  );

  const value = useMemo(
    () => ({
      theme,
      themeMode,
      followsSystem,
      setThemeMode,
      toggleTheme,
      textScale,
      setTextScale,
      compact,
      toggleCompact,
      reducedMotion,
      toggleReducedMotion,
      setReducedMotion,
      sidebarCollapsed,
      isAutoCollapsed,
      toggleSidebarCollapsed,
      setSidebarCollapsed,
      applyPrefs,
    }),
    [
      theme,
      themeMode,
      followsSystem,
      setThemeMode,
      toggleTheme,
      textScale,
      setTextScale,
      compact,
      toggleCompact,
      reducedMotion,
      toggleReducedMotion,
      setReducedMotion,
      sidebarCollapsed,
      isAutoCollapsed,
      toggleSidebarCollapsed,
      setSidebarCollapsed,
      applyPrefs,
    ],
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
