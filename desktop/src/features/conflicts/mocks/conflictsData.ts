export type ConflictsVariant = "default" | "restore-blocked";

export type ConflictInboxItem = {
  id: string;
  game: string;
  summary: string;
  active?: boolean;
  dialogId?: string;
};

export type ConflictCandidate = {
  id: string;
  eyebrow: string;
  origin: string;
  meta: string;
  sha256Lines: readonly [string, string];
  integrityLabel: string;
};

export const CONFLICTS_DIALOG_IDS = {
  celeste: "2:3323",
  download: "2:2875",
  resolve: "2:2891",
  restore: "2:2907",
  restoreBlocked: "2:3231",
} as const;

export const BLOCKED_BANNER = {
  title: "⛨ Restauração bloqueada por configuração segura",
  description:
    "A política do servidor impede substituir saves ativos. Baixe a versão para testar ou registre a decisão sem alterar arquivos.",
} as const;

export const INBOX_BADGE_LABEL = "△ 2 aguardando revisão";

export const CONFLICT_INBOX_ITEMS: readonly ConflictInboxItem[] = [
  {
    id: "hollow-knight",
    game: "Hollow Knight",
    summary: "Windows (Proton) × Recompilados · 14:16",
    active: true,
  },
  {
    id: "celeste",
    game: "Celeste",
    summary: "Windows (Proton) × Recompilados · 12:54",
    dialogId: CONFLICTS_DIALOG_IDS.celeste,
  },
];

export const ACTIVE_CONFLICT_ALERT = {
  title: "△ Hollow Knight · Slot 1",
  description:
    "Duas versões mudaram desde a última sincronização. Compare as origens ou baixe uma cópia para testar sem tocar no save ativo.",
} as const;

export const ACTIVE_CONFLICT_CANDIDATES: readonly ConflictCandidate[] = [
  {
    id: "local",
    eyebrow: "A  /  VERSÃO LOCAL",
    origin: "Aurora · PC Linux",
    meta: "19 dez 2026 · 13:42  ·  384 KB",
    sha256Lines: [
      "49bed3268a2f71c039d44bfa7e10cc06",
      "2718b805b49c089f263cdd65101dff27",
    ],
    integrityLabel: "✓ Integridade verificada",
  },
  {
    id: "switch",
    eyebrow: "B  /  VERSÃO RECOMPILADOS",
    origin: "PC Nativo / Recomp",
    meta: "19 dez 2026 · 14:16  ·  388 KB",
    sha256Lines: [
      "d8b7c3a9f0e152647d61e45f489bbd19",
      "c702395847a0f6721e18932cf661b7d2",
    ],
    integrityLabel: "✓ Integridade verificada",
  },
];

export function resolveConflictsVariant(variant?: string): ConflictsVariant {
  if (variant === "restore-blocked") {
    return "restore-blocked";
  }
  return "default";
}
