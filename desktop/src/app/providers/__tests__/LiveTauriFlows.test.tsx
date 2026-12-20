import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BackendProvider } from "../BackendContext";
import { DialogProvider } from "../Dialogs";
import { UiPrefsProvider } from "../UiPrefs";
import { ConnectPage } from "../../../features/connect/ConnectPage";
import { GamesPage } from "../../../features/games/GamesPage";
import { GameDetailPage } from "../../../features/games/GameDetailPage";
import { ConflictsPage } from "../../../features/conflicts/ConflictsPage";
import { PcSyncPage } from "../../../features/pc-sync/PcSyncPage";
import { StoragePage } from "../../../features/storage/StoragePage";
import { SettingsPage } from "../../../features/settings/SettingsPage";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

function renderLive(initialPath: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <UiPrefsProvider>
        <BackendProvider>
          <DialogProvider>
            <Routes>
              <Route path="/connect" element={<ConnectPage />} />
              <Route path="/games" element={<GamesPage />} />
              <Route path="/games/:slug" element={<GameDetailPage />} />
              <Route path="/conflicts" element={<ConflictsPage />} />
              <Route path="/pc-sync" element={<PcSyncPage />} />
              <Route path="/storage" element={<StoragePage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/overview" element={<div data-testid="overview-landed">OK</div>} />
            </Routes>
          </DialogProvider>
        </BackendProvider>
      </UiPrefsProvider>
    </MemoryRouter>,
  );
}

