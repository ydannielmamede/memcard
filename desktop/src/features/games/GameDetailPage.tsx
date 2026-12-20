import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { DataStateBanner, formatShortTimestamp } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { GameDetailDto } from "../../services/types";
import { GameCover, invalidateGameMedia } from "./components/GameCover";
import { SwitchProfilePicker } from "../switch-sync/components/SwitchProfilePicker";
import {
  extractJksvFolderFromVersions,
  extractJksvProfilesFromVersions,
} from "../switch-sync/jksvProfiles";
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
  const toast = useOptionalToast();

  const numericId = slug && /^\d+$/.test(slug) ? Number.parseInt(slug, 10) : null;
  const [detail, setDetail] = useState<GameDetailDto | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [retentionInput, setRetentionInput] = useState("");
  const [editingNoteId, setEditingNoteId] = useState<number | null>(null);
  const [noteDraft, setNoteDraft] = useState("");
  const [restoreVersionId, setRestoreVersionId] = useState<number | null>(null);
  const [restoreBusy, setRestoreBusy] = useState(false);
  const [applyToPcAfterRestore, setApplyToPcAfterRestore] = useState(true);
  const [confirmLocalPull, setConfirmLocalPull] = useState(false);
  const [pullBusy, setPullBusy] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [uploadTarget, setUploadTarget] = useState("");
  const [uploadLocalPath, setUploadLocalPath] = useState("");
  const [coverRev, setCoverRev] = useState(0);
  const [bannerRev, setBannerRev] = useState(0);
  const [mediaBusy, setMediaBusy] = useState<"cover" | "banner" | null>(null);
  const autoFetchedRef = useRef<Set<string>>(new Set());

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
  const matchedPcGame = detail
    ? (backend.pcAgent?.games.find(
        (g) => g.name.trim().toLowerCase() === detail.name.trim().toLowerCase(),
      ) ?? null)
    : null;
  const isPcGame = Boolean(
    detail && (matchedPcGame || detail.platform.trim().toLowerCase() === "pc"),
  );
  const canForcePullLocal = Boolean(isPcGame && backend.pcAgent?.installed);
  const localPcGameName = matchedPcGame?.name ?? detail?.name ?? "";

  const versionJksvFolder = detail ? extractJksvFolderFromVersions(detail.versions) : null;
  const matchedSwitchGame = detail
    ? (backend.switchAgent?.games.find((g) => {
        const nameLow = detail.name.trim().toLowerCase();
        const folderLow = versionJksvFolder?.toLowerCase() ?? "";
        return (
          (folderLow && g.jksvFolder.trim().toLowerCase() === folderLow) ||
          g.name.trim().toLowerCase() === nameLow ||
          g.jksvFolder.trim().toLowerCase() === nameLow
        );
      }) ?? null)
    : null;
  const jksvFolder = versionJksvFolder ?? matchedSwitchGame?.jksvFolder ?? null;
  const jksvVersionProfiles = detail ? extractJksvProfilesFromVersions(detail.versions) : [];

  const fetchMediaFromSgdb = useCallback(
    async (gameId: number, kind: "cover" | "banner", force: boolean) => {
      if (!backend.isTauri) return;
      if (force) setMediaBusy(kind);
      if (force) {
        setErrorMsg(null);
        setFeedback(null);
      }
      try {
        const res = await tauriClient.fetchGameMediaFromSgdb(gameId, kind, force);
        if (res.hasMedia) {
          invalidateGameMedia(gameId, kind);
          if (kind === "cover") setCoverRev((n) => n + 1);
          else setBannerRev((n) => n + 1);
        }
        setDetail((prev) =>
          prev && prev.id === gameId
            ? kind === "cover"
              ? { ...prev, hasCover: res.hasMedia, coverChecked: true }
              : { ...prev, hasBanner: res.hasMedia, bannerChecked: true }
            : prev,
        );
        if (force) {
          setFeedback(
            res.hasMedia
              ? res.updated
                ? kind === "cover"
                  ? "Capa atualizada via SteamGridDB."
                  : "Banner atualizado via SteamGridDB."
                : kind === "cover"
                  ? "Capa carregada do servidor."
                  : "Banner carregado do servidor."
              : kind === "cover"
                ? "Nenhuma capa encontrada no SteamGridDB para este jogo."
                : "Nenhum banner encontrado no SteamGridDB para este jogo.",
          );
        }
      } catch (err) {
        if (force) {
          const normalized = normalizeCommandError(err);
          setErrorMsg(normalized.message);
          const dialogId = mapErrorCodeToDialogId(normalized.code);
          if (dialogId) openDialog(dialogId);
        }
      } finally {
        if (force) setMediaBusy(null);
      }
    },
    [backend.isTauri, openDialog],
  );

  // Busca automática (única vez) de capa/banner pendentes no SteamGridDB quando configurado.
  useEffect(() => {
    if (!backend.isTauri || !detail || !detail.steamgriddbConfigured || !canWrite) return;
    if (!detail.hasBanner && !detail.bannerChecked) {
      const key = `banner:${detail.id}`;
      if (!autoFetchedRef.current.has(key)) {
        autoFetchedRef.current.add(key);
        void fetchMediaFromSgdb(detail.id, "banner", false);
      }
    }
    if (!detail.hasCover && !detail.coverChecked) {
      const key = `cover:${detail.id}`;
      if (!autoFetchedRef.current.has(key)) {
        autoFetchedRef.current.add(key);
        void fetchMediaFromSgdb(detail.id, "cover", false);
      }
    }
  }, [backend.isTauri, canWrite, detail, fetchMediaFromSgdb]);

  const handleActionError = (err: unknown) => {
    const normalized = normalizeCommandError(err);
    setErrorMsg(normalized.message);
    toast.error(normalized.message);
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
      const msg = res.isFavorite ? "Marcado como favorito." : "Removido dos favoritos.";
      setFeedback(msg);
      toast.success(msg);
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

  const handleForcePullLocal = async () => {
    if (!canForcePullLocal || !localPcGameName) return;
    setPullBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const pullOp = await tauriClient.forcePullPcGame(localPcGameName);
      const pullDetail = pullOp?.message?.trim();
      setConfirmLocalPull(false);
      setFeedback(
        pullDetail
          ? `Save ativo de "${localPcGameName}" carregado do servidor neste PC (${pullDetail}) — já pode abrir o jogo!`
          : `Save ativo de "${localPcGameName}" carregado do servidor neste PC — já pode abrir o jogo!`,
      );
      toast.success(`Save de "${localPcGameName}" pronto neste PC!`);
      await backend.refreshPcAgent();
      if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      setPullBusy(false);
    }
  };

  const handleRestoreConfirm = async () => {
    if (!restoreVersionId) return;
    setRestoreBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.restoreVersion(restoreVersionId, confirmText.trim());
      setRestoreVersionId(null);
      setConfirmText("");
      if (applyToPcAfterRestore && canForcePullLocal && localPcGameName) {
        try {
          const restoredBase = res.restoredPath.split("/").pop() ?? "";
          const archiveName = restoredBase.toLowerCase().endsWith(".zip")
            ? restoredBase
            : undefined;
          const pullOp = await tauriClient.forcePullPcGame(localPcGameName, archiveName);
          const pullDetail = pullOp?.message?.trim();
          setFeedback(
            pullDetail
              ? `Versão ${res.shortHash} restaurada no servidor (${res.restoredPath}) e carregada neste PC (${pullDetail}) — já pode abrir o jogo!`
              : `Versão ${res.shortHash} restaurada no servidor (${res.restoredPath}) e carregada neste PC — já pode abrir o jogo!`,
          );
          toast.success("Save restaurado e aplicado neste PC!");
          await backend.refreshPcAgent();
        } catch (pullErr) {
          const pullMsg = normalizeCommandError(pullErr).message;
          setFeedback(
            `Versão ${res.shortHash} restaurada no servidor (${res.restoredPath}), mas não foi possível aplicar automaticamente neste PC.`,
          );
          setErrorMsg(pullMsg);
          toast.warning("Restaurado no servidor, mas falhou ao aplicar neste PC.");
        }
      } else {
        setFeedback(
          `Versão ${res.shortHash} restaurada no servidor (${res.restoredPath}). Para aplicar no PC, clique em "Carregar neste PC" ou sincronize em Jogos de PC.`,
        );
        toast.success(`Versão ${res.shortHash} restaurada no servidor!`);
      }
      await loadDetail();
      if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    } catch (err) {
      handleActionError(err);
      if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    } finally {
      setRestoreBusy(false);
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
    <div className={styles.content}>
      <section className={styles.steamHero}>
        {detail?.hasBanner ? (
          <div className={styles.steamHeroBanner} aria-hidden="true">
            <GameCover
              gameId={detail.id}
              name={detail.name}
              platform={detail.platform}
              kind="banner"
              fit="cover"
              hasMedia={true}
              refreshKey={bannerRev}
            />
          </div>
        ) : null}
        <div className={styles.steamHeroScrim} aria-hidden="true" />

        <div className={styles.steamHeroInner}>
          <div className={styles.steamHeroTopBar}>
            <p className={styles.steamHeroEyebrow}>BIBLIOTECA  /  JOGOS</p>
            <div className={styles.actions} style={{ flexWrap: "wrap" }}>
              <LinkButton to="/games">← Voltar aos jogos</LinkButton>
              {detail ? (
                <Button disabled={!canWrite} onClick={() => void handleToggleFavorite()}>
                  {detail.isFavorite ? "★ Remover favorito" : "☆ Favoritar"}
                </Button>
              ) : null}
              {detail?.steamgriddbConfigured && canWrite ? (
                <>
                  <Button
                    disabled={mediaBusy !== null}
                    onClick={() => void fetchMediaFromSgdb(detail.id, "cover", true)}
                  >
                    {mediaBusy === "cover"
                      ? "Buscando capa..."
                      : detail.hasCover
                        ? "Atualizar capa"
                        : "Buscar capa"}
                  </Button>
                  <Button
                    disabled={mediaBusy !== null}
                    onClick={() => void fetchMediaFromSgdb(detail.id, "banner", true)}
                  >
                    {mediaBusy === "banner"
                      ? "Buscando banner..."
                      : detail.hasBanner
                        ? "Atualizar banner"
                        : "Buscar banner"}
                  </Button>
                </>
              ) : null}
              <Button disabled={loading} onClick={() => void loadDetail()}>
                {loading ? "Atualizando..." : "Atualizar"}
              </Button>
              {canForcePullLocal ? (
                <Button
                  disabled={pullBusy || restoreBusy}
                  onClick={() => setConfirmLocalPull((v) => !v)}
                >
                  Carregar neste PC
                </Button>
              ) : null}
              {!canWrite ? <Tag tone="warning">Somente leitura</Tag> : null}
            </div>
          </div>

          <div className={styles.steamHeroMain}>
            <div className={styles.liveCoverFrame}>
              <GameCover
                gameId={detail?.id ?? numericId}
                name={detail?.name ?? `Jogo #${numericId}`}
                platform={detail?.platform}
                kind="cover"
                fit="contain"
                hasMedia={detail ? (detail.hasCover ?? true) : false}
                refreshKey={coverRev}
              />
            </div>

            <div className={styles.heroInfo}>
              <h1 className={styles.steamHeroTitle}>{detail?.name ?? `Jogo #${numericId}`}</h1>
              <div className={styles.steamHeroMeta}>
                {detail ? (
                  <>
                    <Tag tone="selection">{detail.platform}</Tag>
                    {detail.core ? <Tag tone="neutral">{detail.core}</Tag> : null}
                    <Tag tone="neutral">{`ID #${detail.id}`}</Tag>
                    <Tag tone="neutral">{`${detail.versions.length} versão(ões)`}</Tag>
                  </>
                ) : (
                  <p className={styles.steamHeroSubtitle}>
                    Carregando histórico real de versões no servidor MemCard...
                  </p>
                )}
              </div>
              {detail ? (
                <>
                  <p className={styles.meta}>
                    {detail.versions[0]?.modifiedAt
                      ? `Última atualização em ${formatShortTimestamp(detail.versions[0].modifiedAt)}`
                      : "Sem registros de modificação"}
                    {"  ·  "}
                    {detail.retentionKeepOverride !== null
                      ? `Retenção personalizada: ${detail.retentionKeepOverride} versões`
                      : "Retenção padrão global"}
                    {detail.fetchedAt ? `  ·  Sincronizado em ${formatShortTimestamp(detail.fetchedAt)}` : ""}
                  </p>
                  <div className={styles.steamHeroControls}>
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
                        className={styles.retentionInput}
                      />
                    </label>
                    <Button disabled={!canWrite} onClick={() => void handleSaveRetention()}>
                      Salvar retenção
                    </Button>
                  </div>
                </>
              ) : null}
            </div>
          </div>
        </div>
      </section>

      {confirmLocalPull && canForcePullLocal ? (
        <Panel>
          <h3 style={{ fontSize: 14, fontWeight: 600, color: "var(--text-primary)" }}>
            Carregar save do servidor neste PC
          </h3>
          <p className={styles.meta} style={{ marginTop: 4 }}>
            Substituir o save local de &ldquo;{localPcGameName}&rdquo; pelo save ativo do servidor?
            Um backup de segurança local é criado automaticamente pelo MemCard. Feche o jogo antes
            de confirmar.
          </p>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
            <Button
              tone="accent"
              disabled={pullBusy}
              onClick={() => void handleForcePullLocal()}
            >
              {pullBusy ? "Carregando no PC..." : "Confirmar carregamento (--force-pull)"}
            </Button>
            <Button disabled={pullBusy} onClick={() => setConfirmLocalPull(false)}>
              Cancelar
            </Button>
          </div>
        </Panel>
      ) : null}

      {errorMsg || detail?.fromCache ? (
        <DataStateBanner
          loading={loading}
          error={errorMsg}
          fromCache={Boolean(detail?.fromCache)}
          fetchedAt={detail?.fetchedAt ?? null}
          onRefresh={() => void loadDetail()}
        />
      ) : null}

      {feedback ? (
        <Callout tone="success" onDismiss={() => setFeedback(null)}>
          {feedback}
        </Callout>
      ) : null}

      {detail ? (
        <>
          {jksvFolder ? (
            <Panel>
              <SwitchProfilePicker
                jksvFolder={jksvFolder}
                initialProfiles={jksvVersionProfiles}
              />
            </Panel>
          ) : null}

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
                        title={
                          !canRestore
                            ? "Requer ALLOW_RESTORE=True no servidor e token com escopo write/admin."
                            : "Restaurar esta versão como save ativo no servidor"
                        }
                        onClick={() => {
                          setRestoreVersionId(restoreVersionId === v.id ? null : v.id);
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
                  {restoreVersionId === v.id ? (
                    <div
                      role="region"
                      aria-label={`Confirmar restauração de ${v.filename}`}
                      style={{
                        padding: 12,
                        borderRadius: 8,
                        border: "1px solid var(--accent-primary)",
                        background: "var(--surface-server)",
                        display: "flex",
                        flexDirection: "column",
                        gap: 8,
                      }}
                    >
                      <h4 style={{ fontSize: 13, fontWeight: 600, color: "var(--text-primary)" }}>
                        Confirmar restauração de {v.filename} (#{v.id})
                      </h4>
                      <p className={styles.meta}>
                        Digite <code>CONFIRMAR</code> para substituir o save ativo no servidor.
                      </p>
                      {canForcePullLocal ? (
                        <label
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: 8,
                            fontSize: 12,
                            color: "var(--text-primary)",
                            cursor: "pointer",
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={applyToPcAfterRestore}
                            disabled={restoreBusy}
                            onChange={(e) => setApplyToPcAfterRestore(e.target.checked)}
                          />
                          Também aplicar este save neste PC agora (feche o jogo antes)
                        </label>
                      ) : null}
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                        <input
                          type="text"
                          autoFocus
                          placeholder="CONFIRMAR"
                          value={confirmText}
                          onChange={(e) => setConfirmText(e.target.value)}
                          onKeyDown={(e) => {
                            if (
                              e.key === "Enter" &&
                              confirmText.trim().toUpperCase() === "CONFIRMAR" &&
                              !restoreBusy
                            ) {
                              void handleRestoreConfirm();
                            }
                          }}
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
                          disabled={restoreBusy || confirmText.trim().toUpperCase() !== "CONFIRMAR"}
                          onClick={() => void handleRestoreConfirm()}
                        >
                          {restoreBusy ? "Restaurando..." : "Aplicar restauração"}
                        </Button>
                        <Button
                          disabled={restoreBusy}
                          onClick={() => {
                            setRestoreVersionId(null);
                            setConfirmText("");
                          }}
                        >
                          Cancelar
                        </Button>
                      </div>
                    </div>
                  ) : null}
                </div>
              ))}
            </Panel>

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
  );
}
