import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button, LinkButton } from "../../components/ui/Button";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { GameDetailDto } from "../../services/types";
import { VersionTimeline } from "./components/VersionTimeline";
import { findGameBySlug, GAMES_DIALOG_IDS } from "./mocks/catalog";
import styles from "./GameDetailPage.module.css";

/**
 * Detalhe do jogo. Frames Figma: 2:786, 2:3979, 2:4110, 2:4241.
 * Em runtime Tauri, consulta `/api/v1/games/<id>/` e suporta favorito, retenção,
 * pin/nota, download isolado, restore com CONFIRMAR e upload manual.
 */
export function GameDetailPage({ readOnly = false }: { variant?: string; readOnly?: boolean }) {
  const { slug } = useParams<{ slug: string }>();
  const backend = useBackend();
  const { openDialog } = useDialog();

  const numericId = slug && /^\d+$/.test(slug) ? Number.parseInt(slug, 10) : null;
  const [detail, setDetail] = useState<GameDetailDto | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [retentionInput, setRetentionInput] = useState("");
  const [restoreVersionId, setRestoreVersionId] = useState<number | null>(null);
  const [confirmText, setConfirmText] = useState("");
  const [uploadTarget, setUploadTarget] = useState("");
  const [uploadLocalPath, setUploadLocalPath] = useState("");

  const loadDetail = useCallback(async () => {
    if (!backend.isTauri || !numericId) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.getGameDetail(numericId);
      setDetail(res);
      setRetentionInput(
        res.retentionKeepOverride !== null ? String(res.retentionKeepOverride) : "",
      );
      if (res.versions.length > 0 && !uploadTarget) {
        setUploadTarget(res.versions[0].relativePath);
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [backend.isTauri, numericId, uploadTarget]);

  useEffect(() => {
    if (backend.isTauri && numericId) {
      void loadDetail();
    }
  }, [backend.isTauri, numericId, loadDetail]);

  if (!backend.isTauri) {
    const game = findGameBySlug(slug);
    if (!game) {
      return (
        <>
          <PageHeader
            eyebrow="BIBLIOTECA  /  JOGOS"
            title="Jogo não encontrado"
            subtitle="O endereço solicitado não corresponde a nenhum jogo catalogado."
          />
          <div className={styles.content}>
            <div className={styles.actions}>
              <LinkButton to="/games">← Voltar aos jogos</LinkButton>
            </div>
            <Panel>
              <h2 className={styles.notFoundTitle}>Entrada inexistente no catálogo</h2>
              <p className={styles.notFoundBody}>
                Não encontramos saves catalogados para o identificador &ldquo;{slug ?? ""}&rdquo;. Retorne ao
                catálogo para consultar um dos jogos disponíveis.
              </p>
            </Panel>
          </div>
        </>
      );
    }

    const metaLine = game.slotLabel
      ? `${game.platformsLabel}   /   ${game.slotLabel}   /   ${game.lastActivityDetail}`
      : `${game.platformsLabel}  /  ${game.lastActivityDetail}`;

    return (
      <>
        <PageHeader
          eyebrow="BIBLIOTECA  /  JOGOS"
          title={game.title}
          subtitle="Consultar o histórico não inicia o jogo nem altera seus arquivos."
        />
        <div className={styles.content}>
          <div className={styles.actions}>
            <LinkButton to="/games">← Voltar aos jogos</LinkButton>
            <Tag tone="neutral">No servidor</Tag>
          </div>
          <Panel className={styles.hero}>
            <div className={styles.heroRow}>
              <div
                className={styles.coverFrame}
                style={game.coverBg ? { background: game.coverBg } : undefined}
              >
                <img className={styles.cover} src={game.cover} alt={`Capa de ${game.title}`} />
              </div>
              <div className={styles.heroInfo}>
                <p className={styles.gameEyebrow}>{game.eyebrow}</p>
                <h2 className={styles.versionsTitle}>{game.versionsDetailTitle}</h2>
                <p className={styles.meta}>{metaLine}</p>
                <span className={styles.infoPill}>ⓘ Consulta sem alterações</span>
              </div>
            </div>
          </Panel>
          <VersionTimeline
            entries={game.history}
            onPinClick={() =>
              openDialog(readOnly ? GAMES_DIALOG_IDS.restrictedAction : GAMES_DIALOG_IDS.pinVersion)
            }
          />
        </div>
      </>
    );
  }

  const canWrite = !backend.isReadOnlySession && !readOnly;
  const canRestore = canWrite && backend.allowRestore;

  const handleActionError = (err: unknown) => {
    const normalized = normalizeCommandError(err);
    setErrorMsg(normalized.message);
    const dialogId = mapErrorCodeToDialogId(normalized.code);
    if (dialogId) openDialog(dialogId);
  };

  const handleToggleFavorite = async () => {
    if (!detail) return;
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.toggleGameFavorite(detail.id, !detail.isFavorite);
      setDetail({ ...detail, isFavorite: res.isFavorite });
      setFeedback(res.isFavorite ? "Marcado como favorito." : "Removido dos favoritos.");
    } catch (err) {
      handleActionError(err);
    }
  };

  const handleSaveRetention = async () => {
    if (!detail) return;
    setErrorMsg(null);
    setFeedback(null);
    const trimmed = retentionInput.trim();
    const parsed = trimmed === "" ? null : Number.parseInt(trimmed, 10);
    if (parsed !== null && (Number.isNaN(parsed) || parsed < 1 || parsed > 500)) {
      setErrorMsg("Informe um inteiro entre 1 e 500 ou deixe em branco.");
      return;
    }
    try {
      const res = await tauriClient.setGameRetention(detail.id, parsed);
      setDetail({ ...detail, retentionKeepOverride: res.retentionKeepOverride });
      setFeedback(
        res.retentionKeepOverride !== null
          ? `Retenção personalizada salva (${res.retentionKeepOverride} versões).`
          : "Retenção voltou ao padrão global do servidor.",
      );
    } catch (err) {
      handleActionError(err);
    }
  };

  const handleTogglePin = async (versionId: number, currentPinned: boolean) => {
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.updateVersionPin(versionId, !currentPinned);
      setDetail((prev) =>
        prev
          ? {
              ...prev,
              versions: prev.versions.map((v) =>
                v.id === versionId ? { ...v, pinned: res.pinned, note: res.note } : v,
              ),
            }
          : prev,
      );
      setFeedback(res.pinned ? "Versão fixada." : "Versão desfixada.");
    } catch (err) {
      handleActionError(err);
    }
  };

  const handleDownload = async (versionId: number, sha256: string) => {
    if (!detail) return;
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.downloadVersion(versionId, detail.name, sha256);
      setFeedback(
        `Versão baixada em ${res.destinationPath} (${res.verified ? "SHA-256 verificado" : "ok"}).`,
      );
    } catch (err) {
      handleActionError(err);
    }
  };

  const handleRestoreConfirm = async () => {
    if (!restoreVersionId) return;
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.restoreVersion(restoreVersionId, confirmText.trim());
      setRestoreVersionId(null);
      setConfirmText("");
      setFeedback(`Versão ${res.shortHash} restaurada para ${res.restoredPath}.`);
      await loadDetail();
    } catch (err) {
      handleActionError(err);
    }
  };

  const handleUpload = async () => {
    if (!detail || !uploadTarget.trim() || !uploadLocalPath.trim()) return;
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.uploadGameSave(
        detail.id,
        uploadTarget.trim(),
        uploadLocalPath.trim(),
        false,
      );
      setUploadLocalPath("");
      setFeedback(`Save enviado para ${res.targetPath} (integridade: ${res.integrityStatus}).`);
      await loadDetail();
    } catch (err) {
      handleActionError(err);
    }
  };

  if (!numericId) {
    return (
      <>
        <PageHeader
          eyebrow="BIBLIOTECA  /  JOGOS"
          title="ID de jogo inválido"
          subtitle="A API v1 identifica jogos por ID numérico."
        />
        <div className={styles.content}>
          <LinkButton to="/games">← Voltar aos jogos</LinkButton>
        </div>
      </>
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="BIBLIOTECA  /  JOGOS"
        title={detail?.name ?? `Jogo #${numericId}`}
        subtitle="Histórico real de versões no servidor MemCard."
      />
      <div className={styles.content}>
        <div className={styles.actions}>
          <LinkButton to="/games">← Voltar aos jogos</LinkButton>
          {detail ? (
            <Button disabled={!canWrite} onClick={() => void handleToggleFavorite()}>
              {detail.isFavorite ? "★ Remover favorito" : "☆ Favoritar"}
            </Button>
          ) : null}
          {!canWrite ? <Tag tone="warning">Somente leitura</Tag> : null}
        </div>

        <DataStateBanner
          loading={loading}
          error={errorMsg}
          fromCache={Boolean(detail?.fromCache)}
          fetchedAt={detail?.fetchedAt ?? null}
          onRefresh={() => void loadDetail()}
        />

        {feedback ? (
          <Panel>
            <p role="status">{feedback}</p>
          </Panel>
        ) : null}

        {detail ? (
          <>
            <Panel>
              <p className={styles.gameEyebrow}>
                {detail.platform}
                {detail.core ? ` · ${detail.core}` : ""} · ID #{detail.id}
              </p>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", marginTop: 10 }}>
                <label style={{ fontSize: 13 }}>
                  Retenção personalizada (1–500, vazio = global):
                  <input
                    type="number"
                    min={1}
                    max={500}
                    value={retentionInput}
                    disabled={!canWrite}
                    onChange={(e) => setRetentionInput(e.target.value)}
                    style={{
                      marginLeft: 8,
                      width: 90,
                      padding: "6px 8px",
                      borderRadius: 6,
                      border: "1px solid var(--border)",
                      background: "var(--bg)",
                      color: "var(--text)",
                    }}
                  />
                </label>
                <Button disabled={!canWrite} onClick={() => void handleSaveRetention()}>
                  Salvar retenção
                </Button>
              </div>
            </Panel>

            <Panel>
              <h2 className={styles.versionsTitle}>Versões ({detail.versions.length})</h2>
              {detail.versions.map((v) => (
                <div
                  key={v.id}
                  style={{
                    padding: "12px 0",
                    borderTop: "1px solid var(--border)",
                    display: "flex",
                    flexWrap: "wrap",
                    justifyContent: "space-between",
                    gap: 10,
                    alignItems: "center",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>
                      {v.pinned ? "📌 " : ""}
                      {v.filename} ({v.sha256.slice(0, 12)})
                    </div>
                    <div className={styles.meta}>
                      {v.relativePath} · {v.size} bytes · {v.device ?? "dispositivo desconhecido"} ·{" "}
                      integridade: {v.integrityStatus}
                      {v.note ? ` · "${v.note}"` : ""}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <Button onClick={() => void handleDownload(v.id, v.sha256)}>Baixar</Button>
                    <Button disabled={!canWrite} onClick={() => void handleTogglePin(v.id, v.pinned)}>
                      {v.pinned ? "Desfixar" : "Fixar"}
                    </Button>
                    <Button
                      tone="accent"
                      disabled={!canRestore}
                      onClick={() => {
                        setRestoreVersionId(v.id);
                        setConfirmText("");
                      }}
                    >
                      Restaurar
                    </Button>
                  </div>
                </div>
              ))}
            </Panel>

            {restoreVersionId ? (
              <Panel>
                <h3>Confirmar restauração da versão #{restoreVersionId}</h3>
                <p className={styles.meta}>
                  Digite <code>CONFIRMAR</code> para substituir o save ativo no servidor.
                </p>
                <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
                  <input
                    type="text"
                    placeholder="CONFIRMAR"
                    value={confirmText}
                    onChange={(e) => setConfirmText(e.target.value)}
                    style={{
                      padding: "6px 10px",
                      borderRadius: 6,
                      border: "1px solid var(--border)",
                      background: "var(--bg)",
                      color: "var(--text)",
                    }}
                  />
                  <Button
                    tone="accent"
                    disabled={confirmText.trim().toUpperCase() !== "CONFIRMAR"}
                    onClick={() => void handleRestoreConfirm()}
                  >
                    Aplicar restauração
                  </Button>
                  <Button onClick={() => setRestoreVersionId(null)}>Cancelar</Button>
                </div>
              </Panel>
            ) : null}

            <Panel>
              <h3>Enviar save manual (API v1)</h3>
              <p className={styles.meta}>
                {canRestore
                  ? "Envie um arquivo de um diretório autorizado (RetroArch ou Downloads/MemCard)."
                  : "Upload direto bloqueado: requer escopo write/admin e ALLOW_RESTORE=True no servidor."}
              </p>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
                <input
                  type="text"
                  placeholder="Caminho relativo no servidor"
                  value={uploadTarget}
                  disabled={!canRestore}
                  onChange={(e) => setUploadTarget(e.target.value)}
                  style={{
                    flex: "1 1 220px",
                    padding: "8px 10px",
                    borderRadius: 6,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    color: "var(--text)",
                  }}
                />
                <input
                  type="text"
                  placeholder="Caminho local autorizado"
                  value={uploadLocalPath}
                  disabled={!canRestore}
                  onChange={(e) => setUploadLocalPath(e.target.value)}
                  style={{
                    flex: "1 1 220px",
                    padding: "8px 10px",
                    borderRadius: 6,
                    border: "1px solid var(--border)",
                    background: "var(--bg)",
                    color: "var(--text)",
                  }}
                />
                <Button
                  tone="accent"
                  disabled={!canRestore || !uploadTarget.trim() || !uploadLocalPath.trim()}
                  onClick={() => void handleUpload()}
                >
                  Enviar save
                </Button>
              </div>
            </Panel>
          </>
        ) : null}
      </div>
    </>
  );
}
