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
  | "AUTH_REVOKED"
  | "INSUFFICIENT_SCOPE"
  | "RESTORE_DISABLED"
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
  theme: "system" | "dark" | "light";
  compact: boolean;
  allowInsecureLocalHttp: boolean;
  telemetryOptIn?: boolean;
  minimizeToTray?: boolean;
  notifyOnGameSync?: boolean;
  detectGamesOutsideWrapper?: boolean;
  autoCheckUpdates?: boolean;
  autoImportDetectedGames?: boolean;
  autoSyncDesktopLaunchers?: boolean;
  createDesktopIconsOnDesktop?: boolean;
  cleanOrphanDesktopLaunchers?: boolean;
};

export type AutoSyncEventDto = {
  ts: string;
  game: string;
  phase: string;
  status: string;
  origin: string;
  message: string;
  durationMs: number;
  bytesTransferred: number;
  lastError: string;
};

export type AutoSyncTestResultDto = {
  ok: boolean;
  gameName: string;
  wrapperOk: boolean;
  wrapperTarget: string;
  toolsOk: boolean;
  webdavOk: boolean;
  notificationOk: boolean;
  details: string[];
  checkedAt: string;
};

export type DeepLinkPairPayloadDto = {
  server: string;
  code: string;
};

export type AppUpdateStatusDto = {
  currentVersion: string;
  latestVersion: string | null;
  updateAvailable: boolean;
  assetName: string | null;
  assetUrl: string | null;
  sha256: string | null;
  sizeBytes: number;
  publishedAt: string | null;
  canSelfUpdate: boolean;
  status: "up_to_date" | "available" | "downloaded" | "error" | "unavailable" | string;
  message: string;
};

export type WatcherControlStatusDto = {
  state: string;
  paused: boolean;
  pausedUntil: string | null;
  pauseDuringGameplay: boolean;
  syncOnGameClose: boolean;
  queueLen: number;
  deferredGames: string[];
  syncSuccessCount: number;
  syncErrorCount: number;
};

export type SyncOverlapWarningDto = {
  clientA: string;
  labelA: string;
  pathA: string;
  clientB: string;
  labelB: string;
  pathB: string;
  message: string;
};

export type DiagnosticsExportResultDto = {
  path: string;
  bytes: number;
  redacted: boolean;
  generatedAt: string;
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
  allowRestore?: boolean;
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
  allowRestore?: boolean;
  checkedAt: string;
};

export type ServerWhoAmIDto = {
  apiVersion: string;
  authType: string;
  userName: string;
  userRole: string;
  scopes: string[];
  allowRestore: boolean;
  tokenPrefix: string;
};

export type ConflictCandidateDto = {
  id: number;
  filename: string;
  relativePath: string;
  sha256: string;
  size: number;
  device: string | null;
  kind: string;
  isDeletedCopy: boolean;
  pinned: boolean;
  note: string;
  integrityStatus: string;
  integrityDetail: string;
  modifiedAt: string | null;
  detectedAt: string | null;
  profile?: string | null;
};

export type ConflictDetailDto = {
  conflict: ConflictDto;
  resolutionNote: string;
  resolutionReason: string;
  allowRestore: boolean;
  convergenceStatus?: string;
  canUndo?: boolean;
  convergedAt?: string | null;
  gameConflictPolicy?: string;
  candidates: ConflictCandidateDto[];
  fetchedAt: string;
};

export type FavoriteResultDto = {
  gameId: number;
  isFavorite: boolean;
};

export type RetentionUpdateResultDto = {
  gameId: number;
  retentionKeepOverride: number | null;
};

export type PinUpdateResultDto = {
  versionId: number;
  pinned: boolean;
  note: string;
};

export type VersionRestoreResultDto = {
  versionId: number;
  gameId: number;
  restoredPath: string;
  shortHash: string;
};

export type DeleteSaveResultDto = {
  gameId: number;
  gameName: string;
  platform: string;
  gameDeleted: boolean;
  deletedVersionIds: number[];
  deletedActiveFiles: string[];
  deletedSnapshots: number;
  bytesFreed: number;
  manifestUpdated: boolean;
  tombstoneWritten: boolean;
  remainingVersions: number;
  localCleaned: boolean;
  localDetails: string[];
  warnings: string[];
};

