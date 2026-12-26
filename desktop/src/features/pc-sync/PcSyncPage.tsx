import { Fragment, useEffect, useState } from "react";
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
import { AgentCard } from "./components/AgentCard";
import { AutomationCard } from "./components/AutomationCard";
import { ConfiguredGamesCard } from "./components/ConfiguredGamesCard";
import { SwitchRecompsPanel } from "./components/SwitchRecompsPanel";
import styles from "./PcSyncPage.module.css";

export type PcSyncTab = "pc" | "recomps";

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
  const resolvedFromUrl: PcSyncTab =
    tabParam === "recomps" ? "recomps" : tabParam === "pc" ? "pc" : defaultTab;
  const [activeTab, setActiveTab] = useState<PcSyncTab>(resolvedFromUrl);

  const [busy, setBusy] = useState(false);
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

  const selectTab = (next: PcSyncTab) => {
    setActiveTab(next);
    const params = new URLSearchParams(searchParams);
    params.set("tab", next);
    setSearchParams(params, { replace: true });
  };

  const pcCount = backend.pcAgent?.games.length ?? 0;
  const recompCount = backend.switchAgent?.games.length ?? 0;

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
    activeTab === "pc"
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
          activeTab === "pc" ? (
            <>
              <Button
                disabled={busy || !pc?.installed}
                onClick={() => void runAction(() => tauriClient.runPcAgentScan())}
              >
                <ActionIcon name="search" />
                Procurar jogos no PC
              </Button>
              <Button
                tone="accent"
                disabled={busy || !pc?.installed}
                onClick={() => void runAction(() => tauriClient.runPcAgentSync())}
              >
                <ActionIcon name="sync" />
                Sincronizar agora
              </Button>
              <Button
                disabled={busy}
                aria-label="Atualizar lista de jogos"
                onClick={() => void backend.refreshPcAgent()}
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

            <Panel className={styles.listPanel}>
              <div className={styles.listHeader}>
                <h2 className={styles.sectionTitle}>
                  Jogos configurados ({pc?.games.length ?? 0})
                </h2>
                <div className={styles.listHeaderLinks}>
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
                          {row.wrapperState === "pending_steam_close" ? (
                            <Tag tone="warning">◷ Pendente</Tag>
                          ) : row.wrapperState === "pending_disable" ? (
                            <Tag tone="neutral">◷ Desativando</Tag>
                          ) : row.wrapperState === "error" ? (
                            <div className={styles.errorStateCell}>
                              <Tag tone="warning">⚠ Falha</Tag>
                              {row.lastError ? (
                                <span className={styles.inlineErrorText}>{row.lastError}</span>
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
    </>
  );
}
