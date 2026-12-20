import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button, LinkButton } from "../../components/ui/Button";
import { DataStateBanner, formatShortTimestamp } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { GameDetailDto } from "../../services/types";
import { GameCover } from "./components/GameCover";
import { VersionTimeline } from "./components/VersionTimeline";
import { findGameBySlug, GAMES_DIALOG_IDS } from "./mocks/catalog";
import styles from "./GameDetailPage.module.css";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  return `${mb.toFixed(2)} MB`;
}

/**
 * Detalhe do jogo. Frames Figma: 2:786, 2:3979, 2:4110, 2:4241.
 * Em runtime Tauri, exibe capa e banner reais do servidor, histórico completo,
 * favorito, retenção por jogo, pin/nota, download isolado, restore com CONFIRMAR e upload.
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
  const [editingNoteId, setEditingNoteId] = useState<number | null>(null);
  const [noteDraft, setNoteDraft] = useState("");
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

  const handleSaveNote = async (versionId: number) => {
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.updateVersionPin(versionId, true, noteDraft.trim());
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
      setEditingNoteId(null);
      setNoteDraft("");
      setFeedback("Nota salva e versão protegida.");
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
            <Panel className={styles.hero}>
              {detail.hasBanner ? (
                <div
                  aria-hidden="true"
                  style={{
                    position: "absolute",
                    inset: 0,
                    opacity: 0.16,
                    pointerEvents: "none",
                  }}
                >
                  <GameCover
                    gameId={detail.id}
                    name={detail.name}
                    platform={detail.platform}
                    kind="banner"
                    hasMedia={true}
                  />
                </div>
              ) : null}
              <div className={styles.heroRow} style={{ position: "relative", zIndex: 1 }}>
                <div className={styles.coverFrame} style={{ background: "var(--surface-panel)" }}>
                  <GameCover
                    gameId={detail.id}
                    name={detail.name}
                    platform={detail.platform}
                    kind="cover"
                    hasMedia={detail.hasCover ?? true}
                  />
                </div>
                <div className={styles.heroInfo}>
                  <p className={styles.gameEyebrow}>
                    {detail.platform}
                    {detail.core ? `  /  ${detail.core}` : ""}
                    {`  /  ID #${detail.id}`}
                  </p>
                  <h2 className={styles.versionsTitle}>
                    {detail.versions.length} versão(ões) preservada(s)
                  </h2>
                  <p className={styles.meta}>
                    {detail.versions[0]?.modifiedAt
                      ? `Última atualização em ${formatShortTimestamp(detail.versions[0].modifiedAt)}`
                      : "Sem registros de modificação"}
                    {"  ·  "}
                    {detail.retentionKeepOverride !== null
                      ? `Retenção personalizada: ${detail.retentionKeepOverride} versões`
                      : "Retenção padrão global"}
                  </p>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginTop: 4 }}>
                    <label style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      Retenção (1–500):
                      <input
                        type="number"
                        min={1}
                        max={500}
                        placeholder="global"
                        value={retentionInput}
                        disabled={!canWrite}
                        onChange={(e) => setRetentionInput(e.target.value)}
                        style={{
                          marginLeft: 6,
                          width: 84,
                          padding: "5px 8px",
                          borderRadius: 6,
                          border: "1px solid var(--border-default)",
                          background: "var(--surface-panel)",
                          color: "var(--text-primary)",
                        }}
                      />
                    </label>
                    <Button disabled={!canWrite} onClick={() => void handleSaveRetention()}>
                      Salvar retenção
                    </Button>
                  </div>
                </div>
              </div>
            </Panel>

            <Panel>
              <h2 className={styles.versionsTitle}>Linha do tempo ({detail.versions.length})</h2>
              {detail.versions.map((v) => (
                <div
                  key={v.id}
                  style={{
                    padding: "12px 0",
                    borderTop: "1px solid var(--border-default)",
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      flexWrap: "wrap",
                      justifyContent: "space-between",
                      gap: 10,
                      alignItems: "center",
                    }}
                  >
                    <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                      <div style={{ fontWeight: 600, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                        <span>
                          {v.pinned ? "📌 " : ""}
                          {v.filename}
                        </span>
                        <Tag tone={v.integrityStatus === "ok" ? "success" : "warning"}>
                          {v.integrityStatus}
                        </Tag>
                        <code style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                          {v.sha256.slice(0, 12)}
                        </code>
                      </div>
                      <div className={styles.meta}>
                        {v.device ?? "dispositivo desconhecido"} · {formatBytes(v.size)} ·{" "}
                        {formatShortTimestamp(v.modifiedAt) || "data indisponível"}
                        {v.note ? ` · "${v.note}"` : ""}
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <Button onClick={() => void handleDownload(v.id, v.sha256)}>Baixar</Button>
                      <Button disabled={!canWrite} onClick={() => void handleTogglePin(v.id, v.pinned)}>
                        {v.pinned ? "Desfixar" : "Fixar"}
                      </Button>
                      <Button
                        disabled={!canWrite}
                        onClick={() => {
                          setEditingNoteId(editingNoteId === v.id ? null : v.id);
                          setNoteDraft(v.note);
                        }}
                      >
                        Nota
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
                  {editingNoteId === v.id ? (
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <input
                        type="text"
                        placeholder="Ex.: antes do chefe final"
                        value={noteDraft}
                        onChange={(e) => setNoteDraft(e.target.value)}
                        style={{
                          flex: "1 1 240px",
                          padding: "6px 10px",
                          borderRadius: 6,
                          border: "1px solid var(--border-default)",
                          background: "var(--surface-panel)",
                          color: "var(--text-primary)",
                        }}
                      />
                      <Button tone="accent" onClick={() => void handleSaveNote(v.id)}>
                        Salvar nota
                      </Button>
                      <Button onClick={() => setEditingNoteId(null)}>Cancelar</Button>
                    </div>
                  ) : null}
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
                      border: "1px solid var(--border-default)",
                      background: "var(--surface-panel)",
                      color: "var(--text-primary)",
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
                    border: "1px solid var(--border-default)",
                    background: "var(--surface-panel)",
                    color: "var(--text-primary)",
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
                    border: "1px solid var(--border-default)",
                    background: "var(--surface-panel)",
                    color: "var(--text-primary)",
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
