import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BackendProvider } from "../../app/providers/BackendContext";
import { DialogProvider } from "../../app/providers/Dialogs";
import { UiPrefsProvider } from "../../app/providers/UiPrefs";
import { ConflictsPage } from "../conflicts/ConflictsPage";
import { GameDetailPage } from "../games/GameDetailPage";
import { GamesPage } from "../games/GamesPage";
import { IntegrationsPage } from "../integrations/IntegrationsPage";
import { PcSyncPage } from "../pc-sync/PcSyncPage";
import { SettingsPage } from "../settings/SettingsPage";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

function renderApp(initialPath: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <UiPrefsProvider>
        <BackendProvider>
          <DialogProvider>
            <Routes>
              <Route path="/games" element={<GamesPage />} />
              <Route path="/games/:slug" element={<GameDetailPage />} />
              <Route path="/conflicts" element={<ConflictsPage />} />
              <Route path="/pc-sync" element={<PcSyncPage />} />
              <Route path="/integrations" element={<IntegrationsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
            </Routes>
          </DialogProvider>
        </BackendProvider>
      </UiPrefsProvider>
    </MemoryRouter>,
  );
}

describe("Desktop v3 Apple HIG screens (live Tauri)", () => {
  beforeEach(() => {
    window.localStorage.clear();
    delete document.documentElement.dataset.textScale;
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    invokeMock.mockReset();
    invokeMock.mockImplementation(async (cmd: string) => {
      switch (cmd) {
        case "app_get_status":
          return {
            appVersion: "0.1.0",
            dataDir: "/tmp/data",
            logPath: "/tmp/data/logs/memcard.log",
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
              lastTestedAt: "2026-12-29T18:00:00Z",
              lastSyncedAt: "2026-12-29T18:00:00Z",
            },
            hasCachedOverview: true,
            pcAgentInstalled: true,
            srmDetected: false,
            retroarchDetected: true,
            webdavConfigured: false,
          };
        case "settings_get":
          return { theme: "dark", compact: false, allowInsecureLocalHttp: false };
        case "settings_update":
          return { theme: "dark", compact: false, allowInsecureLocalHttp: false };
        case "automations_list":
          return [];
        case "server_list_games":
          return {
            games: [
              {
                id: 7,
                name: "Hollow Knight",
                platform: "PC",
                versionCount: 2,
                latestSize: 2048,
                totalSize: 2048,
                openConflicts: 0,
                isFavorite: false,
                lastModified: "2026-12-29T17:00:00Z",
                hasCover: false,
                hasBanner: false,
              },
            ],
            total: 1,
            page: 1,
            pageSize: 48,
            fromCache: false,
            fetchedAt: "2026-12-29T18:00:00Z",
          };
        case "server_get_game_detail":
          return {
            id: 7,
            name: "Hollow Knight",
            platform: "PC",
            core: null,
            isFavorite: false,
            retentionKeepOverride: null,
            hasCover: false,
            hasBanner: false,
            steamgriddbConfigured: false,
            versions: [
              {
                id: 101,
                filename: "user1.dat",
                relativePath: "pc/Hollow Knight/user1.dat",
                kind: "pc",
                size: 2048,
                sha256: "a".repeat(64),
                device: "PC Linux",
                pinned: false,
                note: "",
                integrityStatus: "ok",
                integrityDetail: "",
                modifiedAt: "2026-12-29T17:00:00Z",
                detectedAt: "2026-12-29T17:00:00Z",
                pruned: false,
              },
            ],
            fromCache: false,
            fetchedAt: "2026-12-29T18:00:00Z",
          };
        case "pc_agent_status":
          return {
            installed: true,
            source: "bundled",
            agentVersion: "1.2.7",
            binaryPath: "/app/resources/pc-save-sync.py",
            configPath: "/tmp/config.json",
            configExists: true,
            stateDir: "/tmp/state",
            steamRunning: false,
            pendingCount: 0,
            wrappedCount: 1,
            lastSyncAt: "2026-12-29T17:50:00Z",
            games: [
              {
                name: "Hollow Knight",
                enabled: true,
                wrapped: true,
                launcher: "steam",
                path: "/home/user/saves/hollow-knight",
                accessible: true,
                wrapperState: "active",
                autoSyncDisabled: false,
                lastSyncAt: "2026-12-29T17:50:00Z",
              },
            ],
            recentEvents: [],
            tools: [],
          };
        case "switch_agent_status":
          return { installed: false, games: [] };
        case "game_list_removed_folders":
          return [];
        case "game_list_detected":
          return [];
        case "steam_list_pending_queue":
          return [];
        case "storage_list_libraries":
          return [];
        case "prefix_list_all":
          return {
            steamRunning: false,
            protonTools: [],
            prefixes: [],
            bindings: [],
            quarantine: [],
          };
        case "game_inspect_uninstall":
          return {
            gameName: "Hollow Knight",
            folderPath: "pc-games/Hollow Knight",
            folderExists: true,
            folderSizeBytes: 9_000_000_000,
            appId: "367520",
            hasSteamShortcut: true,
            hasDesktopLauncher: true,
            prefixPath: null,
            prefixSizeBytes: null,
            inPcConfig: true,
            steamRunning: false,
          };
        case "server_list_conflicts":
          return {
            conflicts: [
              {
                id: 50,
                gameId: 7,
                gameName: "Hollow Knight",
                relativePath: "pc/Hollow Knight/user1.dat",
                reasonLabel: "Saves divergiram entre dois dispositivos.",
                isOpen: true,
                createdAt: "2026-12-29T16:00:00Z",
              },
            ],
            openCount: 1,
            fromCache: false,
            fetchedAt: "2026-12-29T18:00:00Z",
          };
        case "server_get_conflict_detail":
          return {
            conflict: {
              id: 50,
              gameId: 7,
              gameName: "Hollow Knight",
              relativePath: "pc/Hollow Knight/user1.dat",
              reasonLabel: "Saves divergiram entre dois dispositivos.",
              isOpen: true,
              createdAt: "2026-12-29T16:00:00Z",
            },
            allowRestore: true,
            gameConflictPolicy: "ask",
            candidates: [
              {
                id: 1,
                filename: "user1_pc.dat",
                size: 2048,
                sha256: "b".repeat(64),
                device: "PC Linux",
                profile: null,
                integrityStatus: "ok",
                modifiedAt: "2026-12-29T16:05:00Z",
                detectedAt: "2026-12-29T16:05:00Z",
              },
              {
                id: 2,
                filename: "user1_deck.dat",
                size: 1024,
                sha256: "c".repeat(64),
                device: "Steam Deck",
                profile: null,
                integrityStatus: "ok",
                modifiedAt: "2026-12-29T15:00:00Z",
                detectedAt: "2026-12-29T15:00:00Z",
              },
            ],
          };
        case "games_local_sync_statuses":
          return [];
        case "game_local_sync_status":
          return null;
        case "server_list_devices":
          return [];
        case "server_list_tokens":
          return [];
        case "server_get_shared_settings":
          return { retentionPolicy: "keep_last_n", retentionKeepSaves: 10 };
        case "automation_settings_get":
          return {
            autoImportDetectedGames: false,
            autoSyncDesktopLaunchers: true,
            createDesktopIconsOnDesktop: true,
            cleanOrphanDesktopLaunchers: true,
            sgdbHasKeyringKey: false,
            sgdbHasServerProxy: false,
            sgdbActiveSource: "none",
          };
        default:
          return null;
      }
    });
  });

  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  });

  it("GamesPage opens AddGameSheet via '+ Adicionar jogo…' and opens UninstallGameSheet from card '⋯' menu", async () => {
    const user = userEvent.setup();
    renderApp("/games");

    await waitFor(
      () => {
        expect(screen.getByRole("link", { name: "Hollow Knight" })).toHaveAttribute(
          "href",
          "/games/7",
        );
      },
      { timeout: 3000 },
    );
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText(/2 KB/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Adicionar jogo…/ }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Mais ações para Hollow Knight" }));
    const syncItem = screen.getByRole("menuitem", { name: "Sincronizar agora" });
    expect(syncItem.querySelector("svg")).not.toBeNull();
    const protonItem = screen.getByRole("menuitem", { name: "Gerenciar prefixo Proton…" });
    expect(protonItem.querySelector("svg")).not.toBeNull();
    const uninstallItem = screen.getByRole("menuitem", { name: "Desinstalar deste PC…" });
    expect(uninstallItem.querySelector("svg")).not.toBeNull();
    await user.click(uninstallItem);

    expect(
      await screen.findByRole("dialog", { name: "Desinstalar Hollow Knight deste PC" }),
    ).toBeInTheDocument();
  });

  it("GameDetailPage switches across 3 segmented tabs and exposes 'Desinstalar deste PC…' in HeroMoreMenu", async () => {
    const user = userEvent.setup();
    renderApp("/games/7");

    expect(await screen.findByRole("heading", { name: "Hollow Knight" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Saves e histórico" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: "Este PC e compatibilidade" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Opções" })).toBeInTheDocument();
    expect(screen.getByText(/Linha do tempo/)).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Este PC e compatibilidade" }));
    expect(screen.getByRole("tab", { name: "Este PC e compatibilidade" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    await user.click(screen.getByRole("tab", { name: "Opções" }));
    expect(screen.getByRole("tab", { name: "Opções" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    await user.click(screen.getByRole("button", { name: "Mais ações" }));
    expect(
      screen.getByRole("menuitem", { name: "Desinstalar deste PC…" }),
    ).toBeInTheDocument();
  });

  it("ConflictsPage renders split view with SegmentedControl, collapsed technical details, 'Preferir Switch', and single 'Manter versão escolhida' CTA", async () => {
    renderApp("/conflicts");

    const matches = await screen.findAllByText(/user1_pc\.dat/);
    expect(matches.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("tab", { name: /Abertos/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Resolvidos/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Todos/ })).toBeInTheDocument();

    const techDetailsSummary = screen.getByText("Detalhes técnicos (caminho do arquivo e SHA-256)");
    expect(techDetailsSummary.closest("details")).not.toHaveAttribute("open");

    const policySelect = screen.getByRole("combobox", { name: "Regra futura para Hollow Knight" });
    expect(policySelect).toHaveTextContent("Preferir Switch");

    expect(screen.getByText("Backup automático antes de substituir.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Manter versão escolhida" })).toBeInTheDocument();
  });

  it("PcSyncPage renders healthy readiness banner when no folders are removed", async () => {
    renderApp("/pc-sync");
    expect(await screen.findByText("Tudo pronto neste computador")).toBeInTheDocument();
    expect(screen.queryByText(/Pastas removidas em pc-games\//)).not.toBeInTheDocument();
  });

  it("PcSyncPage renders removed folders panel and opens UninstallGameSheet on 'Limpar atalhos…'", async () => {
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "game_list_removed_folders") {
        return [
          {
            gameName: "Hollow Knight",
            expectedFolder: "/home/user/MemCardLibrary/pc-games/Hollow Knight",
            appId: "367520",
            hasSteamShortcut: true,
            hasDesktopLauncher: true,
            prefixPath: null,
            prefixSizeBytes: null,
            inPcConfig: true,
          },
        ];
      }
      return prevImpl?.(cmd, args);
    });

    const user = userEvent.setup();
    renderApp("/pc-sync");

    expect(
      await screen.findByText(/Atenção: 1 pasta removida em pc-games\//),
    ).toBeInTheDocument();
    expect(screen.getByText("Pastas removidas em pc-games/ (1)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Limpar atalhos…" }));
    expect(
      await screen.findByRole("dialog", { name: "Desinstalar Hollow Knight deste PC" }),
    ).toBeInTheDocument();
  });

  it("IntegrationsPage associates visible labels with the 3 manual WebDAV fields", async () => {
    const user = userEvent.setup();
    renderApp("/integrations");

    await user.click(
      await screen.findByText("Avançado (endereço do servidor e configuração manual)"),
    );

    expect(screen.getByLabelText("Endereço WebDAV")).toHaveAttribute("id", "webdav-url");
    expect(screen.getByLabelText("Usuário")).toHaveAttribute("id", "webdav-user");
    expect(screen.getByLabelText("Senha (salva no cofre)")).toHaveAttribute("id", "webdav-pass");
  });

  it("SettingsPage updates document data-text-scale and localStorage via Tamanho do texto control", async () => {
    const user = userEvent.setup();
    renderApp("/settings");

    expect(await screen.findByText("Tamanho do texto")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Médio 112%" }));
    expect(document.documentElement.dataset.textScale).toBe("112");
    expect(window.localStorage.getItem("memcard.textScale")).toBe("112");

    await user.click(screen.getByRole("button", { name: "Grande 125%" }));
    expect(document.documentElement.dataset.textScale).toBe("125");
    expect(window.localStorage.getItem("memcard.textScale")).toBe("125");
  });
});
