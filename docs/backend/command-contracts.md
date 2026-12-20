# Contratos de comandos Tauri (IPC)

Todos os comandos vivem em `desktop/src-tauri/src/commands/`, usam `camelCase` na fronteira JSON e retornam `Result<T, CommandErrorDto>`.

## App & preferências (`commands/app.rs`)
- `app_get_status()` → `AppStatusDto`
- `settings_get()` → `AppSettingsDto`
- `settings_update({ settings: AppSettingsDto })` → `AppSettingsDto`
- `operations_list({ limit?: number })` → `OperationRecordDto[]`
- `operation_cancel({ operationId: string })` → `boolean`

## Servidor MemCard (`commands/server.rs`)
- `server_test_connection({ baseUrl, token, allowInsecureLocalHttp })` → `ConnectionTestResultDto`
- `server_connect({ baseUrl, token, allowInsecureLocalHttp })` → `ServerProfileDto`
- `server_disconnect()` → `void`
- `server_sync_catalog()` → `OverviewSnapshotDto`
- `server_get_overview()` → `OverviewSnapshotDto`
- `server_list_games({ query?, platform?, favoritesOnly?, todayOnly?, page?, perPage? })` → `GamesPageDto`
- `server_get_game_detail({ gameId })` → `GameDetailDto`
- `server_list_conflicts({ status? })` → `ConflictsListDto`
- `server_get_storage()` → `StorageSnapshotDto`
- `server_trigger_scan({ full?, notify?, prune?, fetchCovers? })` → `OperationRecordDto`
- `server_write_capability_notice({ action })` → erro tipado `SERVER_WRITE_API_UNAVAILABLE`

## Operações locais (`commands/local.rs`)
- `credentials_status()` → `CredentialStoreStatusDto`
- `pc_agent_status()` → `PcAgentStatusDto`
- `pc_agent_run_scan()` → `OperationRecordDto`
- `pc_agent_run_sync({ gameName? })` → `OperationRecordDto`
- `automations_list()` → `LocalAutomationDto[]`
- `automation_set({ key, enabled })` → `LocalAutomationDto`
- `conflict_download_copy({ sourcePath, gameName, expectedSha256? })` → `DownloadCopyResultDto`
- `retroarch_scan_local({ customPath? })` → `RetroArchScanResultDto`

## Steam e SRM (`commands/srm.rs`)
- `srm_detect({ extraSteamRoots?, extraSrmDir? })` → `SrmDetectionDto`
- `srm_preview_parser_diff({ userDataDir? })` → `ParserDiffDto`
- `srm_apply_parser({ userDataDir? })` → `ParserApplyResultDto`
- `srm_preview_desktop_launchers({ extraSteamRoots? })` → `DesktopLauncherPreviewDto`
- `srm_apply_desktop_launchers({ extraSteamRoots? })` → `DesktopLauncherApplyResultDto`

## WebDAV (`commands/webdav.rs`)
- `webdav_get_profile()` → `WebDavProfileDto | null`
- `webdav_save_and_test({ baseUrl, username, password, allowInsecureLocalHttp })` → `WebDavTestResultDto`
- `webdav_disconnect()` → `void`

## Eventos emitidos (Rust → React)
- `memcard://operation-progress` — payload `OperationProgressEventDto` (`operationId`, `kind`, `status`, `progressPct`, `stage`, `message`, `errorCode`).
