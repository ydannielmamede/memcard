import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useBackend, useOperationProgress } from "../../app/providers/BackendContext";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { ToolsDiagnosticsList } from "../../components/ui/ToolsDiagnosticsList";
import { formatCleanBytes, formatDateTime, pluralize } from "../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  AutomationSettingsSnapshotDto,
  DesktopLauncherPreviewDto,
  DetectedLibraryGameDto,
  GameCommitPipelineResultDto,
  PendingSteamShortcutDto,
  PrefixAssignInputDto,
  PrefixCloneInputDto,
  PrefixCreateInputDto,
  PrefixHubSnapshotDto,
  ProtonHealthReportDto,
  RemovedLibraryGameDto,
  StorageLibraryDto,
  SwitchAgentConfigInputDto,
} from "../../services/types";
import { AddGameSheet } from "../game-onboarding/AddGameSheet";
import { AutoDesktopLaunchersPanel } from "../game-onboarding/AutoDesktopLaunchersPanel";
import { DetectedGamesBanner } from "../game-onboarding/DetectedGamesBanner";
import { PendingSteamQueueCard } from "../game-onboarding/PendingSteamQueueCard";
import { UninstallGameSheet } from "../game-onboarding/UninstallGameSheet";
import {
  PrefixAssignSheet,
  type PrefixAssignGameTarget,
} from "../prefixes/PrefixAssignSheet";
import { PrefixesHubPanel } from "../prefixes/PrefixesHubPanel";
import { resolveGamePrefixContext } from "../prefixes/prefixFormat";
import { SwitchConfigCard } from "../switch-sync/components/SwitchConfigCard";
import { AgentCard } from "./components/AgentCard";
import { AutomationCard } from "./components/AutomationCard";
import styles from "./PcSyncPage.module.css";

export type PcSyncTab = "general" | "prefixes";

