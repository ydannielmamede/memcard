import type {
  GameSummaryDto,
  PcConfiguredGameDto,
  SwitchGameDto,
} from "../../services/types";

const KNOWN_MULTI_EXTENSIONS = [
  ".tar.gz",
  ".tar.xz",
  ".tar.zst",
  ".tar.bz2",
  ".tgz",
  ".tbz2",
  ".txz",
  ".zip",
  ".7z",
  ".rar",
  ".tar",
  ".exe",
  ".appimage",
  ".sh",
] as const;

const KNOWN_RELEASE_DOMAINS = [
  "steamrip.com",
  "steamunlocked.net",
  "steamgg.net",
  "ankergames.net",
  "ovagames.com",
  "igggames.com",
  "igg-games.com",
  "gog-games.to",
  "gog-games.com",
  "online-fix.me",
  "fitgirl-repacks.site",
  "dodi-repacks.site",
  "cs.rin.ru",
  "elamigos.site",
  "skidrowreloaded.com",
  "skidrowcodex.net",
  "codex-pc.com",
  "gamebounty.world",
  "rexagames.com",
  "pivigames.blog",
  "game3rb.com",
  "cracked-games.org",
  "ipcgames.com",
  "oceanofgames.com",
  "koyso.com",
  "gload.to",
  "torlock.com",
  "1337x.to",
] as const;

const GENERIC_TLDS = new Set([
  "com",
  "net",
  "org",
  "to",
  "site",
  "me",
  "ru",
  "gg",
  "cc",
  "xyz",
  "info",
  "world",
  "blog",
]);

const TRUNCATE_SINGLE_TOKENS = new Set([
  "steamrip",
  "fitgirl",
  "dodi",
  "elamigos",
  "steamunlocked",
  "steamgg",
  "ankergames",
  "ovagames",
  "igggames",
  "goggames",
  "onlinefix",
  "skidrowreloaded",
  "insaneramzes",
  "xatab",
  "chovka",
  "repack",
  "repacks",
  "preinstalled",
  "cracked",
  "tenoke",
  "codex",
  "hoodlum",
  "razor1911",
  "skidrow",
  "cpy",
  "p2p",
  "dix18",
  "tinyiso",
  "kaos",
  "0xdeadcode",
]);

const TRUNCATE_TOKEN_PAIRS = new Set([
  "online fix",
  "gog games",
  "pre installed",
  "all dlc",
  "all dlcs",
  "incl dlc",
  "incl dlcs",
  "by fitgirl",
  "by dodi",
  "by xatab",
  "by elamigos",
  "by chovka",
  "by kaos",
]);

const TRAILING_TECH_TOKENS = new Set([
  "setup",
  "install",
  "installer",
  "portable",
  "gog",
  "win64",
  "win32",
  "x64",
  "x86",
  "linux",
  "macos",
  "osx",
  "arm64",
  "rune",
  "plaza",
  "reloaded",
  "flt",
  "empress",
  "goldberg",
  "build",
  "update",
  "hotfix",
  "patch",
]);

