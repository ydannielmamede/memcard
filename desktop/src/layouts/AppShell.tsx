import { useCallback, useEffect, useState } from "react";
import { Outlet, useLocation, useMatches } from "react-router-dom";
import { BackendProvider } from "../app/providers/BackendContext";
import { DialogProvider } from "../app/providers/Dialogs";
import { ToastProvider } from "../app/providers/Toast";
import { ActivityProgressBar } from "../components/ui/ActivityProgressBar";
import { QuickSearchPalette } from "../components/ui/QuickSearchPalette";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import type { SessionState } from "./topbarStates";
import styles from "./AppShell.module.css";

export type RouteHandle = { session?: SessionState; profileLabel?: string };

const NARROW_ROUTE_PREFIXES = ["/integrations", "/connect", "/settings"];
const OVERVIEW_ROUTE_PREFIXES = ["/overview"];

/** Estrutura da janela (Sidebar retrátil + Topbar com Ctrl+K + conteúdo fluido). */
export function AppShell() {
  const matches = useMatches();
  const location = useLocation();
  const [searchOpen, setSearchOpen] = useState(false);

  const openSearch = useCallback(() => setSearchOpen(true), []);
  const closeSearch = useCallback(() => setSearchOpen(false), []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearchOpen((prev) => !prev);
        return;
      }
      if (event.key === "/" && !searchOpen) {
        const tag = (document.activeElement?.tagName || "").toLowerCase();
        const isEditable =
          tag === "input" ||
          tag === "textarea" ||
          tag === "select" ||
          (document.activeElement as HTMLElement | null)?.isContentEditable;
        if (!isEditable) {
          event.preventDefault();
          setSearchOpen(true);
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [searchOpen]);

  const handles = [...matches].reverse().map((m) => m.handle as RouteHandle | undefined);
  const session = handles.map((h) => h?.session).find(Boolean) ?? "connected";
  const profileLabel = handles.map((h) => h?.profileLabel).find(Boolean);
  const isNarrow = NARROW_ROUTE_PREFIXES.some((prefix) => location.pathname.startsWith(prefix));
  const isOverview =
    location.pathname === "/" ||
    OVERVIEW_ROUTE_PREFIXES.some((prefix) => location.pathname.startsWith(prefix));

  return (
    <BackendProvider>
      <ToastProvider>
        <DialogProvider>
          <div className={styles.window}>
            <a href="#main-content" className="sr-only">
              Pular para o conteúdo principal
            </a>
            <Sidebar />
            <div className={styles.workspace}>
              <Topbar
                session={session}
                profileLabelOverride={profileLabel}
                onOpenSearch={openSearch}
              />
              <ActivityProgressBar />
              <main id="main-content" tabIndex={-1} className={styles.scroll}>
                <div
                  className={styles.page}
                  data-page-width={isOverview ? "overview" : isNarrow ? "narrow" : "wide"}
                >
                  <Outlet />
                </div>
              </main>
            </div>
            <QuickSearchPalette open={searchOpen} onClose={closeSearch} />
          </div>
        </DialogProvider>
      </ToastProvider>
    </BackendProvider>
  );
}
