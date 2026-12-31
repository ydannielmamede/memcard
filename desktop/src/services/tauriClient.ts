import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  AppSettingsDto,
  AppStatusDto,
  AppUpdateStatusDto,
  AuditEventDto,
  AutomationSettingsSnapshotDto,
  AutomationSettingsUpdateDto,
  AutoSyncTestResultDto,
  BackendErrorCode,
  CommandErrorDto,
  ConflictDetailDto,
  ConflictResolveResultDto,
  ConflictsListDto,
  ConnectionTestResultDto,
  DeepLinkPairPayloadDto,
  DeleteSaveResultDto,
  DesktopLauncherApplyResultDto,
  DesktopLauncherPreviewDto,
  DetectedLibraryGameDto,
  DiagnosticsExportResultDto,
  FavoriteResultDto,
  GameCommitPipelineInputDto,
  GameCommitPipelineResultDto,
  GameDetailDto,
  GameExtractArchiveInputDto,
  GameExtractArchiveResultDto,
  GameInstallerRunResultDto,
  GameMediaFetchResultDto,
  GameRunInstallerInputDto,
  GameSourceInspectionDto,
  GameUninstallInputDto,
  GameUninstallInspectDto,
  GameUninstallResultDto,
  GamesPageDto,
  RemovedLibraryGameDto,
  GameSyncComparisonDto,
  GameSyncProbeInputDto,
  InstallProgressEventDto,
  LegacyGameDirDto,
  LocalAutomationDto,
  LudusaviMatchDto,
  OperationProgressEventDto,
  OperationRecordDto,
  OverviewSnapshotDto,
  PcAgentStatusDto,
  PcConfiguredGameDto,
  PendingSteamShortcutDto,
  PinUpdateResultDto,
  PrefixAssignInputDto,
  PrefixAssignResultDto,
  PrefixCloneInputDto,
  PrefixCreateInputDto,
  PrefixEntryDto,
  PrefixHubSnapshotDto,
  PrefixRemoveInputDto,
  PrefixRemoveResultDto,
  PrefixRepairResultDto,
  PrefixSizeDto,
  ProtonHealthRepairResultDto,
  ProtonHealthReportDto,
  ProtonToolDto,
  ProtonToolSetInputDto,
  ProtonToolSetResultDto,
  RetentionUpdateResultDto,
  RetroArchScanResultDto,
  SaveUploadResultDto,
  ServerDeviceDto,
  ServerPairingPollResultDto,
  ServerProfileDto,
  ServerTokenDto,
  ServerWhoAmIDto,
  SgdbArtworkBundleDto,
  SharedServerSettingsDto,
  SteamDetectionDto,
  SteamQueueApplyResultDto,
  StorageLibraryCreateInputDto,
  StorageLibraryDto,
  StorageLibraryScanResultDto,
  StorageLibrarySyncResultDto,
  StorageLibraryUpdateInputDto,
  StoragePrefixProvisionResultDto,
  StoragePruneResultDto,
  StorageSnapshotDto,
  SwitchAgentConfigInputDto,
  SwitchAgentStatusDto,
  SyncOverlapWarningDto,
  SystemDiskDto,
  VersionDownloadResultDto,
  VersionRestoreResultDto,
  WatcherControlStatusDto,
  WebDavProfileDto,
  WebDavTestResultDto,
  DevicePairingStartDto,
} from "./types";

export const OPERATION_EVENT_NAME = "memcard://operation-progress";

/** Detecta se o app está executando dentro do runtime nativo Tauri 2 (vs. Vitest/Playwright/navegador). */
export function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

/** Normaliza qualquer erro vindo do IPC Tauri para CommandErrorDto estável. */
export function normalizeCommandError(err: unknown): CommandErrorDto {
  if (err && typeof err === "object" && "code" in err && "message" in err) {
    const candidate = err as Partial<CommandErrorDto>;
    return {
      code: (candidate.code ?? "UNEXPECTED_ERROR") as BackendErrorCode,
      message: String(candidate.message ?? "Erro inesperado."),
      retryable: Boolean(candidate.retryable),
      details: typeof candidate.details === "string" ? candidate.details : null,
    };
  }
  return {
    code: "UNEXPECTED_ERROR",
    message: err instanceof Error ? err.message : String(err),
    retryable: false,
    details: null,
  };
}

