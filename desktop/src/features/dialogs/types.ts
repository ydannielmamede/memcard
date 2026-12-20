import type { DialogId } from "../../app/providers/Dialogs";

export type DialogTone =
  | "default"
  | "accent"
  | "success"
  | "warning"
  | "error"
  | "info"
  | "restricted";

export type DialogButtonTone = "default" | "accent" | "warning" | "danger" | "ghost";

export type DialogActionEffect =
  | { kind: "close" }
  | { kind: "openDialog"; id: DialogId }
  | { kind: "navigate"; to: string };

export type DialogAction = {
  label: string;
  tone: DialogButtonTone;
  effect: DialogActionEffect;
  requiresConfirmation?: boolean;
  /** Nome original do nó/ação no protótipo do Figma (ex.: "@swap-done"). */
  figmaName?: string;
};

export type DialogBlock =
  | { kind: "section"; label: string; value: string }
  | { kind: "lines"; label?: string; lines: string[]; mono?: boolean; tone?: "primary" | "secondary" }
  | { kind: "mono"; label: string; value: string }
  | { kind: "keyValue"; rows: Array<{ key: string; value: string; mono?: boolean }> }
  | { kind: "bullets"; label?: string; items: string[]; checklist?: boolean }
  | { kind: "code"; label?: string; content: string }
  | { kind: "callout"; tone: DialogTone; title?: string; text: string }
  | {
      kind: "searchPreview";
      label?: string;
      placeholder: string;
      value?: string;
      chips?: string[];
    }
  | { kind: "text"; text: string; tone?: "primary" | "secondary" | "warning" };

export type DialogConfirmInput = {
  prompt: string;
  expectedValue: string;
  placeholder: string;
  helperText?: string;
  /** Ação disparada ao pressionar Enter com a confirmação válida. */
  submitEffect?: DialogActionEffect;
};

export type DialogAutomationEffect = {
  key: "saveMonitoring" | "periodicDiscovery" | "agentAutoUpdate";
  enabled: boolean;
};

export type DialogBadge = {
  label: string;
  tone?: DialogTone;
};

export type DialogSpec = {
  id: DialogId;
  name: string;
  scope?: string;
  eyebrow?: string;
  badge?: DialogBadge;
  icon?: string;
  tone?: DialogTone;
  title: string;
  description?: string;
  blocks?: DialogBlock[];
  confirmInput?: DialogConfirmInput;
  actions: DialogAction[];
  /** Metadado do efeito SET_VARIABLE registrado no protótipo do Figma (automações locais). */
  automationEffect?: DialogAutomationEffect;
};
