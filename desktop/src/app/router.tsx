import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, createBrowserRouter, type RouteObject } from "react-router-dom";
import { AppShell } from "../layouts/AppShell";

const ConflictsPage = lazy(() =>
  import("../features/conflicts/ConflictsPage").then((m) => ({ default: m.ConflictsPage })),
);
const GameDetailPage = lazy(() =>
  import("../features/games/GameDetailPage").then((m) => ({ default: m.GameDetailPage })),
);
const GamesPage = lazy(() =>
  import("../features/games/GamesPage").then((m) => ({ default: m.GamesPage })),
);
const IntegrationsPage = lazy(() =>
  import("../features/integrations/IntegrationsPage").then((m) => ({ default: m.IntegrationsPage })),
);
const OverviewPage = lazy(() =>
  import("../features/overview/OverviewPage").then((m) => ({ default: m.OverviewPage })),
);
const PcSyncPage = lazy(() =>
  import("../features/pc-sync/PcSyncPage").then((m) => ({ default: m.PcSyncPage })),
);
const SettingsPage = lazy(() =>
  import("../features/settings/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);
const StoragePage = lazy(() =>
  import("../features/storage/StoragePage").then((m) => ({ default: m.StoragePage })),
);

function LazyRoute({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <div
          role="status"
          aria-live="polite"
          style={{ padding: "24px 0", color: "var(--text-secondary)", fontSize: 13 }}
        >
          Carregando…
        </div>
      }
    >
      {children}
    </Suspense>
  );
}

/**
 * Rotas com code splitting via React.lazy (chunks leves sob demanda).
 */
export const routes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/overview" replace /> },
      { path: "overview", element: <LazyRoute><OverviewPage variant="default" /></LazyRoute> },
      { path: "overview/offline", element: <LazyRoute><OverviewPage variant="offline" /></LazyRoute>, handle: { session: "offline" } },
      { path: "overview/expired", element: <LazyRoute><OverviewPage variant="expired" /></LazyRoute>, handle: { session: "expired" } },
      { path: "connect", element: <Navigate to="/integrations" replace /> },
      { path: "connect/connected", element: <Navigate to="/integrations" replace /> },
      { path: "connect/connecting", element: <Navigate to="/integrations" replace /> },
      { path: "games", element: <LazyRoute><GamesPage variant="cards" /></LazyRoute> },
      { path: "games/table", element: <LazyRoute><GamesPage variant="table" /></LazyRoute> },
      { path: "games/platform-pc", element: <LazyRoute><GamesPage variant="platform-pc" /></LazyRoute> },
      { path: "games/favorites", element: <LazyRoute><GamesPage variant="favorites" /></LazyRoute> },
      { path: "games/today", element: <LazyRoute><GamesPage variant="today" /></LazyRoute> },
      { path: "games/local/:slug", element: <LazyRoute><GameDetailPage localOnly /></LazyRoute> },
      { path: "games/:slug", element: <LazyRoute><GameDetailPage /></LazyRoute> },
      { path: "conflicts", element: <LazyRoute><ConflictsPage variant="default" /></LazyRoute> },
      { path: "conflicts/restore-blocked", element: <LazyRoute><ConflictsPage variant="restore-blocked" /></LazyRoute> },
      { path: "pc-sync", element: <LazyRoute><PcSyncPage /></LazyRoute> },
      { path: "switch-sync", element: <Navigate to="/pc-sync?expand=recomps" replace /> },
      { path: "steam-srm", element: <Navigate to="/pc-sync" replace /> },
      { path: "steam-srm/closed", element: <Navigate to="/pc-sync" replace /> },
      { path: "integrations", element: <LazyRoute><IntegrationsPage /></LazyRoute> },
      { path: "storage", element: <LazyRoute><StoragePage /></LazyRoute> },
      { path: "settings", element: <LazyRoute><SettingsPage variant="default" /></LazyRoute> },
      { path: "settings/read-only", element: <LazyRoute><SettingsPage variant="read-only" /></LazyRoute>, handle: { profileLabel: "Somente leitura" } },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
