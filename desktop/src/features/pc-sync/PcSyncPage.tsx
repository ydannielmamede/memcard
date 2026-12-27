import { Fragment, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useBackend, useOperationProgress } from "../../app/providers/BackendContext";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { ToggleSwitch } from "../../components/ui/ToggleSwitch";
import { ToolsDiagnosticsList } from "../../components/ui/ToolsDiagnosticsList";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import { AddGameSheet } from "../game-onboarding/AddGameSheet";
import { DetectedGamesBanner } from "../game-onboarding/DetectedGamesBanner";
import type {
  AutomationSettingsSnapshotDto,
  DetectedLibraryGameDto,
  GameCommitPipelineResultDto,
  PendingSteamShortcutDto,
  PrefixAssignInputDto,
  PrefixCloneInputDto,
  PrefixCreateInputDto,
  PrefixHubSnapshotDto,
  StorageLibraryDto,
} from "../../services/types";
import { PrefixesHubPanel } from "../prefixes/PrefixesHubPanel";
import {
  PrefixAssignSheet,
  type PrefixAssignGameTarget,
} from "../prefixes/PrefixAssignSheet";
import { resolveGamePrefixContext } from "../prefixes/prefixFormat";
import { AgentCard } from "./components/AgentCard";
import { AutomationCard } from "./components/AutomationCard";
import { ConfiguredGamesCard } from "./components/ConfiguredGamesCard";
import { SwitchRecompsPanel } from "./components/SwitchRecompsPanel";
import styles from "./PcSyncPage.module.css";

export type PcSyncTab = "pc" | "recomps" | "prefixes";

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

