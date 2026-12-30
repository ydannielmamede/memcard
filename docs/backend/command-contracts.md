# Contratos de comandos Tauri (IPC)

Todos os comandos vivem em `desktop/src-tauri/src/commands/`, usam `camelCase` na fronteira JSON e retornam `Result<T, CommandErrorDto>`.

## App & preferências (`commands/app.rs`)
- `app_get_status()` → `AppStatusDto`
- `settings_get()` → `AppSettingsDto`
- `settings_update({ settings: AppSettingsDto })` → `AppSettingsDto`
- `operations_list({ limit?: number })` → `OperationRecordDto[]`
- `operation_cancel({ operationId: string })` → `boolean`

## Servidor MemCard — leitura e conexão (`commands/server.rs`)
- `server_test_connection({ baseUrl, token, allowInsecureLocalHttp })` → `ConnectionTestResultDto` (consulta `/healthz/`, `/api/v1/` e `/api/v1/me/`)
- `server_connect({ baseUrl, token, allowInsecureLocalHttp })` → `ServerProfileDto`
- `server_disconnect()` → `void`
- `server_get_overview({ forceRefresh? })` → `OverviewSnapshotDto`
- `server_list_games({ query?, platform?, favoritesOnly?, page?, perPage? })` → `GamesPageDto` (inclui `hasCover` e `hasBanner`)
- `server_get_game_detail({ gameId })` → `GameDetailDto` (inclui `hasCover`, `hasBanner`, `coverChecked`, `bannerChecked` e `steamgriddbConfigured`)
- `server_list_conflicts({ status? })` → `ConflictsListDto`
- `server_get_storage()` → `StorageSnapshotDto`
- `server_trigger_scan({ full?, notify?, prune?, fetchCovers? })` → `OperationRecordDto`

## Servidor MemCard — escrita, detalhes e administração (`commands/server_writes.rs`)
- `server_fetch_me()` → `ServerWhoAmIDto` (`GET /api/v1/me/`)
- `server_get_game_media({ gameId, kind })` → `string | null` (`GET /api/v1/games/<id>/cover/` ou `/banner/`, `kind: "cover" | "banner"`; retorna `data:<mime>;base64,...` compatível com CSP `img-src 'self' data:` usando cache local em `media-cache/` com permissões `0700`/`0600` e cap de 8 MiB)
- `server_fetch_game_media_sgdb({ gameId, kind, force? })` → `GameMediaFetchResultDto` (`POST /api/v1/games/<id>/fetch-cover/` ou `/fetch-banner/`, escopos `write`/`admin`; busca capa/banner no SteamGridDB configurado no servidor e invalida o `media-cache` local)
- `server_get_conflict_detail({ conflictId })` → `ConflictDetailDto` (`GET /api/v1/conflicts/<id>/`)
- `server_download_version({ versionId, gameName, expectedSha256? })` → `VersionDownloadResultDto` (`GET /api/v1/versions/<id>/download/`, verifica SHA-256 e grava em `~/Downloads/MemCard/<slug>/` sem sobrescrever)
- `server_toggle_game_favorite({ gameId, isFavorite? })` → `FavoriteResultDto` (`POST /api/v1/games/<id>/favorite/`, escopos `write`/`admin`)
- `server_set_game_retention({ gameId, retentionKeepOverride })` → `RetentionUpdateResultDto` (`POST /api/v1/games/<id>/retention/`, escopos `write`/`admin`)
- `server_upload_game_save({ gameId, targetPath, localFilePath, forceCorrupt?, baseSha256? })` → `SaveUploadResultDto` (`POST /api/v1/games/<id>/upload-save/`, multipart, escopos `write`/`admin`, `ALLOW_RESTORE=True`, cap 64 MiB)
- `server_update_version_pin({ versionId, pinned?, note? })` → `PinUpdateResultDto` (`POST /api/v1/versions/<id>/pin/`, escopos `write`/`admin`)
- `server_restore_version({ versionId, confirmText })` → `VersionRestoreResultDto` (`POST /api/v1/versions/<id>/restore/`, exige `CONFIRMAR`, escopos `write`/`admin`, `ALLOW_RESTORE=True`)
- `server_resolve_conflict({ conflictId, chosenVersionId, action, note?, resolutionReason?, cleanupSyncConflicts?, confirmText? })` → `ConflictResolveResultDto` (`POST /api/v1/conflicts/<id>/resolve/`, escopos `write`/`admin`)
- `server_prune_storage({ dryRun?, confirmText? })` → `StoragePruneResultDto` (`POST /api/v1/storage/prune/`, escopos `write`/`admin`)
- `server_list_devices()` → `ServerDeviceDto[]` (`GET /api/v1/devices/`)
- `server_create_device({ name, notes? })` → `ServerDeviceDto` (`POST /api/v1/devices/`, escopo `admin`)
- `server_list_tokens()` → `ServerTokenDto[]` (`GET /api/v1/tokens/`, escopo `admin`, nunca retorna hashes)
- `server_revoke_token({ tokenId })` → `void` (`POST /api/v1/tokens/<id>/revoke/`, escopo `admin`)
- `server_get_shared_settings()` → `SharedServerSettingsDto` (`GET /api/v1/settings/shared/`)
- `server_update_shared_settings({ retentionPolicy?, retentionKeepSaves?, ... })` → `SharedServerSettingsDto` (`POST /api/v1/settings/shared/`, escopo `admin`)
- `server_list_audit_events()` → `AuditEventDto[]` (`GET /api/v1/audit/`)

