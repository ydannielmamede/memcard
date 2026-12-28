import { Outlet, useLocation, useMatches } from "react-router-dom";
import { BackendProvider } from "../app/providers/BackendContext";
import { DialogProvider } from "../app/providers/Dialogs";
import { ToastProvider } from "../app/providers/Toast";
import { ActivityProgressBar } from "../components/ui/ActivityProgressBar";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import type { SessionState } from "./topbarStates";
import styles from "./AppShell.module.css";

export type RouteHandle = { session?: SessionState; profileLabel?: string };

const NARROW_ROUTE_PREFIXES = ["/integrations", "/connect", "/settings"];

/** Estrutura da janela (Sidebar + Topbar + conteúdo centralizado com largura fluida). */
export function AppShell() {
  const matches = useMatches();
  const location = useLocation();
  const handles = [...matches].reverse().map((m) => m.handle as RouteHandle | undefined);
  const session = handles.map((h) => h?.session).find(Boolean) ?? "connected";
  const profileLabel = handles.map((h) => h?.profileLabel).find(Boolean);
  const isNarrow = NARROW_ROUTE_PREFIXES.some((prefix) => location.pathname.startsWith(prefix));
  return (
    <BackendProvider>
      <ToastProvider>
        <DialogProvider>
          <div className={styles.window}>
            <Sidebar />
            <div className={styles.workspace}>
              <Topbar session={session} profileLabelOverride={profileLabel} />
              <ActivityProgressBar />
              <main className={styles.scroll}>
                <div
                  key={location.pathname}
                  className={styles.page}
                  data-page-width={isNarrow ? "narrow" : "wide"}
                >
                  <Outlet />
                </div>
              </main>
            </div>
          </div>
        </DialogProvider>
      </ToastProvider>
    </BackendProvider>
  );
}
