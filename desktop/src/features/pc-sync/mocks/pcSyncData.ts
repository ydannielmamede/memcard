import type { ButtonTone } from "../../../components/ui/Button";
import type { DialogId } from "../../../app/providers/Dialogs";

export type AgentAction = {
  id: string;
  label: string;
  scope: string;
  tone: ButtonTone;
  dialogId: DialogId;
};

export type ConfiguredGameStatusTone = "success" | "warning" | "error";

export type ConfiguredGameRow = {
  id: string;
  game: string;
  localPath: string;
  statusText: string;
  tone: ConfiguredGameStatusTone;
};

export type AutomationItem = {
  id: string;
  title: string;
  description: string;
  scope: string;
  toggleDialogId: DialogId;
  revokeDialogId: DialogId;
};

export const PC_SYNC_HEADER = {
  eyebrow: "ESTE COMPUTADOR",
  title: "PC e sincronização",
  subtitle: "Gerencie o agente local e os caminhos de saves deste PC.",
} as const;

export const AURORA_AGENT = {
  title: "Aurora · agente local",
  meta: "Última sincronização hoje às 14:42 · instalado em ~/.local/bin/memcard-agent",
  statusBadge: "△ Atualização disponível · v1.7.2",
} as const;

export const AGENT_ACTIONS: readonly AgentAction[] = [
  {
    id: "localscan",
    label: "Scan manual",
    scope: "No PC local",
    tone: "default",
    dialogId: "2:2826",
  },
  {
    id: "sync",
    label: "Sincronizar agora",
    scope: "No PC local",
    tone: "accent",
    dialogId: "2:2842",
  },
  {
    id: "agent",
    label: "Atualizar agente",
    scope: "No PC local",
    tone: "default",
    dialogId: "2:2858",
  },
  {
    id: "agentfail",
    label: "Ver falha",
    scope: "No PC local",
    tone: "default",
    dialogId: "2:3247",
  },
];

export const CONFIGURED_GAMES: readonly ConfiguredGameRow[] = [
  {
    id: "hollow-knight",
    game: "Hollow Knight",
    localPath: "~/.config/unity3d/TeamCherry",
    statusText: "✓ Em dia · sincronizado às 14:42",
    tone: "success",
  },
  {
    id: "celeste",
    game: "Celeste",
    localPath: "~/.local/share/Celeste/Saves",
    statusText: "△ Conflito · revise a fila antes de sincronizar",
    tone: "warning",
  },
  {
    id: "stardew-valley",
    game: "Stardew Valley",
    localPath: "~/.config/StardewValley/Saves",
    statusText: "× Pasta inacessível · revise as permissões locais",
    tone: "error",
  },
];

export const AUTOMATION_ITEMS: readonly AutomationItem[] = [
  {
    id: "auto1",
    title: "Monitoramento de saves",
    description:
      "Detecta alterações nas pastas configuradas sem sincronizar automaticamente.",
    scope: "No PC local",
    toggleDialogId: "2:3059",
    revokeDialogId: "2:3075",
  },
  {
    id: "auto2",
    title: "Descoberta periódica",
    description: "Procura novos diretórios de saves a cada 6 horas.",
    scope: "No PC local",
    toggleDialogId: "2:3091",
    revokeDialogId: "2:3107",
  },
  {
    id: "auto3",
    title: "Atualização automática do agente",
    description:
      "Permite buscar e aplicar versões futuras do agente após a autorização inicial.",
    scope: "No PC local",
    toggleDialogId: "2:3123",
    revokeDialogId: "2:3139",
  },
];