/** Mapeia códigos de erro do backend para os diálogos de feedback oficiais do Figma. */
export function mapErrorCodeToDialogId(code: BackendErrorCode): string | null {
  switch (code) {
    case "AUTH_INVALID_TOKEN":
      return "2:3183"; // × Token inválido
    case "SERVER_INCOMPATIBLE":
      return "2:3191"; // × Servidor incompatível
    case "TLS_REQUIRED":
      return "2:3199"; // △ Rede local sem HTTPS
    case "KEYRING_UNAVAILABLE":
      return "2:3215"; // △ Cofre do sistema não encontrado
    case "AGENT_NOT_INSTALLED":
      return "2:3247"; // × Agente local com falha
    case "AUTH_EXPIRED":
    case "INSUFFICIENT_SCOPE":
      return "2:3239"; // ⛨ Ação desabilitada
    case "RESTORE_DISABLED":
      return "2:3114"; // ⛨ Restauração bloqueada
    default:
      return null;
  }
}

async function call<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw normalizeCommandError(err);
  }
}

export type LinkedSaveSet = {
  agent: "pc" | "switch";
  game: string;
  player: string;
  profile: string;
};

export type SaveSetChoice = "local" | "remote" | "undo";
export type ExternalSaveReview = { review: string; files: number; bytes: number; changed: number };
export type SaveSetReview = {
  confirmed_at?: string | null;
  confirmed_here?: boolean;
  pending?: boolean;
  format?: string;
  review: string;
  action: string;
  remote: number;
  remote_name?: string | null;
  local_modified: number;
  uploaded: string | null;
  local_bytes: number;
  remote_bytes: number;
  undo: boolean;
};

