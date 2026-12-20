export type IntegrationRowData = {
  id: string;
  name: string;
  description: string;
  statusLabel: string;
  actionLabel: string;
  action: { kind: "link"; to: string } | { kind: "dialog"; id: string };
  scopeLabel: string;
};

/**
 * Dados mockados determinísticos da tela Outras integrações (Figma frame 2:549).
 */
export const INTEGRATIONS_PANEL_TITLE = "Conexões opcionais";
export const INTEGRATIONS_PANEL_SUBTITLE =
  "Nenhuma integração é ativada automaticamente. Você pode desconectar um serviço sem apagar saves.";

export const INTEGRATIONS_ROWS: IntegrationRowData[] = [
  {
    id: "retroarch",
    name: "RetroArch",
    description: "Importação manual de saves de N64 · 2 jogos catalogados.",
    statusLabel: "✓ Configurado",
    actionLabel: "Consultar",
    action: { kind: "link", to: "/games" },
    scopeLabel: "No PC local",
  },
  {
    id: "webdav",
    name: "WebDAV",
    description: "Backup externo manual · senha mascarada: ••••••••••••",
    statusLabel: "○ Desligado",
    actionLabel: "Configurar",
    action: { kind: "dialog", id: "2:3043" },
    scopeLabel: "No servidor",
  },
  {
    id: "android",
    name: "Android",
    description: "Pixel 7 · última sincronização há 1 h.",
    statusLabel: "✓ Dispositivo conhecido",
    actionLabel: "Consultar",
    action: { kind: "link", to: "/settings" },
    scopeLabel: "No servidor",
  },
];
