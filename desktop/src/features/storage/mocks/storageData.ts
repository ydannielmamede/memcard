export type TaskStatusTone = "default" | "success" | "error";

export type StorageTaskRow = {
  id: string;
  name: string;
  statusLabel: string;
  tone: TaskStatusTone;
  detail: string;
};

export type SpaceTypeRow = {
  id: string;
  label: string;
  description: string;
};

/**
 * Dados mockados determinísticos da tela Armazenamento e tarefas (Figma frame 2:628).
 */
export const TASK_QUEUE_HEADER = {
  title: "Fila de tarefas",
  subtitle: "Tarefas do servidor · última atualização hoje às 14:42.",
};

export const TASK_QUEUE_COLUMNS = ["TAREFA", "ESTADO", "DETALHE / PRÓXIMO PASSO"] as const;

export const TASK_QUEUE_ROWS: StorageTaskRow[] = [
  {
    id: "snapshot",
    name: "Snapshot do catálogo",
    statusLabel: "◌ Em execução · 64%",
    tone: "default",
    detail: "128 de 200 versões copiadas",
  },
  {
    id: "integrity",
    name: "Verificação de integridade",
    statusLabel: "○ Na fila",
    tone: "default",
    detail: "Aguardando o snapshot terminar",
  },
  {
    id: "manual-scan",
    name: "Varredura manual",
    statusLabel: "✓ Concluída",
    tone: "success",
    detail: "Hoje, 14:02 · 4 jogos encontrados",
  },
  {
    id: "webdav-backup",
    name: "Backup externo WebDAV",
    statusLabel: "× Erro",
    tone: "error",
    detail: "Servidor não respondeu. Confira o endereço e tente novamente.",
  },
];

export const SNAPSHOT_PROGRESS_PERCENT = 64;

export const RETENTION_POLICY = {
  title: "Retenção de versões",
  subtitle: "Regra proposta: manter 10 versões por jogo e preservar versões fixadas e snapshots.",
  estimateValue: "3,2 GB",
  estimateDescription:
    "Isto afetaria 142 versões e liberaria 3,2 GB. Nenhum arquivo foi removido.",
  simulateLabel: "Simular retenção",
  simulateDialogId: "2:3281",
  cleanLabel: "Revisar limpeza",
  cleanDialogId: "2:2975",
  scopeLabel: "No servidor",
};

export const SPACE_TYPES_TITLE = "O que ocupa espaço";

export const SPACE_TYPES_ROWS: SpaceTypeRow[] = [
  {
    id: "active-save",
    label: "◉  Save ativo",
    description: "Arquivo usado pelo jogo no dispositivo.",
  },
  {
    id: "cataloged-version",
    label: "▤  Versão catalogada",
    description: "Cópia com data, origem e hash registrada no catálogo.",
  },
  {
    id: "recoverable-snapshot",
    label: "◇  Snapshot recuperável",
    description: "Ponto de recuperação protegido da retenção comum.",
  },
  {
    id: "external-backup",
    label: "↗  Backup externo",
    description: "Cópia armazenada fora do servidor MemCard.",
  },
  {
    id: "local-cache",
    label: "□  Cache local do agente",
    description: "Dados temporários que podem ser reconstruídos no PC.",
  },
];
