import { Fragment, useState } from "react";
import { useBackend } from "../../../app/providers/BackendContext";
import { useOptionalToast } from "../../../app/providers/Toast";
import { ActionIcon } from "../../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../../services/tauriClient";
import type { SwitchAgentConfigInputDto } from "../../../services/types";
import { SwitchConfigCard } from "../../switch-sync/components/SwitchConfigCard";
import { SwitchProfilePicker } from "../../switch-sync/components/SwitchProfilePicker";
import styles from "../../switch-sync/SwitchSyncPage.module.css";

function normalizeBaseUrl(raw?: string | null): string {
  return (raw ?? "").trim().replace(/\/+$/, "").toLowerCase();
}

export function SwitchRecompsPanel() {
  const backend = useBackend();
  const toast = useOptionalToast();
  const [busy, setBusy] = useState(false);
  const [confirmAction, setConfirmAction] = useState<{
    game: string;
    kind: "pull" | "push";
  } | null>(null);
  const [profileOpenGame, setProfileOpenGame] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const sw = backend.switchAgent;

  if (!backend.isTauri) {
    return (
      <Panel className={styles.agentPanel}>
        <div className={styles.agentHeader}>
          <div className={styles.agentIdentity}>
            <h2 className={styles.sectionTitle}>Switch Recomps (Nativos no PC)</h2>
            <p className={styles.sectionDescription}>
              Disponível no aplicativo desktop: detecta automaticamente versões recompiladas
              (Super Odyssey, SuperWonders, LAS Recomp, Metroid Dread, TOTK) nas pastas configuradas
              e bibliotecas locais,
              ativa wrappers no Menu e na Steam e permite trocar de perfil com um clique.
            </p>
          </div>
          <Tag tone="neutral">Modo preview</Tag>
        </div>
      </Panel>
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
      "Preferências de Switch Recomps salvas!",
    );
  };

  const handleFixConnectionNow = () => {
    if (!sw) return;
    void runStatusOp(
      () =>
        tauriClient.configureSwitchAgent({
          jksvProfile: sw.jksvProfile,
          autoDiscoverRecomps: true,
          wrapEmulators: false,
          initialConflictPolicy: sw.initialConflictPolicy || "newest",
          emulatorSaveRoots: [],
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
      "Conexão de arquivos atualizada! Clique em 'Procurar Recomps'.",
    );
  };

  return (
    <>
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
                <ActionIcon name="plug" />
                Atualizar conexão agora
              </Button>
            ) : (
              <LinkButton to="/connect" tone="accent">
                <ActionIcon name="plug" />
                Ir para Conectar
              </LinkButton>
            )
          }
        >
          {urlMismatch
            ? "O endereço usado pelos saves de Switch neste PC está diferente do endereço salvo em Conectar."
            : backend.webdav
              ? "Clique ao lado para concluir a conexão automática usando os dados já salvos."
              : "Configure o Passo 2 em Conectar para habilitar o envio e download de saves."}
        </Callout>
      ) : null}

      <Panel className={styles.agentPanel}>
        <div className={styles.agentHeader}>
          <div className={styles.agentIdentity}>
            <h2 className={styles.sectionTitle}>Switch Recomps neste PC</h2>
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
            tone="accent"
            disabled={busy || !sw?.installed || !sw.rcloneRemoteConfigured}
            onClick={() => void runOp(() => tauriClient.runSwitchAgentScan())}
          >
            <ActionIcon name="search" />
            Procurar Recomps
          </Button>
          <Button
            disabled={busy || !sw?.installed || !sw.configExists}
            onClick={() => void runOp(() => tauriClient.installSwitchAgentWrappers(false))}
          >
            <ActionIcon name="zap" />
            Ativar nos atalhos (Menu + Steam)
          </Button>
          <Button
            disabled={busy || !sw?.installed || !sw.rcloneRemoteConfigured || !sw.configExists}
            onClick={() => void runOp(() => tauriClient.runSwitchAgentSync())}
          >
            <ActionIcon name="sync" />
            Sincronizar todos
          </Button>
          <LinkButton to="/steam-srm">
            <ActionIcon name="gamepad" />
            Importar na Steam (SRM)
          </LinkButton>
          <Button
            disabled={busy || !sw?.installed}
            onClick={() => void runOp(() => tauriClient.removeSwitchAgentWrappers())}
          >
            <ActionIcon name="unlink" />
            Remover dos atalhos
          </Button>
          <Button disabled={busy} onClick={() => void backend.refreshSwitchAgent()}>
            <ActionIcon name="refresh" />
            Atualizar
          </Button>
        </div>
      </Panel>

      <Panel className={styles.listPanel}>
        <h2 className={styles.sectionTitle}>
          Seus Switch Recomps ({sw?.games.length ?? 0})
        </h2>
        {!sw || sw.games.length === 0 ? (
          <p className={styles.sectionDescription}>
            Nenhum recomp encontrado ainda. Clique em <strong>Procurar Recomps</strong> acima (ou
            adicione uma pasta manualmente nas preferências abaixo).
          </p>
        ) : (
          <div className={styles.table} role="table" aria-label="Switch Recomps">
            <div className={styles.tableHeader} role="row">
              <span role="columnheader">JOGO</span>
              <span role="columnheader">PERFIL ATIVO</span>
              <span role="columnheader">PASTA DO SAVE NO PC</span>
              <span role="columnheader">AÇÕES</span>
            </div>
            {sw.games.map((row) => (
              <Fragment key={`${row.source}-${row.jksvFolder}-${row.name}`}>
                <div className={styles.divider} aria-hidden="true" />
                <div className={styles.tableRow} role="row">
                  <span className={styles.cellPrimary} role="cell">
                    {row.name}
                    <span className={styles.cellMeta}>
                      {row.source === "manual" ? "Manual" : "Auto-detectado"}
                    </span>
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
                      <ActionIcon name="sync" />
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
                      <ActionIcon name="user" />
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
                      <ActionIcon name="download" />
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
                      <ActionIcon name="upload" />
                      Enviar do PC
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
                      <ActionIcon name="check" />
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
            <ActionIcon name="alert" />
            Ver conflitos
          </LinkButton>
        </div>
      </Panel>

      <SwitchConfigCard
        status={sw}
        webdav={backend.webdav}
        busy={busy}
        onSave={handleSaveConfig}
      />

      <AdvancedDetails title="Detalhes técnicos e serviço em segundo plano">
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
          {sw?.rcloneRemoteUrl ? <Tag tone="neutral">{sw.rcloneRemoteUrl}</Tag> : null}
        </div>
        <p className={styles.sectionDescription}>
          Configuração: <code>{sw?.configPath ?? "—"}</code> · Versão:{" "}
          {sw?.agentVersion ? `v${sw.agentVersion}` : "—"}
        </p>
        <Callout tone="info" title="Limites manuais do JKSV no console">
          O MemCard nunca acessa saves protegidos nem o Nintendo Switch Online. No console Switch,
          a exportação e importação continuam manuais pelo app JKSV em caminhos suportados.
        </Callout>
        <div className={styles.agentActions}>
          {sw?.watcherStatus ? (
            <>
              <Tag tone={sw.watcherStatus.paused ? "warning" : "neutral"}>
                Estado: {sw.watcherStatus.state} · fila: {sw.watcherStatus.queueLen}
              </Tag>
              <Button
                disabled={busy}
                onClick={() =>
                  void runStatusOp(
                    async () => {
                      await tauriClient.setSwitchWatcherControls({
                        paused: !sw.watcherStatus?.paused,
                        pauseMinutes: sw.watcherStatus?.paused ? null : 15,
                        pauseDuringGameplay: sw.watcherStatus?.pauseDuringGameplay ?? true,
                        syncOnGameClose: sw.watcherStatus?.syncOnGameClose ?? true,
                      });
                      return (await backend.refreshSwitchAgent())!;
                    },
                    sw.watcherStatus?.paused ? "Watcher retomado." : "Watcher pausado por 15 min.",
                  )
                }
              >
                {sw.watcherStatus.paused ? "Retomar watcher" : "Pausar por 15 min"}
              </Button>
            </>
          ) : null}
          {sw?.needsInstallOrUpdate ? (
            <Button
              disabled={busy}
              onClick={() =>
                void runStatusOp(
                  () => tauriClient.installSwitchAgentPersistent(),
                  "Agente atualizado em ~/.local/bin.",
                )
              }
            >
              <ActionIcon name="download" />
              {sw.persistentInstalled
                ? "Atualizar agente em ~/.local/bin"
                : "Instalar agente em ~/.local/bin"}
            </Button>
          ) : null}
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
              onClick={() => {
                if (
                  window.confirm(
                    "O watcher contínuo é opcional e pode usar CPU/I/O em segundo plano. Deseja ativá-lo agora?",
                  )
                ) {
                  void runStatusOp(
                    () => tauriClient.setSwitchAgentWatchService(true),
                    "Monitoramento em segundo plano ativado.",
                  );
                }
              }}
            >
              Ativar serviço em segundo plano (opcional)
            </Button>
          )}
        </div>
      </AdvancedDetails>
    </>
  );
}