export type VersionDownloadResultDto = {
  versionId: number;
  destinationPath: string;
  bytes: number;
  sha256: string;
  verified: boolean;
};

export type SaveUploadResultDto = {
  gameId: number;
  targetPath: string;
  integrityStatus: string;
  integrityDetail: string;
};

export type ConflictResolveResultDto = {
  conflictId: number;
  chosenVersionId: number;
  action: string;
  resolvedAt: string;
  cleanedCount: number;
  directivePublished: boolean;
};

export type StoragePruneResultDto = {
  dryRun: boolean;
  versionsPruned: number;
  snapshotsRemoved: number;
  bytesReclaimed: number;
};

export type ServerDeviceDto = {
  id: number;
  name: string;
  slug: string;
  notes: string;
  webdavUsername: string;
  createdAt: string;
};

export type ServerTokenDto = {
  id: number;
  name: string;
  prefix: string;
  scopes: string[];
  isActive: boolean;
  lastUsedAt: string | null;
  revokedAt: string | null;
  createdAt: string;
};

export type SharedServerSettingsDto = {
  retentionPolicy: "gfs" | "linear" | string;
  retentionKeepSaves: number;
  retentionKeepStates: number;
  retentionKeepOther: number;
  retentionGfsDailyDays: number;
  retentionGfsWeeklyWeeks: number;
  conflictWindowMinutes: number;
  allowRestore: boolean;
};

export type AuditEventDto = {
  id: number;
  actor: string;
  action: string;
  actionLabel: string;
  target: string;
  detail: string;
  createdAt: string;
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
  hasCover?: boolean;
  hasBanner?: boolean;
  lastModified: string | null;
  latestVersionId?: number | null;
  latestDevice?: string | null;
  latestSha256?: string | null;
  latestSize?: number | null;
  latestFilename?: string | null;
  latestRelativePath?: string | null;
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
  hasCover?: boolean;
  hasBanner?: boolean;
  coverChecked?: boolean;
  bannerChecked?: boolean;
  steamgriddbConfigured?: boolean;
  versions: SaveVersionDto[];
  fromCache: boolean;
  fetchedAt: string;
};

export type GameMediaFetchResultDto = {
  gameId: number;
  kind: string;
  updated: boolean;
  hasMedia: boolean;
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
  scannerVersion?: string | null;
  webdavHealth?: string | null;
  lastBackupStatus?: string | null;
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
  conflictPolicy?: string;
  autoSyncDisabled?: boolean;
  wrapperState?:
    | "active"
    | "pending_steam_close"
    | "pending_disable"
    | "inactive"
    | "error"
    | string;
  isNonSteam?: boolean;
  lastSyncAt?: string | null;
  lastError?: string | null;
  preRegistered?: boolean;
  customSavePaths?: string[];
  appId?: string | null;
};

export type ToolDiagnosticDto = {
  name: string;
  available: boolean;
  origin: "bundled" | "managed" | "host_path" | "missing" | string;
  version: string | null;
  expectedVersion: string | null;
  license: string | null;
  path: string | null;
  installable: boolean;
};

export type PcAgentStatusDto = {
  installed: boolean;
  source?: "installed" | "bundled" | "missing" | string;
  agentVersion?: string | null;
  binaryPath: string | null;
  configPath: string;
  configExists: boolean;
  stateDir: string;
  games: PcConfiguredGameDto[];
  lastSyncAt?: string | null;
  pendingCount?: number;
  lastError?: string | null;
  activeGame?: string | null;
  recentEvents?: AutoSyncEventDto[];
  python3Available?: boolean;
  ludusaviAvailable?: boolean;
  rcloneAvailable?: boolean;
  persistentInstalled?: boolean;
  installedVersion?: string | null;
  needsInstallOrUpdate?: boolean;
  steamRunning?: boolean;
  wrappedCount?: number;
  systemdAvailable?: boolean;
  watchServiceActive?: boolean;
  watcherStatus?: WatcherControlStatusDto | null;
  tools?: ToolDiagnosticDto[];
  message: string;
};

export type SrmDetectionDto = {
  steamRoots: string[];
  srmUserDataDirs: string[];
  srmConfigExists: boolean;
  srmRunning: boolean;
  shortcutsFiles: string[];
};

