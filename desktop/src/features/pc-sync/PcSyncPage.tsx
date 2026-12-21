import { Fragment, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import { AgentCard } from "./components/AgentCard";
import { AutomationCard } from "./components/AutomationCard";
import { ConfiguredGamesCard } from "./components/ConfiguredGamesCard";
import { SwitchRecompsPanel } from "./components/SwitchRecompsPanel";
import styles from "./PcSyncPage.module.css";

export type PcSyncTab = "pc" | "recomps";

/** Central unificada de sincronização: Jogos Windows/Steam + Switch Recomps (`/pc-sync`). */
export function PcSyncPage({
  defaultTab = "pc",
}: {
  variant?: string;
  defaultTab?: PcSyncTab;
}) {
  const backend = useBackend();
  const toast = useOptionalToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("tab");
  const resolvedFromUrl: PcSyncTab =
    tabParam === "recomps" ? "recomps" : tabParam === "pc" ? "pc" : defaultTab;
  const [activeTab, setActiveTab] = useState<PcSyncTab>(resolvedFromUrl);

  const [busy, setBusy] = useState(false);
  const [confirmPullGame, setConfirmPullGame] = useState<string | null>(null);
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
        <span>Jogos Windows / Steam</span>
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
        <span>Switch Recomps</span>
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
          subtitle="Sincronize jogos Windows/Steam e Switch Recomps nativos em um só lugar."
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
        subtitle="Sincronize jogos Windows/Steam e Switch Recomps nativos em um só lugar."
      />
      <div className={styles.content}>
        {tabBar}

        {activeTab === "recomps" ? (
          <SwitchRecompsPanel />
        ) : (
          <>
            <Panel className={styles.agentPanel}>
              <div className={styles.agentHeader}>
                <div className={styles.agentIdentity}>
                  <h2 className={styles.sectionTitle}>Sincronização neste computador</h2>
                  <p className={styles.sectionDescription}>
                    {pc?.message ?? "Verificando jogos neste PC…"}
                  </p>
                </div>
                <Tag tone={pc?.installed && !missingEssential ? "success" : "warning"}>
                  {pc?.installed && !missingEssential ? "Pronto" : "Atenção"}
                </Tag>
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {missingEssential ? (
                  <Tag tone="warning">
                    Faltam programas auxiliares (veja Detalhes técnicos abaixo)
                  </Tag>
                ) : null}
                {pc?.lastSyncAt ? (
                  <Tag tone="neutral">Última sincronização: {pc.lastSyncAt}</Tag>
                ) : null}
                {(pc?.pendingCount ?? 0) > 0 ? (
                  <Tag tone="warning">{pc?.pendingCount} pendente(s)</Tag>
                ) : null}
              </div>

              {pc?.lastError ? (
                <Callout tone="warning" title="Último aviso">
                  {pc.lastError}
                </Callout>
              ) : null}

              {backend.activeProgress &&
              (backend.activeProgress.kind === "pc_agent_scan" ||
                backend.activeProgress.kind === "pc_agent_sync" ||
                backend.activeProgress.kind === "pc_agent_wrappers") ? (
                <Callout tone="info" title="Em andamento">
                  {backend.activeProgress.stage}
                  {backend.activeProgress.message ? ` — ${backend.activeProgress.message}` : ""}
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

            <Panel className={styles.agentPanel}>
              <div className={styles.agentHeader}>
                <div className={styles.agentIdentity}>
                  <h2 className={styles.sectionTitle}>Sincronizar ao abrir e fechar jogos</h2>
                  <p className={styles.sectionDescription}>
                    Quando ativado, seus saves são baixados antes de abrir o jogo e enviados ao
                    fechar — sem deixar nenhum programa rodando em segundo plano.
                  </p>
                </div>
                <Tag tone={(pc?.wrappedCount ?? 0) > 0 ? "success" : "neutral"}>
                  {`${pc?.wrappedCount ?? 0} de ${pc?.games.length ?? 0} ativo(s)`}
                </Tag>
              </div>

              {pc?.steamRunning ? (
                <Callout tone="warning">
                  Feche a Steam antes de ativar ou desativar a sincronização automática.
                </Callout>
              ) : null}

              <div className={styles.agentActions}>
                <Button
                  tone="accent"
                  disabled={busy || Boolean(pc?.steamRunning) || (pc?.games.length ?? 0) === 0}
                  onClick={() => void runAction(() => tauriClient.installPcAgentWrappers())}
                >
                  <ActionIcon name="zap" />
                  Ativar sincronização automática
                </Button>
                <Button
                  disabled={busy || Boolean(pc?.steamRunning) || (pc?.wrappedCount ?? 0) === 0}
                  onClick={() => void runAction(() => tauriClient.removePcAgentWrappers())}
                >
                  <ActionIcon name="unlink" />
                  Desativar sincronização automática
                </Button>
              </div>
            </Panel>

            <Panel className={styles.listPanel}>
              <h2 className={styles.sectionTitle}>Seus jogos ({pc?.games.length ?? 0})</h2>
              {!pc || pc.games.length === 0 ? (
                <p className={styles.sectionDescription}>
                  Nenhum jogo encontrado ainda. Clique em <strong>Procurar jogos no PC</strong>{" "}
                  acima.
                </p>
              ) : (
                <div className={styles.table} role="table" aria-label="Jogos configurados">
                  <div className={styles.tableHeader} role="row">
                    <span role="columnheader">JOGO</span>
                    <span role="columnheader">PASTA DOS SAVES</span>
                    <span role="columnheader">AÇÕES</span>
                  </div>
                  {pc.games.map((row) => (
                    <Fragment key={`${row.launcher}-${row.name}`}>
                      <div className={styles.divider} aria-hidden="true" />
                      <div className={styles.tableRow} role="row">
                        <span className={styles.cellPrimary} role="cell">
                          {row.name}
                        </span>
                        <span className={styles.cellMono} role="cell">
                          {row.path ?? "—"}
                        </span>
                        <span
                          role="cell"
                          style={{
                            display: "flex",
                            gap: 8,
                            alignItems: "center",
                            flexWrap: "wrap",
                          }}
                        >
                          <Tag tone={row.wrapped ? "success" : "neutral"}>
                            {row.wrapped ? "Automático" : "Manual"}
                          </Tag>
                          {!row.accessible ? <Tag tone="warning">Pasta ausente</Tag> : null}
                          <Button
                            disabled={busy || !pc.installed}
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
              <p className={styles.sectionDescription}>
                Configuração: <code>{pc?.configPath ?? "—"}</code> · Wrappers gravam backup{" "}
                <code>.memcard.bak</code> nos launchers (Steam <code>localconfig.vdf</code>, Heroic,
                Lutris e <code>.desktop</code>).
              </p>
              <div className={styles.agentActions}>
                {pc?.needsInstallOrUpdate ? (
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void runStatusAction(
                        () => tauriClient.installPcAgentPersistent(),
                        "Atualização concluída com sucesso.",
                      )
                    }
                  >
                    <ActionIcon name="download" />
                    {pc.persistentInstalled ? "Atualizar aplicativo" : "Instalar sincronizador"}
                  </Button>
                ) : null}
                {pc?.watchServiceActive ? (
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void runStatusAction(
                        () => tauriClient.setPcAgentWatchService(false),
                        "Monitoramento em segundo plano desativado.",
                      )
                    }
                  >
                    Desativar monitoramento em segundo plano
                  </Button>
                ) : (
                  <Button
                    disabled={busy || !pc?.systemdAvailable}
                    onClick={() =>
                      void runStatusAction(
                        () => tauriClient.setPcAgentWatchService(true),
                        "Monitoramento em segundo plano ativado.",
                      )
                    }
                  >
                    Ativar monitoramento em segundo plano
                  </Button>
                )}
              </div>
            </AdvancedDetails>
          </>
        )}
      </div>
    </>
  );
}
