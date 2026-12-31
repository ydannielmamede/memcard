import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type {
  PrefixEntryDto,
  PrefixHubSnapshotDto,
  ProtonToolDto,
} from "../../../services/types";
import { GamePrefixCard } from "../GamePrefixCard";
import { PrefixAssignSheet } from "../PrefixAssignSheet";
import { PrefixesHubPanel } from "../PrefixesHubPanel";
import { PrefixRemoveDialog } from "../PrefixRemoveDialog";
import { ProtonToolPicker } from "../ProtonToolPicker";

const SAMPLE_TOOLS: ProtonToolDto[] = [
  {
    id: "proton_experimental",
    displayName: "Proton - Experimental",
    source: "steam",
    path: "/steam/common/Proton - Experimental",
    healthy: true,
    healthReason: null,
    isDefaultRecommended: true,
  },
  {
    id: "custom_broken",
    displayName: "Custom Proton Broken",
    source: "custom",
    path: "/steam/compatibilitytools.d/custom_broken",
    healthy: false,
    healthReason: "DLL 0-byte detectada",
    isDefaultRecommended: false,
  },
];

const SAMPLE_PREFIXES: PrefixEntryDto[] = [
  {
    id: "/mnt/ssd/MemCardLibrary/prefixes/alpha",
    name: "alpha",
    path: "/mnt/ssd/MemCardLibrary/prefixes/alpha",
    pfxPath: "/mnt/ssd/MemCardLibrary/prefixes/alpha/pfx",
    origin: "memcard_library",
    originLabel: "MemCardLibrary · ext4",
    readOnly: false,
    libraryId: "lib-ssd",
    libraryLabel: "SSD Principal",
    filesystem: "ext4",
    supportsPosix: true,
    linkedGames: [
      {
        gameName: "Alpha Game",
        launcher: "steam",
        appId: "111",
        mode: "isolated_library",
        isActive: true,
        pendingApply: false,
      },
    ],
    isOrphan: false,
    protonTool: "proton_experimental",
    protonDisplayName: "Proton - Experimental",
    protonSource: "steam_default",
    protonHealthy: true,
    health: "healthy",
    healthReason: null,
    saveFileCount: 3,
    sizeBytes: 512 * 1024 * 1024,
    launchOptionsPreview: 'STEAM_COMPAT_DATA_PATH="/mnt/ssd/MemCardLibrary/prefixes/alpha" %command%',
    launchOptionsSource: "shortcuts.vdf",
  },
  {
    id: "/steam/compatdata/222",
    name: "compatdata/222",
    path: "/steam/compatdata/222",
    pfxPath: "/steam/compatdata/222/pfx",
    origin: "steam_compatdata",
    originLabel: "Steam compatdata",
    readOnly: false,
    libraryId: null,
    libraryLabel: null,
    filesystem: "ext4",
    supportsPosix: true,
    linkedGames: [],
    isOrphan: true,
    protonTool: null,
    protonDisplayName: null,
    protonSource: "steam_default",
    protonHealthy: null,
    health: "healthy",
    healthReason: null,
    saveFileCount: 2,
    sizeBytes: 256 * 1024 * 1024,
    launchOptionsPreview: null,
    launchOptionsSource: null,
  },
  {
    id: "/home/u/Games/Heroic/Prefixes/Ext",
    name: "Heroic / Ext",
    path: "/home/u/Games/Heroic/Prefixes/Ext",
    pfxPath: "/home/u/Games/Heroic/Prefixes/Ext",
    origin: "heroic",
    originLabel: "Heroic · Somente leitura",
    readOnly: true,
    libraryId: null,
    libraryLabel: null,
    filesystem: "ext4",
    supportsPosix: true,
    linkedGames: [],
    isOrphan: false,
    protonTool: null,
    protonDisplayName: null,
    protonSource: "external",
    protonHealthy: null,
    health: "healthy",
    healthReason: null,
    saveFileCount: 1,
    sizeBytes: null,
    launchOptionsPreview: null,
    launchOptionsSource: null,
  },
];

