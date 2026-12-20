import { Fragment, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useOptionalToast } from "../../app/providers/Toast";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { SwitchAgentConfigInputDto } from "../../services/types";
import { SwitchConfigCard } from "./components/SwitchConfigCard";
import { SwitchProfilePicker } from "./components/SwitchProfilePicker";
import styles from "./SwitchSyncPage.module.css";

function normalizeBaseUrl(raw?: string | null): string {
  return (raw ?? "").trim().replace(/\/+$/, "").toLowerCase();
}

export function SwitchSyncPage() {
  const backend = useBackend();
  const toast = useOptionalToast();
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
          eyebrow="SINCRONIZAÇÃO"
          title="Nintendo Switch"
          subtitle="Sincronize saves entre seu Nintendo Switch e emuladores no PC, trocando de perfil quando quiser."
        />
        <div className={styles.content}>
          <Panel className={styles.agentPanel}>
            <div className={styles.agentHeader}>
              <div className={styles.agentIdentity}>
                <h2 className={styles.sectionTitle}>Nintendo Switch ↔ PC</h2>
                <p className={styles.sectionDescription}>
                  Disponível no aplicativo desktop: conecta aos saves do Switch, detecta emuladores
                  no PC (Eden, Sudachi, Citron, Yuzu) e permite trocar de perfil com um clique.
                </p>
              </div>
              <Tag tone="neutral">Modo preview</Tag>
            </div>
          </Panel>
        </div>
      </>
    );
  }

  const expectedUrl = backend.webdav
    ? `${normalizeBaseUrl(backend.webdav.baseUrl)}/jksv`
    : "";
  const currentUrl = normalizeBaseUrl(sw?.rcloneRemoteUrl);
  const urlMismatch = Boolean(
    expectedUrl && sw?.rcloneRemoteConfigured && currentUrl && currentUrl !== expectedUrl,
  );
  const needsConnectionFix = Boolean(!sw?.rcloneRemoteConfigured || urlMismatch);

  const runOp = async (fn: () => Promise<{ message: string | null }>) => {
    setBusy(true);
    setErrorMsg(null);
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

  const runStatusOp = async (fn: () => Promise<unknown>, successMsg: string) => {
    setBusy(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      await fn();
      setMessage(successMsg);
      toast.success(successMsg);
      await backend.refreshSwitchAgent();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleSaveConfig = async (cfg: SwitchAgentConfigInputDto) => {
    await runStatusOp(
      () => tauriClient.configureSwitchAgent(cfg),
      "Configurações salvas com sucesso!",
    );
  };

  const handleFixConnectionNow = () => {
    if (!sw) return;
    void runStatusOp(
      () =>
        tauriClient.configureSwitchAgent({
          jksvProfile: sw.jksvProfile,
          autoDiscoverRecomps: sw.autoDiscoverRecomps,
          wrapEmulators: sw.wrapEmulators,
          initialConflictPolicy: sw.initialConflictPolicy || "newest",
          emulatorSaveRoots: sw.emulatorSaveRoots.map((e) => ({
            name: e.name,
            rootDir: e.rootDir,
            processNames: e.processNames,
            createMissing: e.createMissing,
            enabled: e.enabled,
          })),
          games: sw.games
            .filter((g) => g.source === "manual")
            .map((g) => ({
              name: g.name,
              jksvFolder: g.jksvFolder,
              localDir: g.localDir,
              jksvProfile:
                g.profile && g.profile !== sw.jksvProfile ? g.profile : "",
            })),
          provisionRcloneRemote: true,
        }),
      "Conexão de arquivos atualizada! Clique em 'Procurar jogos'.",
    );
  };

  return (
    <>
      <PageHeader
        eyebrow="SINCRONIZAÇÃO"
        title="Nintendo Switch"
        subtitle="Sincronize saves entre seu Nintendo Switch e emuladores no PC, trocando de perfil quando quiser."
      />
      <div className={styles.content}>
        {needsConnectionFix ? (
          <Callout
            tone="warning"
            title={
              urlMismatch
                ? "Conexão de arquivos precisa ser atualizada"
                : "Conecte o servidor de arquivos para começar"
            }
            actions={
              backend.webdav ? (
                <Button tone="accent" disabled={busy} onClick={handleFixConnectionNow}>
                  Atualizar conexão agora
                </Button>
              ) : (
                <LinkButton to="/connect" tone="accent">
                  Ir para Conectar
                </LinkButton>
              )
            }
          >
            {urlMismatch
              ? "O endereço usado pelo Nintendo Switch neste PC está diferente do endereço salvo em Conectar."
              : backend.webdav
                ? "Clique ao lado para concluir a conexão automática usando os dados já salvos."
                : "Configure o Passo 2 em Conectar para habilitar o envio e download de saves."}
          </Callout>
        ) : null}

        <Panel className={styles.agentPanel}>
          <div className={styles.agentHeader}>
            <div className={styles.agentIdentity}>
              <h2 className={styles.sectionTitle}>Status da sincronização</h2>
              <p className={styles.sectionDescription}>
                {sw?.message ?? "Verificando configuração…"}
              </p>
            </div>
            <Tag tone={sw?.installed && !needsConnectionFix ? "success" : "warning"}>
              {sw?.installed && !needsConnectionFix ? "Pronto" : "Atenção"}
            </Tag>
          </div>

          {backend.activeProgress &&
          (backend.activeProgress.kind === "switch_agent_scan" ||
            backend.activeProgress.kind === "switch_agent_sync" ||
            backend.activeProgress.kind === "switch_agent_wrappers") ? (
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
              disabled={busy || !sw?.installed || !sw.rcloneRemoteConfigured || !sw.configExists}
              onClick={() => void runOp(() => tauriClient.runSwitchAgentScan())}
            >
              Procurar jogos
            </Button>
            <Button
              tone="accent"
              disabled={busy || !sw?.installed || !sw.rcloneRemoteConfigured || !sw.configExists}
              onClick={() => void runOp(() => tauriClient.runSwitchAgentSync())}
            >
              Sincronizar agora
            </Button>
            <Button disabled={busy} onClick={() => void backend.refreshSwitchAgent()}>
              Atualizar
            </Button>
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
            Seus jogos ({sw?.games.length ?? 0})
          </h2>
          {!sw || sw.games.length === 0 ? (
            <p className={styles.sectionDescription}>
              Nenhum jogo listado ainda. Adicione seu emulador acima e clique em{" "}
              <strong>Procurar jogos</strong>.
            </p>
          ) : (
            <div className={styles.table} role="table" aria-label="Jogos Nintendo Switch">
              <div className={styles.tableHeader} role="row">
                <span role="columnheader">JOGO</span>
                <span role="columnheader">PERFIL ATIVO</span>
                <span role="columnheader">PASTA NO PC</span>
                <span role="columnheader">AÇÕES</span>
              </div>
              {sw.games.map((row) => (
                <Fragment key={`${row.source}-${row.jksvFolder}-${row.name}`}>
                  <div className={styles.divider} aria-hidden="true" />
                  <div className={styles.tableRow} role="row">
                    <span className={styles.cellPrimary} role="cell">
                      {row.name}
                      <span className={styles.cellMeta}>{row.source}</span>
                    </span>
                    <span className={styles.cellPrimary} role="cell">
                      <Tag tone="neutral">{row.profile || "Mais recente"}</Tag>
                    </span>
                    <span className={styles.cellMono} role="cell">
                      {row.localDir}
                      <span className={styles.cellMeta}>
                        {row.exists ? "Acessível" : "Pasta ausente"}
                        {row.lastSyncAt ? ` · Última sincronização: ${row.lastSyncAt}` : ""}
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
                        disabled={busy}
                        onClick={() =>
                          setProfileOpenGame(
                            profileOpenGame === row.jksvFolder ? null : row.jksvFolder,
                          )
                        }
                      >
                        Trocar perfil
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
                        Enviar deste PC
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
                          ? `Substituir o save local de "${row.name}" pelo backup mais recente do Switch? (Um backup local será feito antes.)`
                          : `Substituir o backup na nuvem de "${row.name}" pelo save atual deste PC?`}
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
                        Confirmar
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
              Ver conflitos
            </LinkButton>
          </div>
        </Panel>

        <AdvancedDetails title="Detalhes técnicos e opções avançadas">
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
            {sw?.rcloneRemoteUrl ? (
              <Tag tone="neutral">{sw.rcloneRemoteUrl}</Tag>
            ) : null}
          </div>
          <p className={styles.sectionDescription}>
            Configuração: <code>{sw?.configPath ?? "—"}</code> · Versão:{" "}
            {sw?.agentVersion ? `v${sw.agentVersion}` : "—"}
          </p>
          {sw?.needsInstallOrUpdate ? (
            <div className={styles.agentActions}>
              <Button
                disabled={busy}
                onClick={() =>
                  void runStatusOp(
                    () => tauriClient.installSwitchAgentPersistent(),
                    "Agente instalado/atualizado em ~/.local/bin.",
                  )
                }
              >
                {sw.persistentInstalled
                  ? "Atualizar agente em ~/.local/bin"
                  : "Instalar agente em ~/.local/bin"}
              </Button>
            </div>
          ) : null}
          <label className={styles.checkboxLabel} style={{ fontSize: 12 }}>
            <input
              type="checkbox"
              checked={includeEmulators}
              onChange={(e) => setIncludeEmulators(e.target.checked)}
            />
            Incluir atalhos de emuladores ao ativar sincronização automática nos atalhos
          </label>
          <div className={styles.agentActions}>
            <Button
              disabled={busy || !sw?.installed || !sw.configExists}
              onClick={() =>
                void runOp(() => tauriClient.installSwitchAgentWrappers(includeEmulators))
              }
            >
              Ativar nos atalhos do menu
            </Button>
            <Button
              disabled={busy || !sw?.installed}
              onClick={() => void runOp(() => tauriClient.removeSwitchAgentWrappers())}
            >
              Remover dos atalhos
            </Button>
            {sw?.watchServiceActive ? (
              <Button
                disabled={busy}
                onClick={() =>
                  void runStatusOp(
                    () => tauriClient.setSwitchAgentWatchService(false),
                    "Monitoramento em segundo plano desativado.",
                  )
                }
              >
                Desativar serviço em segundo plano
              </Button>
            ) : (
              <Button
                disabled={busy || !sw?.systemdAvailable || !sw.configExists}
                onClick={() =>
                  void runStatusOp(
                    () => tauriClient.setSwitchAgentWatchService(true),
                    "Monitoramento em segundo plano ativado.",
                  )
                }
              >
                Ativar serviço em segundo plano (opcional)
              </Button>
            )}
          </div>
        </AdvancedDetails>
      </div>
    </>
  );
}
