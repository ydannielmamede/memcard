/**
 * Tipos TypeScript espelhando exatamente os DTOs Rust (camelCase) em
 * desktop/src-tauri/src/domain/{errors,models}.rs.
 */

export type BackendErrorCode =
  | "VALIDATION_ERROR"
  | "PERMISSION_DENIED"
  | "NOT_FOUND"
  | "DISK_FULL"
  | "INTEGRITY_MISMATCH"
  | "DATABASE_ERROR"
  | "NETWORK_ERROR"
  | "TIMEOUT"
  | "TLS_REQUIRED"
  | "AUTH_INVALID_TOKEN"
  | "AUTH_EXPIRED"
  | "RATE_LIMITED"
  | "SERVER_INCOMPATIBLE"
  | "SERVER_WRITE_API_UNAVAILABLE"
  | "KEYRING_UNAVAILABLE"
  | "SRM_RUNNING"
  | "AGENT_NOT_INSTALLED"
  | "CONFLICT"
  | "CANCELLED"
  | "UNEXPECTED_ERROR";

export type CommandErrorDto = {
  code: BackendErrorCode;
  message: string;
  retryable: boolean;
  details: string | null;
};

export type AppSettingsDto = {
  theme: "dark" | "light";
  compact: boolean;
  allowInsecureLocalHttp: boolean;
};

export type CredentialStoreStatusDto = {
  available: boolean;
  backend: string;
  message: string;
};

export type ConnectionStatus =
  | "disconnected"
  | "connecting"
  | "connected"
  | "expired"
  | "revoked"
  | "error";

export type ServerProfileDto = {
  baseUrl: string;
  credentialRef: string;
  allowInsecureLocalHttp: boolean;
  apiVersion: string | null;
  userName: string | null;
  userRole: string | null;
  scopes: string[];
  status: ConnectionStatus;
  lastTestedAt: string | null;
  lastSyncedAt: string | null;
};

export type ConnectionTestResultDto = {
  ok: boolean;
  baseUrl: string;
  httpsValid: boolean;
  apiVersion: string | null;
  dbOk: boolean;
  scannerAlive: boolean;
  userName: string | null;
  userRole: string | null;
  scopes: string[];
  checkedAt: string;
};

export type GameSummaryDto = {
  id: number;
  name: string;
  canonicalKey: string;
  platform: string;
  core: string;
  isFavorite: boolean;
  retentionKeepOverride: number | null;
  versionCount: number;
  openConflicts: number;
  lastModified: string | null;
};

export type GamesPageDto = {
  page: number;
  numPages: number;
  total: number;
  games: GameSummaryDto[];
  fromCache: boolean;
  fetchedAt: string;
};

export type SaveVersionDto = {
  id: number;
  filename: string;
  relativePath: string;
  kind: string;
  size: number;
  sha256: string;
  device: string | null;
  pinned: boolean;
  note: string;
  integrityStatus: string;
  integrityDetail: string;
  modifiedAt: string | null;
  detectedAt: string | null;
  pruned: boolean;
};

export type GameDetailDto = {
  id: number;
  name: string;
  platform: string;
  core: string;
  isFavorite: boolean;
  retentionKeepOverride: number | null;
  versions: SaveVersionDto[];
  fromCache: boolean;
  fetchedAt: string;
};

export type ConflictDto = {
  id: number;
  gameId: number;
  gameName: string;
  platform: string;
  relativePath: string;
  reason: string;
  reasonLabel: string;
  isOpen: boolean;
  detectedAt: string;
  resolvedAt: string | null;
  chosenVersionId: number | null;
};

export type ConflictsListDto = {
  count: number;
  conflicts: ConflictDto[];
  fromCache: boolean;
  fetchedAt: string;
};

export type UsageBucketDto = {
  files: number;
  bytes: number;
};

export type BackgroundJobDto = {
  id: number;
  jobType: string;
  label: string;
  status: string;
  progressPct: number | null;
  progressMessage: string;
  resultSummary: string;
  errorMessage: string;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
};

export type StorageSnapshotDto = {
  saves: UsageBucketDto;
  snapshots: UsageBucketDto;
  media: UsageBucketDto;
  dbBytes: number;
  disk: Record<string, unknown>;
  backupStatus: Record<string, unknown>;
  snapshotVerifyStatus: Record<string, unknown>;
  scannerAlive: boolean;
  jobs: BackgroundJobDto[];
  fromCache: boolean;
  fetchedAt: string;
};