/** Central unificada de sincronização: Windows (Proton) + Nativos / Recompilados (`/pc-sync`). */
export function PcSyncPage({
  defaultTab = "pc",
}: {
  variant?: string;
  defaultTab?: PcSyncTab;
}) {
  const backend = useBackend();
  const { activeProgress } = useOperationProgress();
  const toast = useOptionalToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("tab");
  const libraryParam = searchParams.get("library");
  const resolvedFromUrl: PcSyncTab =
    tabParam === "recomps"
      ? "recomps"
      : tabParam === "prefixes"
        ? "prefixes"
        : tabParam === "pc"
          ? "pc"
          : defaultTab;
  const [activeTab, setActiveTab] = useState<PcSyncTab>(resolvedFromUrl);

  const [busy, setBusy] = useState(false);
  const [prefixSnapshot, setPrefixSnapshot] = useState<PrefixHubSnapshotDto | null>(null);
  const [detectedGames, setDetectedGames] = useState<DetectedLibraryGameDto[]>([]);
  const [pendingQueue, setPendingQueue] = useState<PendingSteamShortcutDto[]>([]);
  const [libraries, setLibraries] = useState<StorageLibraryDto[]>([]);
  const [automationSettings, setAutomationSettings] = useState<AutomationSettingsSnapshotDto | null>(null);
  const [addGameOpen, setAddGameOpen] = useState(false);
  const [configureDetectedGame, setConfigureDetectedGame] = useState<DetectedLibraryGameDto | null>(null);
  const [prefixLoading, setPrefixLoading] = useState(false);
  const [prefixBusy, setPrefixBusy] = useState(false);
  const [createPrefixOpen, setCreatePrefixOpen] = useState(false);
  const [assignGameTarget, setAssignGameTarget] = useState<PrefixAssignGameTarget | null>(null);
  const [confirmPullGame, setConfirmPullGame] = useState<string | null>(null);
  const [expandedGamePath, setExpandedGamePath] = useState<string | null>(null);
  const [confirmEnableWatcher, setConfirmEnableWatcher] = useState(false);
  const [testingGame, setTestingGame] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{
    ok: boolean;
    wrapperOk: boolean;
    gameName: string;
    details: string[];
  } | null>(null);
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

  const loadOnboardingData = useCallback(async () => {
    if (!backend.isTauri) return;
    try {
      const [det, queue, libs, autoCfg] = await Promise.all([
        tauriClient.gameListDetected().catch(() => []),
        tauriClient.steamListPendingQueue().catch(() => []),
        tauriClient.listStorageLibraries().catch(() => []),
        tauriClient.automationSettingsGet().catch(() => null),
      ]);
      setDetectedGames(Array.isArray(det) ? det : []);
      setPendingQueue(Array.isArray(queue) ? queue : []);
      setLibraries(Array.isArray(libs) ? libs : []);
      if (autoCfg) setAutomationSettings(autoCfg);
    } catch {
      // ignore partial mock failures
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (backend.isTauri) {
      void loadPrefixSnapshot();
      void loadOnboardingData();
    }
  }, [backend.isTauri, loadPrefixSnapshot, loadOnboardingData]);

  useEffect(() => {
    if (!backend.isTauri) return;
    let unlisten: (() => void) | undefined;
    let unlistenDetected: (() => void) | undefined;
    void tauriClient
      .subscribeAutosyncEvents((payload) => {
        if (payload.appliedPrefixes || payload.repairedProton || payload.appliedShortcuts) {
          void loadPrefixSnapshot();
          void loadOnboardingData();
        }
      })
      .then((fn) => {
        unlisten = fn;
      });
    void tauriClient
      .subscribeGameDetected(() => {
        void loadOnboardingData();
      })
      .then((fn) => {
        unlistenDetected = fn;
      });
    return () => {
      if (unlisten) unlisten();
      if (unlistenDetected) unlistenDetected();
    };
  }, [backend.isTauri, loadPrefixSnapshot, loadOnboardingData]);

  const selectTab = (next: PcSyncTab) => {
    setActiveTab(next);
    const params = new URLSearchParams(searchParams);
    params.set("tab", next);
    setSearchParams(params, { replace: true });
  };

  const pcCount = backend.pcAgent?.games.length ?? 0;
  const recompCount = backend.switchAgent?.games.length ?? 0;
  const prefixCount = prefixSnapshot?.prefixes.length ?? 0;

  const tabBar = (
    <div className={styles.tabBar} role="tablist" aria-label="Tipo de jogo no PC">
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "pc"}
        className={[
          styles.tabButton,
          activeTab === "pc" ? styles.tabButtonActive : "",
        ]
          .filter(Boolean)
          .join(" ")}
        onClick={() => selectTab("pc")}
      >
        <ActionIcon name="monitor" size={15} />
        <span>Windows (Proton)</span>
        {backend.isTauri ? <span className={styles.tabCount}>{pcCount}</span> : null}
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "recomps"}
        className={[
          styles.tabButton,
          activeTab === "recomps" ? styles.tabButtonActive : "",
        ]
          .filter(Boolean)
          .join(" ")}
        onClick={() => selectTab("recomps")}
      >
        <ActionIcon name="gamepad" size={15} />
        <span>Nativos / Recompilados</span>
        {backend.isTauri ? <span className={styles.tabCount}>{recompCount}</span> : null}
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
          eyebrow="SINCRONIZAÇÃO"
          title="Jogos no PC"
          subtitle="Separe jogos Windows (que precisam de Proton) de jogos nativos e recompilados no Linux."
        />
        <div className={styles.content}>
          {tabBar}
          {activeTab === "recomps" ? (
            <SwitchRecompsPanel />
          ) : activeTab === "prefixes" ? (
            <Panel>
              <p className={styles.sectionDescription}>
                A inspeção e o gerenciamento de prefixos Wine/Proton estão disponíveis no aplicativo
                desktop MemCard.
              </p>
            </Panel>
          ) : (
            <>
              <AgentCard />
              <ConfiguredGamesCard />
              <AutomationCard />
            </>
          )}
        </div>
      </>
    );
  }

  const pc = backend.pcAgent;
  const missingEssential =
    !pc?.python3Available || !pc?.rcloneAvailable || !pc?.ludusaviAvailable;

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
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleGameWrapper = (gameName: string, enabled: boolean) =>
    runAction(() => tauriClient.setPcGameWrapper(gameName, enabled));

  const handleTestAutosync = async (gameName: string) => {
    setTestingGame(gameName);
    setErrorMsg(null);
    setTestResult(null);
    try {
      const res = await tauriClient.testPcGameAutosync(gameName);
      setTestResult({
        ok: res.ok,
        wrapperOk: res.wrapperOk,
        gameName: res.gameName,
        details: res.details,
      });
      if (res.ok) {
        toast.success(`Auto sync de ${gameName} verificado e pronto!`);
      } else {
        toast.warning(`Teste de ${gameName} encontrou avisos.`);
      }
      await backend.refreshPcAgent();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setTestingGame(null);
    }
  };

  const handleCloseSteamAndApply = () =>
    runAction(() => tauriClient.steamCloseAndApplyWrappers());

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

  const handleRepairProtonHealth = async () => {
    setPrefixBusy(true);
    try {
      const res = await tauriClient.repairProtonHealth();
      toast.success(
        `Reparo concluído: ${res.repairedPrefixes.length} prefixo(s) e ${res.quarantinedTools.length} ferramenta(s) corrigidos (${res.preservedUserFiles} save(s) preservados).`,
      );
      await loadPrefixSnapshot();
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
      toast.success(`Prefixo reparado (${res.preservedFiles} save(s) preservados).`);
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
          ? `Prefixo movido para quarentena (${res.backedUpFiles} save(s) com backup).`
          : `Prefixo excluído (${res.backedUpFiles} save(s) com backup).`,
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
          parts.push(`${res.copiedSaveFiles} save(s) copiados com backup`);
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

  const availablePrefixGames: PrefixAssignGameTarget[] = (pc?.games ?? []).map((g) => ({
    gameName: g.name,
    launcher: g.launcher,
    isNonSteam: g.isNonSteam,
  }));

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

  const pcSubtitle =
    activeTab === "prefixes"
      ? "Gerencie prefixos Wine/Proton, versões de compatibilidade e vínculos de saves neste PC."
      : activeTab === "pc"
        ? (pc?.games.length ?? 0) > 0
          ? `${pc?.wrappedCount ?? 0} de ${pc?.games.length ?? 0} com auto sync${
              pc?.lastSyncAt ? ` · Última sync: ${formatSyncTimestamp(pc.lastSyncAt)}` : ""
            }`
          : pc?.message ?? "Gerencie seus jogos Windows / Proton neste computador."
        : "Separe jogos Windows (que precisam de Proton) de jogos nativos e recompilados no Linux.";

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

  return (
    <>
      <PageHeader
        eyebrow="SINCRONIZAÇÃO"
        title="Jogos no PC"
        subtitle={pcSubtitle}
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
          ) : activeTab === "pc" ? (
            <>
              <Button
                disabled={busy || !pc?.installed}
                onClick={() => void runAction(() => tauriClient.runPcAgentScan())}
              >
                <ActionIcon name="search" />
                Procurar jogos no PC
              </Button>
              <Button
                disabled={busy || !pc?.installed}
                onClick={() => void runAction(() => tauriClient.runPcAgentSync())}
              >
                <ActionIcon name="sync" />
                Sincronizar agora
              </Button>
              <Button
                tone="accent"
                disabled={busy}
                onClick={() => {
                  setConfigureDetectedGame(null);
                  setAddGameOpen(true);
                }}
              >
                <ActionIcon name="plus" />
                Adicionar jogo
              </Button>
              <Button
                disabled={busy}
                aria-label="Atualizar lista de jogos"
                onClick={() => {
                  void backend.refreshPcAgent();
                  void loadOnboardingData();
                }}
              >
                <ActionIcon name="refresh" />
                Atualizar
              </Button>
            </>
          ) : undefined
        }
      />
      <div className={styles.content}>
        <div className={styles.toolbarRow}>
          {tabBar}
          {activeTab === "pc" ? (
            <div className={styles.statusCluster}>
              <Tag tone={panelTagTone}>{panelTagLabel}</Tag>
              <Tag tone={backend.webdav?.status === "connected" ? "success" : "neutral"}>
                {backend.webdav?.status === "connected"
                  ? "WebDAV configurado"
                  : "WebDAV não configurado"}
              </Tag>
              {pc?.steamRunning && (pc?.pendingCount ?? 0) === 0 ? (
                <Tag tone="neutral">Steam aberta</Tag>
              ) : null}
              {missingEssential ? (
                <Tag tone="warning">Faltam ferramentas</Tag>
              ) : null}
            </div>
          ) : null}
        </div>

        {activeTab === "recomps" ? (
          <SwitchRecompsPanel />
        ) : activeTab === "prefixes" ? (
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
            onCloseSteamAndApply={handleCloseSteamAndApply}
          />
        ) : (
          <>
            {testResult ? (
              <Callout
                tone={testResult.ok ? "success" : "warning"}
                title={`Teste de auto sync — ${testResult.gameName}`}
                onDismiss={() => setTestResult(null)}
                actions={
                  !testResult.ok && !testResult.wrapperOk ? (
                    <Button
                      disabled={busy}
                      onClick={() => void handleGameWrapper(testResult.gameName, true)}
                    >
                      Ativar auto sync
                    </Button>
                  ) : undefined
                }
              >
                {testResult.details.join(" · ")}
              </Callout>
            ) : null}

            {pc?.steamRunning && (pc?.pendingCount ?? 0) > 0 ? (
              <Callout
                tone="warning"
                title="Steam está aberta"
                actions={
                  <Button
                    disabled={busy}
                    onClick={() => void handleCloseSteamAndApply()}
                  >
                    Fechar Steam e aplicar agora
                  </Button>
                }
              >
                Há {pc.pendingCount} alteração(ões) pendente(s). Elas serão aplicadas automaticamente assim que o Steam encerrar.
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
              activeProgress.kind === "pc_agent_wrappers") ? (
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

            <DetectedGamesBanner
              games={detectedGames}
              mode="compact"
              busy={busy}
              onConfigure={(game) => {
                setConfigureDetectedGame(game);
                setAddGameOpen(true);
              }}
              onDismiss={(id) => {
                void tauriClient
                  .gameDismissDetected(id)
                  .then(() => setDetectedGames((prev) => prev.filter((g) => g.id !== id)))
                  .catch((err) => toast.error(normalizeCommandError(err).message));
              }}
            />

            <Panel className={styles.listPanel}>
              <div className={styles.listHeader}>
                <h2 className={styles.sectionTitle}>
                  Jogos configurados ({pc?.games.length ?? 0})
                </h2>
                <div className={styles.listHeaderLinks}>
                  <button
                    type="button"
                    className={styles.inlineTextLink}
                    onClick={() => selectTab("prefixes")}
                  >
                    Gerenciar todos os prefixos →
                  </button>
                  <LinkButton to="/steam-srm" className={styles.actionButton}>
                    <ActionIcon name="gamepad" />
                    Biblioteca Steam (SRM)
                  </LinkButton>
                  <LinkButton to="/conflicts" className={styles.actionButton}>
                    <ActionIcon name="alert" />
                    Conflitos
                  </LinkButton>
                </div>
              </div>

              {!pc || pc.games.length === 0 ? (
                <p className={styles.sectionDescription}>
                  Nenhum jogo encontrado ainda. Clique em <strong>Procurar jogos no PC</strong>{" "}
                  acima.
                </p>
              ) : (
                <div className={styles.table} role="table" aria-label="Jogos configurados">
                  <div className={styles.tableHeader} role="row">
                    <span role="columnheader">JOGO</span>
                    <span role="columnheader">ESTADO</span>
                    <span role="columnheader">AUTO SYNC</span>
                    <span role="columnheader">AÇÕES</span>
                  </div>
                  {pc.games.map((row) => {
                    const autoSyncOn =
                      row.wrapperState === "pending_disable" || row.autoSyncDisabled
                        ? false
                        : Boolean(row.wrapped || row.wrapperState === "pending_steam_close");
                    const isPendingSteam =
                      row.wrapperState === "pending_steam_close" ||
                      row.wrapperState === "pending_disable";
                    const pfxCtx = prefixSnapshot
                      ? resolveGamePrefixContext(prefixSnapshot, row.name, row.launcher)
                      : null;
                    return (
                    <Fragment key={`${row.launcher}-${row.name}`}>
                      <div className={styles.divider} aria-hidden="true" />
                      <div className={styles.tableRow} role="row">
                        <span className={styles.pathCell} role="cell">
                          <span className={styles.cellPrimary}>{row.name}</span>
                          <span className={styles.gameMetaLine}>
                            <span>
                              {row.isNonSteam
                                ? "Non-Steam · SRM"
                                : row.launcher === "steam"
                                  ? "Steam"
                                  : row.launcher}
                            </span>
                            {pfxCtx?.activePrefix ? (
                              <Tag
                                tone={
                                  pfxCtx.activePrefix.health === "corrupted"
                                    ? "warning"
                                    : pfxCtx.activePrefix.origin === "memcard_library"
                                      ? "success"
                                      : "neutral"
                                }
                              >
                                {pfxCtx.activePrefix.origin === "memcard_library"
                                  ? `Isolado · ${pfxCtx.activePrefix.libraryLabel ?? pfxCtx.activePrefix.name}`
                                  : pfxCtx.activePrefix.name}
                              </Tag>
                            ) : null}
                            {pfxCtx?.protonLabel ? (
                              <Tag tone={pfxCtx.isOverride ? "info" : "neutral"}>
                                {pfxCtx.isOverride
                                  ? `${pfxCtx.protonLabel} · Sobrescrita`
                                  : pfxCtx.protonLabel}
                              </Tag>
                            ) : null}
                            {row.path ? (
                              <>
                                <span aria-hidden="true">·</span>
                                <button
                                  type="button"
                                  className={styles.pathToggle}
                                  aria-expanded={expandedGamePath === row.name}
                                  onClick={() =>
                                    setExpandedGamePath(
                                      expandedGamePath === row.name ? null : row.name,
                                    )
                                  }
                                >
                                  {row.accessible
                                    ? "Pasta configurada · ver caminho"
                                    : "Pasta ausente · ver caminho"}
                                </button>
                              </>
                            ) : (
                              <>
                                <span aria-hidden="true">·</span>
                                <span>Sem pasta configurada</span>
                              </>
                            )}
                          </span>
                          {row.path && expandedGamePath === row.name ? (
                            <code className={styles.pathValue}>{row.path}</code>
                          ) : null}
                        </span>
                        <span role="cell" className={styles.statusDotRow}>
                          {row.wrapperState === "pending_steam_close" ||
                          pendingQueue.some((q) => q.gameName.toLowerCase() === row.name.toLowerCase()) ? (
                            <Tag tone="warning">◷ Pendente Steam</Tag>
                          ) : row.wrapperState === "pending_disable" ? (
                            <Tag tone="neutral">◷ Desativando</Tag>
                          ) : row.wrapperState === "error" ? (
                            <div className={styles.errorStateCell}>
                              <Tag tone="warning">⚠ Falha</Tag>
                              {row.lastError ? (
                                <span className={styles.inlineErrorText}>{row.lastError}</span>
                              ) : null}
                            </div>
                          ) : row.preRegistered && !row.lastSyncAt && !row.accessible ? (
                            <div className={styles.errorStateCell}>
                              <Tag tone="info">◷ Aguardando 1º save</Tag>
                              {autoSyncOn ? (
                                <Tag tone="success">✓ Auto sync armado</Tag>
                              ) : null}
                            </div>
                          ) : !row.accessible ? (
                            <Tag tone="warning">⚠ Pasta ausente</Tag>
                          ) : row.wrapped ? (
                            <Tag tone="success">✓ Ativo</Tag>
                          ) : (
                            <Tag tone="neutral">Manual</Tag>
                          )}
                        </span>
                        <span role="cell">
                          <ToggleSwitch
                            variant="pill"
                            label="Auto sync"
                            ariaLabel={
                              autoSyncOn
                                ? `Desativar automação de ${row.name}`
                                : `Ativar automação de ${row.name} ao abrir e fechar`
                            }
                            checked={autoSyncOn}
                            disabled={busy || !pc.installed}
                            onChange={(next) => void handleGameWrapper(row.name, next)}
                          />
                        </span>
                        <span role="cell" className={styles.gameTableActions}>
                          {isPendingSteam ? (
                            <Button
                              disabled={busy}
                              onClick={() => void handleCloseSteamAndApply()}
                            >
                              Fechar Steam e aplicar
                            </Button>
                          ) : null}
                          <Button
                            disabled={prefixBusy || !prefixSnapshot}
                            aria-label={`Prefixo de ${row.name}`}
                            onClick={() =>
                              setAssignGameTarget({
                                gameName: row.name,
                                launcher: row.launcher,
                                appId:
                                  pfxCtx?.binding?.appId ??
                                  pfxCtx?.activePrefix?.linkedGames[0]?.appId ??
                                  null,
                                isNonSteam: row.isNonSteam,
                              })
                            }
                          >
                            <ActionIcon name="layers" />
                            Prefixo…
                          </Button>
                          <Button
                            disabled={busy || testingGame === row.name}
                            aria-label={`Testar auto sync de ${row.name}`}
                            onClick={() => void handleTestAutosync(row.name)}
                          >
                            <ActionIcon name="check" />
                            {testingGame === row.name ? "Testando…" : "Testar"}
                          </Button>
                          <Button
                            disabled={busy || !pc.installed}
                            aria-label={`Sincronizar ${row.name} agora`}
                            onClick={() =>
                              void runAction(() => tauriClient.runPcAgentSync(row.name))
                            }
                          >
                            <ActionIcon name="sync" />
                            Sincronizar
                          </Button>
                          <Button
                            disabled={busy || !pc.installed}
                            onClick={() =>
                              setConfirmPullGame(confirmPullGame === row.name ? null : row.name)
                            }
                          >
                            <ActionIcon name="download" />
                            Baixar do servidor
                          </Button>
                        </span>
                      </div>
                      {confirmPullGame === row.name ? (
                        <div className={styles.confirmPullBar}>
                          <span>
                            Substituir o save local de <strong>{row.name}</strong> pelo do servidor?
                            Um backup de segurança será criado antes.
                          </span>
                          <Button
                            tone="accent"
                            disabled={busy}
                            onClick={() => {
                              const target = row.name;
                              setConfirmPullGame(null);
                              void runAction(() => tauriClient.forcePullPcGame(target));
                            }}
                          >
                            <ActionIcon name="check" />
                            Confirmar
                          </Button>
                          <Button disabled={busy} onClick={() => setConfirmPullGame(null)}>
                            Cancelar
                          </Button>
                        </div>
                      ) : null}
                    </Fragment>
                    );
                  })}
                </div>
              )}
            </Panel>

            <Panel>
              <div className={styles.listHeader}>
                <span className={styles.sectionDescription}>
                  Atalhos <code>.desktop</code> sincronizam automaticamente ao adicionar jogos ou
                  alterar <code>shortcuts.vdf</code>.
                </span>
                <LinkButton to="/steam-srm" className={styles.actionButton}>
                  Abrir Biblioteca Steam →
                </LinkButton>
              </div>
            </Panel>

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
                  Nenhum evento recente ainda. Clique em <strong>Testar</strong> em um jogo acima
                  para validar ponta a ponta.
                </p>
              ) : (
                <div className={styles.eventList}>
                  {pc.recentEvents.slice(0, 8).map((ev, idx) => (
                    <div
                      key={`${ev.ts}-${ev.game}-${idx}`}
                      className={styles.eventRow}
                    >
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

            <AdvancedDetails title="Detalhes técnicos e opções avançadas">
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
                    Este modo monitora mudanças enquanto o sistema está ligado e pode usar CPU/I/O. Se notar stutter, desative-o; a automação por jogo acima é diferente e não mantém watcher contínuo.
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
                {confirmEnableWatcher ? (
                  <div className={styles.watcherConfirm} role="alertdialog" aria-labelledby="watcher-confirm-title">
                    <strong id="watcher-confirm-title">Watcher contínuo pode afetar a gameplay</strong>
                    <p>Este modo fica ativo em segundo plano e pode usar CPU/I/O. É diferente da automação por jogo. Ative apenas se quiser testar; dá para desligar aqui depois.</p>
                    <div className={styles.actionGroup}>
                      <Button
                        tone="warning"
                        disabled={busy || !pc?.systemdAvailable}
                        onClick={() => {
                          setConfirmEnableWatcher(false);
                          void runStatusAction(
                            () => tauriClient.setPcAgentWatchService(true),
                            "Watcher contínuo ativado. Monitore o impacto e desligue se notar stutter.",
                          );
                        }}
                      >
                        Confirmar ativação
                      </Button>
                      <Button disabled={busy} onClick={() => setConfirmEnableWatcher(false)}>Cancelar</Button>
                    </div>
                  </div>
                ) : null}
              </div>
            </AdvancedDetails>
          </>
        )}
      </div>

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
          steamRunning={Boolean(pc?.steamRunning)}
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
            void loadOnboardingData();
          }}
        />
      ) : null}
    </>
  );
}
