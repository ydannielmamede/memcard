import { Fragment, useState } from "react";
import { useBackend, useOperationProgress } from "../../../app/providers/BackendContext";
import { useOptionalToast } from "../../../app/providers/Toast";
import { ActionIcon } from "../../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { ConfirmDialog } from "../../../components/ui/ConfirmDialog";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { formatDateTime } from "../../../services/formatters";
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
  const { activeProgress } = useOperationProgress();
  const toast = useOptionalToast();
  const [busy, setBusy] = useState(false);
  const [confirmAction, setConfirmAction] = useState<{
    game: string;
    kind: "pull" | "push";
  } | null>(null);
  const [profileOpenGame, setProfileOpenGame] = useState<string | null>(null);
  const [confirmWatchServiceOpen, setConfirmWatchServiceOpen] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const sw = backend.switchAgent;

  if (!backend.isTauri) {
    return (
      <Panel className={styles.agentPanel}>
        <div className={styles.agentHeader}>
          <div className={styles.agentIdentity}>
            <h2 className={styles.sectionTitle}>Nativos / Recompilados (Linux nativo)</h2>
            <p className={styles.sectionDescription}>
              Disponível no aplicativo desktop: detecta automaticamente jogos Linux nativos e
              recompilados (sem Proton nem prefixo Wine) nas pastas configuradas e bibliotecas
              locais, ativa wrappers no Menu e na Steam e permite trocar de perfil com um clique.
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
      "Preferências de Nativos / Recompilados salvas!",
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
      "Conexão de arquivos atualizada! Clique em 'Procurar Nativos / Recompilados'.",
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
            ? "O endereço usado pelos saves de Nativos / Recompilados neste PC está diferente do endereço salvo em Conectar."
            : backend.webdav
              ? "Clique ao lado para concluir a conexão automática usando os dados já salvos."
              : "Configure o Passo 2 em Conectar para habilitar o envio e download de saves."}
        </Callout>
      ) : null}

      <Panel className={styles.agentPanel}>
        <div className={styles.agentHeader}>
          <div className={styles.agentIdentity}>
            <h2 className={styles.sectionTitle}>Nativos / Recompilados neste PC</h2>
            <p className={styles.sectionDescription}>
              {sw?.message ?? "Verificando configuração…"}
            </p>
          </div>
          <Tag tone={sw?.installed && !needsConnectionFix ? "success" : "warning"}>
            {sw?.installed && !needsConnectionFix ? "Pronto" : "Atenção"}
          </Tag>
        </div>

        {activeProgress &&
        (activeProgress.kind === "switch_agent_scan" ||
          activeProgress.kind === "switch_agent_sync" ||
          activeProgress.kind === "switch_agent_wrappers") ? (
          <Callout tone="info" title="Em andamento">
            {activeProgress.stage}
            {activeProgress.message ? ` — ${activeProgress.message}` : ""}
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
            Procurar Nativos / Recompilados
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
          Seus Nativos / Recompilados ({sw?.games.length ?? 0})
        </h2>
        {!sw || sw.games.length === 0 ? (
          <p className={styles.sectionDescription}>
            Nenhum jogo nativo ou recompilado encontrado ainda. Clique em{" "}
            <strong>Procurar Nativos / Recompilados</strong> acima (ou adicione uma pasta
            manualmente nas preferências abaixo).
          </p>
        ) : (
          <div className={styles.table} role="table" aria-label="Nativos / Recompilados">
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
                      {row.lastSyncAt ? ` · Última sincronização em ${formatDateTime(row.lastSyncAt)}` : ""}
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
                      Baixar da nuvem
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
                        ? `Substituir o save local de "${row.name}" pelo backup mais recente da nuvem? (Um backup local será feito antes.)`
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
        <Callout tone="info" title="Execução nativa (sem Proton)">
          Jogos nativos e recompilados rodam diretamente no Linux, sem Proton nem prefixo Wine.
          Por compatibilidade com saves e perfis existentes no servidor, a sincronização usa a
          pasta <code>/jksv/</code> do WebDAV nos bastidores.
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
              onClick={() => setConfirmWatchServiceOpen(true)}
            >
              Ativar serviço em segundo plano (opcional)
            </Button>
          )}
          <ConfirmDialog
            open={confirmWatchServiceOpen}
            title="Ativar monitoramento em segundo plano?"
            description="O serviço opcional observa alterações nos saves de jogos nativos e recompilados mesmo com o app fechado."
            consequence="Pode consumir um pouco de CPU e disco em segundo plano."
            confirmLabel="Ativar serviço"
            tone="warning"
            busy={busy}
            onCancel={() => setConfirmWatchServiceOpen(false)}
            onConfirm={() => {
              setConfirmWatchServiceOpen(false);
              void runStatusOp(
                () => tauriClient.setSwitchAgentWatchService(true),
                "Monitoramento em segundo plano ativado.",
              );
            }}
          />
        </div>
      </AdvancedDetails>
    </>
  );
}
