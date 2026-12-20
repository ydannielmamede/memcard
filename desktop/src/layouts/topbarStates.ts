import type { TagTone } from "../components/ui/Tag";

export type SessionState = "connected" | "justConnected" | "disconnected" | "connecting" | "offline" | "expired";

export type TopbarContent = {
  serverUrl: string;
  statusLabel: string;
  statusTone: TagTone;
  freshness: string;
  statusInteractive?: boolean;
};

/**
 * Conteúdo da barra superior por estado de sessão.
 * Fontes: frames 2:75 (connected), 2:4837 (justConnected), 2:154 (disconnected),
 * 2:4974 (connecting), 2:1761 (offline), 2:1943 (expired).
 */
export const topbarStates: Record<SessionState, TopbarContent> = {
  connected: {
    serverUrl: "https://memcard.home.arpa",
    statusLabel: "✓ Conectado",
    statusTone: "success",
    freshness: "Dados atualizados há 2 min",
  },
  justConnected: {
    serverUrl: "https://memcard.home.arpa",
    statusLabel: "✓ Conectado",
    statusTone: "success",
    freshness: "Dados atualizados há 0 min",
    statusInteractive: false,
  },
  disconnected: {
    serverUrl: "https://memcard.home.arpa",
    statusLabel: "○ Desconectado",
    statusTone: "panel",
    freshness: "Dados ainda não atualizados",
    statusInteractive: false,
  },
  connecting: {
    serverUrl: "https://memcard.home.arpa",
    statusLabel: "◌ Conectando",
    statusTone: "panel",
    freshness: "Dados ainda não atualizados",
    statusInteractive: false,
  },
  offline: {
    serverUrl: "https://memcard.home.arpa",
    statusLabel: "○ Desconectado",
    statusTone: "warning",
    freshness: "Dados atualizados há 12 min",
  },
  expired: {
    serverUrl: "https://memcard.home.arpa",
    statusLabel: "△ Sessão expirada",
    statusTone: "warning",
    freshness: "Dados atualizados há 2 min",
  },
};

export const profileLabel = "Rafa Lima  ·  Administrador";