export type OverviewSnapshotDto = {
  serverUrl: string | null;
  apiVersion: string | null;
  status: ConnectionStatus;
  dbOk: boolean;
  scannerAlive: boolean;
  scannerHeartbeatAgeS: number | null;
  gamesCount: number;
  versionsCount: number;
  openConflicts: number;
  pendingJobs: number;
  diskFreeBytes: number | null;
  savesBytes: number;
  agentsTotal: number;
  agentsOnline: number;
  agents: Array<{ raw: Record<string, unknown> }>;
  jobs: BackgroundJobDto[];
  fromCache: boolean;
  fetchedAt: string;
};

export type LocalAutomationDto = {
  key: string;
  label: string;
  enabled: boolean;
  updatedAt: string;
};

export type OperationStatus = "queued" | "running" | "completed" | "failed" | "cancelled";

export type OperationRecordDto = {
  operationId: string;
  kind: string;
  status: OperationStatus;
  progressPct: number | null;
  stage: string;
  message: string | null;
  errorCode: string | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
};

export type OperationProgressEventDto = {
  operationId: string;
  kind: string;
  status: OperationStatus;
  progressPct: number | null;
  stage: string;
  message: string | null;
  errorCode: string | null;
};

export type PcConfiguredGameDto = {
  name: string;
  enabled: boolean;
  wrapped: boolean;
  launcher: string;
  path: string | null;
  accessible: boolean;
};

export type PcAgentStatusDto = {
  installed: boolean;
  binaryPath: string | null;
  configPath: string;
  configExists: boolean;
  stateDir: string;
  games: PcConfiguredGameDto[];
  message: string;
};

export type SrmDetectionDto = {
  steamRoots: string[];
  srmUserDataDirs: string[];
  srmConfigExists: boolean;
  srmRunning: boolean;
  shortcutsFiles: string[];
};

export type ParserDiffLineDto = {
  op: "+" | "~" | "=" | string;
  field: string;
  detail: string;
};

export type ParserDiffDto = {
  configPath: string;
  backupPreviewPath: string | null;
  action: "create" | "update" | string;
  parserTitle: string;
  srmRunning: boolean;
  lines: ParserDiffLineDto[];
};

export type ParserApplyResultDto = {
  configPath: string;
  backupPath: string | null;
  action: string;
  parserTitle: string;
};

export type DesktopLauncherItemDto = {
  appId: string;
  name: string;
  iconStatus: "local" | "missing" | string;
  iconPath: string | null;
  desktopPath: string;
  action: "create" | "update" | "preserve_external" | string;
};

export type DesktopLauncherPreviewDto = {
  items: DesktopLauncherItemDto[];
  totalFound: number;
  managedCount: number;
  preservedExternalCount: number;
};

export type DesktopLauncherApplyResultDto = {
  created: number;
  updated: number;
  preservedExternal: number;
  iconsMissing: number;
  items: DesktopLauncherItemDto[];
};

export type WebDavProfileDto = {
  baseUrl: string;
  username: string;
  credentialRef: string;
  allowInsecureLocalHttp: boolean;
  status: string;
  lastCheckedAt: string | null;
  lastMessage: string | null;
};

export type WebDavTestResultDto = {
  ok: boolean;
  baseUrl: string;
  methods: string[];
  entryCount: number | null;
  message: string;
  checkedAt: string;
};

export type DownloadCopyResultDto = {
  destinationPath: string;
  bytes: number;
  sha256: string;
  verified: boolean;
};

export type RetroArchSaveFileDto = {
  relativePath: string;
  bytes: number;
  sha256: string;
};

export type RetroArchScanResultDto = {
  savesDir: string | null;
  found: boolean;
  fileCount: number;
  totalBytes: number;
  files: RetroArchSaveFileDto[];
  truncated: boolean;
};

export type AppStatusDto = {
  appVersion: string;
  dataDir: string;
  logPath: string;
  dbPath: string;
  keyring: CredentialStoreStatusDto;
  server: ServerProfileDto | null;
  hasCachedOverview: boolean;
  pcAgentInstalled: boolean;
  srmDetected: boolean;
  retroarchDetected: boolean;
  webdavConfigured: boolean;
};
