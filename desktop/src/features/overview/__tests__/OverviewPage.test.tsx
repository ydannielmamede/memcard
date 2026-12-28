import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UiPrefsProvider } from "../../../app/providers/UiPrefs";
import { routes } from "../../../app/router";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return render(
    <UiPrefsProvider>
      <RouterProvider router={router} />
    </UiPrefsProvider>,
  );
}

describe("OverviewPage & Shell", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.dataset.theme = "dark";
    document.documentElement.dataset.compact = "false";
  });

  it("renders default overview KPI cards, conflict banner, recent activity, and links", () => {
    renderAt("/overview");

    expect(screen.getByRole("heading", { level: 1, name: "Visão geral" })).toBeInTheDocument();
    expect(screen.getAllByText("Jogos").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("128")).toBeInTheDocument();
    expect(screen.getByText("1.904")).toBeInTheDocument();
    expect(screen.getByText("62 GB")).toBeInTheDocument();
    expect(screen.getByText("2 jogos precisam da sua decisão")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Resolver" })).toHaveAttribute("href", "/conflicts");
    expect(screen.getByRole("heading", { level: 2, name: "Atividade recente" })).toBeInTheDocument();
    expect(screen.getByText("Hades II")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.getByText("Metroid Dread")).toBeInTheDocument();

    expect(screen.getByRole("link", { name: "Modo offline" })).toHaveAttribute("href", "/overview/offline");
    expect(screen.getByRole("link", { name: "Sessão expirada" })).toHaveAttribute("href", "/overview/expired");
    expect(screen.getByText("Conectado")).toBeInTheDocument();
  });

  it("opens scan confirmation dialog (2:2810) when clicking Verificar agora in default state", async () => {
    const user = userEvent.setup();
    renderAt("/overview");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2810");
  });

  it("renders offline variant with exact topbar copy, banner, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/offline");

    expect(screen.getByText("Desconectado")).toBeInTheDocument();
    expect(screen.getByText("△ Modo offline · Mostrando dados de há 12 min")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Testar conexão · No servidor" })).toHaveAttribute("href", "/connect");

    expect(screen.queryByRole("link", { name: "Modo offline" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sessão expirada" })).toHaveAttribute("href", "/overview/expired");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("renders expired variant with exact topbar copy, banner, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/expired");

    expect(screen.getAllByText("Sessão expirada").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("link", { name: "Reconectar · No servidor" })).toHaveAttribute("href", "/connect");
    expect(screen.getByRole("link", { name: "Modo offline" })).toHaveAttribute("href", "/overview/offline");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("toggles theme and compact window preferences via Settings controls", async () => {
    const user = userEvent.setup();
    renderAt("/settings");

    await user.click(screen.getByRole("button", { name: "Claro" }));
    expect(document.documentElement.dataset.theme).toBe("light");

    const compactSwitch = screen.getByRole("switch", { name: "Layout compacto" });
    await user.click(compactSwitch);
    expect(document.documentElement.dataset.compact).toBe("true");
    expect(compactSwitch).toHaveAttribute("aria-checked", "true");
  });
});

describe("OverviewPage (live Tauri)", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.dataset.theme = "dark";
    document.documentElement.dataset.compact = "false";
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
  });

  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    invokeMock.mockReset();
  });

  function setupTauriOverviewMock(opts: {
    openConflicts: number;
    conflicts?: Array<{ id: number; gameId: number; gameName: string; platform: string; status: string }>;
    games: Array<{
      id: number;
      name: string;
      platform: string;
      openConflicts: number;
      versionsCount: number;
      lastModified: string;
      hasCover?: boolean;
      latestVersionId?: number | null;
      latestFilename?: string | null;
      latestRelativePath?: string | null;
      latestSize?: number | null;
      latestSha256?: string | null;
      latestDevice?: string | null;
    }>;
    comparisons: Array<{
      gameId: number;
      state: string;
      label: string;
      description: string;
      local: { exists: boolean; source: string; modifiedAt: string | null; size: number | null; sha256: string | null };
      server: { exists: boolean; device: string | null; modifiedAt: string | null; size: number | null; sha256: string | null };
    }>;
    switchAgent?: Record<string, unknown> | null;
  }) {
    invokeMock.mockImplementation(async (cmd: string) => {
      if (cmd === "app_get_status") {
        return {
          appVersion: "0.4.0",
          dataDir: "/tmp/d",
          logPath: "/tmp/d/l",
          dbPath: "/tmp/d/db",
          keyring: { available: true, backend: "secret-service", message: "OK" },
          server: {
            baseUrl: "https://memcard.home.arpa",
            credentialRef: "memcard-server-token",
            allowInsecureLocalHttp: false,
            apiVersion: "memcard-v1",
            userName: "Admin",
            userRole: "admin",
            scopes: ["admin"],
            allowRestore: true,
            status: "connected",
          },
          hasCachedOverview: true,
          pcAgentInstalled: true,
          srmDetected: false,
          retroarchDetected: false,
          webdavConfigured: true,
        };
      }
      if (cmd === "settings_get") {
        return { theme: "dark", compact: false, allowInsecureLocalHttp: false, autoCheckUpdates: false };
      }
      if (cmd === "automations_list") return [];
      if (cmd === "pc_agent_status") {
        return { installed: true, games: [{ name: "Hades II", path: "/saves/hades2" }], wrappedCount: 1 };
      }
      if (cmd === "switch_agent_status") return opts.switchAgent ?? null;
      if (cmd === "srm_detect") {
        return { steamRoots: [], srmUserDataDirs: [], srmConfigExists: false, srmRunning: false, shortcutsFiles: [] };
      }
      if (cmd === "webdav_get_profile") {
        return { baseUrl: "https://memcard.home.arpa/dav", username: "admin", status: "connected" };
      }
      if (cmd === "operations_list") return [];
      if (cmd === "server_fetch_me") {
        return {
          apiVersion: "memcard-v1",
          authType: "token",
          userName: "Admin",
          userRole: "admin",
          scopes: ["admin"],
          allowRestore: true,
          tokenPrefix: "mc_",
        };
      }
      if (cmd === "server_get_overview") {
        return {
          gamesCount: 42,
          versionsCount: 310,
          openConflicts: opts.openConflicts,
          savesBytes: 1024 * 1024 * 512,
          apiVersion: "memcard-v1",
          dbOk: true,
          scannerAlive: true,
          agentsOnline: 1,
          agentsTotal: 1,
          pendingJobs: 0,
          diskFreeBytes: 1024 * 1024 * 1024 * 50,
          webdavHealth: "ok",
          fromCache: false,
          fetchedAt: "2026-12-26T15:00:00Z",
        };
      }
      if (cmd === "server_list_games") {
        return { games: opts.games, total: opts.games.length, page: 1, perPage: 6 };
      }
      if (cmd === "server_list_conflicts") {
        return { conflicts: opts.conflicts ?? [], total: (opts.conflicts ?? []).length };
      }
      if (cmd === "games_local_sync_statuses") {
        return opts.comparisons;
      }
      if (cmd === "pc_agent_force_pull") {
        return { id: "op-1", kind: "pc_pull", status: "succeeded", message: "Save atualizado." };
      }
      if (cmd === "pc_agent_run_sync") {
        return { id: "op-pc", kind: "pc_agent_sync", status: "completed", message: "OK" };
      }
      if (cmd === "switch_agent_run_sync") {
        return { id: "op-sw", kind: "switch_agent_sync", status: "completed", message: "OK" };
      }
      if (cmd === "server_get_game_media") return null;
      return null;
    });
  }

  it("renders calm readiness state with clickable KPIs and collapsed server diagnostics", async () => {
    setupTauriOverviewMock({
      openConflicts: 0,
      games: [
        {
          id: 1,
          name: "Stardew Valley",
          platform: "pc",
          openConflicts: 0,
          versionsCount: 5,
          lastModified: "2026-12-26T14:50:00Z",
          latestDevice: "Deck",
        },
      ],
      comparisons: [
        {
          gameId: 1,
          state: "synced",
          label: "Sincronizado",
          description: "Local e servidor estão idênticos.",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
          server: { exists: true, device: "Deck", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
        },
      ],
    });

    renderAt("/overview");

    expect(await screen.findByText("Local e servidor sincronizados")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Atenção necessária" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Jogos.*42/i })).toHaveAttribute("href", "/games");
    expect(screen.getByRole("link", { name: /Conflitos.*0/i })).toHaveAttribute("href", "/conflicts");
    expect(screen.getByRole("link", { name: /Armazenamento.*512\.0 MB/i })).toHaveAttribute(
      "href",
      "/storage",
    );

    const diagSummary = screen.getByText("Diagnóstico do servidor");
    expect(diagSummary.closest("details")).not.toHaveAttribute("open");
  });

  it("renders AttentionBanner with real game names and requires confirmation before overwriting local save", async () => {
    const user = userEvent.setup();
    setupTauriOverviewMock({
      openConflicts: 1,
      conflicts: [
        { id: 77, gameId: 2, gameName: "Celeste", platform: "pc", status: "open" },
      ],
      games: [
        {
          id: 2,
          name: "Celeste",
          platform: "pc",
          openConflicts: 1,
          versionsCount: 4,
          lastModified: "2026-12-26T14:40:00Z",
        },
        {
          id: 3,
          name: "Hades II",
          platform: "pc",
          openConflicts: 0,
          versionsCount: 8,
          lastModified: "2026-12-26T14:55:00Z",
          latestDevice: "Notebook",
        },
      ],
      comparisons: [
        {
          gameId: 2,
          state: "diverged",
          label: "Conflito aberto",
          description: "Local e servidor divergiram.",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:30:00Z", size: 2048, sha256: "aaa" },
          server: { exists: true, device: "Notebook", modifiedAt: "2026-12-26T14:40:00Z", size: 2048, sha256: "bbb" },
        },
        {
          gameId: 3,
          state: "server_ahead",
          label: "Novo no servidor",
          description: "Servidor está mais recente.",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:00:00Z", size: 4096, sha256: "111" },
          server: { exists: true, device: "Notebook", modifiedAt: "2026-12-26T14:55:00Z", size: 4200, sha256: "222" },
        },
      ],
    });

    renderAt("/overview");

    const banner = await screen.findByRole("region", { name: "Atenção necessária" });
    await waitFor(() => {
      expect(banner).toHaveTextContent("1 conflito (local × servidor) em Celeste");
      expect(banner).toHaveTextContent("1 pendente (Hades II)");
    });

    const pullBtn = await screen.findByRole("button", { name: "Baixar" });
    await user.click(pullBtn);

    expect(
      screen.getByRole("region", { name: "Confirmar download de Hades II" }),
    ).toBeInTheDocument();
    expect(invokeMock).not.toHaveBeenCalledWith("pc_agent_force_pull", expect.anything());

    await user.click(screen.getByRole("button", { name: "Confirmar download" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_force_pull", { gameName: "Hades II" });
    });
  });

  it("Sincronizar agora skips unconfigured bundled switchAgent and only syncs pcAgent", async () => {
    const user = userEvent.setup();
    setupTauriOverviewMock({
      openConflicts: 0,
      games: [
        {
          id: 1,
          name: "Stardew Valley",
          platform: "pc",
          openConflicts: 0,
          versionsCount: 5,
          lastModified: "2026-12-26T14:50:00Z",
        },
      ],
      comparisons: [
        {
          gameId: 1,
          state: "synced",
          label: "Sincronizado",
          description: "Local e servidor estão idênticos.",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
          server: { exists: true, device: "Deck", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
        },
      ],
      switchAgent: {
        installed: true,
        configExists: false,
        rcloneRemoteConfigured: false,
        games: [],
        wrappedCount: 0,
      },
    });

    renderAt("/overview");

    const syncBtn = await screen.findByRole("button", { name: "Sincronizar agora" });
    await user.click(syncBtn);

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_run_sync", { gameName: undefined });
    });
    expect(invokeMock).not.toHaveBeenCalledWith("switch_agent_run_sync", expect.anything());
    expect((await screen.findAllByText("Sincronização local concluída.")).length).toBeGreaterThan(0);
  });

  it("Sincronizar agora syncs both pcAgent and switchAgent when switchAgent is configured", async () => {
    const user = userEvent.setup();
    setupTauriOverviewMock({
      openConflicts: 0,
      games: [
        {
          id: 1,
          name: "Stardew Valley",
          platform: "pc",
          openConflicts: 0,
          versionsCount: 5,
          lastModified: "2026-12-26T14:50:00Z",
        },
      ],
      comparisons: [
        {
          gameId: 1,
          state: "synced",
          label: "Sincronizado",
          description: "Local e servidor estão idênticos.",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
          server: { exists: true, device: "Deck", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
        },
      ],
      switchAgent: {
        installed: true,
        configExists: true,
        rcloneRemoteConfigured: true,
        games: [],
        wrappedCount: 0,
      },
    });

    renderAt("/overview");

    const syncBtn = await screen.findByRole("button", { name: "Sincronizar agora" });
    await user.click(syncBtn);

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_run_sync", { gameName: undefined });
      expect(invokeMock).toHaveBeenCalledWith("switch_agent_run_sync", {
        gameName: undefined,
        mode: undefined,
      });
    });
  });
});
