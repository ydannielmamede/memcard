import type { SwitchAgentStatusDto } from "../../services/types";

export function extractJksvProfileFromRelPath(relPath: string): string | null {
  const parts = relPath
    .trim()
    .replace(/\\/g, "/")
    .split("/")
    .filter(Boolean);
  if (parts.length < 3 || parts[0].toLowerCase() !== "jksv") {
    return null;
  }
  if (parts.length >= 4) {
    const sub = parts[2].trim();
    if (sub && !sub.startsWith(".") && !["deleted", "pc"].includes(sub.toLowerCase())) {
      return sub;
    }
  }
  const filename = parts[parts.length - 1].trim();
  if (!filename.toLowerCase().endsWith(".zip")) {
    return null;
  }
  let stem = filename.slice(0, -4).trim();
  if (stem.toLowerCase().startsWith("auto - ")) {
    return null;
  }
  let hadPrefix = false;
  for (const prefix of ["PC - ", "Android - "]) {
    if (stem.toLowerCase().startsWith(prefix.toLowerCase())) {
      stem = stem.slice(prefix.length).trim();
      hadPrefix = true;
      break;
    }
  }
  if (!stem) return null;
  const sep = stem.indexOf(" - ");
  if (sep > 0) {
    const prof = stem.slice(0, sep).trim();
    return prof || null;
  }
  return hadPrefix ? stem : null;
}

export function extractJksvFolderFromVersions(
  versions: { relativePath: string }[],
): string | null {
  for (const ver of versions) {
    const parts = ver.relativePath
      .trim()
      .replace(/\\/g, "/")
      .split("/")
      .filter(Boolean);
    if (parts.length >= 3 && parts[0].toLowerCase() === "jksv") {
      const folder = parts[1].trim();
      if (folder && !folder.startsWith(".")) {
        return folder;
      }
    }
  }
  return null;
}

export function extractJksvProfilesFromVersions(
  versions: { relativePath: string }[],
): string[] {
  const map = new Map<string, string>();
  for (const ver of versions) {
    const prof = extractJksvProfileFromRelPath(ver.relativePath);
    if (prof && !map.has(prof.toLowerCase())) {
      map.set(prof.toLowerCase(), prof);
    }
  }
  return Array.from(map.values()).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
}

export function mergeJksvProfiles(...lists: string[][]): string[] {
  const map = new Map<string, string>();
  for (const list of lists) {
    for (const raw of list) {
      const clean = raw.trim();
      if (clean && !map.has(clean.toLowerCase())) {
        map.set(clean.toLowerCase(), clean);
      }
    }
  }
  return Array.from(map.values()).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
}

export function findSelectedJksvProfile(
  status: SwitchAgentStatusDto | null,
  jksvFolder: string,
): string {
  if (!status || !jksvFolder.trim()) return "";
  const target = jksvFolder.trim().toLowerCase();
  for (const [k, v] of Object.entries(status.gameProfiles ?? {})) {
    if (k.trim().toLowerCase() === target && v.trim()) {
      return v.trim();
    }
  }
  const matched = status.games.find(
    (g) => g.jksvFolder.trim().toLowerCase() === target || g.name.trim().toLowerCase() === target,
  );
  if (matched?.profile && matched.profile.trim().toLowerCase() !== status.jksvProfile.trim().toLowerCase()) {
    return matched.profile.trim();
  }
  return "";
}
