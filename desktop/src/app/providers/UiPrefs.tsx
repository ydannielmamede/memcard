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

type UiPrefs = {
  theme: Theme;
  followsSystem: boolean;
  toggleTheme: () => void;
  compact: boolean;
  toggleCompact: () => void;
  applyPrefs: (next: { theme?: Theme; compact?: boolean }) => void;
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

export function UiPrefsProvider({ children }: { children: ReactNode }) {
  const followsSystem = isTauriRuntime();
  const [theme, setTheme] = useState<Theme>(() => (followsSystem ? detectSystemTheme() : "dark"));
  const [compact, setCompact] = useState(false);

  // Sincroniza continuamente com o tema do sistema no app Tauri (matchMedia + API nativa de janela).
  useEffect(() => {
    if (!followsSystem) return;
    setTheme(detectSystemTheme());
    let media: MediaQueryList | null = null;
    const onMediaChange = (event: MediaQueryListEvent) => {
      setTheme(event.matches ? "light" : "dark");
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
    if (followsSystem) {
      void import("@tauri-apps/api/window")
        .then(async ({ getCurrentWindow }) => {
          const win = getCurrentWindow();
          try {
            const current = await win.theme();
            if (active && (current === "light" || current === "dark")) {
              setTheme(current);
            }
          } catch {
            /* fallback silencioso para prefers-color-scheme */
          }
          try {
            const fn = await win.onThemeChanged(({ payload }) => {
              if (active) setTheme(payload === "light" ? "light" : "dark");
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

  // No app Tauri o tema segue obrigatoriamente o sistema operacional (sem override manual).
  const toggleTheme = useCallback(() => {
    if (followsSystem) return;
    setTheme((t) => (t === "dark" ? "light" : "dark"));
  }, [followsSystem]);

  const toggleCompact = useCallback(() => setCompact((c) => !c), []);

  const applyPrefs = useCallback(
    (next: { theme?: Theme; compact?: boolean }) => {
      if (!followsSystem && (next.theme === "dark" || next.theme === "light")) {
        setTheme(next.theme);
      }
      if (typeof next.compact === "boolean") setCompact(next.compact);
    },
    [followsSystem],
  );

  const value = useMemo(
    () => ({ theme, followsSystem, toggleTheme, compact, toggleCompact, applyPrefs }),
    [theme, followsSystem, toggleTheme, compact, toggleCompact, applyPrefs],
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