describe("Live Tauri IPC flows (isTauri = true)", () => {
  beforeEach(() => {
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
              lastTestedAt: "2026-12-19T22:00:00Z",
              lastSyncedAt: "2026-12-19T22:00:00Z",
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
          return { theme: "light", compact: false, allowInsecureLocalHttp: false };
        case "automations_list":
          return [
            { key: "save_monitoring", label: "Monitoramento", enabled: false, updatedAt: "" },
            { key: "periodic_discovery", label: "Descoberta", enabled: false, updatedAt: "" },
            { key: "agent_auto_update", label: "Auto-update", enabled: false, updatedAt: "" },
          ];
        case "pc_agent_status":
          return {
            installed: true,
            source: "bundled",
            agentVersion: "1.2.6",
            binaryPath: "/app/resources/pc-save-sync.py",
            configPath: "/tmp/config.json",
            configExists: true,
            stateDir: "/tmp/state",
            games: [
              {
                name: "Hollow Knight",
                enabled: true,
                wrapped: false,
                launcher: "steam",
                path: "/saves/hollow",
                accessible: true,
              },
            ],
            python3Available: true,
            ludusaviAvailable: true,
            rcloneAvailable: true,
            message: "Agente PC (embutido) pronto.",
          };
        case "srm_detect":
          return {
            steamRoots: [],
            srmUserDataDirs: [],
            srmConfigExists: false,
            srmRunning: false,
            shortcutsFiles: [],
          };
        case "webdav_get_profile":
          return null;
        case "operations_list":
          return [];
        case "server_fetch_me":
          return {
            apiVersion: "memcard-v1",
            authType: "token",
            userName: "Admin Desktop",
            userRole: "admin",
            scopes: ["readonly", "scan", "write", "admin"],
            allowRestore: true,
            tokenPrefix: "mc_abc",
          };
        case "server_get_overview":
          return {
            serverUrl: "https://memcard.home.arpa",
            apiVersion: "memcard-v1",
            status: "connected",
            dbOk: true,
            scannerAlive: true,
            scannerHeartbeatAgeS: 2,
            gamesCount: 1,
            versionsCount: 2,
            openConflicts: 1,
            pendingJobs: 0,
            diskFreeBytes: 1024 * 1024 * 1024,
            savesBytes: 4096,
            agentsTotal: 1,
            agentsOnline: 1,
            agents: [],
            jobs: [],
            fromCache: false,
            fetchedAt: "2026-12-19T22:01:00Z",
          };
        case "server_test_connection":
          return {
            ok: true,
            baseUrl: "https://memcard.home.arpa",
            httpsValid: true,
            apiVersion: "memcard-v1",
            dbOk: true,
            scannerAlive: true,
            userName: "Admin Desktop",
            userRole: "admin",
            scopes: ["readonly", "scan", "write", "admin"],
            allowRestore: true,
            checkedAt: "2026-12-19T22:02:00Z",
          };
        case "server_list_games":
          return {
            page: 1,
            numPages: 1,
            total: 1,
            games: [
              {
                id: 7,
                name: "Chrono Trigger",
                canonicalKey: "chrono trigger",
                platform: "SNES",
                core: "snes9x",
                isFavorite: true,
                retentionKeepOverride: null,
                versionCount: 2,
                openConflicts: 1,
                lastModified: "2026-12-19T22:00:00Z",
              },
            ],
            fromCache: true,
            fetchedAt: "2026-12-19T22:00:00Z",
          };
        case "server_get_game_detail":
          return {
            id: 7,
            name: "Chrono Trigger",
            platform: "SNES",
            core: "snes9x",
            isFavorite: false,
            retentionKeepOverride: 10,
            versions: [
              {
                id: 99,
                filename: "chrono.srm",
                relativePath: "retroarch/saves/chrono.srm",
                kind: "srm",
                size: 512,
                sha256: "a".repeat(64),
                device: "Linux PC",
                pinned: false,
                note: "",
                integrityStatus: "ok",
                integrityDetail: "",
                modifiedAt: "2026-12-19T22:00:00Z",
                detectedAt: "2026-12-19T22:00:00Z",
                pruned: false,
              },
            ],
            fromCache: false,
            fetchedAt: "2026-12-19T22:01:00Z",
          };
        case "server_toggle_game_favorite":
          return { gameId: 7, isFavorite: true };
        case "server_list_conflicts":
          return {
            count: 1,
            conflicts: [
              {
                id: 12,
                gameId: 7,
                gameName: "Chrono Trigger",
                platform: "SNES",
                relativePath: "retroarch/saves/chrono.srm",
                reason: "dois_hashes",
                reasonLabel: "Dois hashes diferentes",
                isOpen: true,
                detectedAt: "2026-12-19T22:00:00Z",
                resolvedAt: null,
                chosenVersionId: null,
              },
            ],
            fromCache: false,
            fetchedAt: "2026-12-19T22:01:00Z",
          };
        case "server_get_conflict_detail":
          return {
            conflict: {
              id: 12,
              gameId: 7,
              gameName: "Chrono Trigger",
              platform: "SNES",
              relativePath: "retroarch/saves/chrono.srm",
              reason: "dois_hashes",
              reasonLabel: "Dois hashes diferentes",
              isOpen: true,
              detectedAt: "2026-12-19T22:00:00Z",
              resolvedAt: null,
              chosenVersionId: null,
            },
            resolutionNote: "",
            resolutionReason: "",
            allowRestore: true,
            candidates: [
              {
                id: 99,
                filename: "chrono_alpha.srm",
                relativePath: "retroarch/saves/chrono.srm",
                sha256: "b".repeat(64),
                size: 512,
                device: "Linux PC",
                kind: "srm",
                isDeletedCopy: false,
                pinned: false,
                note: "",
                integrityStatus: "ok",
                integrityDetail: "",
                modifiedAt: "2026-12-19T22:00:00Z",
                detectedAt: "2026-12-19T22:00:00Z",
              },
            ],
            fetchedAt: "2026-12-19T22:01:00Z",
          };
        case "server_get_storage":
          return {
            saves: { files: 2, bytes: 1024 },
            snapshots: { files: 3, bytes: 2048 },
            media: { files: 1, bytes: 512 },
            dbBytes: 4096,
            disk: {},
            backupStatus: {},
            snapshotVerifyStatus: {},
            scannerAlive: true,
            jobs: [],
            fromCache: false,
            fetchedAt: "2026-12-19T22:01:00Z",
          };
        case "server_list_devices":
          return [{ id: 1, name: "Steam Deck", slug: "deck", notes: "Portátil", webdavUsername: "", createdAt: "" }];
        case "server_get_shared_settings":
          return {
            retentionPolicy: "gfs",
            retentionKeepSaves: 10,
            retentionKeepStates: 5,
            retentionKeepOther: 5,
            retentionGfsDailyDays: 7,
            retentionGfsWeeklyWeeks: 4,
            conflictWindowMinutes: 30,
            allowRestore: true,
          };
        case "server_list_tokens":
          return [{ id: 1, name: "Desktop", prefix: "mc_abc", scopes: ["admin"], isActive: true, lastUsedAt: null, revokedAt: null, createdAt: "" }];
        case "server_list_audit_events":
          return [];
        default:
          return null;
      }
    });
  });

  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  });

  it("ConnectPage tests real server connection via IPC", async () => {
    const user = userEvent.setup();
    renderLive("/connect");
    await waitFor(() => expect(screen.getByText(/✓ Conectado/)).toBeInTheDocument());

    await user.type(screen.getByLabelText("Token de API"), "mc_live_123456");
    await user.click(screen.getByRole("button", { name: "Testar conexão" }));

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_test_connection", {
        baseUrl: "https://memcard.home.arpa",
        token: "mc_live_123456",
        allowInsecureLocalHttp: false,
      });
    });
    expect(screen.getByText("✓ HTTPS válido")).toBeInTheDocument();
  });

  it("GamesPage renders live server catalog with cache indicator and numeric ID link", async () => {
    renderLive("/games");
    await waitFor(() => expect(screen.getByText(/Chrono Trigger/)).toBeInTheDocument());
    expect(screen.getByText(/Exibindo dados do cache local/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir detalhes" })).toHaveAttribute("href", "/games/7");
  });

  it("GameDetailPage toggles favorite via real write IPC", async () => {
    const user = userEvent.setup();
    renderLive("/games/7");
    await waitFor(() => expect(screen.getByText("Chrono Trigger")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "☆ Favoritar" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_toggle_game_favorite", {
        gameId: 7,
        isFavorite: true,
      });
    });
  });

  it("ConflictsPage loads real candidates from server", async () => {
    renderLive("/conflicts");
    await waitFor(() => expect(screen.getByText("chrono_alpha.srm")).toBeInTheDocument());
  });

  it("PcSyncPage displays bundled agent origin and dependency status", async () => {
    renderLive("/pc-sync");
    await waitFor(() => expect(screen.getByText(/Embutido no AppImage/)).toBeInTheDocument());
    expect(screen.getByText(/Hollow Knight/)).toBeInTheDocument();
  });

  it("StoragePage displays live storage snapshot", async () => {
    renderLive("/storage");
    await waitFor(() => expect(screen.getByText("Uso por categoria")).toBeInTheDocument());
    expect(screen.getByText("Simular retenção (dry-run)")).toBeInTheDocument();
  });

  it("SettingsPage separates local desktop preferences from server settings", async () => {
    renderLive("/settings");
    await waitFor(() => expect(screen.getByText("Preferências locais do desktop")).toBeInTheDocument());
    expect(screen.getByText("No PC local (SQLite)")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/Steam Deck/)).toBeInTheDocument());
    expect(screen.getByText("Desktop")).toBeInTheDocument();
  });
});
