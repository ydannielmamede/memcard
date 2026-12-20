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
            backend.activeProgress.kind === "pc_agent_sync") ? (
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
                    <span role="cell" style={{ display: "flex", gap: 8, alignItems: "center" }}>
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
                    </span>
                  </div>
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

        <AutomationCard />
      </div>
    </>
  );
}
