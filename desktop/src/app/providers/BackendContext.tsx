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
  SteamDetectionDto,
  SwitchAgentStatusDto,
  WebDavProfileDto,
} from "../../services/types";
import { useOptionalUiPrefs } from "./UiPrefs";

export type LiveConnectionState =
  | "disconnected"
  | "connecting"
  | "revalidating"
  | "connected"
  | "offline"
  | "keyring_locked"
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
  steamEnv: SteamDetectionDto | null;
  webdav: WebDavProfileDto | null;
  lastError: CommandErrorDto | null;
  lastServerContactAt: string | null;
  recordServerContact: (iso?: string | null) => void;
  refresh: () => Promise<void>;
  revalidateServer: () => Promise<void>;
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
  const [steamEnv, setSteamEnv] = useState<SteamDetectionDto | null>(null);
  const [webdav, setWebdav] = useState<WebDavProfileDto | null>(null);
  const [operations, setOperations] = useState<OperationRecordDto[]>([]);
  const [activeProgress, setActiveProgress] = useState<OperationProgressEventDto | null>(null);
  const [lastError, setLastError] = useState<CommandErrorDto | null>(null);
  const [lastServerContactAt, setLastServerContactAt] = useState<string | null>(null);

  const recordServerContact = useCallback((iso?: string | null) => {
    const candidate = iso || new Date().toISOString();
    setLastServerContactAt((prev) => {
      if (!prev) return candidate;
      const prevMs = Date.parse(prev);
      const nextMs = Date.parse(candidate);
      if (Number.isFinite(nextMs) && (!Number.isFinite(prevMs) || nextMs >= prevMs)) {
        return candidate;
      }
      return prev;
    });
  }, []);

  const serverProfile = appStatus?.server ?? null;
  const serverProfileRef = useRef<ServerProfileDto | null>(null);
  serverProfileRef.current = serverProfile;
  const connectionStateRef = useRef<LiveConnectionState>(connectionState);
  connectionStateRef.current = connectionState;
  const overviewRef = useRef<OverviewSnapshotDto | null>(overview);
  overviewRef.current = overview;
  const inFlightProbeRef = useRef(false);
  const retryAttemptRef = useRef(0);
  const lastFocusProbeAtRef = useRef(0);

  const probeServer = useCallback(
    async (profile: ServerProfileDto | null, hasCachedOverview = false) => {
      if (!profile) {
        setWhoAmI(null);
        setOverview(null);
        setConnectionState("disconnected");
        retryAttemptRef.current = 0;
        return;
      }
      if (inFlightProbeRef.current) return;
      inFlightProbeRef.current = true;

      let liveResolved = false;
      if (connectionStateRef.current !== "connected") {
        setConnectionState("revalidating");
      }

      if (hasCachedOverview && !overviewRef.current) {
        void tauriClient
          .getCachedOverview()
          .then((cached) => {
            if (!liveResolved && cached) {
              setOverview((prev) => prev ?? cached);
            }
          })
          .catch(() => {});
      }

      try {
        const [me, ov] = await Promise.all([
          tauriClient.fetchServerMe(),
          tauriClient.getOverview(true),
        ]);
        liveResolved = true;
        setWhoAmI(me);
        setOverview(ov);
        setConnectionState(ov.fromCache ? "offline" : "connected");
        setLastError(null);
        retryAttemptRef.current = 0;
      } catch (err) {
        liveResolved = true;
        const normalized = normalizeCommandError(err);
        setLastError(normalized);
        setWhoAmI(null);

        if (normalized.code === "KEYRING_UNAVAILABLE") {
          setConnectionState("keyring_locked");
        } else if (normalized.code === "AUTH_REVOKED") {
          setConnectionState("revoked");
        } else if (
          normalized.code === "AUTH_INVALID_TOKEN" ||
          normalized.code === "AUTH_EXPIRED"
        ) {
          setConnectionState("expired");
        } else {
          setConnectionState("offline");
        }

        if (!overviewRef.current) {
          try {
            const cached = await tauriClient.getCachedOverview();
            if (cached) setOverview(cached);
          } catch {
            // Sem cache disponível; mantém apenas o estado classificado.
          }
        }
      } finally {
        inFlightProbeRef.current = false;
      }
    },
    [],
  );

  const revalidateServer = useCallback(async () => {
    if (!isTauri) return;
    await probeServer(serverProfileRef.current, Boolean(appStatus?.hasCachedOverview));
  }, [appStatus?.hasCachedOverview, isTauri, probeServer]);

  const refresh = useCallback(async () => {
    if (!isTauri) return;
    try {
      const [status, savedSettings, autoList, pc, sw, steamDet, dav, ops] = await Promise.all([
        tauriClient.getAppStatus(),
        tauriClient.getSettings(),
        tauriClient.listAutomations(),
        tauriClient.getPcAgentStatus(),
        tauriClient.getSwitchAgentStatus().catch(() => null),
        tauriClient.detectSteam(),
        tauriClient.getWebDavProfile(),
        tauriClient.listOperations(20),
      ]);
      setAppStatus(status);
      serverProfileRef.current = status.server;
      setSettings(savedSettings);
      applyPrefs({ theme: savedSettings.theme, compact: savedSettings.compact });
      setAutomations(autoList);
      setPcAgent(pc);
      setSwitchAgent(sw);
      setSteamEnv(steamDet);
      setWebdav(dav);
      setOperations(ops);
      setLastError(null);
      await probeServer(status.server, status.hasCachedOverview);
    } catch (err) {
      setLastError(normalizeCommandError(err));
    } finally {
      setReady(true);
    }
  }, [applyPrefs, isTauri, probeServer]);

  const refreshOverview = useCallback(
    async (forceRefresh = true): Promise<OverviewSnapshotDto | null> => {
      if (!isTauri) return null;
      try {
        const ov = await tauriClient.getOverview(forceRefresh);
        setOverview(ov);
        setConnectionState(ov.fromCache ? "offline" : "connected");
        if (!ov.fromCache) {
          retryAttemptRef.current = 0;
          recordServerContact(ov.fetchedAt);
        }
        setLastError(null);
        return ov;
      } catch (err) {
        const normalized = normalizeCommandError(err);
        setLastError(normalized);
        if (normalized.code === "KEYRING_UNAVAILABLE") {
          setConnectionState("keyring_locked");
        } else if (normalized.code === "AUTH_REVOKED") {
          setConnectionState("revoked");
        } else if (normalized.code === "AUTH_INVALID_TOKEN" || normalized.code === "AUTH_EXPIRED") {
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

  useEffect(() => {
    if (!isTauri || !serverProfile) return;
    if (connectionState !== "offline" && connectionState !== "keyring_locked") return;

    const schedule = [15_000, 30_000, 60_000];
    const idx = Math.min(retryAttemptRef.current, schedule.length - 1);
    const delay = schedule[idx] + Math.floor(Math.random() * 1500);
    retryAttemptRef.current = Math.min(retryAttemptRef.current + 1, schedule.length);

    const timer = window.setTimeout(() => {
      void revalidateServer();
    }, delay);

    const onOnline = () => {
      retryAttemptRef.current = 0;
      void revalidateServer();
    };
    const onFocus = () => {
      const now = Date.now();
      if (now - lastFocusProbeAtRef.current < 2_000) return;
      lastFocusProbeAtRef.current = now;
      void revalidateServer();
    };

    window.addEventListener("online", onOnline);
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("focus", onFocus);
    };
  }, [connectionState, isTauri, revalidateServer, serverProfile]);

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
      steamEnv,
      webdav,
      lastError,
      lastServerContactAt,
      recordServerContact,
      refresh,
      revalidateServer,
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
      steamEnv,
      webdav,
      lastError,
      lastServerContactAt,
      recordServerContact,
      refresh,
      revalidateServer,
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
      steamEnv: null,
      webdav: null,
      lastError: null,
      lastServerContactAt: null,
      recordServerContact: () => {},
      refresh: async () => {},
      revalidateServer: async () => {},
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