export type BrokenProtonToolDto = {
  name: string;
  path: string;
  reason: string;
  zeroByteCount: number;
  brokenSymlinkCount: number;
};

export type CorruptedProtonPrefixDto = {
  appId: string;
  gameName: string;
  compatPath: string;
  reason: string;
  hasUserFiles: boolean;
};

export type BrokenCompatMappingDto = {
  source: "steam_config" | "srm_parser" | string;
  targetId: string;
  toolName: string;
  configPath: string;
};

export type ProtonHealthReportDto = {
  healthy: boolean;
  steamRunning: boolean;
  srmRunning: boolean;
  brokenTools: BrokenProtonToolDto[];
  corruptedPrefixes: CorruptedProtonPrefixDto[];
  brokenToolMappings: BrokenCompatMappingDto[];
  preferredHealthyTool: string;
};

export type ProtonHealthRepairResultDto = {
  quarantinedTools: string[];
  remappedSteamEntries: number;
  remappedSrmParsers: number;
  repairedPrefixes: string[];
  preservedUserFiles: number;
  warnings: string[];
  reportAfter: ProtonHealthReportDto;
};

export type SrmParserKind = "windows" | "switch_recomp";

export type SrmParserEntryDto = {
  parserId: string;
  configTitle: string;
  romDirectory: string;
  parserKind?: SrmParserKind;
  compatToolName: string;
  disabled: boolean;
  directoryExists: boolean;
};

export type SrmParsersListDto = {
  configPath: string;
  configExists: boolean;
  srmRunning: boolean;
  parsers: SrmParserEntryDto[];
  externalParsersCount: number;
};

export type SrmParserSpecDto = {
  parserId?: string | null;
  configTitle: string;
  romDirectory: string;
  parserKind?: SrmParserKind;
  compatToolName?: string | null;
  disabled?: boolean;
};

export type ParserDiffLineDto = {
  op: "+" | "~" | "-" | "=" | string;
  field: string;
  detail: string;
};

export type ParserDiffDto = {
  configPath: string;
  backupPreviewPath: string | null;
  action: "create" | "update" | "noop" | "sync" | string;
  parserTitle: string;
  srmRunning: boolean;
  lines: ParserDiffLineDto[];
  parsersCount?: number;
  createdCount?: number;
  updatedCount?: number;
  removedCount?: number;
  unchangedCount?: number;
};

export type ParserApplyResultDto = {
  configPath: string;
  backupPath: string | null;
  action: string;
  parserTitle: string;
  parsersCount?: number;
  createdCount?: number;
  updatedCount?: number;
  removedCount?: number;
};

export type DesktopLauncherItemDto = {
  appId: string;
  launchId?: string;
  name: string;
  iconStatus: "local" | "missing" | string;
  iconPath: string | null;
  desktopPath: string;
  action: "create" | "update" | "preserve_external" | string;
  iconSource?: "grid" | "librarycache" | "sgdb_cache" | "missing" | string;
  targetLabel?: string;
  pendingSteam?: boolean;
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
  orphansRemoved?: number;
  items: DesktopLauncherItemDto[];
};

export type ServerPairingPollResultDto = {
  paired: boolean;
  profile: ServerProfileDto | null;
  webdavAvailable: boolean;
};

export type DevicePairingStartDto = {
  kind?: string;
  deviceName?: string;
  code: string;
  pollingSecret: string;
  expiresAt: string;
  approvalUrl: string;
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
  tools?: ToolDiagnosticDto[];
};

export type SwitchEmulatorRootDto = {
  name: string;
  rootDir: string;
  processNames: string[];
  createMissing: boolean;
  enabled: boolean;
  exists: boolean;
};

export type SwitchEmulatorPresetDto = {
  name: string;
  rootDir: string;
  processNames: string[];
  exists: boolean;
};

export type SwitchGameDto = {
  name: string;
  jksvFolder: string;
  source: string;
  profile: string;
  localDir: string;
  exists: boolean;
  wrapped: boolean;
  lastSyncAt: string | null;
  lastRemoteZip: string | null;
};

