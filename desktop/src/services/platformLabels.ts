export function formatPlatformLabel(platform: string): string {
  const normalized = platform.trim().toLowerCase();
  if (normalized === "nintendo switch" || normalized === "switch") {
    return "Switch";
  }
  return platform;
}

export function isRecompPlatform(platform: string): boolean {
  const normalized = platform.trim().toLowerCase();
  return normalized.includes("recomp") || normalized.includes("switch");
}

export function extractJksvFolder(relativePath?: string | null): string | null {
  if (!relativePath) return null;
  const parts = relativePath
    .replace(/\\/g, "/")
    .split("/")
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length >= 2 && parts[0].toLowerCase() === "jksv") {
    return parts[1];
  }
  return null;
}

export function resolveGamePlatformLabel(
  game: { platform: string; latestRelativePath?: string | null },
  switchGames?: Array<{ jksvFolder: string; source: string }> | null,
): string {
  const normalized = game.platform.trim().toLowerCase();
  if (normalized === "recompilados") {
    return "Recompilados";
  }
  const folder = extractJksvFolder(game.latestRelativePath);
  if (folder && switchGames && switchGames.length > 0) {
    const folderLow = folder.toLowerCase();
    const matchedRecomp = switchGames.some(
      (sw) =>
        sw.source === "recomp" &&
        sw.jksvFolder.trim().toLowerCase() === folderLow,
    );
    if (matchedRecomp) {
      return "Recompilados";
    }
  }
  return formatPlatformLabel(game.platform);
}
