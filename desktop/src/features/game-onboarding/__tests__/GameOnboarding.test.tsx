import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AddGameSheet } from "../AddGameSheet";
import { AutoDesktopLaunchersPanel } from "../AutoDesktopLaunchersPanel";
import { DetectedGamesBanner } from "../DetectedGamesBanner";
import { PendingSteamQueueCard } from "../PendingSteamQueueCard";
import type {
  DetectedLibraryGameDto,
  PendingSteamShortcutDto,
  ProtonToolDto,
  StorageLibraryDto,
} from "../../../services/types";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

const sampleLibrary: StorageLibraryDto = {
  id: "lib-alpha",
  label: "NVMe Principal",
  rootPath: "/mnt/nvme/MemCardLibrary",
  mountPoint: "/mnt/nvme",
  filesystem: "ext4",
  diskKind: "ssd",
  status: "online",
  isDefault: true,
  subdirs: {
    pcGames: true,
    recomps: true,
    prefixes: true,
    roms: false,
    staging: true,
  },
  totalBytes: 500_000_000_000,
  freeBytes: 210_000_000_000,
  usedPct: 58,
  supportsLinuxPrefixes: true,
  lowSpaceWarning: false,
  issues: [],
  createdAt: "2026-12-27T10:00:00Z",
  updatedAt: "2026-12-27T10:00:00Z",
  lastScannedAt: null,
};

const sampleProton: ProtonToolDto = {
  id: "proton_experimental",
  displayName: "Proton - Experimental",
  source: "steam",
  path: "/opt/proton",
  healthy: true,
  healthReason: null,
  isDefaultRecommended: true,
};

const sampleDetected: DetectedLibraryGameDto = {
  id: "det-1",
  libraryId: "lib-alpha",
  libraryLabel: "NVMe Principal",
  subdir: "pc-games",
  folderName: "SampleQuest",
  folderPath: "/mnt/nvme/MemCardLibrary/pc-games/SampleQuest",
  gameKind: "windows",
  candidateExe: "/mnt/nvme/MemCardLibrary/pc-games/SampleQuest/SampleQuest.exe",
  candidateScore: 95,
  ignoredAuxCount: 2,
  ludusaviTitle: "Sample Quest",
  status: "detected",
  folderMtimeSecs: 1700000000,
  folderSizeBytes: 500000,
  detectedAt: "2026-12-27T11:00:00Z",
  updatedAt: "2026-12-27T11:00:00Z",
};

const samplePending: PendingSteamShortcutDto = {
  id: "pend-1",
  gameKey: "steam::sample-quest",
  gameName: "Sample Quest",
  appId: "2147483650",
  launchId: "9223372045444710400",
  gameKind: "windows",
  status: "pending",
  lastError: null,
  createdAt: "2026-12-27T11:05:00Z",
  updatedAt: "2026-12-27T11:05:00Z",
};

