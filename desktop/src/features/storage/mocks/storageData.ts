import type {
  LegacyGameDirDto,
  StorageLibraryDto,
  SystemDiskDto,
} from "../../../services/types";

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

const GIB = 1024 * 1024 * 1024;

export const MOCK_SYSTEM_DISKS: SystemDiskDto[] = [
  {
    device: "/dev/sdc1",
    mountPoint: "/home",
    label: "home",
    filesystem: "ext4",
    diskKind: "ssd",
    totalBytes: 110 * GIB,
    freeBytes: 6 * GIB,
    usedPct: 94.5,
    writable: true,
    supportsLinuxPrefixes: true,
    lowSpaceWarning: true,
    existingLibraryPath: null,
    steamLibraryPaths: ["/home/usuario/.local/share/Steam"],
  },
  {
    device: "/dev/sdb1",
    mountPoint: "/mnt/hd500",
    label: "hd500",
    filesystem: "ext4",
    diskKind: "hdd",
    totalBytes: 500 * GIB,
    freeBytes: 310 * GIB,
    usedPct: 38.0,
    writable: true,
    supportsLinuxPrefixes: true,
    lowSpaceWarning: false,
    existingLibraryPath: "/mnt/hd500/MemCardLibrary",
    steamLibraryPaths: ["/mnt/hd500/SteamLibrary"],
  },
  {
    device: "/dev/sdd1",
    mountPoint: "/run/media/usuario/USB_NTFS",
    label: "USB_NTFS",
    filesystem: "ntfs3",
    diskKind: "removable",
    totalBytes: 256 * GIB,
    freeBytes: 180 * GIB,
    usedPct: 29.7,
    writable: true,
    supportsLinuxPrefixes: false,
    lowSpaceWarning: false,
    existingLibraryPath: null,
    steamLibraryPaths: [],
  },
];

export const MOCK_STORAGE_LIBRARIES: StorageLibraryDto[] = [
  {
    id: "mock-lib-ssd",
    label: "SSD Sistema",
    rootPath: "/home/MemCardLibrary",
    mountPoint: "/home",
    filesystem: "ext4",
    diskKind: "ssd",
    status: "online",
    isDefault: true,
    subdirs: {
      pcGames: true,
      recomps: true,
      prefixes: true,
      roms: false,
      staging: false,
    },
    totalBytes: 110 * GIB,
    freeBytes: 6 * GIB,
    usedPct: 94.5,
    supportsLinuxPrefixes: true,
    lowSpaceWarning: true,
    issues: [],
    createdAt: "2026-12-20T18:00:00Z",
    updatedAt: "2026-12-21T14:00:00Z",
    lastScannedAt: "2026-12-21T14:00:00Z",
  },
  {
    id: "mock-lib-hdd",
    label: "HD 500GB",
    rootPath: "/mnt/hd500/MemCardLibrary",
    mountPoint: "/mnt/hd500",
    filesystem: "ext4",
    diskKind: "hdd",
    status: "online",
    isDefault: false,
    subdirs: {
      pcGames: true,
      recomps: true,
      prefixes: false,
      roms: true,
      staging: true,
    },
    totalBytes: 500 * GIB,
    freeBytes: 310 * GIB,
    usedPct: 38.0,
    supportsLinuxPrefixes: true,
    lowSpaceWarning: false,
    issues: [],
    createdAt: "2026-12-19T12:00:00Z",
    updatedAt: "2026-12-21T10:00:00Z",
    lastScannedAt: null,
  },
  {
    id: "mock-lib-offline",
    label: "HD Externo",
    rootPath: "/run/media/usuario/EXTERNO/MemCardLibrary",
    mountPoint: "/run/media/usuario/EXTERNO",
    filesystem: "ext4",
    diskKind: "removable",
    status: "offline",
    isDefault: false,
    subdirs: {
      pcGames: true,
      recomps: false,
      prefixes: false,
      roms: true,
      staging: false,
    },
    totalBytes: null,
    freeBytes: null,
    usedPct: null,
    supportsLinuxPrefixes: true,
    lowSpaceWarning: false,
    issues: ["Diretório da biblioteca inacessível (disco desconectado ou desmontado)."],
    createdAt: "2026-12-10T09:00:00Z",
    updatedAt: "2026-12-10T09:00:00Z",
    lastScannedAt: null,
  },
  {
    id: "mock-lib-degraded",
    label: "Disco Secundário",
    rootPath: "/mnt/sec/MemCardLibrary",
    mountPoint: "/mnt/sec",
    filesystem: "ext4",
    diskKind: "hdd",
    status: "degraded",
    isDefault: false,
    subdirs: {
      pcGames: true,
      recomps: true,
      prefixes: false,
      roms: false,
      staging: false,
    },
    totalBytes: 240 * GIB,
    freeBytes: 120 * GIB,
    usedPct: 50.0,
    supportsLinuxPrefixes: true,
    lowSpaceWarning: false,
    issues: ["Subpasta habilitada ausente: recomps/"],
    createdAt: "2026-12-12T09:00:00Z",
    updatedAt: "2026-12-20T09:00:00Z",
    lastScannedAt: null,
  },
];

export const MOCK_LEGACY_GAME_DIRS: LegacyGameDirDto[] = [
  {
    path: "/home/usuario/hydra-games",
    suggestedSubdir: "pc-games",
    entryCount: 3,
    sampleEntries: ["Hades II", "Megabonk", "Silksong"],
    reason: "Pasta padrão legada de jogos Hydra fora de MemCardLibrary/",
  },
  {
    path: "/mnt/hd500/recomps",
    suggestedSubdir: "recomps",
    entryCount: 2,
    sampleEntries: ["TotK Recomp", "Wonder Recomp"],
    reason: "Pasta recomps/ fora de MemCardLibrary/",
  },
];