## Operações locais (`commands/local.rs`)
- `pc_agent_status()` → `PcAgentStatusDto` (inclui `persistentInstalled`, `installedVersion`, `needsInstallOrUpdate`, `steamRunning`, `wrappedCount`, `systemdAvailable`, `watchServiceActive`)
- `pc_agent_run_scan()` → `OperationRecordDto` (executa `--scan --no-auto-wrap`)
- `pc_agent_run_sync({ gameName? })` → `OperationRecordDto` (executa `--mode sync --no-auto-wrap`)
- `pc_agent_install_persistent()` → `PcAgentStatusDto` (instala/atualiza `pc-save-sync.py` embutido em `~/.local/bin/memcard-pc-sync` com `0755`)
- `pc_agent_install_wrappers()` → `OperationRecordDto` (exige Steam fechada; instala/atualiza agente fixo e executa `--install-wrappers`)
- `pc_agent_remove_wrappers()` → `OperationRecordDto` (exige Steam fechada; executa `--unwrap`)
- `pc_agent_set_watch_service({ enabled })` → `PcAgentStatusDto` (gerencia unit opcional `systemd --user` `memcard-pc-sync-watch.service`, desligado por padrão, com `Nice=19`, `IOSchedulingClass=idle`, `CPUQuota=25%`)
- `pc_agent_force_pull({ gameName, archiveName? })` → `OperationRecordDto` (executa `--game <nome> --force-pull [--archive <arquivo.zip>] --no-auto-wrap` para carregar o save ativo — ou um `.zip` recém-restaurado, contornando o cache VFS — com propagação automática cross-prefix entre Wine/Windows/Steam Proton)
- `automations_list()` → `LocalAutomationDto[]`
- `automation_set({ key, enabled })` → `LocalAutomationDto`
- `retroarch_scan_local({ customPath? })` → `RetroArchScanResultDto`

