import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { isTauriRuntime, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  AppStatusDto,
  CommandErrorDto,
  LocalAutomationDto,
  OperationProgressEventDto,
  OperationRecordDto,
  PcAgentStatusDto,
  SrmDetectionDto,
  WebDavProfileDto,
} from "../../services/types";

export type BackendContextValue = {
  isTauri: boolean;
  ready: boolean;
  appStatus: AppStatusDto | null;
  automations: LocalAutomationDto[];
  pcAgent: PcAgentStatusDto | null;
  srm: SrmDetectionDto | null;
  webdav: WebDavProfileDto | null;
  operations: OperationRecordDto[];
  activeProgress: OperationProgressEventDto | null;
  lastError: CommandErrorDto | null;
  refresh: () => Promise<void>;
  setAutomation: (key: string, enabled: boolean) => Promise<LocalAutomationDto | null>;
  clearError: () => void;
};

const BackendContext = createContext<BackendContextValue | null>(null);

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

export function BackendProvider({ children }: { children: ReactNode }) {
  const isTauri = isTauriRuntime();
  const [ready, setReady] = useState(!isTauri);
  const [appStatus, setAppStatus] = useState<AppStatusDto | null>(null);
  const [automations, setAutomations] = useState<LocalAutomationDto[]>(DEFAULT_AUTOMATIONS);
  const [pcAgent, setPcAgent] = useState<PcAgentStatusDto | null>(null);
  const [srm, setSrm] = useState<SrmDetectionDto | null>(null);
  const [webdav, setWebdav] = useState<WebDavProfileDto | null>(null);
  const [operations, setOperations] = useState<OperationRecordDto[]>([]);
  const [activeProgress, setActiveProgress] = useState<OperationProgressEventDto | null>(null);
  const [lastError, setLastError] = useState<CommandErrorDto | null>(null);

  const refresh = useCallback(async () => {
    if (!isTauri) return;
    try {
      const [status, autoList, pc, srmDet, dav, ops] = await Promise.all([
        tauriClient.getAppStatus(),
        tauriClient.listAutomations(),
        tauriClient.getPcAgentStatus(),
        tauriClient.detectSrm(),
        tauriClient.getWebDavProfile(),
        tauriClient.listOperations(20),
      ]);
      setAppStatus(status);
      setAutomations(autoList);
      setPcAgent(pc);
      setSrm(srmDet);
      setWebdav(dav);
      setOperations(ops);
      setLastError(null);
    } catch (err) {
      setLastError(normalizeCommandError(err));
    } finally {
      setReady(true);
    }
  }, [isTauri]);

  useEffect(() => {
    if (!isTauri) return;
    void refresh();
    let unlisten: (() => void) | undefined;
    void tauriClient.subscribeOperationProgress((event) => {
      setActiveProgress(event);
      if (event.status === "completed" || event.status === "failed" || event.status === "cancelled") {
        void tauriClient.listOperations(20).then(setOperations).catch(() => {});
      }
    }).then((fn) => {
      unlisten = fn;
    });
    return () => {
      if (unlisten) unlisten();
    };
  }, [isTauri, refresh]);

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

  const value = useMemo(
    () => ({
      isTauri,
      ready,
      appStatus,
      automations,
      pcAgent,
      srm,
      webdav,
      operations,
      activeProgress,
      lastError,
      refresh,
      setAutomation,
      clearError,
    }),
    [
      isTauri,
      ready,
      appStatus,
      automations,
      pcAgent,
      srm,
      webdav,
      operations,
      activeProgress,
      lastError,
      refresh,
      setAutomation,
      clearError,
    ],
  );

  return <BackendContext.Provider value={value}>{children}</BackendContext.Provider>;
}

export function useBackend(): BackendContextValue {
  const ctx = useContext(BackendContext);
  if (!ctx) {
    // Permite testes isolados de página sem envolver em BackendProvider (fallback seguro).
    return {
      isTauri: false,
      ready: true,
      appStatus: null,
      automations: DEFAULT_AUTOMATIONS,
      pcAgent: null,
      srm: null,
      webdav: null,
      operations: [],
      activeProgress: null,
      lastError: null,
      refresh: async () => {},
      setAutomation: async () => null,
      clearError: () => {},
    };
  }
  return ctx;
}
