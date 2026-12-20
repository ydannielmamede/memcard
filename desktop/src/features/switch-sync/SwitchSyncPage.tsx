import { Fragment, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { Button, LinkButton } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { SwitchAgentConfigInputDto } from "../../services/types";
import { SwitchConfigCard } from "./components/SwitchConfigCard";
import { SwitchProfilePicker } from "./components/SwitchProfilePicker";
import styles from "./SwitchSyncPage.module.css";

export function SwitchSyncPage() {
  const backend = useBackend();
  const [busy, setBusy] = useState(false);
  const [includeEmulators, setIncludeEmulators] = useState(false);
  const [confirmAction, setConfirmAction] = useState<{
    game: string;
    kind: "pull" | "push";
  } | null>(null);
  const [profileOpenGame, setProfileOpenGame] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const sw = backend.switchAgent;

  useEffect(() => {
    if (sw) {
      setIncludeEmulators(sw.wrapEmulators);
    }
  }, [sw]);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow="INTEGRAÇÕES"
          title="Switch e JKSV"
          subtitle="Sincronização bidirecional entre Nintendo Switch (JKSV via WebDAV) e emuladores ou recomps no PC."
        />
        <div className={styles.content}>
          <Panel className={styles.agentPanel}>
            <div className={styles.agentHeader}>
              <div className={styles.agentIdentity}>
                <h2 className={styles.sectionTitle}>Agente memcard-switch-sync</h2>
                <p className={styles.sectionDescription}>
                  Disponível no aplicativo desktop Linux: gerencia o remote{" "}
                  <code>memcard-jksv:</code>, pastas de emuladores (Eden, Sudachi, Citron, Yuzu),
                  recomps, wrappers <code>.desktop</code> e serviço opcional <code>--watch</code>.
                </p>
              </div>
              <Tag tone="neutral">Modo preview</Tag>
            </div>
          </Panel>
        </div>
      </>
    );
  }

  const sourceLabel =
    sw?.source === "installed"
      ? "Instalado (~/.local/bin)"
      : sw?.source === "bundled"
        ? "Embutido no AppImage"
        : "Ausente";

  const runOp = async (fn: () => Promise<{ message: string | null }>) => {
    setBusy(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      const op = await fn();
      setMessage(op.message ?? "Operação concluída.");
      await backend.refreshSwitchAgent();
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const runStatusOp = async (fn: () => Promise<unknown>, successMsg: string) => {
    setBusy(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      await fn();
      setMessage(successMsg);
      await backend.refreshSwitchAgent();
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleSaveConfig = async (cfg: SwitchAgentConfigInputDto) => {
    await runStatusOp(
      () => tauriClient.configureSwitchAgent(cfg),
      cfg.provisionRcloneRemote
        ? "Remote rclone e switch-sync.json salvos com sucesso."
        : "Configuração switch-sync.json salva com sucesso.",
    );
  };

  return (
    <>
      <PageHeader
        eyebrow="INTEGRAÇÕES"
        title="Switch e JKSV"
        subtitle="Sincronização bidirecional entre Nintendo Switch (JKSV via /jksv/) e emuladores ou recomps no PC."
      />
      <div className={styles.content}>
        <Panel className={styles.agentPanel}>
          <div className={styles.agentHeader}>
            <div className={styles.agentIdentity}>
              <h2 className={styles.sectionTitle}>Agente memcard-switch-sync</h2>
              <p className={styles.sectionDescription}>
                Origem: {sourceLabel}
                {sw?.agentVersion ? ` · v${sw.agentVersion}` : ""} · Config:{" "}
                {sw?.configExists ? "encontrada" : "ainda não gerada"}
              </p>
              <p className={styles.sectionDescription}>{sw?.message ?? "Carregando status…"}</p>
            </div>
            <Tag tone={sw?.installed && sw.rcloneRemoteConfigured ? "success" : "warning"}>
              {sw?.installed && sw.rcloneRemoteConfigured ? "Pronto" : "Atenção"}
            </Tag>
          </div>

          <div className={styles.badgeRow}>
            <Tag tone={sw?.python3Available ? "success" : "warning"}>
              python3: {sw?.python3Available ? "OK" : "ausente"}
            </Tag>
            <Tag tone={sw?.rcloneAvailable ? "success" : "warning"}>
              rclone: {sw?.rcloneAvailable ? "OK" : "ausente"}
            </Tag>
            <Tag tone={sw?.rcloneRemoteConfigured ? "success" : "warning"}>
              {`remote ${sw?.remoteName ?? "memcard-jksv"}: ${
                sw?.rcloneRemoteConfigured ? "OK" : "pendente"
              }`}
            </Tag>
            {sw?.configPath ? <Tag tone="neutral">{sw.configPath}</Tag> : null}
          </div>

          {backend.activeProgress &&
          (backend.activeProgress.kind === "switch_agent_scan" ||
            backend.activeProgress.kind === "switch_agent_sync" ||
            backend.activeProgress.kind === "switch_agent_wrappers") ? (
            <p role="status" style={{ fontSize: 13 }}>
              Em andamento: {backend.activeProgress.stage}
              {backend.activeProgress.message ? ` — ${backend.activeProgress.message}` : ""}
            </p>
          ) : null}

          {errorMsg ? (
            <p role="alert" className={styles.errorText}>
              {errorMsg}
            </p>
          ) : null}
          {message ? (
            <p role="status" className={styles.successText}>
              {message}
            </p>
          ) : null}

          <div className={styles.agentActions}>
            <Button
              disabled={busy || !sw?.installed || !sw.rcloneRemoteConfigured || !sw.configExists}
              onClick={() => void runOp(() => tauriClient.runSwitchAgentScan())}
            >
              Detectar jogos (--scan)
            </Button>
            <Button
              tone="accent"
              disabled={busy || !sw?.installed || !sw.rcloneRemoteConfigured || !sw.configExists}
              onClick={() => void runOp(() => tauriClient.runSwitchAgentSync())}
            >
              Sincronizar agora
            </Button>
            <Button disabled={busy} onClick={() => void backend.refreshSwitchAgent()}>
              Atualizar status
            </Button>
            {sw?.needsInstallOrUpdate ? (
              <Button
                disabled={busy}
                onClick={() =>
                  void runStatusOp(
                    () => tauriClient.installSwitchAgentPersistent(),
                    "Agente Switch/JKSV instalado/atualizado em ~/.local/bin/memcard-switch-sync.",
                  )
                }
              >
                {sw.persistentInstalled
                  ? "Atualizar agente em ~/.local/bin"
                  : "Instalar agente em ~/.local/bin"}
              </Button>
            ) : null}
          </div>
        </Panel>

        <SwitchConfigCard
          status={sw}
          webdav={backend.webdav}
          busy={busy}
          onSave={handleSaveConfig}
        />

        <Panel className={styles.listPanel}>
          <h2 className={styles.sectionTitle}>
            Jogos mapeados e descobertos ({sw?.games.length ?? 0})
          </h2>
          {!sw || sw.games.length === 0 ? (
            <p className={styles.sectionDescription}>
              Nenhum jogo encontrado ainda. Configure o remote e as pastas de emuladores acima e
              execute “Detectar jogos (--scan)”.
            </p>
          ) : (
            <div className={styles.table} role="table" aria-label="Jogos Switch e JKSV">
              <div className={styles.tableHeader} role="row">
                <span role="columnheader">JOGO / PASTA JKSV</span>
                <span role="columnheader">ORIGEM / PERFIL</span>
                <span role="columnheader">PASTA LOCAL</span>
                <span role="columnheader">AÇÕES</span>
              </div>
              {sw.games.map((row) => (
                <Fragment key={`${row.source}-${row.jksvFolder}-${row.name}`}>
                  <div className={styles.divider} aria-hidden="true" />
                  <div className={styles.tableRow} role="row">
                    <span className={styles.cellPrimary} role="cell">
                      {row.name}
                      <span className={styles.cellMeta}>JKSV: {row.jksvFolder}</span>
                    </span>
                    <span className={styles.cellPrimary} role="cell">
                      <Tag tone="neutral">{row.source}</Tag>
                      <span className={styles.cellMeta}>
                        Perfil: {row.profile || "Todos"}
                      </span>
                    </span>
                    <span className={styles.cellMono} role="cell">
                      {row.localDir}
                      <span className={styles.cellMeta}>
                        {row.exists ? "Acessível" : "Ausente"}
                        {row.lastSyncAt ? ` · Último sync: ${row.lastSyncAt}` : ""}
                      </span>
                    </span>
                    <span
                      role="cell"
                      style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}
                    >
                      <Button
                        disabled={busy || !sw.installed || !sw.rcloneRemoteConfigured}
                        onClick={() =>
                          void runOp(() => tauriClient.runSwitchAgentSync(row.name, "sync"))
                        }
                      >
                        Sincronizar
                      </Button>
                      <Button
                        disabled={busy || !sw.installed || !sw.rcloneRemoteConfigured}
                        onClick={() =>
                          setConfirmAction(
                            confirmAction?.game === row.name && confirmAction.kind === "pull"
                              ? null
                              : { game: row.name, kind: "pull" },
                          )
                        }
                      >
                        Puxar do Switch
                      </Button>
                      <Button
                        disabled={busy || !sw.installed || !sw.rcloneRemoteConfigured}
                        onClick={() =>
                          setConfirmAction(
                            confirmAction?.game === row.name && confirmAction.kind === "push"
                              ? null
                              : { game: row.name, kind: "push" },
                          )
                        }
                      >
                        Enviar do PC
                      </Button>
                      <Button
                        disabled={busy}
                        onClick={() =>
                          setProfileOpenGame(
                            profileOpenGame === row.jksvFolder ? null : row.jksvFolder,
                          )
                        }
                      >
                        Trocar perfil
                      </Button>
                    </span>
                  </div>
                  {profileOpenGame === row.jksvFolder ? (
                    <SwitchProfilePicker
                      jksvFolder={row.jksvFolder}
                      initialProfiles={row.profile ? [row.profile] : []}
                      compact
                    />
                  ) : null}
                  {confirmAction?.game === row.name ? (
                    <div className={styles.confirmBar}>
                      <span>
                        {confirmAction.kind === "pull"
                          ? `Sobrescrever o save local de "${row.name}" com o backup mais recente do Switch (JKSV)?`
                          : `Forçar envio do save local de "${row.name}" para /jksv/ mesmo em caso de divergência?`}
                      </span>
                      <Button
                        tone="accent"
                        disabled={busy}
                        onClick={() => {
                          const target = row.name;
                          const kind = confirmAction.kind;
                          setConfirmAction(null);
                          void runOp(() =>
                            kind === "pull"
                              ? tauriClient.forcePullSwitchGame(target)
                              : tauriClient.forcePushSwitchGame(target),
                          );
                        }}
                      >
                        {confirmAction.kind === "pull" ? "Confirmar pull" : "Confirmar push"}
                      </Button>
                      <Button disabled={busy} onClick={() => setConfirmAction(null)}>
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
              <h2 className={styles.sectionTitle}>Wrappers .desktop</h2>
              <p className={styles.sectionDescription}>
                Envolve atalhos <code>.desktop</code> de recomps (e opcionalmente emuladores) com{" "}
                <code>--wrap</code> para puxar antes de abrir e enviar ao fechar, mantendo backup{" "}
                <code>.memcard.bak</code>.
              </p>
            </div>
            <Tag tone={sw?.persistentInstalled ? "success" : "warning"}>
              {sw?.persistentInstalled
                ? "✓ ~/.local/bin/memcard-switch-sync"
                : "⚠ Será instalado em ~/.local/bin"}
            </Tag>
          </div>

          <label className={styles.checkboxLabel} style={{ fontSize: 12 }}>
            <input
              type="checkbox"
              checked={includeEmulators}
              onChange={(e) => setIncludeEmulators(e.target.checked)}
            />
            Incluir atalhos de emuladores (--wrap-emulators)
          </label>

          <div className={styles.agentActions}>
            <Button
              tone="accent"
              disabled={busy || !sw?.installed || !sw.configExists}
              onClick={() =>
                void runOp(() => tauriClient.installSwitchAgentWrappers(includeEmulators))
              }
            >
              Ativar wrappers
            </Button>
            <Button
              disabled={busy || !sw?.installed}
              onClick={() => void runOp(() => tauriClient.removeSwitchAgentWrappers())}
            >
              Remover wrappers (--unwrap)
            </Button>
          </div>
        </Panel>

        <Panel className={styles.agentPanel}>
          <div className={styles.agentHeader}>
            <div className={styles.agentIdentity}>
              <h2 className={styles.sectionTitle}>
                Serviço em segundo plano (opcional · desativado por padrão)
              </h2>
              <p className={styles.sectionDescription}>
                O serviço <code>switch-sync-watch.service</code> (<code>systemd --user</code>{" "}
                executando <code>--watch</code>) monitora alterações remotas e locais
                automaticamente.
              </p>
            </div>
            <Tag tone={sw?.watchServiceActive ? "success" : "neutral"}>
              {sw?.watchServiceActive ? "Ativo (systemd --user)" : "Desligado (padrão)"}
            </Tag>
          </div>

          <div className={styles.agentActions}>
            {sw?.watchServiceActive ? (
              <Button
                disabled={busy}
                onClick={() =>
                  void runStatusOp(
                    () => tauriClient.setSwitchAgentWatchService(false),
                    "Serviço opcional switch-sync-watch.service parado e desativado.",
                  )
                }
              >
                Parar e desativar serviço
              </Button>
            ) : (
              <Button
                disabled={busy || !sw?.systemdAvailable || !sw.configExists}
                onClick={() =>
                  void runStatusOp(
                    () => tauriClient.setSwitchAgentWatchService(true),
                    "Serviço opcional switch-sync-watch.service ativado.",
                  )
                }
              >
                Ativar serviço em segundo plano
              </Button>
            )}
            {!sw?.systemdAvailable ? (
              <Tag tone="warning">systemd --user indisponível</Tag>
            ) : null}
          </div>
        </Panel>
      </div>
    </>
  );
}
