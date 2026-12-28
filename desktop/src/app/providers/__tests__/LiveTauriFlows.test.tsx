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
import { SteamSrmPage } from "../../../features/steam-srm/SteamSrmPage";
import { SwitchSyncPage } from "../../../features/switch-sync/SwitchSyncPage";
import { clearGameMediaCache } from "../../../features/games/components/GameCover";
import { Sidebar } from "../../../layouts/Sidebar";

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
              <Route path="/switch-sync" element={<SwitchSyncPage />} />
              <Route path="/storage" element={<StoragePage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/steam-srm" element={<SteamSrmPage />} />
              <Route path="/shell" element={<Sidebar />} />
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
        case "pc_agent_set_game_wrapper":
          return {
            operationId: "op-pc-wrapper",
            kind: "pc_agent_wrappers",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "Wrapper atualizado para Hollow Knight.",
            errorCode: null,
            createdAt: "2026-12-20T11:00:00Z",
            startedAt: "2026-12-20T11:00:00Z",
            finishedAt: "2026-12-20T11:00:01Z",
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
            persistentInstalled: true,
            installedVersion: "1.2.7",
            needsInstallOrUpdate: false,
            steamRunning: false,
            wrappedCount: 0,
            systemdAvailable: true,
            watchServiceActive: false,
            message: "Agente PC (embutido) pronto.",
          };
        case "switch_agent_status":
          return {
            installed: true,
            source: "installed",
            agentVersion: "2.3.1",
            installedVersion: "2.3.1",
            persistentInstalled: true,
            needsInstallOrUpdate: false,
            binaryPath: "/home/user/.local/bin/memcard-switch-sync",
            configPath: "/home/user/.config/memcard/switch-sync.json",
            configExists: true,
            stateDir: "/home/user/.local/state/memcard/switch-sync",
            remoteName: "memcard-jksv",
            rcloneRemoteConfigured: true,
            rcloneRemoteUrl: "http://192.168.0.81:8080/jksv/",
            jksvProfile: "Daniel",
            gameProfiles: {},
            autoDiscoverRecomps: true,
            wrapEmulators: false,
            initialConflictPolicy: "newest",
            emulatorSaveRoots: [
              {
                name: "Eden",
                rootDir: "~/.local/share/eden/nand/user/save/0000000000000000",
                processNames: ["eden"],
                createMissing: true,
                enabled: true,
                exists: true,
              },
            ],
            detectedEmulators: [
              {
                name: "Sudachi",
                rootDir: "~/.local/share/sudachi/nand/user/save/0000000000000000",
                processNames: ["sudachi"],
                exists: true,
              },
            ],
            games: [
              {
                name: "Zelda BOTW",
                jksvFolder: "Zelda BOTW",
                source: "emulador:Eden",
                profile: "Daniel",
                localDir: "/home/user/.local/share/eden/nand/user/save/0000000000000000/01007EF00011E000",
                exists: true,
                wrapped: false,
                lastSyncAt: "2026-12-20T10:00:00Z",
                lastRemoteZip: "Daniel - 2026.12.20.zip",
              },
            ],
            wrappedCount: 0,
            python3Available: true,
            rcloneAvailable: true,
            systemdAvailable: true,
            watchServiceActive: false,
            message: "Agente Switch/JKSV pronto (1/1 jogo(s) com pasta local acessível).",
          };
        case "switch_agent_configure":
          return {
            installed: true,
            source: "installed",
            agentVersion: "2.3.1",
            installedVersion: "2.3.1",
            persistentInstalled: true,
            needsInstallOrUpdate: false,
            binaryPath: "/home/user/.local/bin/memcard-switch-sync",
            configPath: "/home/user/.config/memcard/switch-sync.json",
            configExists: true,
            stateDir: "/home/user/.local/state/memcard/switch-sync",
            remoteName: "memcard-jksv",
            rcloneRemoteConfigured: true,
            rcloneRemoteUrl: "http://192.168.0.81:8080/jksv/",
            jksvProfile: "Daniel",
            gameProfiles: {},
            autoDiscoverRecomps: true,
            wrapEmulators: false,
            initialConflictPolicy: "newest",
            emulatorSaveRoots: [],
            detectedEmulators: [],
            games: [],
            wrappedCount: 0,
            python3Available: true,
            rcloneAvailable: true,
            systemdAvailable: true,
            watchServiceActive: false,
            message: "Configuração salva.",
          };
        case "switch_agent_run_scan":
          return {
            id: "op-sw-scan",
            kind: "switch_agent_scan",
            resourceKey: "switch-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "1 jogo encontrado.",
            errorCode: null,
            createdAt: "2026-12-20T11:00:00Z",
            updatedAt: "2026-12-20T11:00:01Z",
            finishedAt: "2026-12-20T11:00:01Z",
          };
        case "switch_agent_run_sync":
          return {
            id: "op-sw-sync",
            kind: "switch_agent_sync",
            resourceKey: "switch-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "Sincronizado.",
            errorCode: null,
            createdAt: "2026-12-20T11:00:00Z",
            updatedAt: "2026-12-20T11:00:01Z",
            finishedAt: "2026-12-20T11:00:01Z",
          };
        case "switch_agent_force_pull":
          return {
            id: "op-sw-pull",
            kind: "switch_agent_sync",
            resourceKey: "switch-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "Pull concluído.",
            errorCode: null,
            createdAt: "2026-12-20T11:00:00Z",
            updatedAt: "2026-12-20T11:00:01Z",
            finishedAt: "2026-12-20T11:00:01Z",
          };
        case "switch_agent_install_wrappers":
          return {
            id: "op-sw-wrap",
            kind: "switch_agent_wrappers",
            resourceKey: "switch-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "Wrappers ativados.",
            errorCode: null,
            createdAt: "2026-12-20T11:00:00Z",
            updatedAt: "2026-12-20T11:00:01Z",
            finishedAt: "2026-12-20T11:00:01Z",
          };
        case "switch_agent_list_game_profiles":
          return ["Daniel", "Maria"];
        case "switch_agent_set_game_profile":
          return {
            id: "op-sw-prof",
            kind: "switch_agent_sync",
            resourceKey: "switch-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "Perfil 'Maria' aplicado.",
            errorCode: null,
            createdAt: "2026-12-20T11:00:00Z",
            updatedAt: "2026-12-20T11:00:01Z",
            finishedAt: "2026-12-20T11:00:01Z",
          };
        case "pc_agent_install_persistent":
          return {
            installed: true,
            source: "installed",
            agentVersion: "1.2.7",
            binaryPath: "/home/user/.local/bin/memcard-pc-sync",
            configPath: "/tmp/config.json",
            configExists: true,
            stateDir: "/tmp/state",
            games: [],
            python3Available: true,
            ludusaviAvailable: true,
            rcloneAvailable: true,
            persistentInstalled: true,
            installedVersion: "1.2.7",
            needsInstallOrUpdate: false,
            steamRunning: false,
            wrappedCount: 0,
            systemdAvailable: true,
            watchServiceActive: false,
            message: "Instalado.",
          };
        case "pc_agent_install_wrappers":
          return {
            id: "op-wrap-1",
            kind: "pc_agent_wrappers",
            resourceKey: "pc-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "1 wrapper(s) aplicado(s).",
            errorCode: null,
            createdAt: "2026-12-20T00:00:00Z",
            updatedAt: "2026-12-20T00:00:00Z",
          };
        case "pc_agent_remove_wrappers":
          return {
            id: "op-unwrap-1",
            kind: "pc_agent_wrappers",
            resourceKey: "pc-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "1 wrapper(s) removido(s).",
            errorCode: null,
            createdAt: "2026-12-20T00:00:00Z",
            updatedAt: "2026-12-20T00:00:00Z",
          };
        case "pc_agent_force_pull":
          return {
            id: "op-pull-1",
            kind: "pc_agent_sync",
            resourceKey: "pc-agent",
            status: "completed",
            progressPct: 100,
            stage: "Concluído",
            message: "Save restaurado da nuvem MemCard via Ludusavi.",
            errorCode: null,
            createdAt: "2026-12-20T00:00:00Z",
            updatedAt: "2026-12-20T00:00:00Z",
          };
        case "pc_agent_set_watch_service":
          return {
            installed: true,
            source: "installed",
            agentVersion: "1.2.7",
            binaryPath: "/home/user/.local/bin/memcard-pc-sync",
            configPath: "/tmp/config.json",
            configExists: true,
            stateDir: "/tmp/state",
            games: [],
            python3Available: true,
            ludusaviAvailable: true,
            rcloneAvailable: true,
            persistentInstalled: true,
            installedVersion: "1.2.7",
            needsInstallOrUpdate: false,
            steamRunning: false,
            wrappedCount: 0,
            systemdAvailable: true,
            watchServiceActive: true,
            message: "Ativo.",
          };
        case "storage_srm_suggestions":
          return [
            {
              libraryId: "lib-ssd",
              libraryLabel: "SSD Jogos",
              configTitle: "MemCard — SSD Jogos (PC Games)",
              romDirectory: "/mnt/ssd/MemCardLibrary/pc-games",
              parserKind: "windows",
            },
            {
              libraryId: "lib-ssd",
              libraryLabel: "SSD Jogos",
              configTitle: "MemCard — SSD Jogos (Recomps)",
              romDirectory: "/mnt/ssd/MemCardLibrary/recomps",
              parserKind: "switch_recomp",
            },
          ];
        case "srm_detect":
          return {
            steamRoots: ["/home/deck/.local/share/Steam"],
            srmUserDataDirs: ["/home/deck/.config/steam-rom-manager/userData"],
            srmConfigExists: true,
            srmRunning: false,
            shortcutsFiles: ["/home/deck/.local/share/Steam/userdata/1/config/shortcuts.vdf"],
          };
        case "srm_list_parsers":
          return {
            configPath: "/home/deck/.config/steam-rom-manager/userData/userConfigurations.json",
            configExists: true,
            srmRunning: false,
            externalParsersCount: 1,
            parsers: [
              {
                parserId: "179768919582479927",
                configTitle: "MemCard — Windows (Proton)",
                romDirectory: "/home/dannielmamede/hydra-games",
                compatToolName: "proton_experimental",
                disabled: false,
                directoryExists: true,
              },
            ],
          };
        case "srm_pick_directory":
          return "/mnt/hd2/Jogos";
        case "srm_preview_parser_diff":
          return {
            configPath: "/home/deck/.config/steam-rom-manager/userData/userConfigurations.json",
            backupPreviewPath:
              "/home/deck/.config/steam-rom-manager/userData/userConfigurations.json.memcard-backup-20261220",
            action: "create",
            parserTitle: "2 parsers MemCard",
            srmRunning: false,
            parsersCount: 2,
            createdCount: 1,
            updatedCount: 0,
            removedCount: 0,
            unchangedCount: 1,
            lines: [
              {
                op: "=",
                field: "[MemCard — Windows (Proton)]",
                detail: "sem alterações (/home/dannielmamede/hydra-games)",
              },
              {
                op: "+",
                field: "[MemCard — Windows (Proton · Jogos)] romDirectory",
                detail: "/mnt/hd2/Jogos",
              },
            ],
          };
        case "srm_apply_parser":
          return {
            configPath: "/home/deck/.config/steam-rom-manager/userData/userConfigurations.json",
            backupPath:
              "/home/deck/.config/steam-rom-manager/userData/userConfigurations.json.memcard-backup-20261220",
            action: "create",
            parserTitle: "2 parsers MemCard",
            parsersCount: 2,
            createdCount: 1,
            updatedCount: 0,
            removedCount: 0,
          };
        case "srm_preview_desktop_launchers":
          return {
            items: [
              {
                appId: "2812345678",
                launchId: "12078934098386288640",
                name: "Chrono Trigger (SNES)",
                desktopPath: "/home/deck/.local/share/applications/memcard-srm-2812345678.desktop",
                iconPath: "/home/deck/.local/share/Steam/userdata/1/config/grid/2812345678_icon.png",
                iconStatus: "local",
                action: "update",
              },
            ],
            totalFound: 1,
            managedCount: 1,
            preservedExternalCount: 0,
          };
        case "srm_inspect_proton_health":
          return {
            healthy: true,
            steamRunning: false,
            srmRunning: false,
            brokenTools: [],
            corruptedPrefixes: [],
            brokenToolMappings: [],
            preferredHealthyTool: "proton_experimental",
          };
        case "server_get_game_media":
          return "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
        case "server_fetch_game_media_sgdb":
          return { gameId: 7, kind: "banner", updated: true, hasMedia: true };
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
                hasCover: true,
                hasBanner: true,
                lastModified: "2026-12-19T22:00:00Z",
              },
            ],
            fromCache: true,
            fetchedAt: "2026-12-19T22:00:00Z",
          };
        case "games_local_sync_statuses":
          return [];
        case "game_local_sync_status":
          return {
            gameId: 7,
            state: "synced",
            recommendedAction: "none",
            reason: "Hash SHA-256 idêntico entre este PC e o servidor.",
            local: null,
            server: null,
            confidence: "exact_hash",
          };
        case "server_get_game_detail":
          return {
            id: 7,
            name: "Chrono Trigger",
            platform: "SNES",
            core: "snes9x",
            isFavorite: false,
            retentionKeepOverride: 10,
            hasCover: true,
            hasBanner: true,
            coverChecked: true,
            bannerChecked: true,
            steamgriddbConfigured: true,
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
              {
                id: 98,
                filename: "chrono_prev.srm",
                relativePath: "retroarch/saves/chrono.srm",
                kind: "srm",
                size: 500,
                sha256: "c".repeat(64),
                device: "Steam Deck",
                pinned: true,
                note: "Antes do chefe",
                integrityStatus: "ok",
                integrityDetail: "",
                modifiedAt: "2026-12-18T18:00:00Z",
                detectedAt: "2026-12-18T18:00:00Z",
                pruned: false,
              },
            ],
            fromCache: false,
            fetchedAt: "2026-12-19T22:01:00Z",
          };
        case "server_toggle_game_favorite":
          return { gameId: 7, isFavorite: true };
        case "server_restore_version":
          return {
            versionId: 99,
            gameId: 7,
            restoredPath: "retroarch/saves/chrono.srm",
            shortHash: "aaaaaaaaaaaa",
          };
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
    await waitFor(() => expect(screen.getByText("Conectado")).toBeInTheDocument());

    await user.click(screen.getByText("Configuração manual (avançado)"));
    await user.type(screen.getByLabelText("Chave de acesso"), "mc_live_123456");
    await user.click(screen.getByRole("button", { name: "Testar conexão" }));

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_test_connection", {
        baseUrl: "https://memcard.home.arpa",
        token: "mc_live_123456",
        allowInsecureLocalHttp: false,
      });
    });
    expect(screen.getByText("Conexão segura")).toBeInTheDocument();
  });

  it("ConnectPage supports URL-only pairing start and cancel", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "server_pairing_start") {
        return {
          kind: "desktop",
          deviceName: "Linux Lab",
          code: "PAIR2345",
          pollingSecret: "s".repeat(40),
          expiresAt: "2026-12-25T13:00:00Z",
          approvalUrl: "https://memcard.home.arpa/device-pairing/?code=PAIR2345",
        };
      }
      if (cmd === "server_pairing_poll") {
        return { paired: false, profile: null, webdavAvailable: false };
      }
      if (cmd === "server_pairing_cancel") {
        return undefined;
      }
      return prevImpl ? prevImpl(cmd, args) : null;
    });

    renderLive("/connect");
    await waitFor(() => expect(screen.getByLabelText("Endereço do painel")).toBeInTheDocument());
    await user.clear(screen.getByLabelText("Nome deste dispositivo"));
    await user.type(screen.getByLabelText("Nome deste dispositivo"), "Linux Lab");
    await user.click(
      screen.getByRole("button", { name: /Iniciar (novo )?pareamento/ }),
    );

    await waitFor(() => expect(screen.getByText("PAIR2345")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Cancelar" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_pairing_cancel", {
        baseUrl: "https://memcard.home.arpa",
        pollingSecret: "s".repeat(40),
        allowInsecureLocalHttp: false,
      });
    });
    if (prevImpl) invokeMock.mockImplementation(prevImpl);
  });

  it("ConnectPage handles revoked device state and removes local credentials", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "server_fetch_me") {
        throw {
          code: "AUTH_REVOKED",
          message: "Este dispositivo foi revogado no painel.",
          retryable: false,
          details: null,
        };
      }
      if (cmd === "server_disconnect") {
        return undefined;
      }
      return prevImpl ? prevImpl(cmd, args) : null;
    });

    renderLive("/connect");
    await waitFor(() => expect(screen.getByText("Acesso revogado")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Remover credencial local" }));
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith("server_disconnect", undefined));
    if (prevImpl) invokeMock.mockImplementation(prevImpl);
  });

  it("PcSyncPage shows tool diagnostics and triggers checksum-verified recovery", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "pc_agent_status") {
        const base = (await (prevImpl ? prevImpl(cmd, args) : null)) as Record<string, unknown>;
        return {
          ...base,
          rcloneAvailable: false,
          tools: [
            {
              name: "rclone",
              available: false,
              origin: "missing",
              version: null,
              expectedVersion: "1.70.3",
              license: "MIT",
              path: null,
              installable: true,
            },
            {
              name: "ludusavi",
              available: true,
              origin: "bundled",
              version: "ludusavi 0.31.0",
              expectedVersion: "0.31.0",
              license: "MIT",
              path: "/app/resources/tools/ludusavi",
              installable: true,
            },
          ],
        };
      }
      if (cmd === "tools_install_or_repair") {
        return {
          operationId: "op-tool-1",
          kind: "tools_install",
          status: "completed",
          progressPct: 100,
          stage: "Concluído",
          message: "rclone pronto (rclone v1.70.3)",
          errorCode: null,
          createdAt: "2026-12-25T12:00:00Z",
          startedAt: "2026-12-25T12:00:00Z",
          finishedAt: "2026-12-25T12:00:01Z",
        };
      }
      return prevImpl ? prevImpl(cmd, args) : null;
    });

    renderLive("/pc-sync");
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: "Instalar / Recuperar" }).length).toBeGreaterThan(0),
    );
    await user.click(screen.getAllByRole("button", { name: "Instalar / Recuperar" })[0]);
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("tools_install_or_repair", { toolName: "rclone" });
    });
    if (prevImpl) invokeMock.mockImplementation(prevImpl);
  });

  it("GamesPage renders live server catalog with cache indicator and numeric ID link", async () => {
    renderLive("/games");
    await waitFor(() => expect(screen.getByText(/Chrono Trigger/)).toBeInTheDocument());
    expect(screen.getByText(/Exibindo dados do cache local/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Chrono Trigger/ })).toHaveAttribute("href", "/games/7");
  });

  it("GameDetailPage toggles favorite via real write IPC", async () => {
    const user = userEvent.setup();
    renderLive("/games/7");
    await waitFor(() => expect(screen.getByText("Chrono Trigger")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Favoritar jogo" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_toggle_game_favorite", {
        gameId: 7,
        isFavorite: true,
      });
    });
  });

  it("ConflictsPage loads real candidates from server", async () => {
    const user = userEvent.setup();
    renderLive("/conflicts");
    const compareBtn = await screen.findByRole("button", { name: "Comparar e resolver" });
    await user.click(compareBtn);
    await waitFor(() => expect(screen.getByText("chrono_alpha.srm")).toBeInTheDocument());
  });

  it("PcSyncPage displays bundled agent origin and dependency status", async () => {
    renderLive("/pc-sync");
    await waitFor(() => expect(screen.getByText(/Versão: v1\.2\.7 \(bundled\)/)).toBeInTheDocument());
    expect(screen.getByText(/Hollow Knight/)).toBeInTheDocument();
  });

  it("StoragePage displays live storage snapshot", async () => {
    const user = userEvent.setup();
    renderLive("/storage");
    await user.click(await screen.findByRole("tab", { name: "Tarefas e limpeza" }));
    await waitFor(() => expect(screen.getByText("Uso por categoria")).toBeInTheDocument());
    expect(screen.getByText("Simular limpeza")).toBeInTheDocument();
  });

  it("SettingsPage separates local desktop preferences from server settings", async () => {
    const user = userEvent.setup();
    renderLive("/settings");
    await waitFor(() => expect(screen.getByText("Tema")).toBeInTheDocument());
    expect(screen.getByText("Layout compacto")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Administração" }));
    await waitFor(() => expect(screen.getByText(/Steam Deck/)).toBeInTheDocument());
    expect(screen.getByText("Desktop")).toBeInTheDocument();
  });

  it("SteamSrmPage renders Central de Automação Steam and legacy SRM parsers inside AdvancedDetails", async () => {
    const user = userEvent.setup();
    renderLive("/steam-srm");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Biblioteca Steam" })).toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: "Adicionar jogo" })).toBeInTheDocument();
    expect(screen.getByText("Engine nativa ativa")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Jogos detectados nas pastas" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Atalhos .desktop automáticos" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Jogos na Steam" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Avançado" })).not.toBeInTheDocument();

    await user.click(screen.getByText(/Parsers do Steam ROM Manager/));
    expect(screen.getByText("PASTAS CONFIGURADAS")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Escolher e adicionar pasta" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Windows (Proton)" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Nativos / Recompilados" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("SteamSrmPage exposes MemCardLibrary suggestion import and parser editor inline", async () => {
    const user = userEvent.setup();
    renderLive("/steam-srm");
    await user.click(await screen.findByText(/Parsers do Steam ROM Manager/));
    expect(await screen.findByText("Pastas adicionadas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Importar de MemCardLibrary" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revisar alterações" })).toBeInTheDocument();
  });

  it("SteamSrmPage imports MemCardLibrary suggestions into drafts without auto-applying", async () => {
    const user = userEvent.setup();
    renderLive("/steam-srm");
    await user.click(await screen.findByText(/Parsers do Steam ROM Manager/));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Importar de MemCardLibrary" }),
      ).toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Importar de MemCardLibrary" }));
    await waitFor(() =>
      expect(screen.getByDisplayValue("/mnt/ssd/MemCardLibrary/pc-games")).toBeInTheDocument(),
    );
    expect(screen.getByDisplayValue("/mnt/ssd/MemCardLibrary/recomps")).toBeInTheDocument();
    expect(invokeMock).not.toHaveBeenCalledWith("srm_apply_parser", expect.anything());
  });

  it("SteamSrmPage adds a second game directory parser, previews diff and applies payload", async () => {
    const user = userEvent.setup();
    renderLive("/steam-srm");
    await user.click(await screen.findByText(/Parsers do Steam ROM Manager/));
    await waitFor(() =>
      expect(screen.getByDisplayValue("/home/dannielmamede/hydra-games")).toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "+ Escolher e adicionar pasta" }));
    await waitFor(() => expect(screen.getByDisplayValue("/mnt/hd2/Jogos")).toBeInTheDocument());
    expect(screen.getByDisplayValue("MemCard — Windows (Proton · Jogos)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Revisar alterações" }));
    await waitFor(() =>
      expect(
        screen.getByText(/\+ \[MemCard — Windows \(Proton · Jogos\)\] romDirectory: \/mnt\/hd2\/Jogos/),
      ).toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Aplicar parsers" }));
    await waitFor(() =>
      expect(screen.getByText(/Parsers aplicados: 2 parsers MemCard/)).toBeInTheDocument(),
    );

    expect(invokeMock).toHaveBeenCalledWith("srm_apply_parser", {
      userDataDir: "/home/deck/.config/steam-rom-manager/userData",
      parsers: [
        {
          parserId: "179768919582479927",
          configTitle: "MemCard — Windows (Proton)",
          romDirectory: "/home/dannielmamede/hydra-games",
          parserKind: "windows",
          compatToolName: "proton_experimental",
          disabled: false,
        },
        {
          parserId: null,
          configTitle: "MemCard — Windows (Proton · Jogos)",
          romDirectory: "/mnt/hd2/Jogos",
          parserKind: "windows",
          compatToolName: "",
          disabled: false,
        },
      ],
    });
  });

  it("PcSyncPage renders pre-registered game status and opens AddGameSheet", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "pc_agent_status") {
        const base = (await prevImpl?.(cmd, args)) as Record<string, unknown>;
        return {
          ...base,
          games: [
            {
              name: "PreReg Title",
              enabled: true,
              wrapped: true,
              launcher: "steam",
              path: null,
              accessible: false,
              preRegistered: true,
              lastSyncAt: null,
            },
          ],
          wrappedCount: 1,
        };
      }
      if (cmd === "game_list_detected") return [];
      if (cmd === "steam_list_pending_queue") return [];
      if (cmd === "storage_list_libraries") return [];
      if (cmd === "automation_settings_get") {
        return {
          autoImportDetectedGames: false,
          autoSyncDesktopLaunchers: true,
          createDesktopIconsOnDesktop: true,
          cleanOrphanDesktopLaunchers: true,
          sgdbHasKeyringKey: false,
          sgdbHasServerProxy: false,
          sgdbHasSrmKey: false,
          sgdbActiveSource: "none",
        };
      }
      return prevImpl?.(cmd, args);
    });

    renderLive("/pc-sync");
    expect(await screen.findByText("PreReg Title")).toBeInTheDocument();
    expect(screen.getByText("Aguardando 1º save")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Adicionar jogo" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("SettingsPage renders SteamGridDB key section and saves to keyring", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "automation_settings_get") {
        return {
          autoImportDetectedGames: false,
          autoSyncDesktopLaunchers: true,
          createDesktopIconsOnDesktop: true,
          cleanOrphanDesktopLaunchers: true,
          sgdbHasKeyringKey: false,
          sgdbHasServerProxy: true,
          sgdbHasSrmKey: false,
          sgdbActiveSource: "server_proxy",
        };
      }
      if (cmd === "sgdb_key_set") {
        return {
          autoImportDetectedGames: false,
          autoSyncDesktopLaunchers: true,
          createDesktopIconsOnDesktop: true,
          cleanOrphanDesktopLaunchers: true,
          sgdbHasKeyringKey: true,
          sgdbHasServerProxy: true,
          sgdbHasSrmKey: false,
          sgdbActiveSource: "keyring",
        };
      }
      return prevImpl?.(cmd, args);
    });

    renderLive("/settings");
    await user.click(await screen.findByText(/Avançado \(Artes SteamGridDB/i));
    expect(await screen.findByText("SteamGridDB (artes e ícones)")).toBeInTheDocument();
    expect(screen.getByText("Proxy do servidor")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Chave API local do SteamGridDB"), "sgdb-local-test");
    await user.click(screen.getByRole("button", { name: "Salvar no cofre" }));
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith("sgdb_key_set", { apiKey: "sgdb-local-test" }));
    expect(await screen.findByText("Cofre local")).toBeInTheDocument();
  });

  it("GamesPage fetches real game cover via IPC and renders img element", async () => {
    renderLive("/games");
    const img = await screen.findByAltText("Capa de Chrono Trigger");
    expect(img.tagName).toBe("IMG");
    expect(img).toHaveAttribute("src", expect.stringContaining("data:image/png;base64,"));
    expect(invokeMock).toHaveBeenCalledWith("server_get_game_media", {
      gameId: 7,
      kind: "cover",
    });
  });

  it("Sidebar hides Conflitos badge when openConflicts is 0", async () => {
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_get_overview") {
        const base = await prevImpl?.(cmd, args);
        return { ...(base as Record<string, unknown>), openConflicts: 0 };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/shell");
    await waitFor(() => expect(screen.getByText("Conflitos")).toBeInTheDocument());
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith("server_get_overview", { forceRefresh: true }));
    const conflictsLink = screen.getByRole("link", { name: "Conflitos" });
    expect(conflictsLink.textContent).toBe("Conflitos");
  });

  it("Sidebar displays live openConflicts count from server instead of static 2", async () => {
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_get_overview") {
        const base = await prevImpl?.(cmd, args);
        return { ...(base as Record<string, unknown>), openConflicts: 3 };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/shell");
    await waitFor(() => expect(screen.getByRole("link", { name: /Conflitos.*3/ })).toBeInTheDocument());
  });

  it("UiPrefs follows system light theme in Tauri mode without manual toggle button", async () => {
    const originalMatchMedia = window.matchMedia;
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: query === "(prefers-color-scheme: light)",
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }));
    try {
      renderLive("/shell");
      await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
      expect(screen.queryByRole("button", { name: /Tema claro|Tema escuro/ })).not.toBeInTheDocument();
    } finally {
      window.matchMedia = originalMatchMedia;
    }
  });

  it("GameDetailPage renders Steam-style hero banner, menu ⋯, and non-distorted 2:3 cover", async () => {
    const user = userEvent.setup();
    renderLive("/games/7");
    const coverImg = await screen.findByAltText("Capa de Chrono Trigger");
    expect(coverImg.className).toMatch(/coverImgContain/);
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_get_game_media", {
        gameId: 7,
        kind: "banner",
      });
      expect(invokeMock).toHaveBeenCalledWith("server_get_game_media", {
        gameId: 7,
        kind: "cover",
      });
    });
    await user.click(screen.getByRole("button", { name: "Mais ações" }));
    expect(screen.getByRole("menuitem", { name: "Atualizar capa (SteamGridDB)" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Atualizar banner (SteamGridDB)" })).toBeInTheDocument();
  });

  it("GameDetailPage auto-fetches missing unchecked SteamGridDB banner once", async () => {
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_get_game_detail") {
        const base = await prevImpl?.(cmd, args);
        return {
          ...(base as Record<string, unknown>),
          hasBanner: false,
          bannerChecked: false,
          steamgriddbConfigured: true,
        };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/games/7");
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_fetch_game_media_sgdb", {
        gameId: 7,
        kind: "banner",
        force: false,
      });
    });
  });

  it("PcSyncPage toggles wrapper per game and keeps continuous watcher opt-in", async () => {
    const user = userEvent.setup();
    renderLive("/pc-sync");
    const wrapperButton = await screen.findByRole("switch", {
      name: "Ativar automação de Hollow Knight ao abrir e fechar",
    });
    await user.click(wrapperButton);
    await waitFor(() =>
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_set_game_wrapper", {
        gameName: "Hollow Knight",
        enabled: true,
      }),
    );

    await user.click(screen.getByText("Detalhes técnicos e opções avançadas"));
    await user.click(screen.getByRole("button", { name: "Ativar watcher contínuo…" }));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirmar ativação" }));
    await waitFor(() =>
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_set_watch_service", { enabled: true }),
    );
  });

  it("PcSyncPage allows queueing per-game wrapper activation while Steam is running", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "pc_agent_status") {
        const base = await prevImpl?.(cmd, args);
        return { ...(base as Record<string, unknown>), steamRunning: true, pendingCount: 1 };
      }
      if (cmd === "pc_agent_set_game_wrapper") {
        return {
          operationId: "op-pend",
          kind: "pc_agent_wrappers",
          status: "completed",
          progressPct: 100,
          stage: "Pendente — feche o Steam",
          message: "Auto sync de Hollow Knight salvo como pendente.",
          errorCode: null,
          createdAt: "2026-12-25T21:00:00Z",
          startedAt: "2026-12-25T21:00:00Z",
          finishedAt: "2026-12-25T21:00:00Z",
        };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/pc-sync");
    expect(await screen.findByText("Steam está aberta")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fechar Steam e aplicar agora" })).toBeInTheDocument();
    const wrapperButton = await screen.findByRole("switch", {
      name: "Ativar automação de Hollow Knight ao abrir e fechar",
    });
    expect(wrapperButton).not.toBeDisabled();
    await user.click(wrapperButton);
    await waitFor(() =>
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_set_game_wrapper", {
        gameName: "Hollow Knight",
        enabled: true,
      }),
    );
  });

  it("PcSyncPage reflects pending_disable and autoSyncDisabled as off while keeping pending_steam_close on", async () => {
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "pc_agent_status") {
        const base = (await prevImpl?.(cmd, args)) as Record<string, unknown>;
        return {
          ...base,
          steamRunning: true,
          pendingCount: 2,
          games: [
            {
              name: "Game Pending On",
              enabled: true,
              wrapped: false,
              launcher: "steam",
              path: "/saves/on",
              accessible: true,
              wrapperState: "pending_steam_close",
              autoSyncDisabled: false,
            },
            {
              name: "Game Pending Off",
              enabled: true,
              wrapped: true,
              launcher: "steam",
              path: "/saves/off",
              accessible: true,
              wrapperState: "pending_disable",
              autoSyncDisabled: true,
            },
            {
              name: "Game Opted Out",
              enabled: true,
              wrapped: false,
              launcher: "steam",
              path: "/saves/out",
              accessible: true,
              wrapperState: "inactive",
              autoSyncDisabled: true,
            },
          ],
        };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/pc-sync");
    const swOn = await screen.findByRole("switch", {
      name: "Desativar automação de Game Pending On",
    });
    const swOff = await screen.findByRole("switch", {
      name: "Ativar automação de Game Pending Off ao abrir e fechar",
    });
    const swOut = await screen.findByRole("switch", {
      name: "Ativar automação de Game Opted Out ao abrir e fechar",
    });
    expect(swOn).toBeChecked();
    expect(swOff).not.toBeChecked();
    expect(swOut).not.toBeChecked();
    expect(screen.getByText("Desativando")).toBeInTheDocument();
  });

  it("PcSyncPage hides long save paths until expanded", async () => {
    const user = userEvent.setup();
    renderLive("/pc-sync");
    const toggle = await screen.findByRole("button", { name: "Ver pasta" });
    expect(screen.queryByText("/saves/hollow")).not.toBeInTheDocument();
    await user.click(toggle);
    expect(await screen.findByText("/saves/hollow")).toBeInTheDocument();
  });

  it("PcSyncPage explains offline cache and WebDAV status separately", async () => {
    const previous = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "webdav_get_profile") {
        return {
          baseUrl: "https://sync.example.test/webdav",
          username: "memcard",
          credentialRef: "webdav-password",
          allowInsecureLocalHttp: false,
          status: "connected",
          lastCheckedAt: null,
          lastMessage: null,
        };
      }
      if (cmd === "server_get_overview") {
        const snapshot = await previous?.(cmd, args);
        return { ...(snapshot as Record<string, unknown>), fromCache: true };
      }
      return previous?.(cmd, args);
    });
    renderLive("/pc-sync");
    expect(await screen.findByText("Painel offline · cache")).toBeInTheDocument();
    expect(screen.getByText("WebDAV configurado")).toBeInTheDocument();
    expect(screen.getByText(/sincronização direta ainda pode funcionar/i)).toBeInTheDocument();
  });

  it("PcSyncPage warns before enabling the continuous watcher", async () => {
    const user = userEvent.setup();
    renderLive("/pc-sync");
    await user.click(screen.getByText("Detalhes técnicos e opções avançadas"));
    await user.click(screen.getByRole("button", { name: "Ativar watcher contínuo…" }));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(screen.getByText(/pode usar CPU\/I\/O/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(invokeMock).not.toHaveBeenCalledWith("pc_agent_set_watch_service", { enabled: true });
  });



  it("GameDetailPage opens inline restore confirmation and calls server_restore_version", async () => {
    const user = userEvent.setup();
    renderLive("/games/7");
    await waitFor(() => expect(screen.getByText("chrono.srm")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Restaurar" }));
    const confirmInput = await screen.findByPlaceholderText("CONFIRMAR");
    await user.type(confirmInput, "CONFIRMAR");
    await user.click(screen.getByRole("button", { name: "Aplicar restauração" }));

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_restore_version", {
        versionId: 98,
        confirmText: "CONFIRMAR",
      });
    });
    expect(
      await screen.findByText(/restaurada no servidor \(retroarch\/saves\/chrono\.srm\)/),
    ).toBeInTheDocument();
  });

  it("GameDetailPage restores PC game and automatically calls pc_agent_force_pull when checkbox is enabled", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_get_game_detail") {
        const base = await prevImpl?.(cmd, args);
        return {
          ...(base as Record<string, unknown>),
          name: "Hollow Knight",
          platform: "PC",
        };
      }
      if (cmd === "server_restore_version") {
        return {
          versionId: 99,
          gameId: 7,
          restoredPath: "pc/Hollow Knight/Hollow Knight_20-12-2026_01-48-40.zip",
          shortHash: "aaaaaaaaaaaa",
        };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/games/7");
    await waitFor(() => expect(screen.getByText("chrono.srm")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Restaurar" }));
    const checkbox = await screen.findByRole("checkbox", {
      name: /Também aplicar este save neste PC agora/,
    });
    expect(checkbox).toBeChecked();

    await user.type(screen.getByPlaceholderText("CONFIRMAR"), "CONFIRMAR");
    await user.click(screen.getByRole("button", { name: "Aplicar restauração" }));

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_restore_version", {
        versionId: 98,
        confirmText: "CONFIRMAR",
      });
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_force_pull", {
        gameName: "Hollow Knight",
        archiveName: "Hollow Knight_20-12-2026_01-48-40.zip",
      });
    });
  });

  it("GameDetailPage normalizes PC game names across colon/underscore and reports offline_local pull failure", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "pc_agent_status") {
        const base = (await prevImpl?.(cmd, args)) as Record<string, unknown>;
        return {
          ...base,
          games: [
            {
              name: "Hollow Knight: Silksong",
              enabled: true,
              wrapped: true,
              launcher: "steam",
              path: "/saves/silksong",
              accessible: true,
            },
          ],
        };
      }
      if (cmd === "server_get_game_detail") {
        const base = await prevImpl?.(cmd, args);
        return {
          ...(base as Record<string, unknown>),
          name: "Hollow Knight Silksong",
          platform: "PC",
        };
      }
      if (cmd === "server_restore_version") {
        return {
          versionId: 99,
          gameId: 7,
          restoredPath: "pc/Hollow Knight_ Silksong/Hollow Knight_ Silksong_26-12-2026_01-04-02.zip",
          shortHash: "cb71deef46fa",
        };
      }
      if (cmd === "pc_agent_force_pull") {
        return {
          operationId: "op-pull-fail",
          kind: "pc_agent_sync",
          status: "completed",
          message:
            "[Hollow Knight: Silksong] offline_local: Servidor indisponível (directory not found) — usando save local.",
        };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/games/7");
    await waitFor(() => expect(screen.getByText("chrono.srm")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Restaurar" }));
    await user.type(screen.getByPlaceholderText("CONFIRMAR"), "CONFIRMAR");
    await user.click(screen.getByRole("button", { name: "Aplicar restauração" }));

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_force_pull", {
        gameName: "Hollow Knight: Silksong",
        archiveName: "Hollow Knight_ Silksong_26-12-2026_01-04-02.zip",
      });
    });
    expect(
      await screen.findByText(/não foi possível aplicar automaticamente neste PC/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/já pode abrir o jogo/i)).not.toBeInTheDocument();
  });

  it("GameDetailPage Carregar neste PC button confirms and calls pc_agent_force_pull", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_get_game_detail") {
        const base = await prevImpl?.(cmd, args);
        return {
          ...(base as Record<string, unknown>),
          name: "Hollow Knight",
          platform: "PC",
        };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/games/7");
    const pullBtn = await screen.findByRole("button", { name: "Carregar no local" });
    await user.click(pullBtn);
    await user.click(await screen.findByRole("button", { name: /Confirmar carregamento/ }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_force_pull", {
        gameName: "Hollow Knight",
      });
    });
  });

  it("PcSyncPage Baixar do servidor button confirms and calls pc_agent_force_pull", async () => {
    const user = userEvent.setup();
    renderLive("/pc-sync");
    await user.click(await screen.findByRole("button", { name: "Mais ações para Hollow Knight" }));
    await user.click(screen.getByRole("menuitem", { name: /Baixar do servidor/ }));
    await user.click(await screen.findByRole("button", { name: "Baixar e substituir" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("pc_agent_force_pull", {
        gameName: "Hollow Knight",
      });
    });
  });

  it("SwitchRecomps tab saves recomp-only prefs, scans, syncs, force-pulls and wraps", async () => {
    const user = userEvent.setup();
    renderLive("/switch-sync");
    expect(await screen.findByText("Zelda BOTW")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Sudachi" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Salvar preferências" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith(
        "switch_agent_configure",
        expect.objectContaining({
          config: expect.objectContaining({
            jksvProfile: "Daniel",
            autoDiscoverRecomps: true,
            wrapEmulators: false,
            emulatorSaveRoots: [],
          }),
        }),
      );
    });

    await user.click(screen.getByRole("button", { name: "Procurar Nativos / Recompilados" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("switch_agent_run_scan", undefined);
    });

    await user.click(screen.getByRole("button", { name: "Sincronizar todos" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("switch_agent_run_sync", {
        gameName: undefined,
        mode: undefined,
      });
    });

    await user.click(screen.getByRole("button", { name: "Baixar da nuvem" }));
    await user.click(await screen.findByRole("button", { name: "Confirmar" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("switch_agent_force_pull", {
        gameName: "Zelda BOTW",
      });
    });

    await user.click(screen.getByRole("button", { name: "Ativar nos atalhos (Menu + Steam)" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("switch_agent_install_wrappers", {
        includeEmulators: false,
      });
    });

    await user.click(screen.getByRole("button", { name: "Trocar perfil" }));
    await user.click(await screen.findByRole("button", { name: "Maria" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("switch_agent_set_game_profile", {
        jksvFolder: "Zelda BOTW",
        profile: "Maria",
        syncNow: true,
      });
    });
  });

  it("SwitchSyncPage shows mismatch banner and updates connection in one click", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "webdav_get_profile") {
        return {
          baseUrl: "http://192.168.0.81:8080",
          username: "memcard",
          credentialRef: "webdav-password",
          allowInsecureLocalHttp: true,
          status: "connected",
          lastCheckedAt: "2026-12-20T12:00:00Z",
          lastMessage: "OK",
        };
      }
      if (cmd === "switch_agent_status") {
        const base = await prevImpl?.(cmd, args);
        return {
          ...(base as Record<string, unknown>),
          rcloneRemoteConfigured: true,
          rcloneRemoteUrl: "http://192.168.0.81:8083/jksv/",
        };
      }
      return prevImpl?.(cmd, args);
    });
    renderLive("/switch-sync");
    expect(
      await screen.findByText("Conexão de arquivos precisa ser atualizada"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Atualizar conexão agora" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith(
        "switch_agent_configure",
        expect.objectContaining({
          config: expect.objectContaining({ provisionRcloneRemote: true }),
        }),
      );
    });
  });

  it("GameDetailPage renders SwitchProfilePicker for JKSV games and switches profile", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_get_game_detail") {
        const base = await prevImpl?.(cmd, args);
        return {
          ...(base as Record<string, unknown>),
          name: "Zelda BOTW",
          platform: "Nintendo Switch",
          versions: [
            {
              id: 201,
              filename: "Daniel - 2026-12-13.zip",
              relativePath: "jksv/Zelda BOTW/Daniel - 2026-12-13.zip",
              kind: "jksv",
              size: 1200,
              sha256: "a".repeat(64),
              device: "Switch",
              pinned: false,
              note: "",
              integrityStatus: "ok",
              integrityDetail: "",
              modifiedAt: "2026-12-20T10:00:00Z",
              detectedAt: "2026-12-20T10:00:00Z",
              pruned: false,
            },
          ],
        };
      }
      return prevImpl?.(cmd, args);
    });

    renderLive("/games/7");
    expect(await screen.findByTestId("switch-profile-picker")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Maria" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("switch_agent_set_game_profile", {
        jksvFolder: "Zelda BOTW",
        profile: "Maria",
        syncNow: true,
      });
    });
  });

  it("SwitchProfilePicker shows warning callout and link when profile saved without local folder", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_get_game_detail") {
        const base = await prevImpl?.(cmd, args);
        return {
          ...(base as Record<string, unknown>),
          name: "Mario Kart 8 Deluxe",
          platform: "Nintendo Switch",
          versions: [
            {
              id: 202,
              filename: "Daniel - 2026-12-13.zip",
              relativePath: "jksv/Mario Kart 8 Deluxe/Daniel - 2026-12-13.zip",
              kind: "jksv",
              size: 1200,
              sha256: "b".repeat(64),
              device: "Switch",
              pinned: false,
              note: "",
              integrityStatus: "ok",
              integrityDetail: "",
              modifiedAt: "2026-12-20T10:00:00Z",
              detectedAt: "2026-12-20T10:00:00Z",
              pruned: false,
            },
          ],
        };
      }
      if (cmd === "switch_agent_set_game_profile") {
        return {
          id: "op-sw-prof-warn",
          kind: "switch_agent_sync",
          resourceKey: "switch-agent",
          status: "completed",
          progressPct: 100,
          stage: "Perfil salvo (sem pasta local)",
          message:
            "Perfil 'Maria' salvo para 'Mario Kart 8 Deluxe'. Nenhum emulador de Switch foi encontrado configurado neste PC ainda.",
          errorCode: null,
          createdAt: "2026-12-20T11:00:00Z",
          updatedAt: "2026-12-20T11:00:01Z",
          finishedAt: "2026-12-20T11:00:01Z",
        };
      }
      return prevImpl?.(cmd, args);
    });

    renderLive("/games/7");
    await user.click(await screen.findByRole("button", { name: "Maria" }));
    expect(
      await screen.findByText(/Nenhum emulador de Switch foi encontrado configurado/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Configurar Nativos / Recompilados" })).toHaveAttribute(
      "href",
      "/pc-sync?tab=recomps",
    );
  });

  it("deletes a single version with CONFIRMAR and reloads detail", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_delete_version") {
        return {
          gameId: 7,
          gameName: "Hollow Knight",
          platform: "PC",
          gameDeleted: false,
          deletedVersionIds: [101],
          deletedActiveFiles: ["pc/Hollow Knight/save.zip"],
          deletedSnapshots: 1,
          bytesFreed: 2048,
          manifestUpdated: false,
          tombstoneWritten: true,
          remainingVersions: 1,
          localCleaned: true,
          localDetails: ["Estado local limpo."],
          warnings: [],
        };
      }
      return prevImpl?.(cmd, args);
    });

    renderLive("/games/7");
    const menuBtns = await screen.findAllByRole("button", { name: /^Mais ações para / });
    await user.click(menuBtns[0]);
    await user.click(screen.getByRole("menuitem", { name: /Excluir versão/ }));

    const confirmBtn = screen.getByRole("button", { name: "Excluir versão" });
    expect(confirmBtn).toBeDisabled();

    await user.type(screen.getByPlaceholderText("CONFIRMAR"), "CONFIRMAR");
    await user.click(confirmBtn);

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_delete_version", {
        versionId: expect.any(Number),
        confirmText: "CONFIRMAR",
      });
    });
    expect(await screen.findByText(/tombstone gravado para sincronização/)).toBeInTheDocument();
  });

  it("deletes an entire game with CONFIRMAR and redirects to /games with banner", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "server_delete_game") {
        return {
          gameId: 7,
          gameName: "Hollow Knight",
          platform: "PC",
          gameDeleted: true,
          deletedVersionIds: [101, 102],
          deletedActiveFiles: ["pc/Hollow Knight/save.zip"],
          deletedSnapshots: 2,
          bytesFreed: 4096,
          manifestUpdated: false,
          tombstoneWritten: true,
          remainingVersions: 0,
          localCleaned: true,
          localDetails: ["Estado local limpo."],
          warnings: [],
        };
      }
      return prevImpl?.(cmd, args);
    });

    renderLive("/games/7");
    await user.click(await screen.findByRole("button", { name: "Mais ações" }));
    await user.click(screen.getByRole("menuitem", { name: "Apagar todos os saves…" }));
    await user.type(screen.getByPlaceholderText("CONFIRMAR"), "CONFIRMAR");
    await user.click(screen.getByRole("button", { name: "Apagar tudo permanentemente" }));

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_delete_game", {
        gameId: 7,
        confirmText: "CONFIRMAR",
      });
    });
    expect(
      await screen.findByText(/"Hollow Knight" e 2 versões apagadas de todo o sistema/),
    ).toBeInTheDocument();
  });

  it("GameDetailPage shows Atual on latest version, pin/note actions in menu, and opens manual upload modal with native picker", async () => {
    const user = userEvent.setup();
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "local_pick_save_file") {
        return "/home/user/Downloads/chrono.srm";
      }
      if (cmd === "server_upload_game_save") {
        return {
          gameId: 7,
          targetPath: "retroarch/saves/chrono.srm",
          integrityStatus: "ok",
          integrityDetail: "",
        };
      }
      return prevImpl ? prevImpl(cmd, args) : null;
    });

    renderLive("/games/7");
    expect(await screen.findByText("Atual")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Baixar cópia (.zip)" })).toHaveLength(2);
    const menuBtns = screen.getAllByRole("button", { name: /^Mais ações para / });
    await user.click(menuBtns[0]);
    expect(screen.getByRole("menuitem", { name: "Editar nota" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Fixar versão" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.click(menuBtns[1]);
    expect(screen.getByRole("menuitem", { name: "Desafixar versão" })).toBeInTheDocument();
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Enviar save manual…" }));
    expect(screen.getByRole("dialog", { name: "Enviar save manual" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Escolher arquivo…" }));
    await waitFor(() => {
      expect(screen.getByDisplayValue("/home/user/Downloads/chrono.srm")).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: "Enviar save" }));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("server_upload_game_save", {
        gameId: 7,
        targetPath: "retroarch/saves/chrono.srm",
        localFilePath: "/home/user/Downloads/chrono.srm",
        forceCorrupt: false,
      });
    });
  });
});