const syncDateFormatter = new Intl.DateTimeFormat("pt-BR", {
  day: "2-digit",
  month: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

function formatSyncTimestamp(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso.replace("T", " ").slice(0, 16);
  }
  return syncDateFormatter.format(parsed);
}

/**
 * Hub local unificado — "Este PC" (`/pc-sync`).
 * Consolida engine nativa Steam (fila segura, jogos detectados, atalhos .desktop, saúde do Proton),
 * ambientes/prefixos Wine/Proton e preferências globais de Nativos / Recompilados.
 * O controle de Auto sync e Sincronizar por jogo vive no Detalhe do Jogo em "Jogos".
 */
export function PcSyncPage({
  defaultTab = "general",
}: {
  variant?: string;
  defaultTab?: PcSyncTab;
}) {
  const backend = useBackend();
  const { activeProgress } = useOperationProgress();
  const toast = useOptionalToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("tab");
  const expandParam = searchParams.get("expand");
  const libraryParam = searchParams.get("library");
  const resolvedFromUrl: PcSyncTab =
    tabParam === "prefixes"
      ? "prefixes"
      : tabParam === "general"
        ? "general"
        : defaultTab;
  const [activeTab, setActiveTab] = useState<PcSyncTab>(resolvedFromUrl);

  const [busy, setBusy] = useState(false);
  const [prefixSnapshot, setPrefixSnapshot] = useState<PrefixHubSnapshotDto | null>(null);
  const [detectedGames, setDetectedGames] = useState<DetectedLibraryGameDto[]>([]);
  const [removedGames, setRemovedGames] = useState<RemovedLibraryGameDto[]>([]);
  const [uninstallTarget, setUninstallTarget] = useState<RemovedLibraryGameDto | null>(null);
  const [pendingQueue, setPendingQueue] = useState<PendingSteamShortcutDto[]>([]);
  const [launchersPreview, setLaunchersPreview] = useState<DesktopLauncherPreviewDto | null>(null);
  const [lastOrphansRemoved, setLastOrphansRemoved] = useState(0);
  const [libraries, setLibraries] = useState<StorageLibraryDto[]>([]);
  const [automationSettings, setAutomationSettings] =
    useState<AutomationSettingsSnapshotDto | null>(null);
  const [protonHealth, setProtonHealth] = useState<ProtonHealthReportDto | null>(null);
  const [addGameOpen, setAddGameOpen] = useState(false);
  const [configureDetectedGame, setConfigureDetectedGame] =
    useState<DetectedLibraryGameDto | null>(null);
  const [prefixLoading, setPrefixLoading] = useState(false);
  const [prefixBusy, setPrefixBusy] = useState(false);
  const [createPrefixOpen, setCreatePrefixOpen] = useState(false);
  const [assignGameTarget, setAssignGameTarget] = useState<PrefixAssignGameTarget | null>(null);
  const [confirmEnableWatcher, setConfirmEnableWatcher] = useState(false);
  const [confirmSwitchWatcher, setConfirmSwitchWatcher] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [warningMsg, setWarningMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setActiveTab(resolvedFromUrl);
  }, [resolvedFromUrl]);

  const loadPrefixSnapshot = useCallback(async () => {
    if (!backend.isTauri) return;
    setPrefixLoading(true);
    try {
      const snap = await tauriClient.prefixListAll();
      setPrefixSnapshot(snap);
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixLoading(false);
    }
  }, [backend.isTauri, toast]);

  const loadEnvironmentData = useCallback(async () => {
    if (!backend.isTauri) return;
    try {
      const [det, queue, libs, autoCfg, health, preview, removed] = await Promise.all([
        tauriClient.gameListDetected().catch(() => []),
        tauriClient.steamListPendingQueue().catch(() => []),
        tauriClient.listStorageLibraries().catch(() => []),
        tauriClient.automationSettingsGet().catch(() => null),
        tauriClient.inspectProtonHealth().catch(() => null),
        tauriClient.previewSteamDesktopLaunchers().catch(() => null),
        tauriClient.gameListRemovedFolders().catch(() => []),
      ]);
      setDetectedGames(Array.isArray(det) ? det : []);
      setRemovedGames(Array.isArray(removed) ? removed : []);
      setPendingQueue(Array.isArray(queue) ? queue : []);
      setLibraries(Array.isArray(libs) ? libs : []);
      if (autoCfg) setAutomationSettings(autoCfg);
      if (health) setProtonHealth(health);
      if (preview) setLaunchersPreview(preview);
    } catch {
      // ignore partial failures in mock/offline environments
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (backend.isTauri) {
      void loadPrefixSnapshot();
      void loadEnvironmentData();
    }
  }, [backend.isTauri, loadPrefixSnapshot, loadEnvironmentData]);

  useEffect(() => {
    if (!backend.isTauri) return;
    const onSilentRefresh = () => {
      void loadPrefixSnapshot();
      void loadEnvironmentData();
    };
    window.addEventListener("memcard:silent-refresh", onSilentRefresh);
    return () => window.removeEventListener("memcard:silent-refresh", onSilentRefresh);
  }, [backend.isTauri, loadPrefixSnapshot, loadEnvironmentData]);

  useEffect(() => {
    if (!backend.isTauri) return;
    let disposed = false;
    let unlistenAutosync: (() => void) | undefined;
    let unlistenDetected: (() => void) | undefined;
    void tauriClient
      .subscribeAutosyncEvents((payload) => {
        if (disposed) return;
        if (payload.appliedPrefixes || payload.repairedProton || payload.appliedShortcuts) {
          void loadPrefixSnapshot();
          void loadEnvironmentData();
        }
      })
      .then((fn) => {
        if (disposed) fn();
        else unlistenAutosync = fn;
      })
      .catch(() => {});
    void tauriClient
      .subscribeGameDetected(() => {
        if (disposed) return;
        void loadEnvironmentData();
      })
      .then((fn) => {
        if (disposed) fn();
        else unlistenDetected = fn;
      })
      .catch(() => {});
    return () => {
      disposed = true;
      if (unlistenAutosync) unlistenAutosync();
      if (unlistenDetected) unlistenDetected();
    };
  }, [backend.isTauri, loadPrefixSnapshot, loadEnvironmentData]);

  const selectTab = (next: PcSyncTab) => {
    setActiveTab(next);
    const params = new URLSearchParams(searchParams);
    params.set("tab", next);
    setSearchParams(params, { replace: true });
  };

  const prefixCount = prefixSnapshot?.prefixes.length ?? 0;

  const tabBar = (
    <div className={styles.tabBar} role="tablist" aria-label="Áreas deste PC">
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "general"}
        className={[
          styles.tabButton,
          activeTab === "general" ? styles.tabButtonActive : "",
        ]
          .filter(Boolean)
          .join(" ")}
        onClick={() => selectTab("general")}
      >
        <ActionIcon name="monitor" size={15} />
        <span>Geral</span>
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "prefixes"}
        className={[
          styles.tabButton,
          activeTab === "prefixes" ? styles.tabButtonActive : "",
        ]
          .filter(Boolean)
          .join(" ")}
        onClick={() => selectTab("prefixes")}
      >
        <ActionIcon name="layers" size={15} />
        <span>Prefixos</span>
        {backend.isTauri ? <span className={styles.tabCount}>{prefixCount}</span> : null}
      </button>
    </div>
  );

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          title="Este PC"
          subtitle="Instalação de jogos, fila segura da Steam, atalhos .desktop e ambientes Proton neste computador."
        />
        <div className={styles.content}>
          {tabBar}
          {activeTab === "prefixes" ? (
            <Panel>
              <p className={styles.sectionDescription}>
                A inspeção e o gerenciamento de prefixos Wine/Proton estão disponíveis no aplicativo
                desktop MemCard.
              </p>
            </Panel>
          ) : (
            <>
              <AgentCard />
              <AutomationCard />
            </>
          )}
        </div>
      </>
    );
  }

  const pc = backend.pcAgent;
  const sw = backend.switchAgent;
  const missingEssential =
    !pc?.python3Available || !pc?.rcloneAvailable || !pc?.ludusaviAvailable;
  const totalLocalGames = (pc?.games.length ?? 0) + (sw?.games.length ?? 0);
  const onlineLibsCount = libraries.filter((l) => l.status === "online").length;
  const steamRunning = Boolean(protonHealth?.steamRunning || pc?.steamRunning);

  const runAction = async (fn: () => Promise<{ message: string | null }>) => {
    setBusy(true);
    setErrorMsg(null);
    setWarningMsg(null);
    setMessage(null);
    try {
      const op = await fn();
      const text = op.message ?? "Pronto!";
      if (/\b(offline_local|conflict|skipped_corrupt|error):/i.test(text)) {
        setWarningMsg(text);
        toast.warning(text);
      } else {
        setMessage(text);
        toast.success(text);
      }
      await backend.refreshPcAgent();
      await loadEnvironmentData();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const runSwitchAction = async (fn: () => Promise<{ message: string | null }>) => {
    setBusy(true);
    setErrorMsg(null);
    setWarningMsg(null);
    setMessage(null);
    try {
      const op = await fn();
      const text = op.message ?? "Pronto!";
      setMessage(text);
      toast.success(text);
      await backend.refreshSwitchAgent();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const runStatusAction = async (
    fn: () => Promise<unknown>,
    successMsg: string,
  ) => {
    setBusy(true);
    setErrorMsg(null);
    setWarningMsg(null);
    setMessage(null);
    try {
      await fn();
      setMessage(successMsg);
      toast.success(successMsg);
      await backend.refresh();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleCheckFolders = async () => {
    setBusy(true);
    setErrorMsg(null);
    setWarningMsg(null);
    setMessage(null);
    try {
      const found = await tauriClient.gameScanDetectedNow().catch(() => []);
      setDetectedGames(Array.isArray(found) ? found : []);
      if (pc?.installed) {
        await tauriClient.runPcAgentScan().catch(() => null);
      }
      await Promise.all([
        backend.refreshPcAgent(),
        backend.refreshSwitchAgent(),
        loadPrefixSnapshot(),
        loadEnvironmentData(),
      ]);
      const msg =
        Array.isArray(found) && found.length > 0
          ? `Pastas verificadas · ${pluralize(found.length, "novo jogo detectado", "novos jogos detectados")}.`
          : "Pastas verificadas — tudo atualizado.";
      setMessage(msg);
      toast.success(msg);
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleSyncLaunchersNow = async () => {
    setBusy(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      const res = await tauriClient.desktopLaunchersSyncNow();
      if (res) {
        setLastOrphansRemoved(res.orphansRemoved ?? 0);
        setLaunchersPreview({
          items: res.items,
          totalFound: res.items.length,
          managedCount: res.items.filter((i) => i.action !== "preserve_external").length,
          preservedExternalCount: res.preservedExternal,
        });
        const text = `Atalhos .desktop sincronizados: ${pluralize(res.created, "criado", "criados")}, ${pluralize(res.updated, "atualizado", "atualizados")}, ${pluralize(res.orphansRemoved ?? 0, "órfão limpo", "órfãos limpos")}.`;
        setMessage(text);
        toast.success(text);
      }
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleApplySteamQueueNow = async (reopenSteam: boolean) => {
    setBusy(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      const res = await tauriClient.steamShutdownAndApplyQueue(reopenSteam);
      const summary = `Fila aplicada: ${pluralize(res?.appliedShortcuts ?? 0, "atalho", "atalhos")}, ${pluralize(res?.appliedPrefixes ?? 0, "prefixo", "prefixos")}, ${pluralize(res?.desktopLaunchersSynced ?? 0, ".desktop sincronizado", ".desktop sincronizados")}.`;
      setMessage(summary);
      toast.success(summary);
      await Promise.all([
        loadEnvironmentData(),
        loadPrefixSnapshot(),
        backend.refreshPcAgent(),
      ]);
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveQueueItem = async (id: string) => {
    setBusy(true);
    try {
      await tauriClient.steamRemovePendingQueueItem(id);
      setPendingQueue((prev) => prev.filter((q) => q.id !== id));
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleDismissDetected = async (id: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await tauriClient.gameDismissDetected(id);
      setDetectedGames((prev) => prev.filter((g) => g.id !== id));
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleUpdateAutomationSetting = async (patch: {
    autoImportDetectedGames?: boolean;
    createDesktopIconsOnDesktop?: boolean;
    cleanOrphanDesktopLaunchers?: boolean;
  }) => {
    try {
      const updated = await tauriClient.automationSettingsSet(patch);
      if (updated) setAutomationSettings(updated);
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    }
  };

  const handleRepairProtonHealth = async () => {
    setPrefixBusy(true);
    setBusy(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      const res = await tauriClient.repairProtonHealth();
      setProtonHealth(res.reportAfter);
      const text = `Reparo concluído: ${pluralize(res.repairedPrefixes.length, "prefixo", "prefixos")} e ${pluralize(res.quarantinedTools.length, "ferramenta corrigida", "ferramentas corrigidas")} (${pluralize(res.preservedUserFiles, "save preservado", "saves preservados")}).`;
      setMessage(text);
      toast.success(text);
      await loadPrefixSnapshot();
      await loadEnvironmentData();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setPrefixBusy(false);
      setBusy(false);
    }
  };

  const handleComputePrefixSizes = async () => {
    setPrefixBusy(true);
    try {
      await tauriClient.prefixComputeSizes();
      await loadPrefixSnapshot();
      toast.info("Tamanhos de prefixos atualizados.");
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleRepairSinglePrefix = async (prefixPath: string) => {
    setPrefixBusy(true);
    try {
      const res = await tauriClient.prefixRepair(prefixPath);
      toast.success(
        `Prefixo reparado (${pluralize(res.preservedFiles, "save preservado", "saves preservados")}).`,
      );
      await loadPrefixSnapshot();
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleOpenPrefixDir = async (prefixPath: string) => {
    try {
      await tauriClient.prefixOpenDir(prefixPath);
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    }
  };

  const handleCreatePrefix = async (input: PrefixCreateInputDto) => {
    setPrefixBusy(true);
    try {
      const created = await tauriClient.prefixCreate(input);
      toast.success(`Prefixo "${created.name}" criado e registrado no Ludusavi.`);
      await loadPrefixSnapshot();
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleClonePrefix = async (input: PrefixCloneInputDto) => {
    setPrefixBusy(true);
    try {
      const cloned = await tauriClient.prefixClone(input);
      toast.success(`Prefixo clonado em "${cloned.name}".`);
      await loadPrefixSnapshot();
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleRemovePrefix = async (
    prefixPath: string,
    action: "quarantine" | "delete",
    acknowledgeSaves: boolean,
  ) => {
    setPrefixBusy(true);
    try {
      const res = await tauriClient.prefixRemove({ prefixPath, action, acknowledgeSaves });
      toast.success(
        action === "quarantine"
          ? `Prefixo movido para quarentena (${pluralize(res.backedUpFiles, "save com backup", "saves com backup")}).`
          : `Prefixo excluído (${pluralize(res.backedUpFiles, "save com backup", "saves com backup")}).`,
      );
      await loadPrefixSnapshot();
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleAssignGamePrefix = async (input: PrefixAssignInputDto) => {
    setPrefixBusy(true);
    try {
      const res = await tauriClient.prefixAssignGame(input);
      if (res.queuedForSteamClose) {
        toast.warning("Steam aberta: alteração enfileirada para aplicar ao fechar a Steam.");
      } else {
        const parts: string[] = [];
        if (res.copiedSaveFiles > 0) {
          parts.push(
            `${pluralize(res.copiedSaveFiles, "save copiado", "saves copiados")} com backup`,
          );
        }
        if (res.runtimeProvisioned) {
          parts.push("Visual C++ 2015–2022 instalado automaticamente");
        }
        toast.success(
          parts.length > 0
            ? `Prefixo aplicado (${parts.join(" · ")}).`
            : "Prefixo aplicado com sucesso.",
        );
      }
      if (res.warnings.length > 0) {
        toast.warning(res.warnings.join(" · "));
      }
      setAssignGameTarget(null);
      await loadPrefixSnapshot();
      await backend.refreshPcAgent();
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleCloseSteamAndApplyWrappers = () =>
    runAction(() => tauriClient.steamCloseAndApplyWrappers());

  const handleSaveSwitchConfig = async (cfg: SwitchAgentConfigInputDto) => {
    await runStatusAction(
      () => tauriClient.configureSwitchAgent(cfg),
      "Preferências de Nativos / Recompilados salvas!",
    );
  };

  const availablePrefixGames: PrefixAssignGameTarget[] = (pc?.games ?? []).map((g) => ({
    gameName: g.name,
    launcher: g.launcher,
    isNonSteam: g.isNonSteam,
  }));

  const subtitle =
    activeTab === "prefixes"
      ? "Gerencie ambientes Windows, versões de compatibilidade e vínculos neste PC."
      : `${pluralize(totalLocalGames, "jogo configurado", "jogos configurados")} neste computador${
          pc?.lastSyncAt ? ` · Última sincronização em ${formatDateTime(pc.lastSyncAt)}` : ""
        }`;

  const panelTagTone =
    backend.connectionState === "connected"
      ? "success"
      : backend.connectionState === "revalidating"
        ? "info"
        : "warning";
  const panelTagLabel =
    backend.connectionState === "connected"
      ? "Painel conectado"
      : backend.connectionState === "revalidating"
        ? "Sincronizando…"
        : backend.connectionState === "keyring_locked"
          ? "Cofre bloqueado"
          : backend.connectionState === "offline"
            ? "Painel offline · cache"
            : "Painel desconectado";

  const hasRemovedWarning = removedGames.length > 0;
  const readinessNeedsAttention =
    hasRemovedWarning || pendingQueue.length > 0 || Boolean(protonHealth && !protonHealth.healthy);

  return (
    <>
      <PageHeader
        title="Este PC"
        subtitle={subtitle}
        actions={
          activeTab === "prefixes" ? (
            <>
              <Button
                disabled={prefixBusy || prefixLoading}
                onClick={() => void loadPrefixSnapshot()}
              >
                <ActionIcon name="refresh" />
                Verificar saúde
              </Button>
              <Button
                tone="accent"
                disabled={prefixBusy}
                onClick={() => setCreatePrefixOpen(true)}
              >
                <ActionIcon name="plus" />
                Novo prefixo
              </Button>
            </>
          ) : (
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <Button disabled={busy} onClick={() => void handleCheckFolders()}>
                <ActionIcon name="search" />
                Verificar pastas
              </Button>
              <Button
                disabled={busy}
                onClick={() => {
                  setConfigureDetectedGame(null);
                  setAddGameOpen(true);
                }}
              >
                <ActionIcon name="plus" />
                Adicionar jogo…
              </Button>
            </div>
          )
        }
      />
      <div className={styles.content}>
        {activeTab === "general" ? (
          <section
            className={[
              styles.readinessBanner,
              readinessNeedsAttention ? styles.readinessBannerWarn : styles.readinessBannerOk,
            ]
              .filter(Boolean)
              .join(" ")}
            role="status"
          >
            <div className={styles.readinessLeft}>
              <div
                className={[
                  styles.readinessIcon,
                  readinessNeedsAttention ? styles.readinessIconWarn : styles.readinessIconOk,
                ]
                  .filter(Boolean)
                  .join(" ")}
                aria-hidden="true"
              >
                <ActionIcon
                  name={readinessNeedsAttention ? "alert" : "check"}
                  size={20}
                />
              </div>
              <div className={styles.readinessCopy}>
                <h2 className={styles.readinessTitle}>
                  {hasRemovedWarning
                    ? `Atenção: ${pluralize(removedGames.length, "pasta removida", "pastas removidas")} em pc-games/`
                    : pendingQueue.length > 0
                      ? `${pluralize(pendingQueue.length, "atalho pendente", "atalhos pendentes")} na fila da Steam`
                      : protonHealth && !protonHealth.healthy
                        ? "Atenção: problema detectado no Proton"
                        : "Tudo pronto neste computador"}
                </h2>
                <p className={styles.readinessSubtitle}>
                  {hasRemovedWarning
                    ? "Os atalhos da Steam e .desktop continuam apontando para pastas que não existem mais."
                    : pendingQueue.length > 0
                      ? "Feche a Steam para aplicar os novos atalhos com segurança."
                      : `${pluralize(totalLocalGames, "jogo configurado", "jogos configurados")} · Fila da Steam vazia · Atalhos sincronizados.`}
                </p>
              </div>
            </div>
            <Button
              tone="accent"
              disabled={busy || !pc?.installed}
              onClick={() => void runAction(() => tauriClient.runPcAgentSync())}
            >
              <ActionIcon name="sync" />
              Sincronizar PC
            </Button>
          </section>
        ) : null}

        {activeTab === "general" && removedGames.length > 0 ? (
          <Panel className={styles.removedPanel}>
            <div className={styles.removedHeader}>
              <h2 className={styles.removedTitle}>
                Pastas removidas em pc-games/ ({removedGames.length})
              </h2>
              <Tag tone="warning">Pasta removida</Tag>
            </div>
            <div className={styles.removedList}>
              {removedGames.map((rg) => {
                const parts: string[] = [];
                if (rg.hasSteamShortcut) parts.push("Atalho Steam");
                if (rg.hasDesktopLauncher) parts.push(".desktop");
                if (rg.prefixPath) {
                  parts.push(
                    rg.prefixSizeBytes
                      ? `Prefixo Proton (${formatCleanBytes(rg.prefixSizeBytes)})`
                      : "Prefixo Proton",
                  );
                }
                if (rg.inPcConfig) parts.push("config.json");
                return (
                  <div key={`${rg.gameName}-${rg.folderPath}`} className={styles.removedRow}>
                    <div className={styles.removedCopy}>
                      <span className={styles.removedGameName}>{rg.gameName}</span>
                      <span className={styles.removedMeta}>
                        {parts.length > 0 ? parts.join(" + ") : rg.folderPath} · Saves preservados no servidor
                      </span>
                    </div>
                    <Button onClick={() => setUninstallTarget(rg)}>
                      <ActionIcon name="trash" size={14} />
                      Limpar atalhos…
                    </Button>
                  </div>
                );
              })}
            </div>
          </Panel>
        ) : null}

        <div className={styles.toolbarRow}>
          {tabBar}
          {activeTab === "general" ? (
            <div className={styles.statusCluster}>
              <Tag tone={panelTagTone}>{panelTagLabel}</Tag>
              <Tag tone={backend.webdav?.status === "connected" ? "success" : "neutral"}>
                {backend.webdav?.status === "connected"
                  ? "WebDAV configurado"
                  : "WebDAV não configurado"}
              </Tag>
              <Tag tone={steamRunning ? "warning" : "neutral"}>
                {steamRunning ? "Steam aberta" : "Steam fechada · pronto"}
              </Tag>
              {onlineLibsCount > 0 ? (
                <Tag tone="neutral">
                  {pluralize(onlineLibsCount, "biblioteca", "bibliotecas")}
                </Tag>
              ) : null}
              {missingEssential ? <Tag tone="warning">Faltam ferramentas</Tag> : null}
            </div>
          ) : null}
        </div>

        {activeTab === "prefixes" ? (
          <PrefixesHubPanel
            snapshot={prefixSnapshot}
            loading={prefixLoading}
            busy={prefixBusy}
            initialLibraryFilter={libraryParam}
            availableGames={availablePrefixGames}
            createModalOpen={createPrefixOpen}
            onCloseCreateModal={() => setCreatePrefixOpen(false)}
            onComputeSizes={handleComputePrefixSizes}
            onRepairHealth={handleRepairProtonHealth}
            onRepairSinglePrefix={handleRepairSinglePrefix}
            onOpenDir={handleOpenPrefixDir}
            onCreatePrefix={handleCreatePrefix}
            onClonePrefix={handleClonePrefix}
            onRemovePrefix={handleRemovePrefix}
            onAssignGame={handleAssignGamePrefix}
            onCloseSteamAndApply={handleCloseSteamAndApplyWrappers}
          />
        ) : (
          <>
            {protonHealth && !protonHealth.healthy ? (
              <Callout
                tone="warning"
                title="Problema detectado no Proton/compatdata"
                actions={
                  <Button
                    disabled={busy || protonHealth.steamRunning}
                    onClick={() => void handleRepairProtonHealth()}
                  >
                    Reparar Proton e prefixos
                  </Button>
                }
              >
                {protonHealth.brokenTools.length > 0
                  ? `${pluralize(protonHealth.brokenTools.length, "ferramenta corrompida", "ferramentas corrompidas")}. `
                  : ""}
                {protonHealth.corruptedPrefixes.length > 0
                  ? `${pluralize(protonHealth.corruptedPrefixes.length, "prefixo corrompido", "prefixos corrompidos")}. `
                  : ""}
                {protonHealth.steamRunning
                  ? "Feche a Steam para aplicar o reparo automaticamente (saves preservados)."
                  : `Move ferramentas quebradas para quarentena, remapeia para ${protonHealth.preferredHealthyTool} e preserva todos os saves.`}
              </Callout>
            ) : null}

            {missingEssential && (pc?.tools?.length ?? 0) > 0 ? (
              <ToolsDiagnosticsList
                tools={pc?.tools}
                onlyMissing
                onChanged={() => backend.refreshPcAgent()}
              />
            ) : null}

            {activeProgress &&
            (activeProgress.status === "running" || activeProgress.status === "queued") &&
            (activeProgress.kind === "pc_agent_scan" ||
              activeProgress.kind === "pc_agent_sync" ||
              activeProgress.kind === "pc_agent_wrappers" ||
              activeProgress.kind === "switch_agent_scan" ||
              activeProgress.kind === "switch_agent_sync" ||
              activeProgress.kind === "switch_agent_wrappers") ? (
              <Callout tone="info" title="Em andamento">
                {activeProgress.stage}
                {activeProgress.message ? ` — ${activeProgress.message}` : ""}
              </Callout>
            ) : null}

            {backend.connectionState === "offline" ? (
              <Callout tone="info" title="Painel offline">
                Os dados exibidos vêm do cache. A sincronização direta ainda pode funcionar se WebDAV estiver conectado.
              </Callout>
            ) : null}

            {pc?.lastError ? (
              <Callout tone="warning" title="Último aviso">
                {pc.lastError}
              </Callout>
            ) : null}

            {errorMsg ? (
              <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
                {errorMsg}
              </Callout>
            ) : null}

            {warningMsg ? (
              <Callout
                tone="warning"
                title="Sincronização com aviso"
                onDismiss={() => setWarningMsg(null)}
              >
                {warningMsg}
              </Callout>
            ) : null}

            {message ? (
              <Callout tone="success" onDismiss={() => setMessage(null)}>
                {message}
              </Callout>
            ) : null}

            <PendingSteamQueueCard
              items={pendingQueue}
              busy={busy}
              onApplyNow={(reopen) => void handleApplySteamQueueNow(reopen)}
              onRemoveItem={(id) => void handleRemoveQueueItem(id)}
            />

            <DetectedGamesBanner
              games={detectedGames}
              mode="section"
              busy={busy}
              autoImportEnabled={automationSettings?.autoImportDetectedGames ?? false}
              onToggleAutoImport={(next) =>
                void handleUpdateAutomationSetting({ autoImportDetectedGames: next })
              }
              onConfigure={(game) => {
                setConfigureDetectedGame(game);
                setAddGameOpen(true);
              }}
              onDismiss={(id) => void handleDismissDetected(id)}
            />

            <AutoDesktopLaunchersPanel
              items={launchersPreview?.items ?? []}
              pendingQueue={pendingQueue}
              autoSyncEnabled={automationSettings?.autoSyncDesktopLaunchers ?? true}
              createOnDesktop={automationSettings?.createDesktopIconsOnDesktop ?? true}
              cleanOrphans={automationSettings?.cleanOrphanDesktopLaunchers ?? true}
              lastOrphansRemoved={lastOrphansRemoved}
              busy={busy}
              onToggleDesktop={(next) =>
                void handleUpdateAutomationSetting({ createDesktopIconsOnDesktop: next })
              }
              onToggleCleanOrphans={(next) =>
                void handleUpdateAutomationSetting({ cleanOrphanDesktopLaunchers: next })
              }
              onSyncNow={() => void handleSyncLaunchersNow()}
            />

            <AdvancedDetails
              title={`Preferências de Nativos / Recompilados · ${pluralize(sw?.games.length ?? 0, "jogo", "jogos")}`}
              defaultOpen={expandParam === "recomps"}
            >
              <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div className={styles.actionGroup}>
                  <Button
                    disabled={busy || !sw?.installed || !sw.rcloneRemoteConfigured}
                    onClick={() => void runSwitchAction(() => tauriClient.runSwitchAgentScan())}
                  >
                    <ActionIcon name="search" />
                    Procurar Nativos / Recompilados
                  </Button>
                  <Button
                    disabled={busy || !sw?.installed || !sw.configExists}
                    onClick={() =>
                      void runSwitchAction(() => tauriClient.installSwitchAgentWrappers(false))
                    }
                  >
                    <ActionIcon name="zap" />
                    Ativar nos atalhos
                  </Button>
                  <Button
                    disabled={
                      busy || !sw?.installed || !sw.rcloneRemoteConfigured || !sw.configExists
                    }
                    onClick={() => void runSwitchAction(() => tauriClient.runSwitchAgentSync())}
                  >
                    <ActionIcon name="sync" />
                    Sincronizar todos
                  </Button>
                  <Button
                    disabled={busy || !sw?.installed}
                    onClick={() =>
                      void runSwitchAction(() => tauriClient.removeSwitchAgentWrappers())
                    }
                  >
                    <ActionIcon name="unlink" />
                    Remover dos atalhos
                  </Button>
                </div>

                <SwitchConfigCard
                  status={sw}
                  webdav={backend.webdav}
                  busy={busy}
                  onSave={handleSaveSwitchConfig}
                />

                <div className={styles.agentActions}>
                  {sw?.watchServiceActive ? (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void runStatusAction(
                          () => tauriClient.setSwitchAgentWatchService(false),
                          "Monitoramento em segundo plano de recomps desativado.",
                        )
                      }
                    >
                      Desativar serviço em segundo plano (recomps)
                    </Button>
                  ) : (
                    <Button
                      disabled={busy || !sw?.systemdAvailable || !sw.configExists}
                      onClick={() => setConfirmSwitchWatcher(true)}
                    >
                      Ativar serviço em segundo plano (opcional)
                    </Button>
                  )}
                </div>
              </div>
            </AdvancedDetails>

            <AdvancedDetails
              title={
                pc?.activeGame
                  ? `Atividade recente · ▶ Jogando: ${pc.activeGame}`
                  : `Atividade recente (${pc?.recentEvents?.length ?? 0})`
              }
              defaultOpen={Boolean(pc?.activeGame)}
            >
              {!pc?.recentEvents || pc.recentEvents.length === 0 ? (
                <p className={styles.sectionDescription}>
                  Nenhum evento recente ainda. Abra um jogo em <strong>Jogos</strong> para testar a
                  pasta de save ou acompanhar a sincronização individual.
                </p>
              ) : (
                <div className={styles.eventList}>
                  {pc.recentEvents.slice(0, 8).map((ev, idx) => (
                    <div key={`${ev.ts}-${ev.game}-${idx}`} className={styles.eventRow}>
                      <span className={styles.eventTime}>{formatSyncTimestamp(ev.ts)}</span>
                      <strong className={styles.eventGame}>{ev.game || "—"}</strong>
                      <span className={styles.eventMessage}>{ev.message}</span>
                      <Tag tone={ev.status === "error" ? "warning" : "success"}>
                        {ev.status === "error" ? "⚠ Falha" : "✓ OK"}
                      </Tag>
                    </div>
                  ))}
                </div>
              )}
            </AdvancedDetails>

            <AdvancedDetails title="Detalhes técnicos e monitoramento em segundo plano">
              <div className={styles.statusCluster}>
                <Tag tone={pc?.python3Available ? "success" : "warning"}>
                  python3: {pc?.python3Available ? "OK" : "ausente"}
                </Tag>
                <Tag tone={pc?.ludusaviAvailable ? "success" : "warning"}>
                  ludusavi: {pc?.ludusaviAvailable ? "OK" : "ausente"}
                </Tag>
                <Tag tone={pc?.rcloneAvailable ? "success" : "warning"}>
                  rclone: {pc?.rcloneAvailable ? "OK" : "ausente"}
                </Tag>
                <Tag tone="neutral">
                  {`Versão: ${pc?.agentVersion ? `v${pc.agentVersion}` : "—"} (${pc?.source ?? "—"})`}
                </Tag>
              </div>
              {pc?.watcherStatus ? (
                <div className={styles.watcherControlsRow}>
                  <Tag tone={pc.watcherStatus.paused ? "warning" : "neutral"}>
                    Watcher: {pc.watcherStatus.state} · fila: {pc.watcherStatus.queueLen}
                  </Tag>
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void runStatusAction(
                        async () => {
                          await tauriClient.setPcWatcherControls({
                            paused: true,
                            pauseMinutes: 15,
                            pauseDuringGameplay: pc.watcherStatus?.pauseDuringGameplay ?? true,
                            syncOnGameClose: pc.watcherStatus?.syncOnGameClose ?? true,
                          });
                          return backend.refreshPcAgent();
                        },
                        "Watcher pausado por 15 minutos.",
                      )
                    }
                  >
                    Pausar 15 min
                  </Button>
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void runStatusAction(
                        async () => {
                          await tauriClient.setPcWatcherControls({
                            paused: false,
                            pauseMinutes: null,
                            pauseDuringGameplay: pc.watcherStatus?.pauseDuringGameplay ?? true,
                            syncOnGameClose: pc.watcherStatus?.syncOnGameClose ?? true,
                          });
                          return backend.refreshPcAgent();
                        },
                        "Watcher retomado.",
                      )
                    }
                  >
                    Retomar
                  </Button>
                  <label className={styles.checkboxLabel}>
                    <input
                      type="checkbox"
                      checked={pc.watcherStatus.pauseDuringGameplay}
                      onChange={(e) =>
                        void runStatusAction(
                          async () => {
                            await tauriClient.setPcWatcherControls({
                              paused: pc.watcherStatus?.paused ?? false,
                              pauseMinutes: null,
                              pauseDuringGameplay: e.target.checked,
                              syncOnGameClose: pc.watcherStatus?.syncOnGameClose ?? true,
                            });
                            return backend.refreshPcAgent();
                          },
                          "Preferência de pausa durante jogo salva.",
                        )
                      }
                    />
                    Pausar durante gameplay
                  </label>
                </div>
              ) : null}
              {(pc?.tools?.length ?? 0) > 0 ? (
                <ToolsDiagnosticsList
                  tools={pc?.tools}
                  onChanged={() => backend.refreshPcAgent()}
                />
              ) : null}
              <p className={styles.sectionDescription}>
                Ferramentas persistentes em <code>~/.local/share/memcard-desktop/</code> · 0% I/O
                durante gameplay. Configuração: <code>{pc?.configPath ?? "—"}</code> · Wrappers
                gravam backup <code>.memcard.bak</code> em <code>shortcuts.vdf</code>,{" "}
                <code>localconfig.vdf</code>, Heroic, Lutris e <code>.desktop</code>.
              </p>
              <div className={styles.agentActions}>
                {pc?.watchServiceActive ? (
                  <Callout tone="warning" title="Watcher contínuo ativo">
                    Este modo monitora mudanças enquanto o sistema está ligado e pode usar CPU/I/O. Se notar stutter, desative-o; o Auto sync por jogo é diferente e não mantém watcher contínuo.
                  </Callout>
                ) : null}
                {pc?.watchServiceActive ? (
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void runStatusAction(
                        () => tauriClient.setPcAgentWatchService(false),
                        "Monitoramento contínuo desativado.",
                      )
                    }
                  >
                    Desativar watcher contínuo
                  </Button>
                ) : (
                  <Button
                    disabled={busy || !pc?.systemdAvailable}
                    onClick={() => setConfirmEnableWatcher(true)}
                  >
                    Ativar watcher contínuo…
                  </Button>
                )}
              </div>
            </AdvancedDetails>
          </>
        )}
      </div>

      <ConfirmDialog
        open={confirmEnableWatcher}
        title="Watcher contínuo pode afetar a gameplay"
        description="Este modo fica ativo em segundo plano e pode usar CPU/I/O. É diferente do Auto sync por jogo."
        consequence="Ative apenas se quiser testar; você pode desativar aqui depois."
        confirmLabel="Confirmar ativação"
        tone="warning"
        busy={busy}
        onCancel={() => setConfirmEnableWatcher(false)}
        onConfirm={() => {
          setConfirmEnableWatcher(false);
          void runStatusAction(
            () => tauriClient.setPcAgentWatchService(true),
            "Watcher contínuo ativado. Monitore o impacto e desligue se notar stutter.",
          );
        }}
      />

      <ConfirmDialog
        open={confirmSwitchWatcher}
        title="Ativar monitoramento em segundo plano?"
        description="O serviço opcional observa alterações nos saves de jogos nativos e recompilados mesmo com o app fechado."
        consequence="Pode consumir um pouco de CPU e disco em segundo plano."
        confirmLabel="Ativar serviço"
        tone="warning"
        busy={busy}
        onCancel={() => setConfirmSwitchWatcher(false)}
        onConfirm={() => {
          setConfirmSwitchWatcher(false);
          void runStatusAction(
            () => tauriClient.setSwitchAgentWatchService(true),
            "Monitoramento em segundo plano ativado.",
          );
        }}
      />

      {assignGameTarget && prefixSnapshot ? (
        <PrefixAssignSheet
          game={assignGameTarget}
          snapshot={prefixSnapshot}
          currentPrefix={
            resolveGamePrefixContext(
              prefixSnapshot,
              assignGameTarget.gameName,
              assignGameTarget.launcher,
            ).activePrefix
          }
          initialProtonTool={
            resolveGamePrefixContext(
              prefixSnapshot,
              assignGameTarget.gameName,
              assignGameTarget.launcher,
            ).binding?.protonTool ?? null
          }
          busy={prefixBusy}
          onCancel={() => setAssignGameTarget(null)}
          onSubmit={handleAssignGamePrefix}
        />
      ) : null}

      {addGameOpen ? (
        <AddGameSheet
          steamRunning={steamRunning}
          libraries={libraries}
          protonTools={prefixSnapshot?.protonTools ?? []}
          createDesktopIconsOnDesktop={automationSettings?.createDesktopIconsOnDesktop ?? true}
          initialDetectedGame={configureDetectedGame}
          onClose={() => {
            setAddGameOpen(false);
            setConfigureDetectedGame(null);
          }}
          onCompleted={(result: GameCommitPipelineResultDto) => {
            setAddGameOpen(false);
            setConfigureDetectedGame(null);
            const msg = result.queuedForSteamClose
              ? `${result.gameName} preparado e na fila Steam (AppID ${result.appId}).`
              : `${result.gameName} configurado com sucesso (AppID ${result.appId}).`;
            setMessage(msg);
            toast.success(msg);
            void backend.refreshPcAgent();
            void loadPrefixSnapshot();
            void loadEnvironmentData();
          }}
        />
      ) : null}

      <UninstallGameSheet
        open={uninstallTarget !== null}
        gameName={uninstallTarget?.gameName ?? ""}
        appId={uninstallTarget?.appId ?? null}
        onClose={() => setUninstallTarget(null)}
        onUninstalled={(res) => {
          setUninstallTarget(null);
          const summary = res.warnings.length > 0
            ? `"${res.gameName}" limpo com aviso: ${res.warnings.join(" · ")}`
            : `Atalhos e rastros locais de "${res.gameName}" limpos (saves preservados no servidor).`;
          setMessage(summary);
          toast.success(summary);
          void backend.refreshPcAgent();
          void loadPrefixSnapshot();
          void loadEnvironmentData();
        }}
      />
    </>
  );
}
