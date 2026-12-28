import type {
  GameSummaryDto,
  PcConfiguredGameDto,
  SwitchGameDto,
} from "../../services/types";

export function normalizeGameKey(raw: string): string {
  return raw
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[:_\-/]+/g, " ")
    .replace(/[^a-z0-9\s]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function slugifyLocalGame(name: string): string {
  const slug = name
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "jogo-local";
}

export type LocalOnlyGame = {
  slug: string;
  name: string;
  platform: string;
  kind: "pc" | "recomp";
  accessible: boolean;
  lastSyncAt: string | null;
  path: string | null;
  pcGame?: PcConfiguredGameDto;
  switchGame?: SwitchGameDto;
};

/**
 * Retorna jogos configurados neste PC (Windows/Proton ou Nativos/Recompilados)
 * que ainda não possuem entrada correspondente no catálogo do servidor.
 */
export function buildLocalOnlyGames(
  serverGames: readonly GameSummaryDto[],
  pcGames: readonly PcConfiguredGameDto[] = [],
  switchGames: readonly SwitchGameDto[] = [],
): LocalOnlyGame[] {
  const serverKeys = new Set<string>();
  for (const g of serverGames) {
    const key = normalizeGameKey(g.name);
    if (key) serverKeys.add(key);
  }

  const seenSlugs = new Set<string>();
  const out: LocalOnlyGame[] = [];

  for (const pc of pcGames) {
    const key = normalizeGameKey(pc.name);
    if (!key || serverKeys.has(key)) continue;
    const baseSlug = slugifyLocalGame(pc.name);
    const slug = seenSlugs.has(baseSlug) ? `${baseSlug}-pc` : baseSlug;
    seenSlugs.add(slug);
    out.push({
      slug,
      name: pc.name,
      platform: "PC",
      kind: "pc",
      accessible: Boolean(pc.accessible),
      lastSyncAt: pc.lastSyncAt ?? null,
      path: pc.path ?? null,
      pcGame: pc,
    });
  }

  for (const sw of switchGames) {
    const key = normalizeGameKey(sw.name);
    const folderKey = normalizeGameKey(sw.jksvFolder);
    if ((key && serverKeys.has(key)) || (folderKey && serverKeys.has(folderKey))) {
      continue;
    }
    const baseSlug = slugifyLocalGame(sw.name);
    const slug = seenSlugs.has(baseSlug) ? `${baseSlug}-recomp` : baseSlug;
    seenSlugs.add(slug);
    out.push({
      slug,
      name: sw.name,
      platform: "PC",
      kind: "recomp",
      accessible: Boolean(sw.exists),
      lastSyncAt: sw.lastSyncAt ?? null,
      path: sw.localDir ?? null,
      switchGame: sw,
    });
  }

  return out;
}
