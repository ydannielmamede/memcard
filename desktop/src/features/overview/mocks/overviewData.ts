export type OverviewVariant = "default" | "offline" | "expired" | "compact" | "light";

export type ConnectionBannerConfig = {
  title: string;
  body: string;
  actionLabel: string;
  actionTo: string;
  actionTone: "default" | "accent";
};

export type OverviewVariantConfig = {
  banner: ConnectionBannerConfig | null;
  heroStatusLabel: string;
  scanDialogId: string;
  offlineLinkActive: boolean;
  expiredLinkActive: boolean;
};

export type OperationCardData = {
  id: string;
  title: string;
  value: string;
  meta: string;
  actionLabel: string;
  actionTo: string;
  scopeLabel: string;
  progressPercent?: number;
  progressLabel?: string;
};

export type DeviceStatusItem = {
  id: string;
  glyph: string;
  name: string;
  status: string;
};

export const OVERVIEW_HEADER = {
  eyebrow: "CENTRAL DO SERVIDOR",
  title: "Visão geral",
  subtitle: "Acompanhe seus saves, dispositivos e tarefas em um só lugar.",
} as const;

export const SERVER_HERO = {
  eyebrow: "01  /  SERVIDOR PESSOAL",
  title: "Seu progresso, em casa.",
  meta: "memcard.home.arpa   ·   MemCard Server v1.8.4",
  actionLabel: "Detalhes da conexão ↗",
  actionTo: "/connect",
  scopeLabel: "No servidor",
} as const;

export const SCANNER_ALERT = {
  title: "△ Scanner atrasado",
  body: "A última varredura foi há 42 min. Execute uma verificação para atualizar o catálogo.",
  actionLabel: "Verificar agora",
  scopeLabel: "No servidor",
} as const;

export const OPERATIONS_CARDS: readonly OperationCardData[] = [
  {
    id: "scanner",
    title: "Scanner",
    value: "14:02",
    meta: "Última varredura · intervalo de 30 min",
    actionLabel: "Ver histórico",
    actionTo: "/storage",
    scopeLabel: "No servidor",
  },
  {
    id: "conflicts",
    title: "Conflitos abertos",
    value: "02",
    meta: "Hollow Knight e Celeste aguardam revisão.",
    actionLabel: "Abrir fila",
    actionTo: "/conflicts",
    scopeLabel: "No servidor",
  },
  {
    id: "tasks",
    title: "Tarefas em andamento",
    value: "64%",
    meta: "Snapshot · 128 de 200 versões",
    actionLabel: "Ver tarefas",
    actionTo: "/storage",
    scopeLabel: "No servidor",
    progressPercent: 64,
    progressLabel: "Progresso do snapshot em andamento",
  },
];

export const DEVICES_CARD = {
  title: "Agentes e dispositivos",
  actionLabel: "Ver agente local",
  actionTo: "/pc-sync",
  scopeLabel: "No PC local",
  items: [
    { id: "aurora", glyph: "▣", name: "Aurora · PC Linux", status: "✓ há 2 min" },
    { id: "switch", glyph: "◫", name: "PC Nativo / Recomp", status: "✓ há 18 min" },
    { id: "pixel7", glyph: "▯", name: "Pixel 7 · Android", status: "✓ há 1 h" },
  ] satisfies readonly DeviceStatusItem[],
} as const;

export const STORAGE_CARD = {
  title: "Armazenamento",
  value: "18,4 GB de 50 GB",
  progressPercent: 37,
  progressLabel: "Armazenamento em uso",
  usageMeta: "37% em uso · atualizado hoje às 14:42",
  description: "Espaço para versões e snapshots no servidor.",
  actionLabel: "Analisar uso",
  actionTo: "/storage",
  scopeLabel: "No servidor",
} as const;

export const CONNECTION_STATES_FOOTER = {
  label: "Estados da conexão",
  offlineLabel: "Modo offline",
  offlineTo: "/overview/offline",
  expiredLabel: "Sessão expirada",
  expiredTo: "/overview/expired",
} as const;

/** IDs de diálogo conforme inventário Figma (docs/figma/screen-inventory.md). */
export const OVERVIEW_DIALOG_IDS = {
  scanConfirm: "2:2810",
  actionDisabled: "2:3239",
} as const;

const VARIANT_CONFIGS: Record<OverviewVariant, OverviewVariantConfig> = {
  default: {
    banner: null,
    heroStatusLabel: "✓ Conectado",
    scanDialogId: OVERVIEW_DIALOG_IDS.scanConfirm,
    offlineLinkActive: true,
    expiredLinkActive: true,
  },
  compact: {
    banner: null,
    heroStatusLabel: "✓ Conectado",
    scanDialogId: OVERVIEW_DIALOG_IDS.scanConfirm,
    offlineLinkActive: true,
    expiredLinkActive: true,
  },
  light: {
    banner: null,
    heroStatusLabel: "✓ Conectado",
    scanDialogId: OVERVIEW_DIALOG_IDS.scanConfirm,
    offlineLinkActive: true,
    expiredLinkActive: true,
  },
  offline: {
    banner: {
      title: "△ Modo offline · Mostrando dados de há 12 min",
      body: "O servidor não está respondendo. Consulte os dados em cache e teste a conexão antes de executar ações.",
      actionLabel: "Testar conexão · No servidor",
      actionTo: "/connect",
      actionTone: "default",
    },
    heroStatusLabel: "○ Cache local",
    scanDialogId: OVERVIEW_DIALOG_IDS.actionDisabled,
    offlineLinkActive: false,
    expiredLinkActive: true,
  },
  expired: {
    banner: {
      title: "△ Sessão expirada",
      body: "O acesso foi encerrado. Reconecte-se com um token válido para habilitar as ações do servidor.",
      actionLabel: "Reconectar · No servidor",
      actionTo: "/connect",
      actionTone: "accent",
    },
    heroStatusLabel: "○ Acesso expirado",
    scanDialogId: OVERVIEW_DIALOG_IDS.actionDisabled,
    offlineLinkActive: true,
    expiredLinkActive: false,
  },
};

export function resolveOverviewVariant(variant?: string): OverviewVariant {
  if (variant === "offline" || variant === "expired" || variant === "compact" || variant === "light") {
    return variant;
  }
  return "default";
}

export function getOverviewVariantConfig(variant: OverviewVariant): OverviewVariantConfig {
  return VARIANT_CONFIGS[variant];
}
