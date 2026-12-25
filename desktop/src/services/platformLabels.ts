export function formatPlatformLabel(platform: string): string {
  const normalized = platform.trim().toLowerCase();
  if (normalized === "nintendo switch" || normalized === "switch") {
    return "Recompilados";
  }
  return platform;
}

export function isRecompPlatform(platform: string): boolean {
  const normalized = platform.trim().toLowerCase();
  return normalized.includes("recomp") || normalized.includes("switch");
}