export type SwitchAgentStatusDto = {
  installed: boolean;
  source: "installed" | "bundled" | "missing" | string;
  agentVersion: string | null;
  installedVersion: string | null;
  persistentInstalled: boolean;
  needsInstallOrUpdate: boolean;
  binaryPath: string | null;
  configPath: string;
  configExists: boolean;
  stateDir: string;
  remoteName: string;
  rcloneRemoteConfigured: boolean;
  rcloneRemoteUrl?: string | null;
  jksvProfile: string;
  gameProfiles: Record<string, string>;
  autoDiscoverRecomps: boolean;
  wrapEmulators: boolean;
  initialConflictPolicy: "newest" | "switch" | "pc" | "ask" | string;
  emulatorSaveRoots: SwitchEmulatorRootDto[];
  detectedEmulators: SwitchEmulatorPresetDto[];
  games: SwitchGameDto[];
  wrappedCount: number;
  python3Available: boolean;
  rcloneAvailable: boolean;
  systemdAvailable: boolean;
  watchServiceActive: boolean;
  watcherStatus?: WatcherControlStatusDto | null;
  tools?: ToolDiagnosticDto[];
  message: string;
};

export type SwitchEmulatorRootInputDto = {
  name: string;
  rootDir: string;
  processNames: string[];
  createMissing: boolean;
  enabled: boolean;
};

export type SwitchManualGameInputDto = {
  name: string;
  jksvFolder: string;
  localDir: string;
  jksvProfile: string;
};

export type SwitchAgentConfigInputDto = {
  jksvProfile: string;
  autoDiscoverRecomps: boolean;
  wrapEmulators: boolean;
  initialConflictPolicy: string;
  emulatorSaveRoots: SwitchEmulatorRootInputDto[];
  games: SwitchManualGameInputDto[];
  provisionRcloneRemote: boolean;
};

export type DiskKind = "ssd" | "hdd" | "removable" | "unknown";

export type LibraryStatus = "online" | "offline" | "degraded";

export type StorageLibrarySubdirsDto = {
  pcGames: boolean;
  recomps: boolean;
  prefixes: boolean;
  roms: boolean;
  staging: boolean;
};

export type SystemDiskDto = {
  device: string;
  mountPoint: string;
  label: string;
  filesystem: string;
  diskKind: DiskKind;
  totalBytes: number;
  freeBytes: number;
  usedPct: number;
  writable: boolean;
  suggestedPath?: string | null;
  supportsLinuxPrefixes: boolean;
  lowSpaceWarning: boolean;
  existingLibraryPath: string | null;
  steamLibraryPaths: string[];
};

export type StorageLibraryDto = {
  id: string;
  label: string;
  rootPath: string;
  mountPoint: string | null;
  filesystem: string | null;
  diskKind: DiskKind;
  status: LibraryStatus;
  isDefault: boolean;
  subdirs: StorageLibrarySubdirsDto;
  totalBytes: number | null;
  freeBytes: number | null;
  usedPct: number | null;
  supportsLinuxPrefixes: boolean;
  lowSpaceWarning: boolean;
  issues: string[];
  createdAt: string;
  updatedAt: string;
  lastScannedAt: string | null;
};

export type StorageLibraryCreateInputDto = {
  parentPath: string;
  label?: string;
  isDefault?: boolean;
  subdirs: StorageLibrarySubdirsDto;
  allowIncompatiblePrefixes?: boolean;
};

export type StorageLibraryUpdateInputDto = {
  id: string;
  label: string;
  subdirs: StorageLibrarySubdirsDto;
  allowIncompatiblePrefixes?: boolean;
};

export type StorageLibrarySyncResultDto = {
  ludusaviUpdated: boolean;
  ludusaviRootsAdded: number;
  switchSyncUpdated: boolean;
  pcSyncStagingUpdated: boolean;
  warnings: string[];
};

export type StorageLibraryScanResultDto = {
  libraryId: string;
  pcGamesFound: string[];
  recompsFound: string[];
  prefixesFound: string[];
  romFoldersFound: string[];
  durationMs: number;
  scannedAt: string;
};

export type StoragePrefixProvisionResultDto = {
  libraryId: string;
  gameName: string;
  slug: string;
  prefixPath: string;
  pfxPath: string;
  created: boolean;
  ludusaviUpdated: boolean;
  warnings: string[];
};

export type SrmLibrarySuggestionDto = {
  libraryId: string;
  libraryLabel: string;
  configTitle: string;
  romDirectory: string;
  parserKind: "windows" | "switch_recomp" | string;
};