const SAMPLE_SNAPSHOT: PrefixHubSnapshotDto = {
  prefixes: SAMPLE_PREFIXES,
  protonTools: SAMPLE_TOOLS,
  libraries: [
    {
      id: "lib-ssd",
      label: "SSD Principal",
      rootPath: "/mnt/ssd/MemCardLibrary",
      mountPoint: "/mnt/ssd",
      filesystem: "ext4",
      diskKind: "ssd",
      status: "online",
      isDefault: true,
      subdirs: { pcGames: true, recomps: true, prefixes: true, roms: false, staging: false },
      totalBytes: 500_000_000_000,
      freeBytes: 120_000_000_000,
      usedPct: 76,
      supportsLinuxPrefixes: true,
      lowSpaceWarning: false,
      issues: [],
      createdAt: "",
      updatedAt: "",
      lastScannedAt: null,
    },
    {
      id: "lib-ntfs",
      label: "Externo NTFS",
      rootPath: "/mnt/ntfs/MemCardLibrary",
      mountPoint: "/mnt/ntfs",
      filesystem: "ntfs3",
      diskKind: "removable",
      status: "online",
      isDefault: false,
      subdirs: { pcGames: true, recomps: false, prefixes: true, roms: false, staging: false },
      totalBytes: 500_000_000_000,
      freeBytes: 300_000_000_000,
      usedPct: 40,
      supportsLinuxPrefixes: false,
      lowSpaceWarning: false,
      issues: [],
      createdAt: "",
      updatedAt: "",
      lastScannedAt: null,
    },
  ],
  bindings: [],
  steamRunning: false,
  pendingApplyCount: 0,
  healthReport: {
    healthy: true,
    steamRunning: false,
    brokenTools: [],
    corruptedPrefixes: [],
    brokenToolMappings: [],
    preferredHealthyTool: "proton_experimental",
  },
};

