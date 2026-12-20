import { Outlet, useMatches } from "react-router-dom";
import { BackendProvider } from "../app/providers/BackendContext";
import { DialogProvider } from "../app/providers/Dialogs";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import type { SessionState } from "./topbarStates";
import styles from "./AppShell.module.css";

export type RouteHandle = { session?: SessionState; profileLabel?: string };

/** Estrutura da janela (Figma "Navegação principal" 256px + "Área de trabalho"). */
export function AppShell() {
  const matches = useMatches();
  const handles = [...matches].reverse().map((m) => m.handle as RouteHandle | undefined);
  const session = handles.map((h) => h?.session).find(Boolean) ?? "connected";
  const profileLabel = handles.map((h) => h?.profileLabel).find(Boolean);
  return (
    <BackendProvider>
      <DialogProvider>
        <div className={styles.window}>
          <Sidebar />
          <div className={styles.workspace}>
            <Topbar session={session} profileLabelOverride={profileLabel} />
            <main className={styles.scroll}>
              <div className={styles.page}>
                <Outlet />
              </div>
            </main>
          </div>
        </div>
      </DialogProvider>
    </BackendProvider>
  );
}
