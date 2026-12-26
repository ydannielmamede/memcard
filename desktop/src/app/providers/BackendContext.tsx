import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { isTauriRuntime, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  AppSettingsDto,
  AppStatusDto,
  CommandErrorDto,
  ConnectionTestResultDto,
  LocalAutomationDto,
  OperationProgressEventDto,
  OperationRecordDto,
  OverviewSnapshotDto,
  PcAgentStatusDto,
  ServerProfileDto,
  ServerWhoAmIDto,
  SrmDetectionDto,
  SwitchAgentStatusDto,
  WebDavProfileDto,
} from "../../services/types";
import { useOptionalUiPrefs } from "./UiPrefs";

export type LiveConnectionState =
  | "disconnected"
  | "connecting"
  | "connected"
  | "offline"
  | "expired"
  | "revoked";

export type BackendContextValue = {
  isTauri: boolean;
  ready: boolean;
  appStatus: AppStatusDto | null;
  settings: AppSettingsDto;
  serverProfile: ServerProfileDto | null;
  whoAmI: ServerWhoAmIDto | null;
  overview: OverviewSnapshotDto | null;
  connectionState: LiveConnectionState;
  isReadOnlySession: boolean;
  isAdminSession: boolean;
  allowRestore: boolean;
  automations: LocalAutomationDto[];
  pcAgent: PcAgentStatusDto | null;
  switchAgent: SwitchAgentStatusDto | null;
  srm: SrmDetectionDto | null;
  webdav: WebDavProfileDto | null;
  lastError: CommandErrorDto | null;
  refresh: () => Promise<void>;
  refreshOverview: (forceRefresh?: boolean) => Promise<OverviewSnapshotDto | null>;
  refreshPcAgent: () => Promise<PcAgentStatusDto | null>;
  refreshSwitchAgent: () => Promise<SwitchAgentStatusDto | null>;
  updateSettings: (next: AppSettingsDto) => Promise<AppSettingsDto | null>;
  testServerConnection: (
    baseUrl: string,
    token: string,
    allowInsecureLocalHttp: boolean,
  ) => Promise<ConnectionTestResultDto>;
  connectServer: (
    baseUrl: string,
    token: string,
    allowInsecureLocalHttp: boolean,
  ) => Promise<ServerProfileDto>;
  disconnectServer: () => Promise<void>;
  setAutomation: (key: string, enabled: boolean) => Promise<LocalAutomationDto | null>;
  clearError: () => void;
};

export type OperationProgressContextValue = {
  operations: OperationRecordDto[];
  activeProgress: OperationProgressEventDto | null;
};

const BackendContext = createContext<BackendContextValue | null>(null);
const OperationProgressContext = createContext<OperationProgressContextValue | null>(null);

const DEFAULT_SETTINGS: AppSettingsDto = {
  theme: "system",
  compact: false,
  allowInsecureLocalHttp: false,
};

const DEFAULT_AUTOMATIONS: LocalAutomationDto[] = [
  { key: "save_monitoring", label: "Monitoramento de saves", enabled: false, updatedAt: "" },
  { key: "periodic_discovery", label: "Descoberta periódica", enabled: false, updatedAt: "" },
  {
    key: "agent_auto_update",
    label: "Atualização automática do agente",
    enabled: false,
    updatedAt: "",
  },
];

function deriveConnectionState(
  profile: ServerProfileDto | null,
  whoAmI: ServerWhoAmIDto | null,
  overview: OverviewSnapshotDto | null,
): LiveConnectionState {
  if (!profile) return "disconnected";
  if (profile.status === "revoked") return "revoked";
  if (profile.status === "expired") return "expired";
  if (whoAmI) return "connected";
  if (overview) return overview.fromCache ? "offline" : "connected";
  return profile.status === "connected" ? "offline" : "disconnected";
}