## Switch e JKSV (`commands/switch_sync.rs`)
- `switch_agent_status()` → `SwitchAgentStatusDto` (lê `~/.config/memcard/switch-sync.json`, `~/.local/state/memcard/switch-sync/state.json`, emuladores detectados, remote `rclone` e status do serviço opcional `switch-sync-watch.service`)
- `switch_agent_install_persistent()` → `SwitchAgentStatusDto` (instala/atualiza `switch-pc-sync.py` embutido em `~/.local/bin/memcard-switch-sync` com `0755`)
- `switch_agent_configure({ config })` → `SwitchAgentStatusDto` (valida e grava `switch-sync.json` atomicamente preservando chaves avançadas; se `provisionRcloneRemote=true`, cria o remote `rclone` usando o perfil WebDAV salvo + senha do Keyring)
- `switch_agent_run_scan()` → `OperationRecordDto` (executa `--scan --no-auto-update`)
- `switch_agent_run_sync({ gameName?, mode? })` → `OperationRecordDto` (executa `--no-auto-update` / `--pull` / `--push`, opcionalmente filtrado por `--game <nome>`)
- `switch_agent_force_pull({ gameName })` → `OperationRecordDto` (executa `--game <nome> --force-pull --no-auto-update`)
- `switch_agent_force_push({ gameName })` → `OperationRecordDto` (executa `--game <nome> --force-push --no-auto-update`)
- `switch_agent_install_wrappers({ includeEmulators })` → `OperationRecordDto` (instala/atualiza agente fixo e executa `--install-wrappers [--wrap-emulators] --no-auto-update`)
- `switch_agent_remove_wrappers()` → `OperationRecordDto` (executa `--unwrap`)
- `switch_agent_set_watch_service({ enabled })` → `SwitchAgentStatusDto` (gerencia unit opcional `systemd --user` `switch-sync-watch.service`, desligado por padrão)
- `switch_agent_list_game_profiles({ jksvFolder })` → `string[]` (lista perfis JKSV encontrados em `<remote>:<jksvFolder>` via `rclone lsf`)
- `switch_agent_set_game_profile({ jksvFolder, profile, syncNow? })` → `OperationRecordDto` (atualiza `game_profiles` em `switch-sync.json` com `remote_config_sync=false` e, se `syncNow=true`, executa `switch-pc-sync` para trocar automaticamente o save local no PC com backup do anterior)

## Steam e SRM (`commands/srm.rs`)
- `srm_detect({ extraSteamRoots?, extraSrmDir? })` → `SrmDetectionDto`
- `srm_list_parsers({ userDataDir? })` → `SrmParsersListDto` (lista todos os parsers `MemCard*` e contagem de parsers externos preservados)
- `srm_pick_directory({ initialDir? })` → `string | null` (seletor nativo de pastas via `zenity`/`kdialog` sem shell)
- `srm_preview_parser_diff({ userDataDir?, parsers? })` → `ParserDiffDto` (aceita lista `SrmParserSpecDto[]` para múltiplos diretórios/HDs; omitir mantém o modo legado de parser único)
- `srm_apply_parser({ userDataDir?, parsers? })` → `ParserApplyResultDto` (cria backup, preserva parsers externos e grava `userConfigurations.json` de forma atômica)
- `srm_preview_desktop_launchers({ extraSteamRoots? })` → `DesktopLauncherPreviewDto` (cada item inclui `appId` 32-bit e `launchId` 64-bit `steam://rungameid/<id64>`)
- `srm_apply_desktop_launchers({ extraSteamRoots? })` → `DesktopLauncherApplyResultDto` (grava `Exec=xdg-open steam://rungameid/<launchId>` preservando arquivos externos)

## WebDAV (`commands/webdav.rs`)
- `webdav_get_profile()` → `WebDavProfileDto | null`
- `webdav_save_and_test({ baseUrl, username, password, allowInsecureLocalHttp })` → `WebDavTestResultDto`
- `webdav_disconnect()` → `void`