describe("game-onboarding components (dynamic, zero Figma hardcoding)", () => {
  beforeEach(() => {
    invokeMock.mockReset();
  });

  it("DetectedGamesBanner renders empty state and dynamic cards with actions", async () => {
    const user = userEvent.setup();
    const onConfigure = vi.fn();
    const onDismiss = vi.fn();

    const { rerender } = render(
      <DetectedGamesBanner
        games={[]}
        mode="section"
        onConfigure={onConfigure}
        onDismiss={onDismiss}
      />,
    );
    expect(
      screen.getByText("Nenhum jogo novo aguardando configuração nas pastas monitoradas."),
    ).toBeInTheDocument();

    rerender(
      <DetectedGamesBanner
        games={[sampleDetected]}
        mode="section"
        onConfigure={onConfigure}
        onDismiss={onDismiss}
      />,
    );
    expect(screen.getByText("SampleQuest")).toBeInTheDocument();
    expect(screen.getByText("1 novo")).toBeInTheDocument();
    expect(screen.getByText(/2 auxiliares ignorados/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Configurar em 1 clique" }));
    expect(onConfigure).toHaveBeenCalledWith(sampleDetected);

    await user.click(screen.getByRole("button", { name: "Ignorar" }));
    expect(onDismiss).toHaveBeenCalledWith("det-1");
  });

  it("PendingSteamQueueCard hides when empty and expands queue details", async () => {
    const user = userEvent.setup();
    const onApply = vi.fn();
    const onRemove = vi.fn();

    const { container, rerender } = render(
      <PendingSteamQueueCard items={[]} onApplyNow={onApply} onRemoveItem={onRemove} />,
    );
    expect(container).toBeEmptyDOMElement();

    rerender(
      <PendingSteamQueueCard
        items={[samplePending]}
        onApplyNow={onApply}
        onRemoveItem={onRemove}
      />,
    );
    expect(screen.getByText("1 alteração aguardando a Steam fechar")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Ver fila…" }));
    expect(screen.getByText("AppID 2147483650")).toBeInTheDocument();

    await user.click(screen.getByLabelText("Reabrir a Steam automaticamente após aplicar a fila"));
    await user.click(screen.getByRole("button", { name: "Fechar Steam e aplicar agora" }));
    expect(onApply).toHaveBeenCalledWith(true);

    await user.click(screen.getByRole("button", { name: "Remover" }));
    expect(onRemove).toHaveBeenCalledWith("pend-1");
  });

  it("AutoDesktopLaunchersPanel merges pending queue rows and fires toggles", async () => {
    const user = userEvent.setup();
    const onToggleDesktop = vi.fn();
    const onToggleClean = vi.fn();
    const onSync = vi.fn();

    render(
      <AutoDesktopLaunchersPanel
        items={[
          {
            appId: "3000000001",
            launchId: "12884901892352245760",
            name: "Existing Native",
            iconStatus: "local",
            iconPath: "/tmp/icon.png",
            desktopPath: "/home/u/.local/share/applications/memcard-srm-3000000001.desktop",
            action: "update",
            iconSource: "sgdb_cache",
            targetLabel: "Menu + Desktop",
            pendingSteam: false,
          },
        ]}
        pendingQueue={[samplePending]}
        autoSyncEnabled
        createOnDesktop
        cleanOrphans
        lastOrphansRemoved={2}
        onToggleDesktop={onToggleDesktop}
        onToggleCleanOrphans={onToggleClean}
        onSyncNow={onSync}
      />,
    );

    expect(screen.getByText(/1 ativo · 2 órfãos limpos/)).toBeInTheDocument();
    expect(screen.getByText("Existing Native")).toBeInTheDocument();
    expect(screen.getByText("Sample Quest")).toBeInTheDocument();
    expect(screen.getByText("◷ Aguardando Steam")).toBeInTheDocument();
    expect(screen.getByText("Ícone SGDB (cache)")).toBeInTheDocument();

    await user.click(screen.getByRole("switch", { name: "Criar atalhos na Área de Trabalho" }));
    expect(onToggleDesktop).toHaveBeenCalledWith(false);

    await user.click(screen.getByRole("switch", { name: "Limpar atalhos .desktop órfãos" }));
    expect(onToggleClean).toHaveBeenCalledWith(false);

    await user.click(screen.getByRole("button", { name: "Sincronizar .desktop" }));
    expect(onSync).toHaveBeenCalled();
  });

  it("AddGameSheet Step 1 switches tabs, keeps delete-archive unchecked, and advances to Step 2", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onCompleted = vi.fn();

    invokeMock.mockImplementation(async (cmd: string) => {
      switch (cmd) {
        case "game_pick_source_file":
          return "/home/u/Downloads/SampleQuest.zip";
        case "game_inspect_source":
          return {
            sourceType: "archive",
            sourcePath: "/home/u/Downloads/SampleQuest.zip",
            suggestedName: "Sample Quest",
            suggestedKind: "windows",
            sizeBytes: 1024 * 1024 * 50,
            archiveFormat: "zip",
            extractorAvailable: true,
            candidates: [],
            ignoredAuxCount: 0,
            ignoredAuxSamples: [],
            computedAppId: null,
            computedLaunchId: null,
          };
        case "game_extract_archive":
          return {
            operationId: "op-ext",
            destinationDir: "/mnt/nvme/MemCardLibrary/pc-games/Sample Quest",
            deletedArchive: false,
            inspection: {
              sourceType: "folder",
              sourcePath: "/mnt/nvme/MemCardLibrary/pc-games/Sample Quest",
              suggestedName: "Sample Quest",
              suggestedKind: "windows",
              sizeBytes: 1024 * 1024 * 90,
              archiveFormat: null,
              extractorAvailable: true,
              candidates: [
                {
                  path: "/mnt/nvme/MemCardLibrary/pc-games/Sample Quest/SampleQuest.exe",
                  relativePath: "SampleQuest.exe",
                  kind: "windows",
                  score: 95,
                  sizeBytes: 1024 * 1024 * 4,
                  isRecommended: true,
                },
              ],
              ignoredAuxCount: 1,
              ignoredAuxSamples: ["unins000.exe"],
              computedAppId: "2222222222",
              computedLaunchId: "9544371770000000000",
            },
          };
        case "game_lookup_ludusavi_titles":
          return [{ title: "Sample Quest", exact: true, score: 100, source: "ludusavi_cli" }];
        case "game_search_sgdb_artwork":
          return {
            source: "keyring",
            sgdbGameId: "777",
            sgdbGameName: "Sample Quest",
            verticalGrids: [{ url: "https://cdn2.steamgriddb.com/grid/1.png", thumb: "https://cdn2.steamgriddb.com/grid/1.png", width: 600, height: 900, mime: "image/png" }],
            horizontalGrids: [],
            heroes: [],
            logos: [],
            icons: [{ url: "https://cdn2.steamgriddb.com/icon/1.ico", thumb: "https://cdn2.steamgriddb.com/icon/1.ico", width: 64, height: 64, mime: "image/x-icon" }],
          };
        case "game_fetch_image_preview":
          return "data:image/png;base64,iVBORw0KGgo=";
        case "game_commit_pipeline":
          return {
            appId: "2222222222",
            launchId: "9544371770000000000",
            gameName: "Sample Quest",
            gameKind: "windows",
            exePath: "/mnt/nvme/MemCardLibrary/pc-games/Sample Quest/SampleQuest.exe",
            prefixPath: "/mnt/nvme/MemCardLibrary/prefixes/sample-quest",
            queuedForSteamClose: true,
            shortcutsUpdated: 0,
            compatMappingUpdated: 0,
            gridFilesWritten: 2,
            desktopLaunchersSynced: 0,
            orphansRemoved: 0,
            warnings: [],
          };
        default:
          return undefined;
      }
    });

    render(
      <AddGameSheet
        steamRunning
        libraries={[sampleLibrary]}
        protonTools={[sampleProton]}
        createDesktopIconsOnDesktop={false}
        onClose={onClose}
        onCompleted={onCompleted}
      />,
    );

    const deleteCheckbox = screen.getByRole("checkbox", {
      name: /Remover arquivo compactado após extrair/i,
    });
    expect(deleteCheckbox).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: "Escolher arquivo…" }));
    expect(await screen.findByText("SampleQuest.zip")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Extrair e revisar…" }));
    await waitFor(() =>
      expect(screen.getByText(/Passo 2 de 2 · Revisão inteligente/)).toBeInTheDocument(),
    );

    expect(screen.getByText("Resumo do pipeline automático")).toBeInTheDocument();
    await waitFor(() => {
      const coverImg = screen.getByAltText("Capa de Sample Quest");
      expect(coverImg).toHaveAttribute("src", "data:image/png;base64,iVBORw0KGgo=");
    });
    const iconImg = screen.getByAltText("Ícone real");
    expect(iconImg).toHaveAttribute("src", "data:image/png;base64,iVBORw0KGgo=");
    expect(invokeMock).toHaveBeenCalledWith("game_fetch_image_preview", {
      source: "https://cdn2.steamgriddb.com/grid/1.png",
    });
    expect(invokeMock).toHaveBeenCalledWith("game_fetch_image_preview", {
      source: "https://cdn2.steamgriddb.com/icon/1.ico",
    });
    expect(screen.getByText(/Menu · Ícone real/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fechar Steam e finalizar" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Salvar na fila" }));
    await waitFor(() => expect(onCompleted).toHaveBeenCalled());
  });

  it("AddGameSheet auto-selects the game's own library for the isolated prefix", async () => {
    const user = userEvent.setup();
    const homeLib: StorageLibraryDto = {
      ...sampleLibrary,
      id: "lib-home",
      label: "Home SSD",
      rootPath: "/home/u/MemCardLibrary",
      mountPoint: "/home",
      isDefault: false,
    };
    const detectedHome: DetectedLibraryGameDto = {
      ...sampleDetected,
      libraryId: "lib-home",
      libraryLabel: "Home SSD",
      folderPath: "/home/u/MemCardLibrary/pc-games/SampleQuest",
      candidateExe: "/home/u/MemCardLibrary/pc-games/SampleQuest/SampleQuest.exe",
    };

    invokeMock.mockImplementation(async (cmd: string) => {
      if (cmd === "game_inspect_source") {
        return {
          sourceType: "folder",
          sourcePath: detectedHome.folderPath,
          suggestedName: "SampleQuest",
          suggestedKind: "windows",
          sizeBytes: 500000,
          archiveFormat: null,
          extractorAvailable: true,
          candidates: [
            {
              path: detectedHome.candidateExe,
              relativePath: "SampleQuest.exe",
              kind: "windows",
              score: 95,
              sizeBytes: 500000,
              isRecommended: true,
            },
          ],
          ignoredAuxCount: 0,
          ignoredAuxSamples: [],
          computedAppId: "123456",
          computedLaunchId: "123456",
        };
      }
      if (cmd === "game_lookup_ludusavi_titles") return [];
      if (cmd === "game_search_sgdb_artwork") {
        return {
          source: "none",
          sgdbGameId: null,
          sgdbGameName: null,
          verticalGrids: [],
          horizontalGrids: [],
          heroes: [],
          logos: [],
          icons: [],
        };
      }
      return undefined;
    });

    render(
      <AddGameSheet
        steamRunning={false}
        libraries={[sampleLibrary, homeLib]}
        protonTools={[sampleProton]}
        initialDetectedGame={detectedHome}
        onClose={vi.fn()}
        onCompleted={vi.fn()}
      />,
    );

    expect(await screen.findByText(/Isolado · Home SSD\/prefixes/)).toBeInTheDocument();
    expect(screen.getByText("Mesma biblioteca do jogo")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Alterar…" }));
    const libSelect = screen.getByLabelText("Biblioteca do prefixo") as HTMLSelectElement;
    expect(libSelect.value).toBe("lib-home");
  });

  it("AddGameSheet re-searches SGDB artwork when game name is edited in Step 2", async () => {
    const user = userEvent.setup();
    const detected: DetectedLibraryGameDto = {
      ...sampleDetected,
      folderName: "Hollow",
    };
    const sgdbQueries: string[] = [];

    invokeMock.mockImplementation(async (cmd: string, args?: { query?: string }) => {
      if (cmd === "game_inspect_source") {
        return {
          sourceType: "folder",
          sourcePath: detected.folderPath,
          suggestedName: "Hollow",
          suggestedKind: "windows",
          sizeBytes: 500000,
          archiveFormat: null,
          extractorAvailable: true,
          candidates: [
            {
              path: detected.candidateExe,
              relativePath: "hollow_knight.exe",
              kind: "windows",
              score: 95,
              sizeBytes: 500000,
              isRecommended: true,
            },
          ],
          ignoredAuxCount: 0,
          ignoredAuxSamples: [],
          computedAppId: "2448599789",
          computedLaunchId: "2448599789",
        };
      }
      if (cmd === "game_lookup_ludusavi_titles") return [];
      if (cmd === "game_search_sgdb_artwork") {
        const q = args?.query ?? "";
        sgdbQueries.push(q);
        if (q === "Hollow Knight") {
          return {
            source: "keyring",
            sgdbGameId: "123",
            sgdbGameName: "Hollow Knight",
            verticalGrids: [{ url: "https://cdn2.steamgriddb.com/grid/hk.png", thumb: "https://cdn2.steamgriddb.com/grid/hk.png", width: 600, height: 900, mime: "image/png" }],
            horizontalGrids: [],
            heroes: [],
            logos: [],
            icons: [],
          };
        }
        return {
          source: "none",
          sgdbGameId: null,
          sgdbGameName: null,
          verticalGrids: [],
          horizontalGrids: [],
          heroes: [],
          logos: [],
          icons: [],
        };
      }
      if (cmd === "game_fetch_image_preview") {
        return "data:image/png;base64,iVBORw0KGgo=";
      }
      return undefined;
    });

    render(
      <AddGameSheet
        steamRunning={false}
        libraries={[sampleLibrary]}
        protonTools={[sampleProton]}
        initialDetectedGame={detected}
        onClose={vi.fn()}
        onCompleted={vi.fn()}
      />,
    );

    const nameInput = await screen.findByLabelText("Nome na Steam");
    await waitFor(() => expect(sgdbQueries).toContain("Hollow"));

    await user.clear(nameInput);
    await user.type(nameInput, "Hollow Knight");

    await waitFor(
      () => {
        expect(sgdbQueries).toContain("Hollow Knight");
      },
      { timeout: 1500 },
    );

    await waitFor(() => {
      expect(screen.getByAltText("Capa de Hollow Knight")).toHaveAttribute(
        "src",
        "data:image/png;base64,iVBORw0KGgo=",
      );
    });
  });
});
