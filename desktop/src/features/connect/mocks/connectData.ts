export type ConnectVariant = "default" | "connected" | "connecting";

export type DiagnosticRow = {
  id: string;
  label: string;
  value: string;
};

export type SampleErrorTrigger = {
  id: string;
  label: string;
  dialogId: string;
};

export const CONNECT_DEFAULTS = {
  serverUrl: "https://memcard.home.arpa",
  maskedToken: "•••• •••• •••• •••• ••••",
  autoAdvanceDelayMs: 3000,
} as const;

export const CONNECT_DIALOG_IDS = {
  showToken: "2:3207",
  vaultFallback: "2:3215",
} as const;

export const CONNECTION_DIAGNOSTIC_ROWS: readonly DiagnosticRow[] = [
  { id: "api-version", label: "Versão da API", value: "v1.8.4" },
  { id: "user", label: "Usuário identificado", value: "Rafa Lima" },
  { id: "role", label: "Papel", value: "Administrador" },
  { id: "scopes", label: "Escopos", value: "readonly · scan · agent" },
];

export const SAMPLE_ERROR_TRIGGERS: readonly SampleErrorTrigger[] = [
  { id: "badtoken", label: "Token inválido", dialogId: "2:3183" },
  { id: "incompatible", label: "Incompatível", dialogId: "2:3191" },
  { id: "tls", label: "Sem HTTPS", dialogId: "2:3199" },
];

export function resolveConnectVariant(variant?: string): ConnectVariant {
  if (variant === "connected" || variant === "connecting") {
    return variant;
  }
  return "default";
}