## Bibliotecas locais de armazenamento (`commands/storage_libraries.rs`)
- `storage_list_system_disks()` → `SystemDiskDto[]` (lê `/proc/mounts`, `/sys/block` e `statvfs` filtrando pseudo-filesystems e montagens internas; inclui `SteamLibrary` somente-leitura)
- `storage_list_libraries()` → `StorageLibraryDto[]` (bibliotecas no SQLite com status em tempo real: `online`/`offline`/`degraded`)
- `storage_add_library({ input: StorageLibraryCreateInputDto })` → `StorageLibraryDto` (cria `MemCardLibrary/` ou adota manifesto `.memcard-library.json` existente, registra em `authorized_roots` e sincroniza agentes)
- `storage_update_library({ input: StorageLibraryUpdateInputDto })` → `StorageLibraryDto` (atualiza rótulo e flags de subpastas)
- `storage_remove_library({ id })` → `void` (desvincula do SQLite e `authorized_roots`; nunca apaga arquivos do disco)
- `storage_set_default_library({ id })` → `StorageLibraryDto` (define biblioteca padrão em transação única)
- `storage_sync_agent_roots()` → `StorageLibrarySyncResultDto` (propaga raízes das bibliotecas online para `ludusavi/config.yaml`, `switch-sync.json` e `staging_dir` opcional em `memcard-pc-sync/config.json`)
- `storage_scan_library({ id })` → `StorageLibraryScanResultDto` (scan rápido nível-1 sob demanda, não-recursivo)
- `storage_open_library_dir({ id })` → `void` (valida `root_path` cadastrado e abre via `xdg-open`)
- `storage_provision_prefix({ id, gameName })` → `StoragePrefixProvisionResultDto` (cria `prefixes/<slug>/pfx` em biblioteca POSIX)
- `storage_srm_suggestions()` → `SrmLibrarySuggestionDto[]` (sugestões `windows`/`switch_recomp` derivadas das bibliotecas online)
- `storage_detect_legacy_dirs()` → `LegacyGameDirDto[]` (detecção somente-leitura de pastas antigas fora de `MemCardLibrary/`)

## Eventos emitidos (Rust → React)
- `memcard://operation-progress` — payload `OperationProgressEventDto` (`operationId`, `kind`, `status`, `progressPct`, `stage`, `message`, `errorCode`).

## Envio condicional por arquivo

O campo `upload_bases` de `GET /api/v1/games/<id>/` associa o destino canônico de cada arquivo ativo indexado nas 50 versões visíveis ao SHA-256 dos bytes locais do servidor. Um arquivo arquivado pode aparecer primeiro na linha do tempo. Use a base correspondente ao caminho selecionado, nunca a posição da versão no histórico.

O cliente envia `base_sha256` em hexadecimal minúsculo junto de `target_path` e `save_file` no formulário multipart. O servidor compara a base com os bytes ativos dentro da trava do scanner. Uma resposta 200 inclui `sha256` e `already_current`. Repetir o mesmo conteúdo após perda da resposta retorna `already_current=true` enquanto os bytes continuarem ativos. Após uma nova alteração, a base anterior gera 409 com `error=base_changed` e `current_sha256`, que pode ser nulo durante uma mudança externa ou exclusão. Preserve o arquivo local e apresente a divergência. Não repita automaticamente com o novo hash.

O protocolo legado sem base continua disponível. Arquivos diferentes de um mesmo save ainda são operações separadas. Escritas WebDAV diretas não participam da trava. Esse contrato oferece comparação de conteúdo por arquivo e não identifica duas revisões de conteúdo idêntico como eventos diferentes.


No desktop o diálogo conserva a base exibida ao abrir. Uma atualização em segundo plano não muda a base de uma operação em andamento. Se a lista vier do cache ou o destino estiver sem índice, atualize o histórico antes de enviar. Em um servidor anterior ao campo `upload_bases`, o envio manual exige consentimento explícito. Ao receber conflito, o desktop atualiza o histórico sem repetir o envio. Quando enviou uma base, o cliente só aceita uma confirmação com o mesmo jogo, caminho e hash dos bytes transmitidos.
