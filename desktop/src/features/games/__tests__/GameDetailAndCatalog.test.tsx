import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BackendProvider } from "../../../app/providers/BackendContext";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { UiPrefsProvider } from "../../../app/providers/UiPrefs";
import { GameDetailPage } from "../GameDetailPage";
import { GamesPage } from "../GamesPage";
import { clearGameMediaCache } from "../components/GameCover";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

function renderWithProviders(initialPath: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <UiPrefsProvider>
        <BackendProvider>
          <DialogProvider>
            <Routes>
              <Route path="/games" element={<GamesPage />} />
              <Route path="/games/local/:slug" element={<GameDetailPage localOnly />} />
              <Route path="/games/:slug" element={<GameDetailPage />} />
            </Routes>
          </DialogProvider>
        </BackendProvider>
      </UiPrefsProvider>
    </MemoryRouter>,
  );
}

describe("Unified Games catalog & per-game sync controls", () => {
  beforeEach(() => {
    clearGameMediaCache();
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    invokeMock.mockReset();
    invokeMock.mockImplementation(async (cmd: string) => {
      switch (cmd) {
        case "app_get_status":
          return {
            appVersion: "0.1.0",
            dataDir: "/tmp/data",
            logPath: "/tmp/data/logs/memcard-desktop.log",
            dbPath: "/tmp/data/memcard.db",
            keyring: { available: true, backend: "secret-service", message: "Cofre pronto." },
            server: {
              baseUrl: "https://memcard.home.arpa",
              credentialRef: "memcard-server-token",
              allowInsecureLocalHttp: false,
              apiVersion: "memcard-v1",
              userName: "Admin Desktop",
              userRole: "admin",
              scopes: ["readonly", "scan", "write", "admin"],
              allowRestore: true,
              status: "connected",
              lastTestedAt: "2026-12-28T01:00:00Z",
              lastSyncedAt: "2026-12-28T01:00:00Z",
            },
            hasCachedOverview: true,
            pcAgentInstalled: true,
            steamDetected: true,
            retroarchDetected: false,
            webdavConfigured: true,
          };
        case "settings_get":
          return { theme: "dark", compact: false, allowInsecureLocalHttp: false };
        case "automations_list":
          return [];
        case "operations_list":
          return [];
        case "steam_detect":
          return { steamRoots: [], shortcutsFiles: [] };
        case "webdav_get_profile":
          return {
            baseUrl: "https://sync.example.test/webdav",
            username: "memcard",
            credentialRef: "webdav-password",
            allowInsecureLocalHttp: false,
            status: "connected",
            lastCheckedAt: null,
            lastMessage: null,
          };
        case "server_fetch_me":
          return {
            apiVersion: "memcard-v1",
            authType: "token",
            userName: "Admin Desktop",
            userRole: "admin",
            scopes: ["readonly", "scan", "write", "admin"],
            allowRestore: true,
            tokenPrefix: "mc_",
          };
        case "server_get_overview":
          return {
            gamesCount: 1,
            versionsCount: 2,
            openConflicts: 0,
            savesBytes: 1024,
            fromCache: false,
            fetchedAt: "2026-12-28T01:00:00Z",
          };
        case "server_list_games":
          return {
            games: [
              {
                id: 7,
                name: "Stardew Valley",
                platform: "PC",
                core: null,
                versionCount: 2,
                openConflicts: 0,
                isFavorite: true,
                lastModified: "2026-12-28T01:00:00Z",
                latestFilename: "stardew.zip",
                latestVersionId: 101,
                latestSize: 1024,
              },
            ],
            page: 1,
            numPages: 1,
            total: 1,
            fromCache: false,
            fetchedAt: "2026-12-28T01:00:00Z",
          };
        case "server_get_game_detail":
          return {
            id: 7,
            name: "Stardew Valley",
            platform: "PC",
            core: null,
            isFavorite: true,
            retentionKeepOverride: null,
            versions: [
              {
                id: 101,
                filename: "stardew.zip",
                relativePath: "pc/Stardew Valley/stardew.zip",
                kind: "pc",
                size: 1024,
                sha256: "a".repeat(64),
                device: "PC",
                modifiedAt: "2026-12-28T01:00:00Z",
                isActive: true,
                isPinned: false,
              },
            ],
            fromCache: false,
            fetchedAt: "2026-12-28T01:00:00Z",
          };
        case "game_local_sync_status":
          return {
            gameId: 7,
            state: "synced",
            confidence: "exact_hash",
            reason: "Hashes coincidem.",
            recommendedAction: "none",
            local: {
              source: "pc_agent",
              exists: true,
              path: "/saves/stardew",
              fileCount: 1,
              totalBytes: 1024,
              modifiedAt: "2026-12-28T01:00:00Z",
              sha256: "a".repeat(64),
              lastSyncedAt: "2026-12-28T01:00:00Z",
              lastSyncedHash: "a".repeat(64),
              lastRemoteZip: "stardew.zip",
            },
            server: {
              latestVersionId: 101,
              filename: "stardew.zip",
              relativePath: "pc/Stardew Valley/stardew.zip",
              totalBytes: 1024,
              modifiedAt: "2026-12-28T01:00:00Z",
              sha256: "a".repeat(64),
              device: "PC",
              kind: "pc",
            },
          };
        case "games_local_sync_statuses":
          return [];
        case "pc_agent_status":
          return {
            installed: true,
            source: "bundled",
            agentVersion: "1.2.7",
            binaryPath: "/home/user/.local/bin/memcard-pc-sync",
            configPath: "/home/user/.config/memcard/pc-sync.json",
            configExists: true,
            python3Available: true,
            ludusaviAvailable: true,
            rcloneAvailable: true,
            systemdAvailable: true,
            watchServiceActive: false,
            steamRunning: true,
            pendingCount: 1,
            wrappedCount: 1,
            games: [
              {
                name: "Stardew Valley",
                enabled: true,
                wrapped: false,
                launcher: "steam",
                path: "/saves/stardew",
                accessible: true,
                wrapperState: "pending_steam_close",
                autoSyncDisabled: false,
                lastSyncAt: "2026-12-28T01:00:00Z",
              },
              {
                name: "Lego Batman",
                enabled: true,
                wrapped: true,
                launcher: "steam",
                isNonSteam: true,
                path: "/saves/lego-batman",
                accessible: true,
                wrapperState: "active",
                autoSyncDisabled: false,
                lastSyncAt: null,
              },
            ],
            recentEvents: [],
            tools: [],
          };
        case "switch_agent_status":
          return null;
        case "pc_agent_set_game_wrapper":
          return {
            operationId: "op-wrapper",
            kind: "pc_agent_wrappers",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "Wrapper atualizado.",
            errorCode: null,
            createdAt: "2026-12-28T01:00:00Z",
            startedAt: "2026-12-28T01:00:00Z",
            finishedAt: "2026-12-28T01:00:01Z",
          };
        case "server_fetch_game_media_sgdb":
        case "server_get_game_media":
          return null;
        case "game_get_prefix":
        case "prefix_list_all":
          return null;
        default:
          return null;
      }
    });
  });

  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  });

  it("GamesPage merges local-only PC games with 'Aguardando 1º save' badge and links to /games/local/:slug", async () => {
    renderWithProviders("/games");

    await waitFor(() => {
      expect(screen.getByRole("link", { name: "Stardew Valley" })).toHaveAttribute(
        "href",
        "/games/7",
      );
    });
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(await screen.findByText("Lego Batman")).toBeInTheDocument();
    expect(screen.getAllByText("Aguardando 1º save").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("link", { name: /Lego Batman/ })).toHaveAttribute(
      "href",
      "/games/local/lego-batman",
    );
  });

  it("filtra a grade e a lista pela origem real e mantém o vínculo com o servidor", async () => {
    const user = userEvent.setup();
    const baseImpl = invokeMock.getMockImplementation()!;
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      const result = await baseImpl(cmd, args);
      if (cmd === "pc_agent_status") {
        result.games[0] = { ...result.games[0], isNonSteam: true, heroicRunner: "legendary" };
      }
      return result;
    });
    renderWithProviders("/games");
    expect(await screen.findByText("PC · Heroic")).toBeInTheDocument();
    expect(screen.getByText("PC · Standalone")).toBeInTheDocument();
    const filter = screen.getByRole("combobox", { name: "Origem do jogo" });
    await user.selectOptions(filter, "Standalone");
    expect(screen.queryByText("Stardew Valley")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Lista" }));
    expect(screen.getByRole("cell", { name: "PC · Standalone" })).toBeInTheDocument();
    await user.selectOptions(filter, "Heroic");
    expect(screen.queryByText("Lego Batman")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Todos" }));
    expect(screen.getByText("Lego Batman")).toBeInTheDocument();
    await user.click(screen.getByText("Stardew Valley"));
    expect(await screen.findByText("Heroic · Epic Games")).toBeInTheDocument();
  });

  it("abre os saves locais e permite repetir a verificação de compatibilidade", async () => {
    const user = userEvent.setup();
    const baseImpl = invokeMock.getMockImplementation()!;
    let attempts = 0;
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "prefix_list_all") {
        if (++attempts === 1) throw new Error("offline");
        return { prefixes: [], bindings: [], protonTools: [], steamRunning: false };
      }
      return baseImpl(cmd, args);
    });
    renderWithProviders("/games/7?tab=pc");
    await user.click(await screen.findByRole("button", { name: "Abrir pasta de saves" }));
    expect(invokeMock).toHaveBeenCalledWith("local_open_save_dir", { path: "/saves/stardew" });
    await user.click(await screen.findByRole("button", { name: "Tentar novamente" }));
    expect(await screen.findByText("Nenhum ambiente detectado")).toBeVisible();
    expect(screen.queryByText("Nenhum ajuste necessário")).not.toBeInTheDocument();
  });

  it("separa o perfil do Switch da instalação de PC com o mesmo título", async () => {
    const baseImpl = invokeMock.getMockImplementation()!;
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "game_local_sync_status") return null;
      const result = await baseImpl(cmd, args);
      if (cmd === "server_get_game_detail") {
        result.platform = "Nintendo Switch";
        result.versions[0].relativePath = "jksv/Stardew Valley/Daniel - 2026-12-28.zip";
      }
      return result;
    });
    renderWithProviders("/games/7?tab=pc");
    expect(await screen.findByRole("button", { name: "Trocar perfil" })).toBeVisible();
    expect(screen.queryByText("Saves neste PC")).not.toBeInTheDocument();
    expect(invokeMock.mock.calls.some(([cmd]) => cmd === "prefix_list_all")).toBe(false);
    expect(screen.queryByText("Ambiente Windows")).not.toBeInTheDocument();
  });

  it("mostra a data e revela o arquivo e o SHA-256 ao expandir a versão", async () => {
    const user = userEvent.setup();
    renderWithProviders("/games/7");
    const summary = (await screen.findByText("Atual")).closest("summary")!;
    const version = summary.closest("details")!;
    expect(summary).toHaveTextContent(/\d{2}:\d{2}/);
    expect(summary).not.toHaveTextContent("stardew.zip");
    expect(version).not.toHaveAttribute("open");
    await user.click(summary);
    expect(version).toHaveAttribute("open");
    expect(version).toHaveTextContent("stardew.zip");
    expect(version).toHaveTextContent("a".repeat(64));
  });

  it("GameDetailPage shows pending Steam close status, Auto sync toggle and HeroMoreMenu test action", async () => {
    const user = userEvent.setup();
    renderWithProviders("/games/7");

    expect(await screen.findByRole("heading", { name: "Stardew Valley" })).toBeInTheDocument();
    expect(await screen.findByText("Pendente fechar Steam")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fechar Steam e aplicar" })).toBeInTheDocument();

    const autoSyncSwitch = screen.getByRole("switch", {
      name: "Sincronização automática",
    });
    expect(autoSyncSwitch).toBeChecked();
    await user.click(autoSyncSwitch);
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_set_game_wrapper", {
        gameName: "Stardew Valley",
        enabled: false,
      });
    });

    await user.click(screen.getByRole("button", { name: "Mais ações" }));
    expect(screen.getByRole("menuitem", { name: "Testar pasta de save" })).toBeInTheDocument();
    expect(
      screen.getByRole("menuitem", { name: "Baixar do servidor (sobrescrever)…" }),
    ).toBeInTheDocument();
  });

  it("GameDetailPage renders local-only route with empty timeline and Sincronizar action", async () => {
    renderWithProviders("/games/local/lego-batman");

    expect(await screen.findByRole("heading", { name: "Lego Batman" })).toBeInTheDocument();
    expect(screen.getByText("Standalone")).toBeInTheDocument();
    expect(screen.getByText(/Aguardando 1º save|Só neste PC/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sincronizar" })).toBeInTheDocument();
    expect(screen.getByText(/ainda não possui histórico no servidor/i)).toBeInTheDocument();
  });

  it("GamesPage checks all server pages before marking PC games as local-only", async () => {
    const baseImpl = invokeMock.getMockImplementation()!;
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "server_list_games") {
        const page = typeof args?.page === "number" ? args.page : 1;
        const perPage = typeof args?.perPage === "number" ? args.perPage : 24;
        if (perPage === 100) {
          return {
            games: [
              {
                id: 72,
                name: "Ultrakill",
                canonicalKey: "ultrakill",
                platform: "PC",
                core: "Ludusavi",
                versionCount: 1,
                openConflicts: 0,
                isFavorite: false,
                retentionKeepOverride: null,
                lastModified: "2026-12-28T15:00:00Z",
                hasCover: false,
              },
              {
                id: 10,
                name: "Hollow Knight",
                canonicalKey: "hollow-knight",
                platform: "PC",
                core: "Ludusavi",
                versionCount: 1,
                openConflicts: 0,
                isFavorite: false,
                retentionKeepOverride: null,
                lastModified: "2026-12-28T00:00:00Z",
                hasCover: false,
              },
              {
                id: 11,
                name: "Stardew Valley",
                canonicalKey: "stardew-valley",
                platform: "PC",
                core: "Ludusavi",
                versionCount: 1,
                openConflicts: 0,
                isFavorite: false,
                retentionKeepOverride: null,
                lastModified: "2026-12-28T00:00:00Z",
                hasCover: false,
              },
            ],
            page: 1,
            numPages: 1,
            total: 3,
            fromCache: false,
            fetchedAt: "2026-12-28T15:00:00Z",
          };
        }
        return {
          games:
            page === 1
              ? [
                  {
                    id: 72,
                    name: "Ultrakill",
                    canonicalKey: "ultrakill",
                    platform: "PC",
                    core: "Ludusavi",
                    versionCount: 1,
                    openConflicts: 0,
                    isFavorite: false,
                    retentionKeepOverride: null,
                    lastModified: "2026-12-28T15:00:00Z",
                    hasCover: false,
                  },
                ]
              : [],
          page,
          numPages: 2,
          total: 3,
          fromCache: false,
          fetchedAt: "2026-12-28T15:00:00Z",
        };
      }
      if (cmd === "pc_agent_status") {
        const base = (await baseImpl(cmd, args)) as Record<string, unknown>;
        return {
          ...base,
          games: [
            {
              name: "Hollow Knight",
              enabled: true,
              wrapped: true,
              launcher: "steam",
              path: "/saves/hk",
              accessible: true,
              wrapperState: "active",
              autoSyncDisabled: false,
              lastSyncAt: null,
            },
            {
              name: "Stardew Valley",
              enabled: true,
              wrapped: true,
              launcher: "steam",
              path: "/saves/sv",
              accessible: true,
              wrapperState: "active",
              autoSyncDisabled: false,
              lastSyncAt: null,
            },
            {
              name: "Only Local Game",
              enabled: true,
              wrapped: true,
              launcher: "steam",
              path: "/saves/local",
              accessible: false,
              wrapperState: "active",
              autoSyncDisabled: false,
              lastSyncAt: null,
            },
          ],
        };
      }
      return baseImpl(cmd, args);
    });

    renderWithProviders("/games");

    expect(await screen.findByText("Ultrakill")).toBeInTheDocument();
    expect(await screen.findByText("Only Local Game")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Only Local Game" })).toHaveAttribute(
      "href",
      "/games/local/only-local-game",
    );
    expect(screen.getByRole("link", { name: "Hollow Knight" })).toHaveAttribute(
      "href",
      "/games/10",
    );
    expect(screen.getByRole("link", { name: "Stardew Valley" })).toHaveAttribute(
      "href",
      "/games/11",
    );
  });

  it("GamesPage aligns unified local + server cards to full grid rows across pages", async () => {
    const user = userEvent.setup();
    const baseImpl = invokeMock.getMockImplementation()!;
    const serverGames = Array.from({ length: 30 }, (_, idx) => ({
      id: 100 + idx,
      name: `Server Game ${idx + 1}`,
      canonicalKey: `server-game-${idx + 1}`,
      platform: "SNES",
      core: "Snes9x",
      versionCount: 1,
      openConflicts: 0,
      isFavorite: false,
      retentionKeepOverride: null,
      lastModified: "2026-12-28T15:00:00Z",
      hasCover: false,
    }));
    const localGames = Array.from({ length: 5 }, (_, idx) => ({
      name: `Local Game ${idx + 1}`,
      enabled: true,
      wrapped: true,
      launcher: "steam",
      path: `/saves/local-${idx + 1}`,
      accessible: true,
      wrapperState: "active",
      autoSyncDisabled: false,
      lastSyncAt: null,
    }));

    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "server_list_games") {
        return {
          games: serverGames,
          page: 1,
          numPages: 1,
          total: serverGames.length,
          fromCache: false,
          fetchedAt: "2026-12-28T15:00:00Z",
        };
      }
      if (cmd === "pc_agent_status") {
        const base = (await baseImpl(cmd, args)) as Record<string, unknown>;
        return { ...base, games: localGames };
      }
      return baseImpl(cmd, args);
    });

    renderWithProviders("/games");

    expect(await screen.findByText("Página 1 de 2")).toBeInTheDocument();
    const page1Cards = screen.getAllByRole("link").filter((el) => {
      const href = el.getAttribute("href") ?? "";
      return href.startsWith("/games/");
    });
    expect(page1Cards).toHaveLength(28);
    expect(screen.getByRole("link", { name: "Local Game 1" })).toHaveAttribute(
      "href",
      "/games/local/local-game-1",
    );
    expect(screen.getByRole("link", { name: "Server Game 23" })).toHaveAttribute(
      "href",
      "/games/122",
    );
    expect(screen.queryByRole("link", { name: "Server Game 24" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Próxima →" }));

    expect(await screen.findByText("Página 2 de 2")).toBeInTheDocument();
    const page2Cards = screen.getAllByRole("link").filter((el) => {
      const href = el.getAttribute("href") ?? "";
      return href.startsWith("/games/");
    });
    expect(page2Cards).toHaveLength(7);
    expect(screen.getByRole("link", { name: "Server Game 24" })).toHaveAttribute(
      "href",
      "/games/123",
    );
    expect(screen.getByRole("link", { name: "Server Game 30" })).toHaveAttribute(
      "href",
      "/games/129",
    );
  });
});