function basicAlnumKey(raw: string): string {
  return raw
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[:_\-./]+/g, " ")
    .replace(/[^a-z0-9\s]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function isSepChar(ch: string): boolean {
  return ch === "-" || ch === "_" || ch === "." || ch === " " || ch === "\t";
}

function stripTrailingDomains(input: string): string {
  let name = input;
  while (true) {
    name = name.trimEnd();
    const low = name.toLowerCase();
    let stripped = false;

    for (const domain of KNOWN_RELEASE_DOMAINS) {
      for (const cand of [`www.${domain}`, domain]) {
        if (low.endsWith(cand)) {
          const plen = low.length - cand.length;
          const prefix = name.slice(0, plen);
          if (plen > 0 && isSepChar(prefix[prefix.length - 1] ?? "")) {
            const cleanPrefix = prefix.replace(/[\-_. \t]+$/, "").trim();
            if (cleanPrefix) {
              name = cleanPrefix;
              stripped = true;
              break;
            }
          }
        }
      }
      if (stripped) break;
    }
    if (stripped) continue;

    const dotPos = low.lastIndexOf(".");
    if (dotPos > 0) {
      const tld = low.slice(dotPos + 1);
      if (GENERIC_TLDS.has(tld)) {
        const before = low.slice(0, dotPos);
        let sepIdx = -1;
        for (let i = before.length - 1; i >= 0; i -= 1) {
          if (isSepChar(before[i])) {
            sepIdx = i;
            break;
          }
        }
        const host = before.slice(sepIdx + 1);
        if (sepIdx > 0 && /^[a-z0-9-]+$/.test(host) && isSepChar(before[sepIdx])) {
          let cleanPrefix = name.slice(0, sepIdx).replace(/[\-_. \t]+$/, "").trim();
          if (cleanPrefix) {
            if (cleanPrefix.toLowerCase().endsWith("www")) {
              const wPrefix = cleanPrefix.slice(0, -3);
              if (wPrefix && isSepChar(wPrefix[wPrefix.length - 1])) {
                const wTrimmed = wPrefix.replace(/[\-_. \t]+$/, "").trim();
                if (wTrimmed) cleanPrefix = wTrimmed;
              }
            }
            name = cleanPrefix;
            stripped = true;
          }
        }
      }
    }

    if (!stripped) return name;
  }
}

export function cleanGameNameForKey(raw: string): string {
  const original = raw.trim();
  if (!original) return "";

  let name = original;
  const lowName = name.toLowerCase();
  for (const ext of KNOWN_MULTI_EXTENSIONS) {
    if (lowName.endsWith(ext) && name.length > ext.length) {
      name = name.slice(0, -ext.length);
      break;
    }
  }

  name = stripTrailingDomains(name);

  let spaced = "";
  let bDepth = 0;
  let pDepth = 0;
  for (const ch of name) {
    if (ch === "[") bDepth += 1;
    else if (ch === "]") bDepth = Math.max(0, bDepth - 1);
    else if (ch === "(") pDepth += 1;
    else if (ch === ")") pDepth = Math.max(0, pDepth - 1);
    else if (bDepth === 0 && pDepth === 0) {
      spaced += ch === "." || ch === "_" || ch === "-" ? " " : ch;
    }
  }

  const rawTokens = spaced.split(/\s+/).filter(Boolean);
  const tokens: string[] = [];

  for (let i = 0; i < rawTokens.length; i += 1) {
    const tok = rawTokens[i];
    const low = tok.toLowerCase();

    if (tokens.length > 0) {
      const isVersion = /^v\d/.test(low) || /^multi\d+$/.test(low);
      if (isVersion) break;
      if (low === "build" && rawTokens[i + 1] && /^\d/.test(rawTokens[i + 1])) break;
      if (TRUNCATE_SINGLE_TOKENS.has(low)) break;
      const nextTok = rawTokens[i + 1];
      if (nextTok && TRUNCATE_TOKEN_PAIRS.has(`${low} ${nextTok.toLowerCase()}`)) break;
    }
    tokens.push(tok);
  }

  while (tokens.length > 1) {
    const lastLow = tokens[tokens.length - 1].toLowerCase();
    if (TRAILING_TECH_TOKENS.has(lastLow)) {
      tokens.pop();
    } else {
      break;
    }
  }

  return tokens.join(" ").trim() || original;
}

export function hasReleaseNoise(raw: string): boolean {
  const basic = basicAlnumKey(raw);
  const canon = normalizeGameKey(raw);
  return Boolean(basic && canon && basic !== canon);
}

export function normalizeGameKey(raw: string): string {
  return basicAlnumKey(cleanGameNameForKey(raw));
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

export type PcOrigin = "Steam" | "Heroic" | "Standalone" | "Lutris";

export function pcOrigin(game?: PcConfiguredGameDto | null): PcOrigin | null {
  if (!game) return null;
  if (game.heroicRunner || game.launcher === "heroic" || game.wrapperState?.startsWith("heroic_")) {
    return "Heroic";
  }
  switch (game.launcher) {
    case "steam": return game.isNonSteam ? "Standalone" : "Steam";
    case "desktop":
    case "standalone": return "Standalone";
    case "lutris": return "Lutris";
    default: return null;
  }
}

export function pcOriginDetail(game?: PcConfiguredGameDto | null) {
  const origin = pcOrigin(game);
  if (!game?.heroicRunner) return origin;
  const store = { legendary: "Epic Games", gog: "GOG", nile: "Amazon Games" }[game.heroicRunner];
  return `Heroic · ${store}`;
}

// The server holds saves across devices. Only label PC games with a local match.
export function catalogOrigins(pcGames: readonly PcConfiguredGameDto[], games: readonly GameSummaryDto[]) {
  const byTitle = new Map<string, PcOrigin | null>();
  for (const pc of pcGames) {
    const key = normalizeGameKey(pc.name);
    const origin = pcOrigin(pc);
    if (!key || !origin) continue;
    byTitle.set(key, byTitle.has(key) && byTitle.get(key) !== origin ? null : origin);
  }
  const result = new Map<number, PcOrigin>();
  for (const game of games) {
    if (game.platform.trim().toLowerCase() !== "pc") continue;
    const key = normalizeGameKey(game.name);
    const folder = game.latestRelativePath?.replace(/\\/g, "/").match(/^\/*pc\/([^/]+)/i)?.[1];
    const origin = byTitle.has(key) ? byTitle.get(key) : folder && byTitle.get(normalizeGameKey(folder));
    if (origin) result.set(game.id, origin);
  }
  return result;
}

function scorePcGame(pc: PcConfiguredGameDto): number {
  let score = 0;
  if (!hasReleaseNoise(pc.name)) score += 1000;
  if (pc.accessible) score += 200;
  if (pc.wrapped) score += 100;
  if (!pc.preRegistered) score += 50;
  return score;
}

function pickBetterPcGame(a: PcConfiguredGameDto, b: PcConfiguredGameDto): PcConfiguredGameDto {
  const sa = scorePcGame(a);
  const sb = scorePcGame(b);
  if (sb > sa) return b;
  if (sb < sa) return a;
  return b.name.trim().length < a.name.trim().length ? b : a;
}

/**
 * Retorna jogos configurados neste PC (Windows/Proton ou Nativos/Recompilados)
 * que ainda não possuem entrada correspondente no catálogo do servidor.
 * Também deduplica entradas locais equivalentes (ex.: tags de release/site).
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

  // Deduplica pcGames por chave canônica e por appId não vazio.
  const dedupedPc: PcConfiguredGameDto[] = [];
  const keyToIdx = new Map<string, number>();
  const appIdToIdx = new Map<string, number>();

  function storeId(pc: PcConfiguredGameDto) {
    const id = pc.appId?.trim();
    return id && pc.launcher === "heroic" ? `heroic-${id}` : id || "";
  }
  for (const pc of pcGames) {
    const key = normalizeGameKey(pc.name);
    if (!key) continue;
    const appId = storeId(pc);
    const existingByKey = keyToIdx.get(key);
    const existingByAppId = appId ? appIdToIdx.get(appId) : undefined;
    const targetIdx = existingByKey ?? existingByAppId;

    if (targetIdx !== undefined) {
      const winner = pickBetterPcGame(dedupedPc[targetIdx], pc);
      dedupedPc[targetIdx] = winner;
      const winKey = normalizeGameKey(winner.name);
      if (winKey) keyToIdx.set(winKey, targetIdx);
      if (appId) appIdToIdx.set(appId, targetIdx);
      if (storeId(winner)) appIdToIdx.set(storeId(winner), targetIdx);
    } else {
      const idx = dedupedPc.length;
      dedupedPc.push(pc);
      keyToIdx.set(key, idx);
      if (appId) appIdToIdx.set(appId, idx);
    }
  }

  const seenSlugs = new Set<string>();
  const out: LocalOnlyGame[] = [];

  for (const pc of dedupedPc) {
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

  const seenSwitchKeys = new Set<string>();
  for (const sw of switchGames) {
    const key = normalizeGameKey(sw.name);
    const folderKey = normalizeGameKey(sw.jksvFolder);
    if ((key && serverKeys.has(key)) || (folderKey && serverKeys.has(folderKey))) {
      continue;
    }
    if ((key && seenSwitchKeys.has(key)) || (folderKey && seenSwitchKeys.has(folderKey))) {
      continue;
    }
    if (key) seenSwitchKeys.add(key);
    if (folderKey) seenSwitchKeys.add(folderKey);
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