export function BackendProvider({ children }: { children: ReactNode }) {
  const isTauri = isTauriRuntime();
  const uiPrefs = useOptionalUiPrefs();
  const uiPrefsRef = useRef(uiPrefs);
  uiPrefsRef.current = uiPrefs;
  const applyPrefs = useCallback(
    (next: { theme?: "system" | "dark" | "light"; compact?: boolean }) => {
      uiPrefsRef.current?.applyPrefs(next);
    },
    [],
  );
  const [ready, setReady] = useState(!isTauri);
  const [appStatus, setAppStatus] = useState<AppStatusDto | null>(null);
  const [settings, setSettings] = useState<AppSettingsDto>(DEFAULT_SETTINGS);
  const [whoAmI, setWhoAmI] = useState<ServerWhoAmIDto | null>(null);
  const [overview, setOverview] = useState<OverviewSnapshotDto | null>(null);
  const [connectionState, setConnectionState] = useState<LiveConnectionState>("disconnected");
  const [automations, setAutomations] = useState<LocalAutomationDto[]>(DEFAULT_AUTOMATIONS);
  const [pcAgent, setPcAgent] = useState<PcAgentStatusDto | null>(null);
  const [switchAgent, setSwitchAgent] = useState<SwitchAgentStatusDto | null>(null);
  const [srm, setSrm] = useState<SrmDetectionDto | null>(null);
  const [webdav, setWebdav] = useState<WebDavProfileDto | null>(null);
  const [operations, setOperations] = useState<OperationRecordDto[]>([]);
  const [activeProgress, setActiveProgress] = useState<OperationProgressEventDto | null>(null);
  const [lastError, setLastError] = useState<CommandErrorDto | null>(null);

  const serverProfile = appStatus?.server ?? null;

  const probeServer = useCallback(async (profile: ServerProfileDto | null) => {
    if (!profile) {
      setWhoAmI(null);
      setOverview(null);
      setConnectionState("disconnected");
      return;
    }
    try {
      const [me, ov] = await Promise.all([
        tauriClient.fetchServerMe(),
        tauriClient.getOverview(false),
      ]);
      setWhoAmI(me);
      setOverview(ov);
      setConnectionState(ov.fromCache ? "offline" : "connected");
      setLastError(null);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setLastError(normalized);
      if (normalized.code === "AUTH_REVOKED") {
        setWhoAmI(null);
        setConnectionState("revoked");
      } else if (normalized.code === "AUTH_INVALID_TOKEN" || normalized.code === "AUTH_EXPIRED") {
        setWhoAmI(null);
        setConnectionState("expired");
      } else {
        setWhoAmI(null);
        // Tenta recuperar overview do cache local em modo offline
        try {
          const cached = await tauriClient.getOverview(false);
          setOverview(cached);
          setConnectionState(cached.fromCache ? "offline" : "connected");
        } catch {
          setConnectionState("offline");
        }
      }
    }
  }, []);

  const refresh = useCallback(async () => {
    if (!isTauri) return;
    try {
      const [status, savedSettings, autoList, pc, sw, srmDet, dav, ops] = await Promise.all([
        tauriClient.getAppStatus(),
        tauriClient.getSettings(),
        tauriClient.listAutomations(),
        tauriClient.getPcAgentStatus(),
        tauriClient.getSwitchAgentStatus().catch(() => null),
        tauriClient.detectSrm(),
        tauriClient.getWebDavProfile(),
        tauriClient.listOperations(20),
      ]);
      setAppStatus(status);
      setSettings(savedSettings);
      applyPrefs({ theme: savedSettings.theme, compact: savedSettings.compact });
      setAutomations(autoList);
      setPcAgent(pc);
      setSwitchAgent(sw);
      setSrm(srmDet);
      setWebdav(dav);
      setOperations(ops);
      setLastError(null);
      await probeServer(status.server);
    } catch (err) {
      setLastError(normalizeCommandError(err));
    } finally {
      setReady(true);
    }
  }, [applyPrefs, isTauri, probeServer]);

  const refreshOverview = useCallback(
    async (forceRefresh = false): Promise<OverviewSnapshotDto | null> => {
      if (!isTauri) return null;
      try {
        const ov = await tauriClient.getOverview(forceRefresh);
        setOverview(ov);
        setConnectionState(ov.fromCache ? "offline" : "connected");
        setLastError(null);
        return ov;
      } catch (err) {
        const normalized = normalizeCommandError(err);
        setLastError(normalized);
        if (normalized.code === "AUTH_INVALID_TOKEN" || normalized.code === "AUTH_EXPIRED") {
          setConnectionState("expired");
        } else if (normalized.code === "NETWORK_ERROR" || normalized.code === "TIMEOUT") {
          setConnectionState("offline");
        }
        return null;
      }
    },
    [isTauri],
  );

  const refreshPcAgent = useCallback(async (): Promise<PcAgentStatusDto | null> => {
    if (!isTauri) return null;
    try {
      const status = await tauriClient.getPcAgentStatus();
      setPcAgent(status);
      return status;
    } catch (err) {
      setLastError(normalizeCommandError(err));
      return null;
    }
  }, [isTauri]);

  const refreshSwitchAgent = useCallback(async (): Promise<SwitchAgentStatusDto | null> => {
    if (!isTauri) return null;
    try {
      const status = await tauriClient.getSwitchAgentStatus();
      setSwitchAgent(status);
      return status;
    } catch (err) {
      setLastError(normalizeCommandError(err));
      return null;
    }
  }, [isTauri]);

  const updateSettings = useCallback(
    async (next: AppSettingsDto): Promise<AppSettingsDto | null> => {
      applyPrefs({ theme: next.theme, compact: next.compact });
      setSettings(next);
      if (!isTauri) return next;
      try {
        const saved = await tauriClient.updateSettings(next);
        setSettings(saved);
        applyPrefs({ theme: saved.theme, compact: saved.compact });
        return saved;
      } catch (err) {
        setLastError(normalizeCommandError(err));
        return null;
      }
    },
    [applyPrefs, isTauri],
  );

  const testServerConnection = useCallback(
    async (baseUrl: string, token: string, allowInsecureLocalHttp: boolean) => {
      setConnectionState("connecting");
      try {
        const res = await tauriClient.testServerConnection(baseUrl, token, allowInsecureLocalHttp);
        setConnectionState(
          res.ok ? "connected" : deriveConnectionState(serverProfile, whoAmI, overview),
        );
        setLastError(null);
        return res;
      } catch (err) {
        const normalized = normalizeCommandError(err);
        setLastError(normalized);
        setConnectionState(deriveConnectionState(serverProfile, whoAmI, overview));
        throw normalized;
      }
    },
    [overview, serverProfile, whoAmI],
  );

  const connectServer = useCallback(
    async (baseUrl: string, token: string, allowInsecureLocalHttp: boolean) => {
      setConnectionState("connecting");
      try {
        const profile = await tauriClient.connectServer(baseUrl, token, allowInsecureLocalHttp);
        await refresh();
        return profile;
      } catch (err) {
        const normalized = normalizeCommandError(err);
        setLastError(normalized);
        setConnectionState(deriveConnectionState(serverProfile, whoAmI, overview));
        throw normalized;
      }
    },
    [overview, refresh, serverProfile, whoAmI],
  );

  const disconnectServer = useCallback(async () => {
    if (!isTauri) return;
    await tauriClient.disconnectServer();
    setWhoAmI(null);
    setOverview(null);
    setConnectionState("disconnected");
    setAppStatus((prev) => (prev ? { ...prev, server: null, hasCachedOverview: false } : prev));
    setLastError(null);
  }, [isTauri]);

  useEffect(() => {
    if (!isTauri) return;
    void refresh();
    let unlisten: (() => void) | undefined;
    let unlistenAutoSync: (() => void) | undefined;
    void tauriClient
      .subscribeOperationProgress((event) => {
        setActiveProgress(event);
        if (
          event.status === "completed" ||
          event.status === "failed" ||
          event.status === "cancelled"
        ) {
          void tauriClient.listOperations(20).then(setOperations).catch(() => {});
          if (event.kind === "pc_agent_scan" || event.kind === "pc_agent_sync") {
            void refreshPcAgent();
          }
          if (
            event.kind === "switch_agent_scan" ||
            event.kind === "switch_agent_sync" ||
            event.kind === "switch_agent_wrappers"
          ) {
            void refreshSwitchAgent();
          }
        }
      })
      .then((fn) => {
        unlisten = fn;
      });
    void tauriClient
      .subscribeAutosyncEvents(() => {
        void refreshPcAgent();
      })
      .then((fn) => {
        unlistenAutoSync = fn;
      });
    return () => {
      if (unlisten) unlisten();
      if (unlistenAutoSync) unlistenAutoSync();
    };
  }, [isTauri, refresh, refreshPcAgent, refreshSwitchAgent]);

  const setAutomation = useCallback(
    async (key: string, enabled: boolean): Promise<LocalAutomationDto | null> => {
      if (!isTauri) {
        let updated: LocalAutomationDto | null = null;
        setAutomations((prev) =>
          prev.map((item) => {
            if (item.key === key) {
              updated = { ...item, enabled, updatedAt: new Date().toISOString() };
              return updated;
            }
            return item;
          }),
        );
        return updated;
      }
      try {
        const updated = await tauriClient.setAutomation(key, enabled);
        setAutomations((prev) => prev.map((item) => (item.key === key ? updated : item)));
        return updated;
      } catch (err) {
        setLastError(normalizeCommandError(err));
        return null;
      }
    },
    [isTauri],
  );

  const clearError = useCallback(() => setLastError(null), []);

  const activeScopes = useMemo(
    () => new Set((whoAmI?.scopes ?? serverProfile?.scopes ?? []).map((s) => s.toLowerCase())),
    [serverProfile?.scopes, whoAmI?.scopes],
  );

  const isAdminSession = activeScopes.has("admin") || whoAmI?.userRole === "admin";
  const isReadOnlySession = isTauri && serverProfile !== null
    ? !activeScopes.has("write") && !activeScopes.has("admin")
    : false;
  const allowRestore = whoAmI?.allowRestore ?? serverProfile?.allowRestore ?? false;

  const value = useMemo(
    () => ({
      isTauri,
      ready,
      appStatus,
      settings,
      serverProfile,
      whoAmI,
      overview,
      connectionState,
      isReadOnlySession,
      isAdminSession,
      allowRestore,
      automations,
      pcAgent,
      switchAgent,
      srm,
      webdav,
      lastError,
      refresh,
      refreshOverview,
      refreshPcAgent,
      refreshSwitchAgent,
      updateSettings,
      testServerConnection,
      connectServer,
      disconnectServer,
      setAutomation,
      clearError,
    }),
    [
      isTauri,
      ready,
      appStatus,
      settings,
      serverProfile,
      whoAmI,
      overview,
      connectionState,
      isReadOnlySession,
      isAdminSession,
      allowRestore,
      automations,
      pcAgent,
      switchAgent,
      srm,
      webdav,
      lastError,
      refresh,
      refreshOverview,
      refreshPcAgent,
      refreshSwitchAgent,
      updateSettings,
      testServerConnection,
      connectServer,
      disconnectServer,
      setAutomation,
      clearError,
    ],
  );

  const progressValue = useMemo<OperationProgressContextValue>(
    () => ({ operations, activeProgress }),
    [operations, activeProgress],
  );

  return (
    <BackendContext.Provider value={value}>
      <OperationProgressContext.Provider value={progressValue}>
        {children}
      </OperationProgressContext.Provider>
    </BackendContext.Provider>
  );
}