export const tauriClient = {
  linkSaveSet: (input: LinkedSaveSet & { gameId: number; format: string; root: string; extraRoots?: string[] }) =>
    call<void>("link_save_set", input),
  listSaveSets: () => call<LinkedSaveSet[]>("list_save_sets"),
  reviewExternalSave: ({ agent, game }: LinkedSaveSet, importFrom: string) =>
    call<ExternalSaveReview>("review_save_set", { agent, game, importFrom }),
  importExternalSave: ({ agent, game }: LinkedSaveSet, importFrom: string, reviewId: string) =>
    call<void>("review_save_set", { agent, game, importFrom, choice: "import", reviewId }),
  reviewSaveSet: ({ agent, game }: LinkedSaveSet) =>
    call<SaveSetReview>("review_save_set", { agent, game }),
  chooseSaveSet: ({ agent, game }: LinkedSaveSet, choice: SaveSetChoice, reviewId: string) =>
    call<void>("review_save_set", { agent, game, choice, reviewId }),
  // App & preferências
  getAppStatus: () => call<AppStatusDto>("app_get_status"),
  getSettings: () => call<AppSettingsDto>("settings_get"),
  updateSettings: (settings: AppSettingsDto) =>
    call<AppSettingsDto>("settings_update", { settings }),
  listOperations: (limit?: number) =>
    call<OperationRecordDto[]>("operations_list", { limit }),
  cancelOperation: (operationId: string) =>
    call<boolean>("operation_cancel", { operationId }),
  exportDiagnostics: () =>
    call<DiagnosticsExportResultDto>("app_export_diagnostics"),

  // Servidor MemCard (API v1)
  testServerConnection: (baseUrl: string, token: string, allowInsecureLocalHttp = false) =>
    call<ConnectionTestResultDto>("server_test_connection", {
      baseUrl,
      token,
      allowInsecureLocalHttp,
    }),
  connectServer: (baseUrl: string, token: string, allowInsecureLocalHttp = false) =>
    call<ServerProfileDto>("server_connect", {
      baseUrl,
      token,
      allowInsecureLocalHttp,
    }),
  disconnectServer: () => call<void>("server_disconnect"),
  startServerPairing: (
    baseUrl: string,
    deviceName: string,
    allowInsecureLocalHttp = false,
  ) =>
    call<DevicePairingStartDto>("server_pairing_start", {
      baseUrl,
      deviceName,
      allowInsecureLocalHttp,
    }),
  pollServerPairing: (
    baseUrl: string,
    pollingSecret: string,
    allowInsecureLocalHttp = false,
  ) =>
    call<ServerPairingPollResultDto>("server_pairing_poll", {
      baseUrl,
      pollingSecret,
      allowInsecureLocalHttp,
    }),
  cancelServerPairing: (
    baseUrl: string,
    pollingSecret: string,
    allowInsecureLocalHttp = false,
  ) =>
    call<void>("server_pairing_cancel", {
      baseUrl,
      pollingSecret,
      allowInsecureLocalHttp,
    }),
  getOverview: (forceRefresh = false, cacheOnly = false) =>
    call<OverviewSnapshotDto>(
      "server_get_overview",
      cacheOnly ? { forceRefresh, cacheOnly: true } : { forceRefresh },
    ),
  getCachedOverview: () =>
    call<OverviewSnapshotDto>("server_get_overview", {
      forceRefresh: false,
      cacheOnly: true,
    }),
  listGames: (params?: {
    query?: string;
    platform?: string;
    sort?: string;
    favoritesOnly?: boolean;
    page?: number;
    perPage?: number;
  }) => call<GamesPageDto>("server_list_games", params),
  getGameDetail: (gameId: number) =>
    call<GameDetailDto>("server_get_game_detail", { gameId }),
  listConflicts: (status: "open" | "resolved" | "all" = "open") =>
    call<ConflictsListDto>("server_list_conflicts", { status }),
  getStorage: () => call<StorageSnapshotDto>("server_get_storage"),
  triggerScan: (options?: {
    full?: boolean;
    notify?: boolean;
    prune?: boolean;
    fetchCovers?: boolean;
  }) => call<OperationRecordDto>("server_trigger_scan", options),

  // Servidor MemCard — escrita, detalhes e administração (API v1)
  fetchServerMe: () => call<ServerWhoAmIDto>("server_fetch_me"),
  getConflictDetail: (conflictId: number) =>
    call<ConflictDetailDto>("server_get_conflict_detail", { conflictId }),
  downloadVersion: (versionId: number, gameName: string, expectedSha256?: string) =>
    call<VersionDownloadResultDto>("server_download_version", {
      versionId,
      gameName,
      expectedSha256,
    }),
  toggleGameFavorite: (gameId: number, isFavorite?: boolean) =>
    call<FavoriteResultDto>("server_toggle_game_favorite", { gameId, isFavorite }),
  setGameRetention: (gameId: number, retentionKeepOverride: number | null) =>
    call<RetentionUpdateResultDto>("server_set_game_retention", {
      gameId,
      retentionKeepOverride,
    }),
  uploadGameSave: (
    gameId: number,
    targetPath: string,
    localFilePath: string,
    forceCorrupt = false,
    baseSha256: string | null = null,
  ) =>
    call<SaveUploadResultDto>("server_upload_game_save", {
      gameId,
      targetPath,
      localFilePath,
      forceCorrupt,
      baseSha256,
    }),
  updateVersionPin: (versionId: number, pinned?: boolean, note?: string) =>
    call<PinUpdateResultDto>("server_update_version_pin", { versionId, pinned, note }),
  restoreVersion: (versionId: number, confirmText: string) =>
    call<VersionRestoreResultDto>("server_restore_version", { versionId, confirmText }),
  deleteVersion: (versionId: number, confirmText: string) =>
    call<DeleteSaveResultDto>("server_delete_version", { versionId, confirmText }),
  deleteGame: (gameId: number, confirmText: string) =>
    call<DeleteSaveResultDto>("server_delete_game", { gameId, confirmText }),
  resolveConflict: (params: {
    conflictId: number;
    chosenVersionId: number;
    action: "mark" | "restore";
    note?: string;
    resolutionReason?: string;
    cleanupSyncConflicts?: boolean;
    confirmText?: string;
  }) => call<ConflictResolveResultDto>("server_resolve_conflict", params),
  confirmConflictConvergence: (conflictId: number) =>
    call<Record<string, unknown>>("server_confirm_conflict_convergence", { conflictId }),
  undoConflictResolution: (conflictId: number, confirmText: string) =>
    call<Record<string, unknown>>("server_undo_conflict_resolution", {
      conflictId,
      confirmText,
    }),
  setGameConflictPolicy: (gameId: number, policy: string) =>
    call<Record<string, unknown>>("server_set_game_conflict_policy", { gameId, policy }),
  pruneStorage: (dryRun = true, confirmText?: string) =>
    call<StoragePruneResultDto>("server_prune_storage", { dryRun, confirmText }),
  listServerDevices: () => call<ServerDeviceDto[]>("server_list_devices"),
  createServerDevice: (name: string, notes?: string) =>
    call<ServerDeviceDto>("server_create_device", { name, notes }),
  listServerTokens: () => call<ServerTokenDto[]>("server_list_tokens"),
  revokeServerToken: (tokenId: number) =>
    call<void>("server_revoke_token", { tokenId }),
  getSharedServerSettings: () =>
    call<SharedServerSettingsDto>("server_get_shared_settings"),
  updateSharedServerSettings: (update: Partial<Omit<SharedServerSettingsDto, "allowRestore">>) =>
    call<SharedServerSettingsDto>("server_update_shared_settings", update),
  listAuditEvents: () => call<AuditEventDto[]>("server_list_audit_events"),
  getGameMedia: (gameId: number, kind: "cover" | "banner") =>
    call<string | null>("server_get_game_media", { gameId, kind }),
  fetchGameMediaFromSgdb: (gameId: number, kind: "cover" | "banner", force = false) =>
    call<GameMediaFetchResultDto>("server_fetch_game_media_sgdb", { gameId, kind, force }),

  // Operações locais
  getPcAgentStatus: () => call<PcAgentStatusDto>("pc_agent_status"),
  runPcAgentScan: () => call<OperationRecordDto>("pc_agent_run_scan"),
  runPcAgentSync: (gameName?: string) =>
    call<OperationRecordDto>("pc_agent_run_sync", { gameName }),
  installPcAgentPersistent: () =>
    call<PcAgentStatusDto>("pc_agent_install_persistent"),
  enableReviewedShortcut: (expected: PcConfiguredGameDto) =>
    call<OperationRecordDto>("pc_agent_set_game_wrapper", { gameName: expected.name, enabled: true, expected }),
  setPcGameWrapper: (gameName: string, enabled: boolean) =>
    call<OperationRecordDto>("pc_agent_set_game_wrapper", { gameName, enabled }),
  installPcAgentWrappers: () =>
    call<OperationRecordDto>("pc_agent_install_wrappers"),
  removePcAgentWrappers: () =>
    call<OperationRecordDto>("pc_agent_remove_wrappers"),
  setPcAgentWatchService: (enabled: boolean) =>
    call<PcAgentStatusDto>("pc_agent_set_watch_service", { enabled }),
  forcePullPcGame: (gameName: string, archiveName?: string | null) =>
    call<OperationRecordDto>(
      "pc_agent_force_pull",
      archiveName ? { gameName, archiveName } : { gameName },
    ),
  getSwitchAgentStatus: () => call<SwitchAgentStatusDto>("switch_agent_status"),
  installSwitchAgentPersistent: () =>
    call<SwitchAgentStatusDto>("switch_agent_install_persistent"),
  configureSwitchAgent: (config: SwitchAgentConfigInputDto) =>
    call<SwitchAgentStatusDto>("switch_agent_configure", { config }),
  runSwitchAgentScan: () => call<OperationRecordDto>("switch_agent_run_scan"),
  runSwitchAgentSync: (gameName?: string, mode?: "sync" | "pull" | "push") =>
    call<OperationRecordDto>("switch_agent_run_sync", { gameName, mode }),
  forcePullSwitchGame: (gameName: string) =>
    call<OperationRecordDto>("switch_agent_force_pull", { gameName }),
  forcePushSwitchGame: (gameName: string) =>
    call<OperationRecordDto>("switch_agent_force_push", { gameName }),
  installSwitchAgentWrappers: (includeEmulators: boolean) =>
    call<OperationRecordDto>("switch_agent_install_wrappers", { includeEmulators }),
  removeSwitchAgentWrappers: () =>
    call<OperationRecordDto>("switch_agent_remove_wrappers"),
  setSwitchAgentWatchService: (enabled: boolean) =>
    call<SwitchAgentStatusDto>("switch_agent_set_watch_service", { enabled }),
  listSwitchGameProfiles: (jksvFolder: string) =>
    call<string[]>("switch_agent_list_game_profiles", { jksvFolder }),
  setSwitchGameProfile: (jksvFolder: string, profile: string, syncNow = true) =>
    call<OperationRecordDto>("switch_agent_set_game_profile", {
      jksvFolder,
      profile,
      syncNow,
    }),
  listAutomations: () => call<LocalAutomationDto[]>("automations_list"),
  setAutomation: (key: string, enabled: boolean) =>
    call<LocalAutomationDto>("automation_set", { key, enabled }),
  scanRetroArchLocal: (customPath?: string) =>
    call<RetroArchScanResultDto>("retroarch_scan_local", { customPath }),
  installOrRepairTool: (toolName: "rclone" | "ludusavi") =>
    call<OperationRecordDto>("tools_install_or_repair", { toolName }),
  setPcWatcherControls: (params: {
    paused: boolean;
    pauseMinutes?: number | null;
    pauseDuringGameplay: boolean;
    syncOnGameClose: boolean;
  }) => call<WatcherControlStatusDto>("pc_agent_set_watcher_controls", params),
  setPcConflictPolicy: (gameName: string, policy: string) =>
    call<void>("pc_agent_set_conflict_policy", { gameName, policy }),
  detectSyncOverlaps: () => call<SyncOverlapWarningDto[]>("sync_detect_overlaps"),
  getGameLocalSyncStatus: (gameId: number, game?: GameSyncProbeInputDto) =>
    call<GameSyncComparisonDto>("game_local_sync_status", game ? { gameId, game } : { gameId }),
  getGamesLocalSyncStatuses: (games: GameSyncProbeInputDto[]) =>
    call<GameSyncComparisonDto[]>("games_local_sync_statuses", { games }),
  pickLocalSaveFile: (initialDir?: string) =>
    call<string | null>("local_pick_save_file", initialDir ? { initialDir } : undefined),
  openLocalSaveDir: (path: string) =>
    call<void>("local_open_save_dir", { path }),
  setSwitchWatcherControls: (params: {
    paused: boolean;
    pauseMinutes?: number | null;
    pauseDuringGameplay: boolean;
    syncOnGameClose: boolean;
  }) => call<WatcherControlStatusDto>("switch_agent_set_watcher_controls", params),
  testWebDavSubpath: (subpath: string) =>
    call<WebDavTestResultDto>("webdav_test_subpath", { subpath }),

  // Steam & ambiente local (engine nativa)
  detectSteam: (extraSteamRoots?: string[]) =>
    call<SteamDetectionDto>("steam_detect", { extraSteamRoots }),
  pickLocalDirectory: (initialDir?: string) =>
    call<string | null>("local_pick_directory", { initialDir }),
  previewSteamDesktopLaunchers: (extraSteamRoots?: string[]) =>
    call<DesktopLauncherPreviewDto>("steam_preview_desktop_launchers", { extraSteamRoots }),
  applySteamDesktopLaunchers: (extraSteamRoots?: string[]) =>
    call<DesktopLauncherApplyResultDto>("steam_apply_desktop_launchers", { extraSteamRoots }),
  inspectProtonHealth: (extraSteamRoots?: string[]) =>
    call<ProtonHealthReportDto>("steam_inspect_proton_health", { extraSteamRoots }),
  repairProtonHealth: (extraSteamRoots?: string[]) =>
    call<ProtonHealthRepairResultDto>("steam_repair_proton_health", { extraSteamRoots }),

  // WebDAV
  getWebDavProfile: () => call<WebDavProfileDto | null>("webdav_get_profile"),
  saveAndTestWebDav: (
    baseUrl: string,
    username: string,
    password: string,
    allowInsecureLocalHttp = false,
  ) =>
    call<WebDavTestResultDto>("webdav_save_and_test", {
      baseUrl,
      username,
      password,
      allowInsecureLocalHttp,
    }),
  disconnectWebDav: () => call<void>("webdav_disconnect"),
  startWebDavPairing: (deviceName: string) =>
    call<DevicePairingStartDto>("webdav_pairing_start", { deviceName }),
  pollWebDavPairing: (pollingSecret: string) =>
    call<boolean>("webdav_pairing_poll", { pollingSecret }),
  pairWebDavFromPanel: () =>
    call<WebDavTestResultDto>("webdav_pair_from_panel"),

  // Bibliotecas locais de armazenamento (MemCardLibrary)
  listSystemDisks: () => call<SystemDiskDto[]>("storage_list_system_disks"),
  listStorageLibraries: () => call<StorageLibraryDto[]>("storage_list_libraries"),
  addStorageLibrary: (input: StorageLibraryCreateInputDto) =>
    call<StorageLibraryDto>("storage_add_library", { input }),
  updateStorageLibrary: (input: StorageLibraryUpdateInputDto) =>
    call<StorageLibraryDto>("storage_update_library", { input }),
  removeStorageLibrary: (id: string) => call<void>("storage_remove_library", { id }),
  setDefaultStorageLibrary: (id: string) =>
    call<StorageLibraryDto>("storage_set_default_library", { id }),
  syncStorageAgentRoots: () =>
    call<StorageLibrarySyncResultDto>("storage_sync_agent_roots"),
  scanStorageLibrary: (id: string) =>
    call<StorageLibraryScanResultDto>("storage_scan_library", { id }),
  openStorageLibraryDir: (id: string) => call<void>("storage_open_library_dir", { id }),
  provisionStoragePrefix: (id: string | undefined, gameName: string) =>
    call<StoragePrefixProvisionResultDto>("storage_provision_prefix", { id, gameName }),
  detectLegacyGameDirs: () =>
    call<LegacyGameDirDto[]>("storage_detect_legacy_dirs"),

  // Prefixos e Compatibilidade (Proton/Wine)
  prefixListAll: () => call<PrefixHubSnapshotDto>("prefix_list_all"),
  prefixComputeSizes: (paths?: string[]) =>
    call<PrefixSizeDto[]>("prefix_compute_sizes", { paths: paths ?? null }),
  prefixListProtonTools: () => call<ProtonToolDto[]>("prefix_list_proton_tools"),
  prefixCreate: (input: PrefixCreateInputDto) =>
    call<PrefixEntryDto>("prefix_create", { input }),
  prefixAssignGame: (input: PrefixAssignInputDto) =>
    call<PrefixAssignResultDto>("prefix_assign_game", { input }),
  prefixSetProtonTool: (input: ProtonToolSetInputDto) =>
    call<ProtonToolSetResultDto>("prefix_set_proton_tool", { input }),
  prefixClone: (input: PrefixCloneInputDto) =>
    call<PrefixEntryDto>("prefix_clone", { input }),
  prefixRepair: (prefixPath: string) =>
    call<PrefixRepairResultDto>("prefix_repair", { prefixPath }),
  prefixRemove: (input: PrefixRemoveInputDto) =>
    call<PrefixRemoveResultDto>("prefix_remove", { input }),
  prefixOpenDir: (prefixPath: string) =>
    call<void>("prefix_open_dir", { prefixPath }),

  // Instalação automática, Engine Steam Nativa e Atalhos .desktop
  gamePickSourceFile: (mode: "archive" | "installer" | "executable" | "image", initialDir?: string) =>
    call<string | null>("game_pick_source_file", { mode, initialDir }),
  gameInspectSource: (path: string, kindHint?: string) =>
    call<GameSourceInspectionDto>("game_inspect_source", { path, kindHint }),
  gameExtractArchive: (input: GameExtractArchiveInputDto) =>
    call<GameExtractArchiveResultDto>("game_extract_archive", { input }),
  gameRunWindowsInstaller: (input: GameRunInstallerInputDto) =>
    call<GameInstallerRunResultDto>("game_run_windows_installer", { input }),
  gameLookupLudusaviTitles: (query: string) =>
    call<LudusaviMatchDto[]>("game_lookup_ludusavi_titles", { query }),
  gameSearchSgdbArtwork: (query: string) =>
    call<SgdbArtworkBundleDto>("game_search_sgdb_artwork", { query }),
  gameFetchImagePreview: (source: string) =>
    call<string>("game_fetch_image_preview", { source }),
  gameCommitPipeline: (input: GameCommitPipelineInputDto) =>
    call<GameCommitPipelineResultDto>("game_commit_pipeline", { input }),
  gameListDetected: () =>
    call<DetectedLibraryGameDto[]>("game_list_detected"),
  gameScanDetectedNow: () =>
    call<DetectedLibraryGameDto[]>("game_scan_detected_now"),
  gameDismissDetected: (id: string) =>
    call<void>("game_dismiss_detected", { id }),
  steamListPendingQueue: () =>
    call<PendingSteamShortcutDto[]>("steam_list_pending_queue"),
  steamRemovePendingQueueItem: (id: string) =>
    call<void>("steam_remove_pending_queue_item", { id }),
  steamShutdownAndApplyQueue: (reopenSteam = false) =>
    call<SteamQueueApplyResultDto>("steam_shutdown_and_apply_queue", { reopenSteam }),
  desktopLaunchersSyncNow: () =>
    call<DesktopLauncherApplyResultDto>("desktop_launchers_sync_now"),
  automationSettingsGet: () =>
    call<AutomationSettingsSnapshotDto>("automation_settings_get"),
  automationSettingsSet: (update: AutomationSettingsUpdateDto) =>
    call<AutomationSettingsSnapshotDto>("automation_settings_set", { update }),
  sgdbKeySet: (apiKey: string) =>
    call<AutomationSettingsSnapshotDto>("sgdb_key_set", { apiKey }),
  sgdbKeyClear: () =>
    call<AutomationSettingsSnapshotDto>("sgdb_key_clear"),
  gameListRemovedFolders: () =>
    call<RemovedLibraryGameDto[]>("game_list_removed_folders"),
  gameInspectUninstall: (gameName: string, appId?: string | null) =>
    call<GameUninstallInspectDto>("game_inspect_uninstall", {
      gameName,
      appId: appId ?? null,
    }),
  gameUninstallFromPc: (input: GameUninstallInputDto) =>
    call<GameUninstallResultDto>("game_uninstall_from_pc", { input }),

  // Auto Sync confiança, Deep Link e Atualizações automáticas
  steamCloseAndApplyWrappers: () =>
    call<OperationRecordDto>("steam_close_and_apply_wrappers"),
  testPcGameAutosync: (gameName: string) =>
    call<AutoSyncTestResultDto>("pc_agent_test_game_autosync", { gameName }),
  claimDeepLinkPairing: (
    serverUrl: string,
    code: string,
    deviceName: string,
    allowInsecureLocalHttp = false,
  ) =>
    call<ServerPairingPollResultDto>("server_claim_deep_link_pairing", {
      serverUrl,
      code,
      deviceName,
      allowInsecureLocalHttp,
    }),
  consumePendingDeepLink: () =>
    call<DeepLinkPairPayloadDto | null>("app_consume_pending_deep_link"),
  checkAppUpdate: (repo?: string) =>
    call<AppUpdateStatusDto>("app_check_update", { repo }),
  applyAppUpdate: (assetUrl: string, expectedSha256: string) =>
    call<AppUpdateStatusDto>("app_apply_update", { assetUrl, expectedSha256 }),

  // Eventos em segundo plano
  subscribeOperationProgress: async (
    handler: (event: OperationProgressEventDto) => void,
  ): Promise<UnlistenFn> => {
    if (!isTauriRuntime()) {
      return () => {};
    }
    return listen<OperationProgressEventDto>(OPERATION_EVENT_NAME, (event) => {
      handler(event.payload);
    });
  },
  subscribeAutosyncEvents: async (
    handler: (payload: Record<string, unknown>) => void,
  ): Promise<UnlistenFn> => {
    if (!isTauriRuntime()) {
      return () => {};
    }
    return listen<Record<string, unknown>>("memcard://autosync-event", (event) => {
      handler(event.payload);
    });
  },
  subscribeDeepLinkPair: async (
    handler: (payload: DeepLinkPairPayloadDto) => void,
  ): Promise<UnlistenFn> => {
    if (!isTauriRuntime()) {
      return () => {};
    }
    return listen<DeepLinkPairPayloadDto>("memcard://deep-link-pair", (event) => {
      handler(event.payload);
    });
  },
  subscribeInstallProgress: async (
    handler: (payload: InstallProgressEventDto) => void,
  ): Promise<UnlistenFn> => {
    if (!isTauriRuntime()) {
      return () => {};
    }
    return listen<InstallProgressEventDto>("memcard://install-progress", (event) => {
      handler(event.payload);
    });
  },
  subscribeGameDetected: async (
    handler: (payload: DetectedLibraryGameDto) => void,
  ): Promise<UnlistenFn> => {
    if (!isTauriRuntime()) {
      return () => {};
    }
    return listen<DetectedLibraryGameDto>("memcard://game-detected", (event) => {
      handler(event.payload);
    });
  },
};
