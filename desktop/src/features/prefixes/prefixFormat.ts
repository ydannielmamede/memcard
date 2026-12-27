import type {
  GamePrefixBindingDto,
  PrefixEntryDto,
  PrefixHubSnapshotDto,
  PrefixMode,
  ProtonToolDto,
} from "../../services/types";

export function formatPrefixBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) {
    return "—";
  }
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  const gb = mb / 1024;
  if (gb < 1024) return `${gb.toFixed(1)} GB`;
  return `${(gb / 1024).toFixed(2)} TB`;
}

export function slugifyPrefixName(raw: string): string {
  const cleaned = raw
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return cleaned || "prefix";
}

export function originBadgeMeta(origin: string): {
  tone: "success" | "neutral" | "pinned" | "info";
  shortLabel: string;
} {
  switch (origin) {
    case "memcard_library":
      return { tone: "success", shortLabel: "MemCardLibrary" };
    case "steam_compatdata":
      return { tone: "neutral", shortLabel: "Steam compatdata" };
    case "heroic":
      return { tone: "pinned", shortLabel: "Heroic" };
    case "lutris":
      return { tone: "pinned", shortLabel: "Lutris" };
    case "bottles":
      return { tone: "pinned", shortLabel: "Bottles" };
    case "hydra":
      return { tone: "pinned", shortLabel: "Hydra" };
    case "wine_default":
      return { tone: "pinned", shortLabel: "Wine padrão" };
    default:
      return { tone: "info", shortLabel: "Personalizado" };
  }
}

export function healthBadgeMeta(health: string): {
  tone: "success" | "warning" | "error";
  label: string;
} {
  switch (health) {
    case "corrupted":
      return { tone: "warning", label: "Corrompido" };
    case "missing":
      return { tone: "error", label: "Ausente" };
    default:
      return { tone: "success", label: "Saudável" };
  }
}

export function prefixModeLabel(mode: PrefixMode | string): string {
  switch (mode) {
    case "isolated_library":
      return "Isolado na MemCardLibrary";
    case "shared_existing":
      return "Existente / compartilhado";
    case "cloned":
      return "Clonar / migrar";
    default:
      return "Automático da Steam";
  }
}

export function protonDisplayLabel(
  toolId: string | null | undefined,
  tools: readonly ProtonToolDto[],
): string {
  const clean = (toolId ?? "").trim();
  if (!clean) return "Padrão global da Steam";
  const matched = tools.find((t) => t.id === clean);
  return matched ? matched.displayName : clean;
}

export function isExternalOrigin(origin: string): boolean {
  return (
    origin === "heroic" ||
    origin === "lutris" ||
    origin === "bottles" ||
    origin === "hydra" ||
    origin === "wine_default"
  );
}

export function resolveGamePrefixContext(
  snapshot: PrefixHubSnapshotDto | null,
  gameName: string,
  launcher: string,
): {
  binding: GamePrefixBindingDto | null;
  activePrefix: PrefixEntryDto | null;
  protonLabel: string;
  isOverride: boolean;
} {
  if (!snapshot) {
    return {
      binding: null,
      activePrefix: null,
      protonLabel: "Padrão",
      isOverride: false,
    };
  }

  const nameLow = gameName.trim().toLowerCase();
  const launcherLow = launcher.trim().toLowerCase();

  const binding =
    snapshot.bindings.find(
      (b) =>
        b.gameName.trim().toLowerCase() === nameLow &&
        b.launcher.trim().toLowerCase() === launcherLow,
    ) ??
    snapshot.bindings.find((b) => b.gameName.trim().toLowerCase() === nameLow) ??
    null;

  let activePrefix: PrefixEntryDto | null = null;
  if (binding?.prefixPath) {
    activePrefix =
      snapshot.prefixes.find((p) => p.path === binding.prefixPath) ?? null;
  }
  if (!activePrefix) {
    activePrefix =
      snapshot.prefixes.find((p) =>
        p.linkedGames.some((g) => g.gameName.trim().toLowerCase() === nameLow),
      ) ?? null;
  }

  const hasExplicitOverride =
    binding?.protonTool !== null &&
    binding?.protonTool !== undefined &&
    binding.protonTool.trim() !== "";

  const effectiveToolId = hasExplicitOverride
    ? binding?.protonTool
    : activePrefix?.protonTool ?? snapshot.srmDefaultProton ?? null;

  const isOverride =
    hasExplicitOverride || activePrefix?.protonSource === "override";

  const protonLabel = effectiveToolId
    ? protonDisplayLabel(effectiveToolId, snapshot.protonTools)
    : activePrefix?.protonDisplayName ?? "Padrão Steam";

  return {
    binding,
    activePrefix,
    protonLabel,
    isOverride,
  };
}