export type LegacyGameDirDto = {
  path: string;
  suggestedSubdir: string;
  entryCount: number;
  sampleEntries: string[];
  reason: string;
};

export type SaveSyncOriginState =
  | "synced"
  | "local_ahead"
  | "server_ahead"
  | "diverged"
  | "server_only"
  | "local_only"
  | "untracked"
  | "unverified";

export type LocalSaveSnapshotDto = {
  exists: boolean;
  source: "pc_agent" | "switch_agent" | "retroarch" | string;
  path: string | null;
  fileCount: number;
  totalBytes: number;
  modifiedAt: string | null;
  lastSyncedAt: string | null;
  lastSyncedHash: string | null;
  lastRemoteZip: string | null;
  sha256: string | null;
};

export type ServerSaveSnapshotDto = {
  latestVersionId: number | null;
  filename: string | null;
  modifiedAt: string | null;
  size: number | null;
  sha256: string | null;
  device: string | null;
  openConflicts: number;
};

export type GameSyncComparisonDto = {
  gameId: number;
  state: SaveSyncOriginState;
  recommendedAction: "none" | "push" | "pull" | "resolve_conflict" | string;
  reason: string;
  local: LocalSaveSnapshotDto | null;
  server: ServerSaveSnapshotDto | null;
  confidence: "exact_hash" | "state_and_mtime" | "agent_only" | "server_only" | string;
};

export type GameSyncProbeInputDto = {
  gameId: number;
  name: string;
  platform: string;
  openConflicts?: number;
  latestVersionId?: number | null;
  latestFilename?: string | null;
  latestRelativePath?: string | null;
  latestModifiedAt?: string | null;
  latestSize?: number | null;
  latestSha256?: string | null;
  latestDevice?: string | null;
};

// ---------------------------------------------------------------------------
// Sistema de Prefixos e Compatibilidade (Proton/Wine)
// ---------------------------------------------------------------------------

export type PrefixMode = "steam_auto" | "isolated_library" | "shared_existing" | "cloned";

export type PrefixSaveStrategy = "copy_with_backup" | "point_only" | "pull_from_server";

export type GamePrefixBindingDto = {
  gameKey: string;
  gameName: string;
  launcher: string;
  appId: string | null;
  mode: "steam_auto" | "isolated_library" | "shared_existing" | string;
  prefixPath: string | null;
  libraryId: string | null;
  protonTool: string | null;
  pendingApply: boolean;
  updatedAt: string;
};

export type ProtonToolDto = {
  id: string;
  displayName: string;
  source: "steam" | "custom" | string;
  path: string;
  healthy: boolean;
  healthReason: string | null;
  isDefaultRecommended: boolean;
};

export type PrefixLinkedGameDto = {
  gameName: string;
  launcher: string;
  appId: string | null;
  mode: string;
  isActive: boolean;
  pendingApply: boolean;
};

export type PrefixEntryDto = {
  id: string;
  name: string;
  path: string;
  pfxPath: string;
  origin:
    | "memcard_library"
    | "steam_compatdata"
    | "heroic"
    | "lutris"
    | "bottles"
    | "hydra"
    | "wine_default"
    | "custom"
    | string;
  originLabel: string;
  readOnly: boolean;
  libraryId: string | null;
  libraryLabel: string | null;
  filesystem: string | null;
  supportsPosix: boolean;
  linkedGames: PrefixLinkedGameDto[];
  isOrphan: boolean;
  protonTool: string | null;
  protonDisplayName: string | null;
  protonSource: "override" | "srm_default" | "steam_default" | "external" | "unknown" | string;
  protonHealthy: boolean | null;
  health: "healthy" | "corrupted" | "missing" | string;
  healthReason: string | null;
  saveFileCount: number;
  sizeBytes: number | null;
  launchOptionsPreview: string | null;
  launchOptionsSource: "shortcuts.vdf" | "localconfig.vdf" | string | null;
};

export type GameLibraryHintDto = {
  gameName: string;
  appId?: string | null;
  installPath: string;
  libraryId?: string | null;
};

