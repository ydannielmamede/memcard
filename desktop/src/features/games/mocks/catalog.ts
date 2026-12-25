import celesteCover from "../../../assets/games/celeste.png";
import hollowKnightCover from "../../../assets/games/hollow-knight.png";
import stardewValleyCover from "../../../assets/games/stardew-valley.png";
import zeldaCover from "../../../assets/games/zelda-ocarina-of-time.png";

export type GameBadgeTone = "selection" | "warning" | "success";

export type GameVersionPinState = "none" | "pinned" | "can-pin";

export type GameVersionEntry = {
  id: string;
  isLatest: boolean;
  headline: string;
  size: string;
  sha256: string;
  note: string;
  integrityLabel: string;
  pinState: GameVersionPinState;
};

export type CatalogGame = {
  slug: string;
  title: string;
  eyebrow: string;
  cover: string;
  coverBg?: string;
  platformsLabel: string;
  platforms: readonly string[];
  versionsCount: number;
  versionsSummary: string;
  versionsDetailTitle: string;
  lastActivityShort: string;
  lastActivityDetail: string;
  slotLabel?: string;
  badge: {
    label: string;
    tone: GameBadgeTone;
  };
  isFavorite: boolean;
  hasActivityToday: boolean;
  history: readonly GameVersionEntry[];
};

export type GamesVariant = "cards" | "table" | "platform-pc" | "favorites" | "today";

export const GAMES_DIALOG_IDS = {
  search: "2:3313",
  platformFilter: "2:3289",
  favoritesFilter: "2:3297",
  activityFilter: "2:3305",
  pinVersion: "2:2995",
  restrictedAction: "2:3223",
} as const;

export const CATALOG_GAMES: readonly CatalogGame[] = [
  {
    slug: "hollow-knight",
    title: "Hollow Knight",
    eyebrow: "HOLLOW KNIGHT",
    cover: hollowKnightCover,
    coverBg: "#203752",
    platformsLabel: "Windows (Proton) · Recompilados",
    platforms: ["PC", "Recompilados"],
    versionsCount: 24,
    versionsSummary: "24 versões",
    versionsDetailTitle: "24 versões catalogadas",
    lastActivityShort: "Hoje, 14:16",
    lastActivityDetail: "atividade hoje, 14:16",
    slotLabel: "Slot 1",
    badge: {
      label: "Abrir histórico ↗",
      tone: "selection",
    },
    isFavorite: true,
    hasActivityToday: true,
    history: [
      {
        id: "hk-1",
        isLatest: true,
        headline: "Hoje, 14:16  ·  Recompilados · importação",
        size: "388 KB",
        sha256: "d8b7c3a9f0e152647d61e45f489bbd19c702395847a0f6721e18932cf661b7d2",
        note: "Palácio Branco · antes do chefe",
        integrityLabel: "✓ Integridade verificada",
        pinState: "can-pin",
      },
      {
        id: "hk-2",
        isLatest: false,
        headline: "Hoje, 13:42  ·  Aurora · PC Linux · sincronização",
        size: "384 KB",
        sha256: "49bed3268a2f71c039d44bfa7e10cc062718b805b49c089f263cdd65101dff27",
        note: "Banco salvo em Dirtmouth",
        integrityLabel: "✓ Integridade verificada",
        pinState: "pinned",
      },
      {
        id: "hk-3",
        isLatest: false,
        headline: "Ontem, 22:10  ·  Aurora · PC Linux · snapshot",
        size: "382 KB",
        sha256: "82b433ad5ee61283f730a20dbe16791d382fe6852ea49206461e073b2781884c",
        note: "Snapshot antes da sincronização",
        integrityLabel: "✓ Integridade verificada",
        pinState: "can-pin",
      },
    ],
  },
  {
    slug: "celeste",
    title: "Celeste",
    eyebrow: "CELESTE",
    cover: celesteCover,
    platformsLabel: "Windows (Proton) · Recompilados",
    platforms: ["PC", "Recompilados"],
    versionsCount: 16,
    versionsSummary: "16 versões",
    versionsDetailTitle: "16 versões catalogadas",
    lastActivityShort: "Hoje, 12:54",
    lastActivityDetail: "atividade 19 dez, 12:54",
    badge: {
      label: "△ Conflito aberto",
      tone: "warning",
    },
    isFavorite: false,
    hasActivityToday: true,
    history: [
      {
        id: "celeste-1",
        isLatest: true,
        headline: "19 dez, 12:54  ·  Recompilados · sincronização",
        size: "28 KB",
        sha256: "8b7c3a9f0e152647d61e45f489bbd19c702395847a0f6721e18932cf661b7d2d",
        note: "Capítulo 7 · antes do último trecho",
        integrityLabel: "✓ Integridade verificada",
        pinState: "none",
      },
      {
        id: "celeste-2",
        isLatest: false,
        headline: "18 dez, 19:40  ·  Recompilados · sincronização",
        size: "28 KB",
        sha256: "9bed3268a2f71c039d44bfa7e10cc062718b805b49c089f263cdd65101dff274",
        note: "Versão anterior preservada",
        integrityLabel: "✓ Integridade verificada",
        pinState: "pinned",
      },
      {
        id: "celeste-3",
        isLatest: false,
        headline: "17 dez, 21:10  ·  Recompilados · snapshot",
        size: "28 KB",
        sha256: "2b433ad5ee61283f730a20dbe16791d382fe6852ea49206461e073b2781884c8",
        note: "Snapshot antes da sincronização",
        integrityLabel: "✓ Integridade verificada",
        pinState: "none",
      },
    ],
  },
  {
    slug: "zelda-ocarina-of-time",
    title: "Zelda: Ocarina of Time",
    eyebrow: "ZELDA: OCARINA OF TIME",
    cover: zeldaCover,
    platformsLabel: "N64 · RetroArch",
    platforms: ["N64", "RetroArch"],
    versionsCount: 12,
    versionsSummary: "12 versões",
    versionsDetailTitle: "12 versões catalogadas",
    lastActivityShort: "Ontem, 21:05",
    lastActivityDetail: "atividade 18 dez, 21:05",
    badge: {
      label: "✓ Verificado",
      tone: "success",
    },
    isFavorite: false,
    hasActivityToday: false,
    history: [
      {
        id: "zelda-1",
        isLatest: true,
        headline: "18 dez, 21:05  ·  Aurora · RetroArch · sincronização",
        size: "32 KB",
        sha256: "b7c3a9f0e152647d61e45f489bbd19c702395847a0f6721e18932cf661b7d2d8",
        note: "Templo da Floresta · entrada",
        integrityLabel: "✓ Integridade verificada",
        pinState: "none",
      },
      {
        id: "zelda-2",
        isLatest: false,
        headline: "18 dez, 19:40  ·  Aurora · RetroArch · sincronização",
        size: "32 KB",
        sha256: "bed3268a2f71c039d44bfa7e10cc062718b805b49c089f263cdd65101dff2749",
        note: "Versão anterior preservada",
        integrityLabel: "✓ Integridade verificada",
        pinState: "pinned",
      },
      {
        id: "zelda-3",
        isLatest: false,
        headline: "17 dez, 21:10  ·  Aurora · RetroArch · snapshot",
        size: "32 KB",
        sha256: "b433ad5ee61283f730a20dbe16791d382fe6852ea49206461e073b2781884c82",
        note: "Snapshot antes da sincronização",
        integrityLabel: "✓ Integridade verificada",
        pinState: "none",
      },
    ],
  },
  {
    slug: "stardew-valley",
    title: "Stardew Valley",
    eyebrow: "STARDEW VALLEY",
    cover: stardewValleyCover,
    platformsLabel: "PC · Android",
    platforms: ["PC", "Android"],
    versionsCount: 32,
    versionsSummary: "32 versões",
    versionsDetailTitle: "32 versões catalogadas",
    lastActivityShort: "Hoje, 13:27",
    lastActivityDetail: "atividade 19 dez, 13:27",
    badge: {
      label: "✓ Verificado",
      tone: "success",
    },
    isFavorite: true,
    hasActivityToday: true,
    history: [
      {
        id: "stardew-1",
        isLatest: true,
        headline: "19 dez, 13:27  ·  Pixel 7 · Android · sincronização",
        size: "6,8 MB",
        sha256: "7c3a9f0e152647d61e45f489bbd19c702395847a0f6721e18932cf661b7d2d8b",
        note: "Fazenda Ipê · outono, dia 14",
        integrityLabel: "✓ Integridade verificada",
        pinState: "none",
      },
      {
        id: "stardew-2",
        isLatest: false,
        headline: "18 dez, 19:40  ·  Pixel 7 · Android · sincronização",
        size: "6,8 MB",
        sha256: "ed3268a2f71c039d44bfa7e10cc062718b805b49c089f263cdd65101dff2749b",
        note: "Versão anterior preservada",
        integrityLabel: "✓ Integridade verificada",
        pinState: "pinned",
      },
      {
        id: "stardew-3",
        isLatest: false,
        headline: "17 dez, 21:10  ·  Pixel 7 · Android · snapshot",
        size: "6,8 MB",
        sha256: "433ad5ee61283f730a20dbe16791d382fe6852ea49206461e073b2781884c82b",
        note: "Snapshot antes da sincronização",
        integrityLabel: "✓ Integridade verificada",
        pinState: "none",
      },
    ],
  },
];

