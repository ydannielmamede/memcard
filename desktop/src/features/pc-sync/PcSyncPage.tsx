import { Fragment, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { Button, LinkButton } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import { AgentCard } from "./components/AgentCard";
import { AutomationCard } from "./components/AutomationCard";
import { ConfiguredGamesCard } from "./components/ConfiguredGamesCard";
import { PC_SYNC_HEADER } from "./mocks/pcSyncData";
import styles from "./PcSyncPage.module.css";

/** PC e sincronização — Figma frame 2:391 (`/pc-sync`). */
export function PcSyncPage(_props: { variant?: string }) {
  const backend = useBackend();
  const [busy, setBusy] = useState(false);
  const [confirmPullGame, setConfirmPullGame] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow={PC_SYNC_HEADER.eyebrow}
          title={PC_SYNC_HEADER.title}
          subtitle={PC_SYNC_HEADER.subtitle}
        />
        <div className={styles.content}>
          <AgentCard />
          <ConfiguredGamesCard />
          <AutomationCard />
        </div>
      </>
    );
  }

  const pc = backend.pcAgent;
  const sourceLabel =
    pc?.source === "installed"
      ? "Instalado (~/.local/bin)"
      : pc?.source === "bundled"
        ? "Embutido no AppImage"
        : "Ausente";

  const runAction = async (fn: () => Promise<{ message: string | null }>) => {
    setBusy(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      const op = await fn();
      setMessage(op.message ?? "Operação concluída.");
      await backend.refreshPcAgent();
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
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
      await backend.refresh();
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow={PC_SYNC_HEADER.eyebrow}
        title={PC_SYNC_HEADER.title}
        subtitle="Sincronização bidirecional de saves de PC (Ludusavi + WebDAV via agente local ou embutido)."
      />
      <div className={styles.content}>
        <Panel className={styles.agentPanel}>
          <div className={styles.agentHeader}>
            <div className={styles.agentIdentity}>
              <h2 className={styles.sectionTitle}>Agente memcard-pc-sync</h2>
              <p className={styles.sectionDescription}>
                Origem: {sourceLabel}
                {pc?.agentVersion ? ` · v${pc.agentVersion}` : ""} · Config:{" "}
                {pc?.configExists ? "encontrada" : "ainda não gerada"}
              </p>
              <p className={styles.sectionDescription}>{pc?.message ?? "Carregando status…"}</p>
            </div>
            <Tag tone={pc?.installed ? "success" : "warning"}>
              {pc?.installed ? "Pronto" : "Atenção"}
            </Tag>
          </div>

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
            {pc?.lastSyncAt ? <Tag tone="neutral">Último sync: {pc.lastSyncAt}</Tag> : null}
            {(pc?.pendingCount ?? 0) > 0 ? (
              <Tag tone="warning">{pc?.pendingCount} pendente(s)</Tag>
            ) : null}
          </div>

          {pc?.lastError ? (
            <p role="alert" style={{ color: "var(--danger, #f87171)", fontSize: 13 }}>
              Último erro do agente: {pc.lastError}
            </p>
          ) : null}

          {backend.activeProgress &&
          (backend.activeProgress.kind === "pc_agent_scan" ||
            backend.activeProgress.kind === "pc_agent_sync" ||
            backend.activeProgress.kind === "pc_agent_wrappers") ? (
            <p role="status" style={{ fontSize: 13 }}>
              Em andamento: {backend.activeProgress.stage}
              {backend.activeProgress.message ? ` — ${backend.activeProgress.message}` : ""}
            </p>
          ) : null}

          {errorMsg ? (
            <p role="alert" style={{ color: "var(--danger, #f87171)", fontSize: 13 }}>
              {errorMsg}
            </p>
          ) : null}
          {message ? (
            <p role="status" style={{ color: "var(--success, #4ade80)", fontSize: 13 }}>
              {message}
            </p>
          ) : null}

          <div className={styles.agentActions}>
            <Button
              disabled={busy || !pc?.installed}
              onClick={() => void runAction(() => tauriClient.runPcAgentScan())}
            >
              Detectar jogos (--scan)
            </Button>
            <Button
              tone="accent"
              disabled={busy || !pc?.installed}
              onClick={() => void runAction(() => tauriClient.runPcAgentSync())}
            >
              Sincronizar agora (--mode sync)
            </Button>
            <Button disabled={busy} onClick={() => void backend.refreshPcAgent()}>
              Atualizar status
            </Button>
            {pc?.needsInstallOrUpdate ? (
              <Button
                disabled={busy}
                onClick={() =>
                  void runStatusAction(
                    () => tauriClient.installPcAgentPersistent(),
                    "Agente PC instalado/atualizado em ~/.local/bin/memcard-pc-sync.",
                  )
                }
              >
                {pc.persistentInstalled
                  ? "Atualizar agente em ~/.local/bin"
                  : "Instalar agente em ~/.local/bin"}
              </Button>
            ) : null}
          </div>
        </Panel>

        <Panel className={styles.agentPanel}>
          <div className={styles.agentHeader}>
            <div className={styles.agentIdentity}>
              <h2 className={styles.sectionTitle}>
                Sync automático ao abrir e fechar jogos (Wrappers)
              </h2>
              <p className={styles.sectionDescription}>
                Gravado diretamente nos launchers (<code>LaunchOptions</code> na Steam, Heroic,
                Lutris e <code>.desktop</code> standalone) com backup <code>.memcard.bak</code> —{" "}
                <strong>zero serviço em segundo plano</strong>. Exibe notificação ao abrir o jogo
                (<em>MemCard ativo</em>) e ao fechar (<em>Save enviado para o servidor</em>).
              </p>
            </div>
            <Tag tone={(pc?.wrappedCount ?? 0) > 0 ? "success" : "neutral"}>
              {`${pc?.wrappedCount ?? 0} de ${pc?.games.length ?? 0} jogo(s)`}
            </Tag>
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            <Tag tone={pc?.steamRunning ? "warning" : "success"}>
              {pc?.steamRunning
                ? "△ Steam aberta — feche antes de editar"
                : "✓ Steam fechada — pronto"}
            </Tag>
            <Tag tone={pc?.persistentInstalled ? "success" : "warning"}>
              {pc?.persistentInstalled
                ? "✓ ~/.local/bin/memcard-pc-sync"
                : "⚠ Será instalado em ~/.local/bin"}
            </Tag>
          </div>

          <div className={styles.agentActions}>
            <Button
              tone="accent"
              disabled={busy || Boolean(pc?.steamRunning) || (pc?.games.length ?? 0) === 0}
              onClick={() => void runAction(() => tauriClient.installPcAgentWrappers())}
            >
              Ativar wrappers (--install-wrappers)
            </Button>
            <Button
              disabled={busy || Boolean(pc?.steamRunning) || (pc?.wrappedCount ?? 0) === 0}
              onClick={() => void runAction(() => tauriClient.removePcAgentWrappers())}
            >
              Remover wrappers (--unwrap)
            </Button>
          </div>
        </Panel>

        <Panel className={styles.listPanel}>
          <h2 className={styles.sectionTitle}>Jogos configurados ({pc?.games.length ?? 0})</h2>
          {!pc || pc.games.length === 0 ? (
            <p className={styles.sectionDescription}>
              Nenhum jogo configurado em <code>{pc?.configPath ?? "config.json"}</code>. Execute
              “Detectar jogos (--scan)” após configurar o Ludusavi e o rclone.
            </p>
          ) : (
            <div className={styles.table} role="table" aria-label="Jogos configurados">
              <div className={styles.tableHeader} role="row">
                <span role="columnheader">JOGO</span>
                <span role="columnheader">CAMINHO LOCAL</span>
                <span role="columnheader">ESTADO / AÇÃO</span>
              </div>
              {pc.games.map((row) => (
                <Fragment key={`${row.launcher}-${row.name}`}>
                  <div className={styles.divider} aria-hidden="true" />
                  <div className={styles.tableRow} role="row">
                    <span className={styles.cellPrimary} role="cell">
                      {row.name} ({row.launcher})
                    </span>
                    <span className={styles.cellMono} role="cell">
                      {row.path ?? "—"}
                    </span>
                    <span role="cell" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                      <Tag tone={row.wrapped ? "success" : "neutral"}>
                        {row.wrapped ? "☁ Wrapper ativo" : "Manual"}
                      </Tag>
                      <Tag tone={row.accessible ? "success" : "warning"}>
                        {row.accessible ? "Acessível" : "Caminho ausente"}
                      </Tag>
                      <Button
                        disabled={busy || !pc.installed}
                        onClick={() =>
                          void runAction(() => tauriClient.runPcAgentSync(row.name))
                        }
                      >
                        Sincronizar
                      </Button>
                      <Button
                        disabled={busy || !pc.installed}
                        onClick={() =>
                          setConfirmPullGame(confirmPullGame === row.name ? null : row.name)
                        }
                      >
                        Puxar do servidor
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
                        Sobrescrever save local de <strong>{row.name}</strong> com o do servidor?
                        (Feche o jogo antes.)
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
                        Confirmar pull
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
              Abrir fila de conflitos
            </LinkButton>
            <Tag tone="neutral">No servidor</Tag>
          </div>
        </Panel>

        <Panel className={styles.agentPanel}>
          <div className={styles.agentHeader}>
            <div className={styles.agentIdentity}>
              <h2 className={styles.sectionTitle}>
                Serviço em segundo plano (opcional · desativado por padrão)
              </h2>
              <p className={styles.sectionDescription}>
                O serviço <code>memcard-pc-watch.service</code> (<code>systemd --user</code>{" "}
                executando <code>--watch</code>) é totalmente opcional e começa desligado. Ative
                apenas se quiser enviar saves durante a partida ou aplicar wrappers pendentes
                automaticamente quando a Steam fechar.
              </p>
            </div>
            <Tag tone={pc?.watchServiceActive ? "success" : "neutral"}>
              {pc?.watchServiceActive ? "Ativo (systemd --user)" : "Desligado (padrão)"}
            </Tag>
          </div>

          <div className={styles.agentActions}>
            {pc?.watchServiceActive ? (
              <Button
                disabled={busy}
                onClick={() =>
                  void runStatusAction(
                    () => tauriClient.setPcAgentWatchService(false),
                    "Serviço opcional memcard-pc-watch.service parado e desativado.",
                  )
                }
              >
                Parar e desativar serviço
              </Button>
            ) : (
              <Button
                disabled={busy || !pc?.systemdAvailable}
                onClick={() =>
                  void runStatusAction(
                    () => tauriClient.setPcAgentWatchService(true),
                    "Serviço opcional memcard-pc-watch.service ativado.",
                  )
                }
              >
                Ativar serviço em segundo plano
              </Button>
            )}
            {!pc?.systemdAvailable ? (
              <Tag tone="warning">systemd --user indisponível</Tag>
            ) : null}
          </div>
        </Panel>

        <AutomationCard />
      </div>
    </>
  );
}
