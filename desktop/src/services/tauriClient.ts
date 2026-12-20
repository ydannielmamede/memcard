import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  AppSettingsDto,
  AppStatusDto,
  BackendErrorCode,
  CommandErrorDto,
  ConflictsListDto,
  ConnectionTestResultDto,
  CredentialStoreStatusDto,
  DesktopLauncherApplyResultDto,
  DesktopLauncherPreviewDto,
  DownloadCopyResultDto,
  GameDetailDto,
  GamesPageDto,
  LocalAutomationDto,
  OperationProgressEventDto,
  OperationRecordDto,
  OverviewSnapshotDto,
  ParserApplyResultDto,
  ParserDiffDto,
  PcAgentStatusDto,
  RetroArchScanResultDto,
  ServerProfileDto,
  SrmDetectionDto,
  StorageSnapshotDto,
  WebDavProfileDto,
  WebDavTestResultDto,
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
    case "SRM_RUNNING":
      return "2:3263"; // ⛨ Feche o SRM antes de continuar
    case "AGENT_NOT_INSTALLED":
      return "2:3247"; // × Agente local com falha
    case "AUTH_EXPIRED":
      return "2:3239"; // ⛨ Ação desabilitada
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

export const tauriClient = {
  // App & preferências
  getAppStatus: () => call<AppStatusDto>("app_get_status"),
  getSettings: () => call<AppSettingsDto>("settings_get"),
  updateSettings: (settings: AppSettingsDto) =>
    call<AppSettingsDto>("settings_update", { settings }),
  listOperations: (limit?: number) =>
    call<OperationRecordDto[]>("operations_list", { limit }),
  cancelOperation: (operationId: string) =>
    call<boolean>("operation_cancel", { operationId }),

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
  syncCatalog: () => call<OverviewSnapshotDto>("server_sync_catalog"),
  getOverview: (forceRefresh = false) =>
    call<OverviewSnapshotDto>("server_get_overview", { forceRefresh }),
  listGames: (params?: {
    query?: string;
    platform?: string;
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
  notifyWriteApiUnavailable: (action: string) =>
    call<void>("server_write_capability_notice", { action }),

  // Operações locais
  getCredentialsStatus: () => call<CredentialStoreStatusDto>("credentials_status"),
  getPcAgentStatus: () => call<PcAgentStatusDto>("pc_agent_status"),
  runPcAgentScan: () => call<OperationRecordDto>("pc_agent_run_scan"),
  runPcAgentSync: (gameName?: string) =>
    call<OperationRecordDto>("pc_agent_run_sync", { gameName }),
  listAutomations: () => call<LocalAutomationDto[]>("automations_list"),
  setAutomation: (key: string, enabled: boolean) =>
    call<LocalAutomationDto>("automation_set", { key, enabled }),
  downloadConflictCopy: (sourcePath: string, gameName: string, expectedSha256?: string) =>
    call<DownloadCopyResultDto>("conflict_download_copy", {
      sourcePath,
      gameName,
      expectedSha256,
    }),
  scanRetroArchLocal: (customPath?: string) =>
    call<RetroArchScanResultDto>("retroarch_scan_local", { customPath }),

  // Steam & SRM
  detectSrm: (extraSteamRoots?: string[], extraSrmDir?: string) =>
    call<SrmDetectionDto>("srm_detect", { extraSteamRoots, extraSrmDir }),
  previewSrmParserDiff: (userDataDir?: string) =>
    call<ParserDiffDto>("srm_preview_parser_diff", { userDataDir }),
  applySrmParser: (userDataDir?: string) =>
    call<ParserApplyResultDto>("srm_apply_parser", { userDataDir }),
  previewSrmDesktopLaunchers: (extraSteamRoots?: string[]) =>
    call<DesktopLauncherPreviewDto>("srm_preview_desktop_launchers", { extraSteamRoots }),
  applySrmDesktopLaunchers: (extraSteamRoots?: string[]) =>
    call<DesktopLauncherApplyResultDto>("srm_apply_desktop_launchers", { extraSteamRoots }),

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
};