const DEFAULT_OPERATION_PROGRESS: OperationProgressContextValue = {
  operations: [],
  activeProgress: null,
};

export function useOperationProgress(): OperationProgressContextValue {
  return useContext(OperationProgressContext) ?? DEFAULT_OPERATION_PROGRESS;
}

export function useBackend(): BackendContextValue {
  const ctx = useContext(BackendContext);
  if (!ctx) {
    return {
      isTauri: false,
      ready: true,
      appStatus: null,
      settings: DEFAULT_SETTINGS,
      serverProfile: null,
      whoAmI: null,
      overview: null,
      connectionState: "disconnected",
      isReadOnlySession: false,
      isAdminSession: false,
      allowRestore: false,
      automations: DEFAULT_AUTOMATIONS,
      pcAgent: null,
      switchAgent: null,
      srm: null,
      webdav: null,
      lastError: null,
      refresh: async () => {},
      refreshOverview: async () => null,
      refreshPcAgent: async () => null,
      refreshSwitchAgent: async () => null,
      updateSettings: async () => null,
      testServerConnection: async () => {
        throw new Error("Indisponível fora do runtime Tauri.");
      },
      connectServer: async () => {
        throw new Error("Indisponível fora do runtime Tauri.");
      },
      disconnectServer: async () => {},
      setAutomation: async () => null,
      clearError: () => {},
    };
  }
  return ctx;
}