export function normalizeGamesVariant(variant?: string): GamesVariant {
  switch (variant) {
    case "table":
    case "platform-pc":
    case "favorites":
    case "today":
      return variant;
    default:
      return "cards";
  }
}

export function findGameBySlug(slug?: string): CatalogGame | undefined {
  if (!slug) return undefined;
  return CATALOG_GAMES.find((game) => game.slug === slug);
}

export function filterCatalogGames(variant: GamesVariant, query: string): CatalogGame[] {
  const normalizedQuery = query.trim().toLowerCase();

  return CATALOG_GAMES.filter((game) => {
    if (variant === "platform-pc" && !game.platforms.includes("PC")) return false;
    if (variant === "favorites" && !game.isFavorite) return false;
    if (variant === "today" && !game.hasActivityToday) return false;
    if (!normalizedQuery) return true;
    return (
      game.title.toLowerCase().includes(normalizedQuery) ||
      game.platformsLabel.toLowerCase().includes(normalizedQuery)
    );
  });
}

export function getCatalogSummary(variant: GamesVariant, count: number, query: string): string {
  const trimmed = query.trim();
  if (trimmed) {
    const noun = count === 1 ? "jogo encontrado" : "jogos encontrados";
    return `${count} ${noun}  ·  busca: "${trimmed}"`;
  }
  switch (variant) {
    case "platform-pc":
      return `${count} jogos na plataforma PC  ·  filtro ativo`;
    case "favorites":
      return `${count} jogos marcados como favoritos  ·  filtro ativo`;
    case "today":
      return `${count} jogos com atividade hoje  ·  filtro ativo`;
    default:
      return `${count} jogos catalogados  ·  ordenados por atividade recente`;
  }
}
