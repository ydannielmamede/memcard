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

  it("renders default overview KPI cards, conflict banner, recent activity, and links", async () => {
    renderAt("/overview");

    expect(await screen.findByRole("heading", { level: 1, name: "Visão geral" })).toBeInTheDocument();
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

    await user.click(await screen.findByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2810");
  });

  it("renders offline variant with exact topbar copy, banner, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/offline");

    expect(await screen.findByText("△ Modo offline · Mostrando dados de há 12 min")).toBeInTheDocument();
    expect(screen.getByText("Desconectado")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Testar conexão · No servidor" })).toHaveAttribute("href", "/connect");

    expect(screen.queryByRole("link", { name: "Modo offline" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sessão expirada" })).toHaveAttribute("href", "/overview/expired");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("renders expired variant with exact topbar copy, banner, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/expired");

    expect(await screen.findByRole("link", { name: "Reconectar · No servidor" })).toHaveAttribute("href", "/connect");
    expect(screen.getAllByText("Sessão expirada").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("link", { name: "Modo offline" })).toHaveAttribute("href", "/overview/offline");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("toggles theme and compact window preferences via Settings controls", async () => {
    const user = userEvent.setup();
    renderAt("/settings");

    await user.click(await screen.findByRole("button", { name: "Claro" }));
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
      recommendedAction?: string;
      label?: string;
      description?: string;
      confidence?: string;
      local: { exists: boolean; source: string; modifiedAt: string | null; size: number | null; sha256: string | null } | null;
      server: { exists: boolean; device: string | null; modifiedAt: string | null; size: number | null; sha256: string | null } | null;
    }>;
    switchAgent?: Record<string, unknown> | null;
    pcAgentError?: string | null;
    fromCache?: boolean;
    localDeviceName?: string | null;
    failedFeed?: string;
  }) {
    invokeMock.mockImplementation(async (cmd: string) => {
      if (opts.failedFeed === cmd) throw new Error("indisponível");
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
          steamDetected: false,
          retroarchDetected: false,
          webdavConfigured: true,
        };
      }
      if (cmd === "settings_get") {
        return { theme: "dark", compact: false, allowInsecureLocalHttp: false, autoCheckUpdates: false };
      }
      if (cmd === "automations_list") return [];
      if (cmd === "pc_agent_status") {
        return {
          installed: true,
          configExists: true,
          games: [{ name: "Hades II", path: "/saves/hades2" }],
          wrappedCount: 1,
          localDeviceName: opts.localDeviceName ?? "Desktop-Daniel",
          lastError: opts.pcAgentError ?? null,
        };
      }
      if (cmd === "switch_agent_status") return opts.switchAgent ?? null;
      if (cmd === "steam_detect") {
        return { steamRoots: [], shortcutsFiles: [] };
      }
      if (cmd === "webdav_get_profile") {
        return { baseUrl: "https://memcard.home.arpa/dav", username: "admin", status: "connected" };
      }
      if (cmd === "operations_list") return [];
      if (cmd === "server_fetch_me") {
        if (opts.fromCache) throw new Error("network error");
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
          fromCache: Boolean(opts.fromCache),
          fetchedAt: "2026-12-26T15:00:00Z",
        };
      }
      if (cmd === "server_list_games") {
        return {
          games: opts.games,
          total: opts.games.length,
          page: 1,
          numPages: 1,
          fromCache: Boolean(opts.fromCache),
          fetchedAt: "2026-12-26T15:00:00Z",
        };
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

  it.each(["server_list_games", "server_list_conflicts", "games_local_sync_statuses"])(
    "does not claim sync when %s fails",
    async (failedFeed) => {
      setupTauriOverviewMock({
        openConflicts: 0,
        games: [{ id: 1, name: "Hades II", platform: "PC", openConflicts: 0, versionsCount: 1, lastModified: "2026-12-26T14:55:00Z" }],
        comparisons: [],
        failedFeed,
      });
      renderAt("/overview");
      await waitFor(() => expect(invokeMock.mock.calls.some(([cmd]) => cmd === failedFeed)).toBe(true));
      expect(await screen.findByText("Verificação incompleta")).toBeInTheDocument();
      expect(screen.queryByText("Tudo em dia neste PC")).not.toBeInTheDocument();
    },
  );

  it("renders calm unified readiness block, discreet SyncOriginBadge, plain-text versions count, and no Atualizar button", async () => {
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
          latestSize: 128 * 1024,
          latestDevice: "Deck",
        },
        {
          id: 2,
          name: "Pokémon Emerald",
          platform: "GBA",
          openConflicts: 0,
          versionsCount: 1,
          lastModified: "2026-12-25T14:50:00Z",
          latestSize: 32 * 1024,
          latestDevice: "Android",
        },
      ],
      comparisons: [
        {
          gameId: 1,
          state: "synced",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
          server: { exists: true, device: "Deck", modifiedAt: "2026-12-26T14:50:00Z", size: 4096, sha256: "abc" },
        },
        {
          gameId: 2,
          state: "server_only",
          local: null,
          server: { exists: true, device: "Android", modifiedAt: "2026-12-25T14:50:00Z", size: 32768, sha256: "def" },
        },
      ],
    });

    renderAt("/overview");

    // server_only does NOT prevent "Tudo em dia neste PC"
    expect(await screen.findByText("Tudo em dia neste PC")).toBeInTheDocument();
    expect(screen.getByText("Veja se seus saves estão em dia")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Atualizar/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Precisa de atenção" })).not.toBeInTheDocument();

    // Discreet check badge keeps accessible name and hover tooltip
    const check = await screen.findByRole("img", { name: "Sincronizado" });
    expect(check).toHaveAttribute("title", "Sincronizado");

    // Versões guardadas is plain text (NO link!), Armazenamento links to /storage
    const versionsEl = screen.getByText("310 versões guardadas");
    expect(versionsEl.closest("a")).toBeNull();
    expect(screen.getByRole("link", { name: /Armazenamento: 512 MB/i })).toHaveAttribute(
      "href",
      "/storage",
    );

    const diagSummary = screen.getByText("Diagnóstico do servidor");
    expect(diagSummary.closest("details")).not.toHaveAttribute("open");
  });

  it("shows '1 jogo sem verificação neste PC' and distinguishes Ver detalhes vs Configurar pasta…", async () => {
    setupTauriOverviewMock({
      openConflicts: 0,
      games: [
        {
          id: 10,
          name: "Vampire Survivors",
          platform: "PC",
          openConflicts: 0,
          versionsCount: 2,
          lastModified: "2026-12-29T00:57:00Z",
          latestSize: 128 * 1024,
          latestDevice: "Desktop-Daniel",
        },
        {
          id: 11,
          name: "Hollow Knight",
          platform: "PC",
          openConflicts: 0,
          versionsCount: 3,
          lastModified: "2026-12-28T21:15:00Z",
          latestSize: 64 * 1024,
          latestDevice: "Desktop-Daniel",
        },
      ],
      comparisons: [
        {
          gameId: 10,
          state: "unverified",
          recommendedAction: "view_details",
          confidence: "agent_only",
          local: { exists: false, source: "pc_agent", modifiedAt: null, size: null, sha256: null },
          server: null,
        },
        {
          gameId: 11,
          state: "unverified",
          recommendedAction: "configure_path",
          confidence: "missing_path",
          local: { exists: false, source: "pc_agent", modifiedAt: null, size: null, sha256: null },
          server: null,
        },
      ],
    });

    renderAt("/overview");

    expect(await screen.findByText("2 jogos sem verificação neste PC")).toBeInTheDocument();
    expect(screen.queryByText("Tudo em dia neste PC")).not.toBeInTheDocument();
    const attention = screen.getByRole("region", { name: "Precisa de atenção" });
    expect(attention).toHaveTextContent("Vampire Survivors");
    expect(attention).toHaveTextContent("Hollow Knight");
    expect(screen.getByRole("link", { name: "Ver detalhes" })).toHaveAttribute("href", "/games/10");
    expect(screen.getByRole("link", { name: "Configurar pasta…" })).toHaveAttribute("href", "/games/11");
  });

  it("shows agent errors directly in the top block and never claims synced while offline/cache", async () => {
    setupTauriOverviewMock({
      openConflicts: 0,
      fromCache: true,
      pcAgentError: "Falha de autenticação WebDAV",
      games: [
        {
          id: 1,
          name: "Hades II",
          platform: "PC",
          openConflicts: 0,
          versionsCount: 3,
          lastModified: "2026-12-29T01:00:00Z",
        },
      ],
      comparisons: [
        {
          gameId: 1,
          state: "synced",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-29T01:00:00Z", size: 1024, sha256: "abc" },
          server: null,
        },
      ],
    });

    renderAt("/overview");

    expect(await screen.findByText("Sem conexão com o servidor")).toBeInTheDocument();
    expect(screen.queryByText("Tudo em dia neste PC")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Falha de autenticação WebDAV");
    expect(screen.getByRole("link", { name: "Abrir Este PC" })).toHaveAttribute("href", "/pc-sync");
  });

  it("evaluates games beyond top 6, deduplicates Atividade recente up to 6, and collapses excess with Mostrar mais (N)", async () => {
    const user = userEvent.setup();
    const games = Array.from({ length: 12 }, (_, idx) => ({
      id: idx + 1,
      name: `Jogo ${idx + 1}`,
      platform: "PC",
      openConflicts: idx === 0 ? 1 : 0,
      versionsCount: 1,
      lastModified: "2026-12-29T01:00:00Z",
    }));
    const comparisons = games.map((g, idx) => ({
      gameId: g.id,
      state: idx === 0 ? "diverged" : idx < 5 ? "local_ahead" : "synced",
      recommendedAction: idx === 0 ? "resolve_conflict" : idx < 5 ? "push" : "none",
      local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-29T01:00:00Z", size: 1024, sha256: "x" },
      server: null,
    }));

    setupTauriOverviewMock({
      openConflicts: 1,
      conflicts: [{ id: 1, gameId: 1, gameName: "Jogo 1", platform: "PC", status: "open" }],
      games,
      comparisons,
    });

    renderAt("/overview");

    expect(await screen.findByText("1 conflito e 4 pendentes neste PC")).toBeInTheDocument();
    const attention = screen.getByRole("region", { name: "Precisa de atenção" });
    expect(attention).toHaveTextContent("5 itens");

    const showMore = screen.getByRole("button", { name: "Mostrar mais (1)" });
    await user.click(showMore);
    expect(screen.getByRole("button", { name: "Mostrar menos" })).toBeInTheDocument();

    // Atividade recente must be deduplicated (no Jogo 1..5) and filled to 6 games (Jogo 6..11)
    const recent = screen.getByRole("region", { name: "Atividade recente" });
    expect(recent).not.toHaveTextContent("Jogo 1\n");
    expect(recent).toHaveTextContent("Jogo 6");
    expect(recent).toHaveTextContent("Jogo 11");
  });

  it("requires inline confirmation before overwriting local save on Baixar", async () => {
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
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:30:00Z", size: 2048, sha256: "aaa" },
          server: { exists: true, device: "Notebook", modifiedAt: "2026-12-26T14:40:00Z", size: 2048, sha256: "bbb" },
        },
        {
          gameId: 3,
          state: "server_ahead",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-26T14:00:00Z", size: 4096, sha256: "111" },
          server: { exists: true, device: "Notebook", modifiedAt: "2026-12-26T14:55:00Z", size: 4200, sha256: "222" },
        },
      ],
    });

    renderAt("/overview");

    const pullBtn = await screen.findByRole("button", { name: "Baixar" });
    await user.click(pullBtn);

    expect(
      screen.getByRole("region", { name: "Confirmar download de Hades II" }),
    ).toBeInTheDocument();
    expect(invokeMock).not.toHaveBeenCalledWith("pc_agent_force_pull", expect.anything());

    await user.click(screen.getByRole("button", { name: "Confirmar download" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_run_sync", { gameName: "Hades II" });
      expect(invokeMock).not.toHaveBeenCalledWith("pc_agent_force_pull", expect.anything());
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

  it("triggers silent status check on F5 without running sync", async () => {
    const user = userEvent.setup();
    setupTauriOverviewMock({
      openConflicts: 0,
      games: [
        {
          id: 1,
          name: "Hades II",
          platform: "PC",
          openConflicts: 0,
          versionsCount: 1,
          lastModified: "2026-12-29T01:00:00Z",
        },
      ],
      comparisons: [
        {
          gameId: 1,
          state: "synced",
          local: { exists: true, source: "pc_agent", modifiedAt: "2026-12-29T01:00:00Z", size: 1024, sha256: "a" },
          server: null,
        },
      ],
    });

    renderAt("/overview");
    await screen.findByText("Tudo em dia neste PC");
    invokeMock.mockClear();

    await user.keyboard("{F5}");
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("games_local_sync_statuses", expect.anything());
    });
    expect(invokeMock).not.toHaveBeenCalledWith("pc_agent_run_sync", expect.anything());
    expect(invokeMock).not.toHaveBeenCalledWith("switch_agent_run_sync", expect.anything());
  });

  it("handles local-only divergence without linking to empty /conflicts and reflects it in readiness card", async () => {
    setupTauriOverviewMock({
      openConflicts: 0,
      games: [
        {
          id: 20,
          name: "Mother 3",
          platform: "GBA",
          openConflicts: 0,
          versionsCount: 3,
          lastModified: "2026-12-28T11:37:00Z",
          latestSize: 452 * 1024,
        },
        {
          id: 21,
          name: "Vampire Survivors",
          platform: "PC",
          openConflicts: 0,
          versionsCount: 2,
          lastModified: "2026-12-29T00:57:00Z",
          latestSize: 16 * 1024,
        },
      ],
      comparisons: [
        {
          gameId: 20,
          state: "diverged",
          recommendedAction: "resolve_conflict",
          confidence: "exact_hash",
          local: { exists: true, source: "retroarch", modifiedAt: "2026-12-28T11:37:00Z", size: 452 * 1024, sha256: "aaa" },
          server: { exists: true, device: "Desktop-Daniel", modifiedAt: "2026-12-28T11:37:00Z", size: 452 * 1024, sha256: "bbb" },
        },
        {
          gameId: 21,
          state: "unverified",
          recommendedAction: "view_details",
          confidence: "agent_only",
          local: { exists: false, source: "pc_agent", modifiedAt: null, size: null, sha256: null },
          server: null,
        },
      ],
    });

    renderAt("/overview");

    expect(
      await screen.findByText("1 divergência local e 1 sem verificação neste PC"),
    ).toBeInTheDocument();
    const attention = screen.getByRole("region", { name: "Precisa de atenção" });
    expect(attention).toHaveTextContent("Divergência local");
    expect(attention).not.toHaveTextContent("Conflito aberto");
    expect(screen.getByRole("link", { name: "Comparar" })).toHaveAttribute("href", "/games/20");
    const linksToConflicts = screen
      .queryAllByRole("link")
      .filter((el) => el.getAttribute("href") === "/conflicts");
    // Apenas o item da sidebar deve apontar para /conflicts; nenhum CTA da Visão geral.
    const mainEl = document.querySelector("main") ?? document.body;
    expect(linksToConflicts.filter((el) => mainEl.contains(el))).toHaveLength(0);
  });
});
