import { Navigate, createBrowserRouter, type RouteObject } from "react-router-dom";
import { AppShell } from "../layouts/AppShell";
import { ConflictsPage } from "../features/conflicts/ConflictsPage";
import { GameDetailPage } from "../features/games/GameDetailPage";
import { GamesPage } from "../features/games/GamesPage";
import { IntegrationsPage } from "../features/integrations/IntegrationsPage";
import { OverviewPage } from "../features/overview/OverviewPage";
import { PcSyncPage } from "../features/pc-sync/PcSyncPage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { StoragePage } from "../features/storage/StoragePage";

/**
 * Rotas ↔ frames do Figma (file ErLKUiRggvPIDUJjZeUaYu). Navegação conforme interações do protótipo.
 */
export const routes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/overview" replace /> },
      { path: "overview", element: <OverviewPage variant="default" /> }, // 2:75
      { path: "overview/offline", element: <OverviewPage variant="offline" />, handle: { session: "offline" } }, // 2:1761
      { path: "overview/expired", element: <OverviewPage variant="expired" />, handle: { session: "expired" } }, // 2:1943
      { path: "connect", element: <Navigate to="/integrations" replace /> },
      { path: "connect/connected", element: <Navigate to="/integrations" replace /> },
      { path: "connect/connecting", element: <Navigate to="/integrations" replace /> },
      { path: "games", element: <GamesPage variant="cards" /> }, // 2:233
      { path: "games/table", element: <GamesPage variant="table" /> }, // 2:865
      { path: "games/platform-pc", element: <GamesPage variant="platform-pc" /> }, // 2:4372
      { path: "games/favorites", element: <GamesPage variant="favorites" /> }, // 2:4504
      { path: "games/today", element: <GamesPage variant="today" /> }, // 2:4635
      { path: "games/local/:slug", element: <GameDetailPage localOnly /> },
      { path: "games/:slug", element: <GameDetailPage /> }, // 2:786, 2:3979, 2:4110, 2:4241
      { path: "conflicts", element: <ConflictsPage variant="default" /> }, // 2:312
      { path: "conflicts/restore-blocked", element: <ConflictsPage variant="restore-blocked" /> }, // 2:2125
      { path: "pc-sync", element: <PcSyncPage /> }, // 2:391
      { path: "switch-sync", element: <Navigate to="/pc-sync?expand=recomps" replace /> },
      { path: "steam-srm", element: <Navigate to="/pc-sync" replace /> },
      { path: "steam-srm/closed", element: <Navigate to="/pc-sync" replace /> },
      { path: "integrations", element: <IntegrationsPage /> }, // 2:549
      { path: "storage", element: <StoragePage /> }, // 2:628
      { path: "settings", element: <SettingsPage variant="default" /> }, // 2:707
      { path: "settings/read-only", element: <SettingsPage variant="read-only" />, handle: { profileLabel: "Rafa Lima  ·  Somente leitura" } }, // 2:2478
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