describe("Prefixes module", () => {
  it("renders dynamic hub KPIs, filters, and empty state cleanly", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <PrefixesHubPanel
        snapshot={SAMPLE_SNAPSHOT}
        createModalOpen={false}
        onCloseCreateModal={vi.fn()}
        onComputeSizes={vi.fn()}
        onRepairHealth={vi.fn()}
        onRepairSinglePrefix={vi.fn()}
        onOpenDir={vi.fn()}
        onCreatePrefix={vi.fn()}
        onClonePrefix={vi.fn()}
        onRemovePrefix={vi.fn()}
        onAssignGame={vi.fn()}
      />,
    );

    expect(screen.getByText("3 prefixos")).toBeInTheDocument();
    expect(screen.getByText("Atenção necessária")).toBeInTheDocument();
    expect(screen.queryByText("Tudo saudável")).not.toBeInTheDocument();
    expect(screen.getAllByText("1 órfão").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Alpha Game")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Órfãos (1)" }));
    expect(screen.getByText("compatdata/222")).toBeInTheDocument();
    expect(screen.queryByText("Alpha Game")).not.toBeInTheDocument();

    rerender(
      <PrefixesHubPanel
        snapshot={{ ...SAMPLE_SNAPSHOT, prefixes: [] }}
        createModalOpen={false}
        onCloseCreateModal={vi.fn()}
        onComputeSizes={vi.fn()}
        onRepairHealth={vi.fn()}
        onRepairSinglePrefix={vi.fn()}
        onOpenDir={vi.fn()}
        onCreatePrefix={vi.fn()}
        onClonePrefix={vi.fn()}
        onRemovePrefix={vi.fn()}
        onAssignGame={vi.fn()}
      />,
    );

    expect(screen.getByText("0 prefixos")).toBeInTheDocument();
    expect(
      screen.getByText(/Nenhum prefixo Wine\/Proton detectado ainda/i),
    ).toBeInTheDocument();
  });

  it("blocks NTFS library in PrefixAssignSheet and switches CTA when Steam is open", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();

    render(
      <PrefixAssignSheet
        game={{ gameName: "Alpha Game", launcher: "steam", appId: "111", isNonSteam: true }}
        snapshot={{ ...SAMPLE_SNAPSHOT, steamRunning: true }}
        currentPrefix={SAMPLE_PREFIXES[0]}
        onCancel={vi.fn()}
        onSubmit={onSubmit}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Alterar destino" }));
    const ntfsButton = screen.getByRole("button", { name: /Externo NTFS/i });
    expect(ntfsButton).toBeDisabled();
    expect(screen.getByText(/Resumo de destino e guarda de saves/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enfileirar na Steam" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fechar Steam e aplicar" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Enfileirar na Steam" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        gameName: "Alpha Game",
        mode: "isolated_library",
        targetLibraryId: "lib-ssd",
        saveStrategy: "copy_with_backup",
        closeSteamFirst: false,
      }),
    );
  });

  it("auto-selects the game's own library collapsed and redirects with warning when game is on NTFS", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const secondaryHome = {
      ...SAMPLE_SNAPSHOT.libraries[0],
      id: "lib-home",
      label: "home",
      rootPath: "/home/u/MemCardLibrary",
      isDefault: false,
    };
    const snapshotWithHome: PrefixHubSnapshotDto = {
      ...SAMPLE_SNAPSHOT,
      libraries: [...SAMPLE_SNAPSHOT.libraries, secondaryHome],
      gameLibraryHints: [
        {
          gameName: "Hollow Knight Silksong",
          appId: "2208483220",
          installPath: "/home/u/MemCardLibrary/pc-games/Hollow Knight - Silksong",
          libraryId: "lib-home",
        },
        {
          gameName: "NTFS Game",
          appId: "999",
          installPath: "/mnt/ntfs/MemCardLibrary/pc-games/NTFS Game",
          libraryId: "lib-ntfs",
        },
      ],
    };

    const { rerender } = render(
      <PrefixAssignSheet
        game={{ gameName: "Hollow Knight Silksong", launcher: "steam", appId: "2208483220", isNonSteam: true }}
        snapshot={snapshotWithHome}
        onCancel={vi.fn()}
        onSubmit={onSubmit}
      />,
    );

    expect(screen.getByText("Mesma biblioteca do jogo")).toBeInTheDocument();
    expect(screen.getByText("/home/u/MemCardLibrary/prefixes/hollow-knight-silksong/pfx")).toBeInTheDocument();
    expect(screen.queryByLabelText("Nome da pasta do prefixo (slug)")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Aplicar prefixo" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        targetLibraryId: "lib-home",
        mode: "isolated_library",
      }),
    );

    rerender(
      <PrefixAssignSheet
        key="ntfs"
        game={{ gameName: "NTFS Game", launcher: "steam", appId: "999", isNonSteam: true }}
        snapshot={snapshotWithHome}
        onCancel={vi.fn()}
        onSubmit={onSubmit}
      />,
    );
    expect(screen.getByText(/não suporta prefixos Proton/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Externo NTFS/i })).toBeDisabled();
  });

  it("mantém caminho e comando nos detalhes e abre a pasta correta", async () => {
    const user = userEvent.setup();
    const prefix = SAMPLE_PREFIXES[0];
    const onOpenDir = vi.fn();
    const onChangePrefix = vi.fn();
    render(
      <GamePrefixCard
        prefix={prefix}
        binding={null}
        protonLabel="Proton - Experimental"
        isOverride={false}
        onChangePrefix={onChangePrefix}
        onOpenDir={onOpenDir}
      />,
    );

    expect(screen.getByText("Pasta própria em SSD Principal")).toBeVisible();
    expect(screen.getByText("Proton - Experimental")).toBeVisible();
    const details = screen.getByText("Detalhes técnicos");
    expect(details.closest("details")).not.toHaveAttribute("open");
    await user.click(details);
    expect(screen.getByText(prefix.path)).toBeVisible();
    expect(screen.getByText(prefix.launchOptionsPreview!)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Abrir pasta do ambiente" }));
    expect(onOpenDir).toHaveBeenCalledWith(prefix.path);
    await user.click(screen.getByRole("button", { name: "Configurar ambiente…" }));
    expect(onChangePrefix).toHaveBeenCalledOnce();
  });

  it("avisa sobre danos e permite reparar apenas ambientes graváveis", async () => {
    const user = userEvent.setup();
    const onRepair = vi.fn();
    const props = { binding: null, protonLabel: "Padrão Steam", isOverride: false, onChangePrefix: vi.fn(), onRepair };
    const { rerender } = render(
      <GamePrefixCard {...props} prefix={{ ...SAMPLE_PREFIXES[0], health: "corrupted" }} />,
    );
    expect(screen.getByText(/Há arquivos danificados/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Reparar" }));
    expect(onRepair).toHaveBeenCalledWith(SAMPLE_PREFIXES[0].path);
    rerender(<GamePrefixCard {...props} prefix={{ ...SAMPLE_PREFIXES[2], health: "corrupted" }} />);
    expect(screen.getByText("Heroic · Somente leitura")).toBeVisible();
    expect(screen.getByText(/Repare o ambiente no aplicativo de origem/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Reparar" })).not.toBeInTheDocument();
  });

  it("permite voltar ao padrão ao fechar a Steam e avisa sobre versões danificadas", async () => {
    const user = userEvent.setup();
    const onQuickChangeProton = vi.fn();
    render(
      <GamePrefixCard
        prefix={{ ...SAMPLE_PREFIXES[0], protonSource: "override" }}
        binding={null}
        protonLabel="Proton - Experimental"
        isOverride
        protonTools={SAMPLE_TOOLS}
        steamRunning
        onChangePrefix={vi.fn()}
        onQuickChangeProton={onQuickChangeProton}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Trocar versão" }));
    const picker = screen.getByRole("combobox", { name: "Versão do Proton" });
    expect(picker).toHaveValue("proton_experimental");
    await user.selectOptions(picker, "custom_broken");
    expect(screen.getByRole("alert")).toHaveTextContent("DLL 0-byte detectada");
    await user.selectOptions(picker, "");
    await user.click(screen.getByRole("button", { name: "Aplicar ao fechar a Steam" }));
    expect(onQuickChangeProton).toHaveBeenCalledWith(null, false);
    await user.click(await screen.findByRole("button", { name: "Trocar versão" }));
    await user.selectOptions(screen.getByRole("combobox"), "");
    await user.click(screen.getByRole("button", { name: "Fechar Steam e aplicar" }));
    expect(onQuickChangeProton).toHaveBeenLastCalledWith(null, true);
  });

  it("switches only Proton quickly from GamePrefixCard without opening prefix sheet", async () => {
    const user = userEvent.setup();
    const onQuickChangeProton = vi.fn();
    const onChangePrefix = vi.fn();

    render(
      <GamePrefixCard
        prefix={SAMPLE_PREFIXES[0]}
        binding={null}
        protonLabel="Proton - Experimental"
        isOverride={false}
        protonTools={[
          ...SAMPLE_TOOLS,
          {
            id: "proton_11",
            displayName: "Proton 11.0",
            source: "steam",
            path: "/steam/common/Proton 11.0",
            healthy: true,
            healthReason: null,
            isDefaultRecommended: false,
          },
        ]}
        currentProtonTool="proton_experimental"
        steamRunning={false}
        onChangePrefix={onChangePrefix}
        onQuickChangeProton={onQuickChangeProton}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Trocar versão" }));
    expect(screen.getByText(/mantém seus saves/i)).toBeVisible();
    const picker = screen.getByRole("combobox", { name: "Versão do Proton" });
    expect(picker).toHaveValue("proton_experimental");
    expect(screen.getByRole("button", { name: "Aplicar versão" })).toBeDisabled();
    await user.selectOptions(picker, "proton_11");
    await user.click(screen.getByRole("button", { name: "Aplicar versão" }));

    expect(onQuickChangeProton).toHaveBeenCalledWith("proton_11", false);
    expect(onChangePrefix).not.toHaveBeenCalled();
  });

  it("requires explicit acknowledgement in PrefixRemoveDialog when saves exist", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();

    render(
      <PrefixRemoveDialog
        prefix={SAMPLE_PREFIXES[1]}
        onCancel={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    const confirmBtn = screen.getByRole("button", { name: "Mover para quarentena" });
    expect(confirmBtn).toBeDisabled();

    await user.click(screen.getByRole("checkbox"));
    expect(confirmBtn).toBeEnabled();
    await user.click(confirmBtn);
    expect(onConfirm).toHaveBeenCalledWith("quarantine", true);
  });

  it("selects Proton tools including health badges and steam default", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();

    render(
      <ProtonToolPicker
        tools={SAMPLE_TOOLS}
        value="proton_experimental"
        onChange={onChange}
      />,
    );

    await user.click(screen.getByRole("button", { name: /Versão do Proton/i }));
    expect(screen.getByText("Custom Proton Broken")).toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: /Usar padrão global da Steam/i }));
    expect(onChange).toHaveBeenCalledWith("");
  });
});
