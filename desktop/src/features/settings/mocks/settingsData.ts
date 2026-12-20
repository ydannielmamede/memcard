export type SettingsVariant = "default" | "read-only";

export type ApiTokenItem = {
  id: string;
  name: string;
  metadata: string;
};

export type ActionHistoryItem = {
  id: string;
  when: string;
  actor: string;
  action: string;
};

export function resolveSettingsVariant(raw?: string): SettingsVariant {
  return raw === "read-only" ? "read-only" : "default";
}

/**
 * Dados mockados determinísticos da tela Configurações e segurança
 * (Figma frames 2:707 default e 2:2478 read-only).
 */
export const READ_ONLY_ALERT = {
  title: "ⓘ Ações administrativas desabilitadas",
  description:
    "Motivo: papel Somente leitura. Solicite acesso a um administrador para alterar dados.",
};

export const SESSION_ROLE_COPY: Record<
  SettingsVariant,
  {
    title: string;
    description: string;
    actionLabel: string;
    targetRoute: string;
    scopeLabel: string;
  }
> = {
  default: {
    title: "Rafa Lima · Administrador",
    description: "Você pode gerenciar tokens, dispositivos e preferências do servidor.",
    actionLabel: "Ver como somente leitura",
    targetRoute: "/settings/read-only",
    scopeLabel: "No servidor",
  },
  "read-only": {
    title: "Rafa Lima · Somente leitura",
    description:
      "Você pode consultar dados. Gerenciar tokens, dispositivos e preferências requer acesso de Administrador.",
    actionLabel: "Voltar à visão de Administrador",
    targetRoute: "/settings",
    scopeLabel: "No servidor",
  },
};

export const API_TOKENS_HEADER = {
  title: "Tokens de API",
  subtitle: "Os valores permanecem mascarados e nunca são incluídos em mensagens de erro.",
};

export const API_TOKENS: ApiTokenItem[] = [
  {
    id: "aurora-agent",
    name: "Agente Aurora",
    metadata: "••••••••••••  ·  readonly · scan · agent  ·  Hoje, 14:42",
  },
  {
    id: "tablet-readonly",
    name: "Leitura do tablet",
    metadata: "••••••••••••  ·  readonly  ·  Ontem, 19:10",
  },
];

export const REVOKE_TOKEN_DIALOG_ID = "2:3011";
export const PREFERENCES_DIALOG_ID = "2:3027";
export const READ_ONLY_PERMISSION_DIALOG_ID = "2:3223";

export const KNOWN_DEVICES_TITLE = "Dispositivos conhecidos";
export const KNOWN_DEVICES = [
  "✓ Aurora · PC Linux",
  "✓ Switch da sala · Switch",
  "✓ Pixel 7 · Android",
] as const;

export const PREFERENCES_PANEL = {
  title: "Preferências",
  lines: [
    "Tema: escuro por padrão · foco de teclado destacado.",
    "Restauração protegida: o servidor pode impedir substituições de saves ativos.",
  ],
  actionLabel: "Revisar preferências",
  readOnlyActionLabel: "⛨ Revisar preferências",
  scopeLabel: "No servidor",
};

export const ACTION_HISTORY_TITLE = "Histórico de ações";
export const ACTION_HISTORY_COLUMNS = ["QUANDO", "ATOR", "AÇÃO"] as const;

export const ACTION_HISTORY_ROWS: ActionHistoryItem[] = [
  {
    id: "evt-1",
    when: "Hoje, 14:42",
    actor: "Aurora",
    action: "Sincronizou Hollow Knight",
  },
  {
    id: "evt-2",
    when: "Hoje, 14:02",
    actor: "Rafa Lima",
    action: "Solicitou varredura manual",
  },
  {
    id: "evt-3",
    when: "Ontem, 21:43",
    actor: "Rafa Lima",
    action: "Fixou uma versão de Hollow Knight",
  },
];
