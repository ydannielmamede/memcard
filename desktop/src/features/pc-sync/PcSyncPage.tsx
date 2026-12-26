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
    setMessage(null);
    try {
      const op = await fn();
      const text = op.message ?? "Pronto!";
      setMessage(text);
      toast.success(text);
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
            {/* Health Banner (Frame 2) */}
            {pc?.installed && !missingEssential ? (
              <Callout tone="success" title="Motor pronto">
                {`${pc.wrappedCount ?? 0} jogo(s) protegido(s) · Ferramentas persistentes em ~/.local/share/memcard-desktop/ · 0% I/O durante gameplay`}
              </Callout>
            ) : null}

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

            <Panel className={styles.agentPanel}>
              <div className={styles.agentHeader}>
                <div className={styles.agentIdentity}>
                  <h2 className={styles.sectionTitle}>Windows (Proton) neste computador</h2>
                  <p className={styles.sectionDescription}>
                    {pc?.message ?? "Verificando jogos neste PC…"}
                  </p>
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, justifyContent: "flex-end" }}>
                  <Tag tone={pc?.installed && !missingEssential ? "success" : "warning"}>
                    {pc?.installed && !missingEssential ? "Agente local pronto" : "Agente local incompleto"}
                  </Tag>
                  <Tag tone={backend.connectionState === "connected" ? "success" : "warning"}>
                    {backend.connectionState === "connected" ? "Painel conectado" : backend.connectionState === "offline" ? "Painel offline · cache" : "Painel desconectado"}
                  </Tag>
                  <Tag tone={backend.webdav?.status === "connected" ? "success" : "neutral"}>
                    {backend.webdav?.status === "connected" ? "WebDAV configurado" : "WebDAV não configurado"}
                  </Tag>
                </div>
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {missingEssential ? (
                  <Tag tone="warning">
                    Faltam programas auxiliares (instale abaixo sem comandos)
                  </Tag>
                ) : null}
                {pc?.lastSyncAt ? (
                  <Tag tone="neutral">Última sincronização: {pc.lastSyncAt}</Tag>
                ) : null}
                {(pc?.pendingCount ?? 0) > 0 ? (
                  <Tag tone="warning">{pc?.pendingCount} pendente(s)</Tag>
                ) : null}
              </div>

              {missingEssential && (pc?.tools?.length ?? 0) > 0 ? (
                <ToolsDiagnosticsList
                  tools={pc?.tools}
                  onlyMissing
                  onChanged={() => backend.refreshPcAgent()}
                />
              ) : null}

              {pc?.lastError ? (
                <Callout tone="warning" title="Último aviso">
                  {pc.lastError}
                </Callout>
              ) : null}

              {activeProgress &&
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
                  Os dados exibidos vêm do cache. A sincronização direta ainda pode funcionar se WebDAV estiver conectado; confira o estado WebDAV antes de iniciar.
                </Callout>
              ) : null}
              {errorMsg ? (
                <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
                  {errorMsg}
                </Callout>
              ) : null}
              {message ? (
                <Callout tone="success" onDismiss={() => setMessage(null)}>
                  {message}
                </Callout>
              ) : null}

              <div className={styles.agentActions}>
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
                <LinkButton to="/steam-srm">
                  <ActionIcon name="gamepad" />
                  Abrir Biblioteca Steam (SRM)
                </LinkButton>
                <Button disabled={busy} onClick={() => void backend.refreshPcAgent()}>
                  <ActionIcon name="refresh" />
                  Atualizar
                </Button>
              </div>
            </Panel>

            {/* Health Banner (Frame 2) */}
            {pc?.installed && !missingEssential ? (
              <Callout tone="success" title="Motor pronto">
                {`${pc.wrappedCount ?? 0} jogo(s) protegido(s) · Ferramentas persistentes em ~/.local/share/memcard-desktop/ · 0% I/O durante gameplay`}
              </Callout>
            ) : null}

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

            <Panel className={styles.agentPanel}>
              <div className={styles.agentHeader}>
                <div className={styles.agentIdentity}>
                  <h2 className={styles.sectionTitle}>Automação opcional por jogo</h2>
                  <p className={styles.sectionDescription}>
                    Use “Ativar ao abrir/fechar” na linha do jogo. O wrapper sincroniza antes de abrir e depois de fechar; não mantém watcher contínuo, mas pode aumentar esses tempos.
                  </p>
                </div>
                <Tag tone={(pc?.wrappedCount ?? 0) > 0 ? "success" : "neutral"}>
                  {`${pc?.wrappedCount ?? 0} de ${pc?.games.length ?? 0} ativo(s)`}
                </Tag>
              </div>

              {pc?.steamRunning ? (
                <Callout
                  tone="warning"
                  title="Steam está aberta"
                  actions={
                    (pc.pendingCount ?? 0) > 0 ? (
                      <Button
                        disabled={busy}
                        onClick={() => void handleCloseSteamAndApply()}
                      >
                        Fechar Steam e aplicar agora
                      </Button>
                    ) : undefined
                  }
                >
                  Alterações de Auto sync ficam salvas como <strong>Pendente — feche o Steam</strong> e são aplicadas automaticamente assim que o Steam encerrar.
                </Callout>
              ) : (
                <Callout tone="info">
                  O wrapper sincroniza ao abrir e fechar o jogo, com zero leitura, hash ou envio durante a partida.
                </Callout>
              )}
            </Panel>

            <Panel className={styles.listPanel}>
              <h2 className={styles.sectionTitle}>Seus jogos Windows / Proton ({pc?.games.length ?? 0})</h2>
              {!pc || pc.games.length === 0 ? (
                <p className={styles.sectionDescription}>
                  Nenhum jogo encontrado ainda. Clique em <strong>Procurar jogos no PC</strong>{" "}
                  acima.
                </p>
              ) : (
                <div className={styles.table} role="table" aria-label="Jogos configurados">
                  <div className={styles.tableHeader} role="row">
                    <span role="columnheader">JOGO</span>
                    <span role="columnheader">PASTA DE SAVES</span>
                    <span role="columnheader">ESTADO</span>
                    <span role="columnheader">AO ABRIR / FECHAR</span>
                    <span role="columnheader">AÇÃO MANUAL</span>
                  </div>
                  {pc.games.map((row) => (
                    <Fragment key={`${row.launcher}-${row.name}`}>
                      <div className={styles.divider} aria-hidden="true" />
                      <div className={styles.tableRow} role="row">
                        <span className={styles.cellPrimary} role="cell">
                          {row.name}
                          <div style={{ fontSize: 11, color: "var(--text-muted-soft)", fontFamily: "var(--font-mono)", fontWeight: 400, marginTop: 2 }}>
                            {row.isNonSteam
                              ? "Non-Steam / SRM · shortcuts.vdf"
                              : row.launcher === "steam"
                                ? "Steam nativo · localconfig.vdf"
                                : row.launcher}
                          </div>
                        </span>
                        <span className={styles.pathCell} role="cell">
                          {row.path ? (
                            <>
                              <button
                                type="button"
                                className={styles.pathToggle}
                                aria-expanded={expandedGamePath === row.name}
                                onClick={() => setExpandedGamePath(expandedGamePath === row.name ? null : row.name)}
                              >
                                {row.accessible ? "Pasta configurada · ver caminho" : "Pasta ausente · ver caminho"}
                              </button>
                              {expandedGamePath === row.name ? <code className={styles.pathValue}>{row.path}</code> : null}
                            </>
                          ) : "Sem pasta configurada"}
                        </span>
                        <span role="cell" className={styles.statusDotRow}>
                          {row.wrapperState === "pending_steam_close" ? (
                            <Tag tone="warning">◷ Pendente — feche o Steam</Tag>
                          ) : row.wrapperState === "error" ? (
                            <div>
                              <Tag tone="warning">⚠ Falha no último sync</Tag>
                              {row.lastError ? (
                                <div style={{ fontSize: 11, color: "var(--status-danger)", marginTop: 3 }}>
                                  {row.lastError}
                                </div>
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
                              row.wrapped
                                ? `Desativar automação de ${row.name}`
                                : `Ativar automação de ${row.name} ao abrir e fechar`
                            }
                            checked={row.wrapped || row.wrapperState === "pending_steam_close"}
                            disabled={busy || !pc.installed || !row.accessible}
                            onChange={(next) => void handleGameWrapper(row.name, next)}
                          />
                        </span>
                        <span role="cell" className={styles.gameTableActions}>
                          {row.wrapperState === "pending_steam_close" ? (
                            <Button
                              disabled={busy}
                              onClick={() => void handleCloseSteamAndApply()}
                            >
                              Fechar Steam e aplicar
                            </Button>
                          ) : null}
                          <Button
                            disabled={busy || testingGame === row.name}
                            onClick={() => void handleTestAutosync(row.name)}
                          >
                            <ActionIcon name="check" />
                            {testingGame === row.name ? "Testando…" : "Testar auto sync"}
                          </Button>
                          <Button
                            disabled={busy || !pc.installed}
                            onClick={() =>
                              void runAction(() => tauriClient.runPcAgentSync(row.name))
                            }
                          >
                            <ActionIcon name="sync" />
                            Sincronizar agora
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
                        <div
                          style={{
                            display: "flex",
                            gap: 8,
                            flexWrap: "wrap",
                            alignItems: "center",
                            padding: "8px 12px",
                            borderRadius: 8,
                            border: "1px solid var(--accent-primary)",
                            background: "var(--surface-server)",
                            fontSize: 12,
                          }}
                        >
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
                  ))}
                </div>
              )}

              <div className={styles.actionGroup}>
                <LinkButton to="/conflicts" className={styles.actionButton}>
                  <ActionIcon name="alert" />
                  Ver conflitos
                </LinkButton>
              </div>
            </Panel>

            {/* Atividade de jogos ao vivo (Frame 2) */}
            <Panel className={styles.listPanel}>
              <div className={styles.agentHeader}>
                <div className={styles.agentIdentity}>
                  <h2 className={styles.sectionTitle}>Atividade de jogos ao vivo</h2>
                  <p className={styles.sectionDescription}>
                    Eventos reais gravados em <code>status.json</code> e <code>events.jsonl</code>.
                  </p>
                </div>
                <Tag tone={pc?.activeGame ? "success" : "neutral"}>
                  {pc?.activeGame ? `▶ Jogando: ${pc.activeGame}` : "Monitor leve ativo"}
                </Tag>
              </div>
              {!pc?.recentEvents || pc.recentEvents.length === 0 ? (
                <p className={styles.sectionDescription}>
                  Nenhum evento recente ainda. Clique em <strong>Testar auto sync</strong> em um jogo acima para validar ponta a ponta.
                </p>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {pc.recentEvents.slice(0, 8).map((ev, idx) => (
                    <div
                      key={`${ev.ts}-${ev.game}-${idx}`}
                      style={{
                        display: "grid",
                        gridTemplateColumns: "145px 150px 100px 1fr auto",
                        gap: 12,
                        alignItems: "center",
                        padding: "8px 0",
                        borderTop: idx > 0 ? "1px solid var(--border-subtle)" : "none",
                        fontSize: 12.5,
                      }}
                    >
                      <code style={{ color: "var(--text-muted-soft)", fontSize: 11.5 }}>
                        {ev.ts.replace("T", " ").slice(0, 19)}
                      </code>
                      <strong>{ev.game || "—"}</strong>
                      <Tag tone="neutral">{ev.origin}</Tag>
                      <span style={{ color: "var(--text-secondary)" }}>{ev.message}</span>
                      <Tag tone={ev.status === "error" ? "warning" : "success"}>
                        {ev.status === "error" ? "⚠ Falha" : "✓ OK"}
                      </Tag>
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <AdvancedDetails title="Detalhes técnicos e opções avançadas">
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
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
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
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
                  <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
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
                Configuração: <code>{pc?.configPath ?? "—"}</code> · Wrappers gravam backup{" "}
                <code>.memcard.bak</code> nos launchers (Steam <code>localconfig.vdf</code>, Heroic,
                Lutris e <code>.desktop</code>).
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