export type PrefixHubSnapshotDto = {
  prefixes: PrefixEntryDto[];
  protonTools: ProtonToolDto[];
  libraries: StorageLibraryDto[];
  bindings: GamePrefixBindingDto[];
  steamRunning: boolean;
  pendingApplyCount: number;
  healthReport: ProtonHealthReportDto;
  srmDefaultProton: string | null;
  gameLibraryHints?: GameLibraryHintDto[];
};

export type ProtonToolSetInputDto = {
  gameName: string;
  launcher: string;
  appId?: string | null;
  protonTool?: string | null;
  closeSteamFirst?: boolean;
};

export type ProtonToolSetResultDto = {
  binding: GamePrefixBindingDto;
  appliedImmediately: boolean;
  queuedForSteamClose: boolean;
  effectiveProtonTool?: string | null;
  warnings: string[];
};

export type PrefixSizeDto = {
  path: string;
  sizeBytes: number;
};

export type PrefixCreateInputDto = {
  libraryId: string;
  name: string;
  bindGameName?: string | null;
  bindLauncher?: string | null;
  bindAppId?: string | null;
  protonTool?: string | null;
};

export type PrefixAssignInputDto = {
  gameName: string;
  launcher: string;
  appId?: string | null;
  isNonSteam?: boolean;
  mode: PrefixMode;
  targetLibraryId?: string | null;
  targetPrefixPath?: string | null;
  sourcePrefixPath?: string | null;
  customSlug?: string | null;
  protonTool?: string | null;
  saveStrategy: PrefixSaveStrategy;
  closeSteamFirst?: boolean;
};

export type PrefixAssignResultDto = {
  binding: GamePrefixBindingDto;
  appliedImmediately: boolean;
  queuedForSteamClose: boolean;
  copiedSaveFiles: number;
  backupDir: string | null;
  ludusaviUpdated: boolean;
  pcSyncConfigUpdated: boolean;
  pulledFromServer: boolean;
  runtimeProvisioned?: boolean;
  runtimeStatus?: string | null;
  warnings: string[];
};

export type PrefixCloneInputDto = {
  sourcePrefixPath: string;
  targetLibraryId: string;
  newName: string;
};

export type PrefixRepairResultDto = {
  prefixPath: string;
  preservedFiles: number;
  backupDir: string | null;
  warnings: string[];
};

export type PrefixRemoveInputDto = {
  prefixPath: string;
  action: "quarantine" | "delete";
  acknowledgeSaves: boolean;
};

export type PrefixRemoveResultDto = {
  action: string;
  originalPath: string;
  quarantinePath: string | null;
  backupDir: string | null;
  backedUpFiles: number;
};

// ---------------------------------------------------------------------------
// Instalação automática, Engine Steam Nativa e Atalhos .desktop
// ---------------------------------------------------------------------------

export type GameExecutionKind = "windows" | "native_recomp";

export type DetectedLibraryGameDto = {
  id: string;
  libraryId: string;
  libraryLabel: string;
  subdir: string;
  folderName: string;
  folderPath: string;
  gameKind: GameExecutionKind | string;
  candidateExe: string | null;
  candidateScore: number;
  ignoredAuxCount: number;
  ludusaviTitle: string | null;
  status: "detected" | "configured" | "ignored" | string;
  folderMtimeSecs: number;
  folderSizeBytes: number;
  detectedAt: string;
  updatedAt: string;
};

export type PendingSteamShortcutDto = {
  id: string;
  gameKey: string;
  gameName: string;
  appId: string;
  launchId: string;
  gameKind: GameExecutionKind | string;
  status: "pending" | "applied" | "failed" | string;
  lastError: string | null;
  createdAt: string;
  updatedAt: string;
};

export type ExecutableCandidateDto = {
  path: string;
  relativePath: string;
  kind: GameExecutionKind | string;
  score: number;
  sizeBytes: number;
  isRecommended: boolean;
};

export type GameSourceInspectionDto = {
  sourceType: "folder" | "archive" | "installer" | "native_binary" | string;
  sourcePath: string;
  suggestedName: string;
  suggestedKind: GameExecutionKind | string;
  sizeBytes: number;
  archiveFormat: string | null;
  extractorAvailable: boolean;
  candidates: ExecutableCandidateDto[];
  ignoredAuxCount: number;
  ignoredAuxSamples: string[];
  computedAppId: string | null;
  computedLaunchId: string | null;
};

export type InstallProgressEventDto = {
  operationId: string;
  stage: string;
  pct: number;
  bytesDone: number;
  bytesTotal: number;
  etaSecs: number | null;
  message: string;
  done: boolean;
  cancelled: boolean;
  error: string | null;
};

export type GameExtractArchiveInputDto = {
  archivePath: string;
  libraryId: string;
  gameKind: GameExecutionKind;
  folderName: string;
  deleteArchiveAfter?: boolean;
};

export type GameExtractArchiveResultDto = {
  operationId: string;
  destinationDir: string;
  deletedArchive: boolean;
  inspection: GameSourceInspectionDto;
};

export type GameRunInstallerInputDto = {
  installerPath: string;
  libraryId: string;
  gameName: string;
  protonToolId?: string | null;
  ensureVcredist?: boolean;
};

export type GameInstallerRunResultDto = {
  operationId: string;
  prefixPath: string;
  targetDir: string;
  vcredistInstalled: boolean;
  warnings: string[];
  newCandidates: ExecutableCandidateDto[];
  inspection: GameSourceInspectionDto;
};

export type LudusaviMatchDto = {
  title: string;
  exact: boolean;
  score: number;
  source: "ludusavi_cli" | "manifest_cache" | string;
};

export type SgdbAssetOptionDto = {
  url: string;
  thumb: string;
  width: number | null;
  height: number | null;
  mime: string | null;
};

export type SgdbArtworkBundleDto = {
  source: "keyring" | "server_proxy" | "srm_local" | "none" | string;
  sgdbGameId: string | null;
  sgdbGameName: string | null;
  verticalGrids: SgdbAssetOptionDto[];
  horizontalGrids: SgdbAssetOptionDto[];
  heroes: SgdbAssetOptionDto[];
  logos: SgdbAssetOptionDto[];
  icons: SgdbAssetOptionDto[];
};

export type GameCommitPipelineInputDto = {
  gameName: string;
  gameKind: GameExecutionKind;
  exePath: string;
  startDir?: string | null;
  moveToLibraryId?: string | null;
  prefixMode: "isolated_library" | "steam_auto" | "shared_existing" | "none";
  prefixLibraryId?: string | null;
  existingPrefixPath?: string | null;
  protonToolId?: string | null;
  ludusaviTitle?: string | null;
  customSavePaths?: string[];
  switchJksvFolder?: string | null;
  armAutoSync: boolean;
  coverUrl?: string | null;
  heroUrl?: string | null;
  logoUrl?: string | null;
  horizontalGridUrl?: string | null;
  iconUrl?: string | null;
  localCoverPath?: string | null;
  localIconPath?: string | null;
  detectedGameId?: string | null;
  closeSteamFirst?: boolean;
  reopenSteam?: boolean;
};

export type GameCommitPipelineResultDto = {
  appId: string;
  launchId: string;
  gameName: string;
  gameKind: GameExecutionKind | string;
  exePath: string;
  prefixPath: string | null;
  queuedForSteamClose: boolean;
  shortcutsUpdated: number;
  compatMappingUpdated: number;
  gridFilesWritten: number;
  desktopLaunchersSynced: number;
  orphansRemoved: number;
  warnings: string[];
};

export type SteamQueueApplyResultDto = {
  appliedShortcuts: number;
  appliedWrappers: number;
  appliedPrefixes: number;
  desktopLaunchersSynced: number;
  orphansRemoved: number;
  steamReopened: boolean;
  warnings: string[];
};

export type AutomationSettingsSnapshotDto = {
  autoImportDetectedGames: boolean;
  autoSyncDesktopLaunchers: boolean;
  createDesktopIconsOnDesktop: boolean;
  cleanOrphanDesktopLaunchers: boolean;
  sgdbHasKeyringKey: boolean;
  sgdbHasServerProxy: boolean;
  sgdbHasSrmKey: boolean;
  sgdbActiveSource: "keyring" | "server_proxy" | "srm_local" | "none" | string;
};

export type AutomationSettingsUpdateDto = {
  autoImportDetectedGames?: boolean;
  autoSyncDesktopLaunchers?: boolean;
  createDesktopIconsOnDesktop?: boolean;
  cleanOrphanDesktopLaunchers?: boolean;
};
