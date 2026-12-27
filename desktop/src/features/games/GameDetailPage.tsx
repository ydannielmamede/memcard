import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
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
import type {
  GameDetailDto,
  GameSyncComparisonDto,
  PrefixAssignInputDto,
  PrefixHubSnapshotDto,
} from "../../services/types";
import { GamePrefixCard } from "../prefixes/GamePrefixCard";
import { PrefixAssignSheet } from "../prefixes/PrefixAssignSheet";
import { resolveGamePrefixContext } from "../prefixes/prefixFormat";
import { GameCover, invalidateGameMedia } from "./components/GameCover";
import { HeroMoreMenu } from "./components/HeroMoreMenu";
import { ManualSaveUploadDialog } from "./components/ManualSaveUploadDialog";
import { SaveOriginComparisonCard } from "./components/SaveOriginComparisonCard";
import { SyncOriginBadge } from "./components/SyncOriginBadge";
import { TimelineIcon } from "./components/TimelineIcons";
import { formatPlatformLabel } from "../../services/platformLabels";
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

function normalizeGameKey(raw: string): string {
  return raw
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[:_\-/]+/g, " ")
    .replace(/[^a-z0-9\s]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function extractPcFolderFromVersions(versions: Array<{ relativePath: string }>): string | null {
  for (const v of versions) {
    const clean = v.relativePath.replace(/\\/g, "/").replace(/^\/+/, "");
    const parts = clean.split("/");
    if (parts.length >= 2 && parts[0].toLowerCase() === "pc" && parts[1].trim()) {
      return parts[1].trim();
    }
  }
  return null;
}

function extractPullFailureSummary(detail?: string | null): string | null {
  if (!detail) return null;
  const match = detail.match(/\b(offline_local|conflict|skipped_corrupt|skipped_empty|error):\s*([^\n\r]+)/i);
  if (!match) return null;
  const kind = match[1].toLowerCase();
  const rawFirstLine = match[2].trim();
  const firstLine = rawFirstLine.length > 180 ? `${rawFirstLine.slice(0, 177)}…` : rawFirstLine;
  if (kind === "offline_local") {
    return firstLine.includes("directory not found") || firstLine.includes("404")
      ? "Arquivo ou pasta do save não encontrado no servidor. Verifique o nome do jogo ou baixe pela aba Jogos no PC."
      : `Não foi possível baixar do servidor (${firstLine}).`;
  }
  if (kind === "conflict") {
    return `Conflito detectado ao sincronizar (${firstLine}).`;
  }
  return `Falha ao aplicar o save neste PC (${firstLine}).`;
}

/**
 * Detalhe do jogo. Frames Figma: 2:786, 2:3979, 2:4110, 2:4241.
 * Em runtime Tauri, exibe capa e banner reais do servidor, histórico completo,
 * favorito, retenção por jogo, pin/nota, download isolado, restore com CONFIRMAR e upload.
 */
export function GameDetailPage({ readOnly = false }: { variant?: string; readOnly?: boolean }) {
  const { slug } = useParams<{ slug: string }>();
  const navigate = useNavigate();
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
  const [deleteVersionId, setDeleteVersionId] = useState<number | null>(null);
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [showGameDeleteConfirm, setShowGameDeleteConfirm] = useState(false);
  const [gameDeleteConfirmText, setGameDeleteConfirmText] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [applyToPcAfterRestore, setApplyToPcAfterRestore] = useState(true);
  const [confirmLocalPull, setConfirmLocalPull] = useState(false);
  const [pullBusy, setPullBusy] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [uploadTarget, setUploadTarget] = useState("");
  const [uploadDialogOpen, setUploadDialogOpen] = useState(false);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [coverRev, setCoverRev] = useState(0);
  const [bannerRev, setBannerRev] = useState(0);
  const [mediaBusy, setMediaBusy] = useState<"cover" | "banner" | null>(null);
  const [syncComparison, setSyncComparison] = useState<GameSyncComparisonDto | null>(null);
  const [syncComparisonLoading, setSyncComparisonLoading] = useState(false);
  const [syncActionBusy, setSyncActionBusy] = useState(false);
  const [prefixSnapshot, setPrefixSnapshot] = useState<PrefixHubSnapshotDto | null>(null);
  const [prefixSheetOpen, setPrefixSheetOpen] = useState(false);
  const [prefixBusy, setPrefixBusy] = useState(false);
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

  const loadSyncComparison = useCallback(async (target: GameDetailDto) => {
    if (!backend.isTauri) return;
    setSyncComparisonLoading(true);
    try {
      const latest = target.versions[0];
      const cmp = await tauriClient.getGameLocalSyncStatus(target.id, {
        gameId: target.id,
        name: target.name,
        platform: target.platform,
        openConflicts: 0,
        latestVersionId: latest?.id ?? null,
        latestFilename: latest?.filename ?? null,
        latestRelativePath: latest?.relativePath ?? null,
        latestModifiedAt: latest?.modifiedAt ?? null,
        latestSize: latest?.size ?? null,
        latestSha256: latest?.sha256 ?? null,
        latestDevice: latest?.device ?? null,
      });
      setSyncComparison(cmp ?? null);
    } catch {
      setSyncComparison(null);
    } finally {
      setSyncComparisonLoading(false);
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (!backend.isTauri || !detail) return;
    void loadSyncComparison(detail);
  }, [backend.isTauri, detail, loadSyncComparison]);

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
      ? `${game.platformsLabel} · ${game.slotLabel} · ${game.lastActivityDetail}`
      : `${game.platformsLabel} · ${game.lastActivityDetail}`;

    return (
      <>
        <div className={styles.topBar}>
          <LinkButton to="/games">← Voltar aos jogos</LinkButton>
          <Tag tone="neutral">No servidor</Tag>
        </div>
        <PageHeader
          eyebrow="BIBLIOTECA / JOGOS"
          title={game.title}
          subtitle="Consultar o histórico não inicia o jogo nem altera seus arquivos."
        />
        <div className={styles.content}>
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
          <div className={styles.detailGrid}>
            <VersionTimeline
              entries={game.history}
              onPinClick={() =>
                openDialog(readOnly ? GAMES_DIALOG_IDS.restrictedAction : GAMES_DIALOG_IDS.pinVersion)
              }
            />
            <Panel className={styles.policyCard}>
              <h2 className={styles.versionsTitle}>Política deste jogo</h2>
              <p className={styles.meta}>
                Manter versões recentes e snapshots protegidos contra limpeza automática.
              </p>
              <span className={styles.infoPill}>Retenção padrão do servidor</span>
            </Panel>
          </div>
        </div>
      </>
    );
  }

  const canWrite = !backend.isReadOnlySession && !readOnly;
  const canRestore = canWrite && backend.allowRestore;
  const versionPcFolder = detail ? extractPcFolderFromVersions(detail.versions) : null;
  const matchedPcGame = detail
    ? (backend.pcAgent?.games.find(
        (g) => g.name.trim().toLowerCase() === detail.name.trim().toLowerCase(),
      ) ??
        backend.pcAgent?.games.find((g) => {
          const gKey = normalizeGameKey(g.name);
          if (!gKey) return false;
          if (gKey === normalizeGameKey(detail.name)) return true;
          if (versionPcFolder && gKey === normalizeGameKey(versionPcFolder)) return true;
          return false;
        }) ??
        null)
    : null;
  const isPcGame = Boolean(
    detail && (matchedPcGame || detail.platform.trim().toLowerCase() === "pc"),
  );
  const canForcePullLocal = Boolean(isPcGame && backend.pcAgent?.installed);
  const localPcGameName = matchedPcGame?.name ?? detail?.name ?? "";

  const loadPrefixSnapshot = useCallback(async () => {
    if (!backend.isTauri || !isPcGame) return;
    try {
      const snap = await tauriClient.prefixListAll();
      setPrefixSnapshot(snap);
    } catch {
      setPrefixSnapshot(null);
    }
  }, [backend.isTauri, isPcGame]);

  useEffect(() => {
    if (backend.isTauri && isPcGame) {
      void loadPrefixSnapshot();
    }
  }, [backend.isTauri, isPcGame, loadPrefixSnapshot]);

  const gamePrefixCtx =
    isPcGame && prefixSnapshot
      ? resolveGamePrefixContext(
          prefixSnapshot,
          localPcGameName,
          matchedPcGame?.launcher ?? "steam",
        )
      : null;

  const handleAssignPrefix = async (input: PrefixAssignInputDto) => {
    setPrefixBusy(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.prefixAssignGame(input);
      if (res.queuedForSteamClose) {
        toast.warning("Steam aberta: prefixo enfileirado para aplicar ao fechar a Steam.");
      } else {
        const parts: string[] = [];
        if (res.copiedSaveFiles > 0) {
          parts.push(`${res.copiedSaveFiles} save(s) copiados com backup`);
        }
        if (res.runtimeProvisioned) {
          parts.push("Visual C++ 2015–2022 instalado automaticamente");
        }
        toast.success(
          parts.length > 0
            ? `Prefixo aplicado (${parts.join(" · ")}).`
            : "Prefixo aplicado com sucesso.",
        );
      }
      if (res.warnings.length > 0) {
        toast.warning(res.warnings.join(" · "));
      }
      setPrefixSheetOpen(false);
      await loadPrefixSnapshot();
      await backend.refreshPcAgent();
    } catch (err) {
      const msg = normalizeCommandError(err).message;
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleQuickChangeProton = async (
    protonTool: string | null,
    closeSteamFirst: boolean,
  ) => {
    setPrefixBusy(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.prefixSetProtonTool({
        gameName: localPcGameName,
        launcher: matchedPcGame?.launcher ?? "steam",
        appId:
          gamePrefixCtx?.binding?.appId ??
          gamePrefixCtx?.activePrefix?.linkedGames[0]?.appId ??
          null,
        protonTool,
        closeSteamFirst,
      });
      if (res.queuedForSteamClose) {
        toast.warning("Steam aberta: versão do Proton enfileirada para aplicar ao fechar a Steam.");
      } else {
        toast.success("Versão do Proton atualizada. Prefixo e saves preservados.");
      }
      if (res.warnings.length > 0) {
        toast.warning(res.warnings.join(" · "));
      }
      await loadPrefixSnapshot();
    } catch (err) {
      const msg = normalizeCommandError(err).message;
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setPrefixBusy(false);
    }
  };

  const handleOpenPrefixDir = async (prefixPath: string) => {
    try {
      await tauriClient.prefixOpenDir(prefixPath);
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    }
  };

  const handleRepairPrefix = async (prefixPath: string) => {
    setPrefixBusy(true);
    try {
      const res = await tauriClient.prefixRepair(prefixPath);
      toast.success(`Prefixo reparado (${res.preservedFiles} save(s) preservados).`);
      await loadPrefixSnapshot();
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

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
  const canPushFromComparison = Boolean(
    matchedSwitchGame && backend.switchAgent?.installed,
  ) || Boolean(matchedPcGame && backend.pcAgent?.installed) || isPcGame;
  const canPullFromComparison = Boolean(
    matchedSwitchGame && backend.switchAgent?.installed,
  ) || canForcePullLocal;

  const handleComparisonPush = async () => {
    if (!detail) return;
    setSyncActionBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      if (matchedSwitchGame && backend.switchAgent?.installed) {
        const op = await tauriClient.forcePushSwitchGame(matchedSwitchGame.name);
        const msg = op.message ?? `Save de "${detail.name}" enviado para o servidor.`;
        setFeedback(msg);
        toast.success(msg);
      } else {
        const op = await tauriClient.runPcAgentSync(localPcGameName || detail.name);
        const msg = op.message ?? `Sincronização de "${detail.name}" concluída.`;
        setFeedback(msg);
        toast.success(msg);
      }
      await loadDetail();
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setErrorMsg(normalized.message);
      toast.error(normalized.message);
    } finally {
      setSyncActionBusy(false);
    }
  };

  const handleComparisonPull = async () => {
    if (!detail) return;
    setSyncActionBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      if (matchedSwitchGame && backend.switchAgent?.installed) {
        const op = await tauriClient.forcePullSwitchGame(matchedSwitchGame.name);
        const msg = op.message ?? `Save de "${detail.name}" baixado para este PC.`;
        setFeedback(msg);
        toast.success(msg);
      } else {
        const op = await tauriClient.forcePullPcGame(localPcGameName || detail.name);
        const msg = op.message ?? `Save de "${detail.name}" puxado para este PC.`;
        setFeedback(msg);
        toast.success(msg);
      }
      await loadDetail();
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setErrorMsg(normalized.message);
      toast.error(normalized.message);
    } finally {
      setSyncActionBusy(false);
    }
  };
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
      const pullErr = extractPullFailureSummary(pullDetail);
      setConfirmLocalPull(false);
      if (pullErr) {
        setFeedback(`Não foi possível aplicar o save de "${localPcGameName}" neste PC.`);
        setErrorMsg(pullErr);
        toast.warning(pullErr);
      } else {
        setFeedback(
          pullDetail
            ? `Save ativo de "${localPcGameName}" carregado do servidor neste PC (${pullDetail}) — já pode abrir o jogo!`
            : `Save ativo de "${localPcGameName}" carregado do servidor neste PC — já pode abrir o jogo!`,
        );
        toast.success(`Save de "${localPcGameName}" pronto neste PC!`);
      }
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
          const pullErr = extractPullFailureSummary(pullDetail);
          if (pullErr) {
            setFeedback(
              `Versão ${res.shortHash} restaurada no servidor (${res.restoredPath}), mas não foi possível aplicar automaticamente neste PC.`,
            );
            setErrorMsg(pullErr);
            toast.warning("Restaurado no servidor, mas falhou ao aplicar neste PC.");
          } else {
            setFeedback(
              pullDetail
                ? `Versão ${res.shortHash} restaurada no servidor (${res.restoredPath}) e carregada neste PC (${pullDetail}) — já pode abrir o jogo!`
                : `Versão ${res.shortHash} restaurada no servidor (${res.restoredPath}) e carregada neste PC — já pode abrir o jogo!`,
            );
            toast.success("Save restaurado e aplicado neste PC!");
          }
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

  const handleUploadSubmit = async (targetPath: string, localFilePath: string) => {
    if (!detail || !targetPath.trim() || !localFilePath.trim()) return;
    setUploadBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.uploadGameSave(
        detail.id,
        targetPath.trim(),
        localFilePath.trim(),
        false,
      );
      setUploadDialogOpen(false);
      setFeedback(`Save enviado para ${res.targetPath} (integridade: ${res.integrityStatus}).`);
      toast.success("Save enviado para o servidor.");
      await loadDetail();
    } catch (err) {
      handleActionError(err);
    } finally {
      setUploadBusy(false);
    }
  };

  const localSaveDir =
    syncComparison?.local?.exists && syncComparison.local.path
      ? syncComparison.local.path
      : (matchedPcGame?.path ?? matchedSwitchGame?.localDir ?? null);

  const handleOpenLocalSaveDir = async () => {
    if (!localSaveDir) return;
    setErrorMsg(null);
    try {
      await tauriClient.openLocalSaveDir(localSaveDir);
    } catch (err) {
      handleActionError(err);
    }
  };

  const refreshAfterDelete = async () => {
    await Promise.allSettled([
      backend.refreshOverview(true),
      backend.refreshPcAgent(),
      backend.refreshSwitchAgent(),
    ]);
  };

  const handleDeleteVersionConfirm = async (versionId: number) => {
    if (!detail) return;
    setDeleteBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.deleteVersion(versionId, deleteConfirmText.trim());
      setDeleteVersionId(null);
      setDeleteConfirmText("");
      await refreshAfterDelete();

      if (res.gameDeleted) {
        invalidateGameMedia(detail.id, "cover");
        invalidateGameMedia(detail.id, "banner");
        const deletedMessage = `Último save de "${res.gameName}" apagado de todo o sistema (${res.deletedSnapshots} snapshot(s) liberado(s)). Jogo removido do catálogo.`;
        toast.success(`Saves de "${res.gameName}" apagados.`);
        navigate("/games", { replace: true, state: { deletedMessage } });
        return;
      }

      const parts = [
        `Versão #${versionId} apagada`,
        `${res.deletedActiveFiles.length} arquivo(s) ativo(s)`,
        `${res.deletedSnapshots} snapshot(s)`,
      ];
      if (res.manifestUpdated) parts.push("manifesto atualizado");
      if (res.tombstoneWritten) parts.push("tombstone gravado para sincronização");
      if (res.localDetails.length > 0) parts.push(...res.localDetails);
      const summary = `${parts.join(" · ")}.`;
      setFeedback(
        res.warnings.length > 0
          ? `${summary}\nAvisos: ${res.warnings.join(" | ")}`
          : summary,
      );
      toast.success(`Versão #${versionId} apagada de todo o sistema.`);
      await loadDetail();
    } catch (err) {
      handleActionError(err);
    } finally {
      setDeleteBusy(false);
    }
  };

  const handleDeleteGameConfirm = async () => {
    if (!detail) return;
    setDeleteBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.deleteGame(detail.id, gameDeleteConfirmText.trim());
      setShowGameDeleteConfirm(false);
      setGameDeleteConfirmText("");
      invalidateGameMedia(detail.id, "cover");
      invalidateGameMedia(detail.id, "banner");
      await refreshAfterDelete();
      const warningSuffix =
        res.warnings.length > 0 ? ` Avisos locais: ${res.warnings.join(" | ")}` : "";
      const deletedMessage =
        `"${res.gameName}" e ${res.deletedVersionIds.length} versão(ões) apagado(s) de todo o sistema ` +
        `(${res.deletedActiveFiles.length} arquivo(s) ativo(s), ${res.deletedSnapshots} snapshot(s) liberado(s)).` +
        warningSuffix;
      toast.success(`"${res.gameName}" apagado de todo o sistema.`);
      navigate("/games", { replace: true, state: { deletedMessage } });
    } catch (err) {
      handleActionError(err);
    } finally {
      setDeleteBusy(false);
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
            <LinkButton to="/games">← Voltar aos jogos</LinkButton>
            <div className={styles.actions}>
              {!canWrite ? <Tag tone="warning">Somente leitura</Tag> : null}
              {detail ? (
                <HeroMoreMenu
                  loading={loading}
                  mediaBusy={mediaBusy}
                  showMediaActions={Boolean(detail.steamgriddbConfigured && canWrite)}
                  hasCover={Boolean(detail.hasCover)}
                  hasBanner={Boolean(detail.hasBanner)}
                  localSaveDir={localSaveDir}
                  canRestore={canRestore}
                  deleteBusy={deleteBusy || restoreBusy}
                  onRefresh={() => void loadDetail()}
                  onUpdateCover={() => void fetchMediaFromSgdb(detail.id, "cover", true)}
                  onUpdateBanner={() => void fetchMediaFromSgdb(detail.id, "banner", true)}
                  onOpenLocalDir={() => void handleOpenLocalSaveDir()}
                  onDeleteAllSaves={() => {
                    setShowGameDeleteConfirm((v) => !v);
                    setGameDeleteConfirmText("");
                    setDeleteVersionId(null);
                    setRestoreVersionId(null);
                  }}
                />
              ) : null}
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
                    <Tag tone="selection">{formatPlatformLabel(detail.platform)}</Tag>
                    {detail.core ? <Tag tone="neutral">{detail.core}</Tag> : null}
                    <span className={styles.meta}>
                      {`${detail.versions.length} versão(ões)`}
                      {detail.versions[0]?.modifiedAt
                        ? ` · atualizado em ${formatShortTimestamp(detail.versions[0].modifiedAt)}`
                        : ""}
                    </span>
                  </>
                ) : (
                  <p className={styles.steamHeroSubtitle}>
                    Carregando histórico real de versões no servidor MemCard...
                  </p>
                )}
              </div>
              {detail ? (
                <div className={styles.steamHeroCtas}>
                  {canForcePullLocal ? (
                    <Button
                      tone="accent"
                      disabled={pullBusy || restoreBusy || deleteBusy}
                      onClick={() => setConfirmLocalPull((v) => !v)}
                    >
                      <TimelineIcon name="sync" size={15} />
                      Carregar no local
                    </Button>
                  ) : null}
                  <Button
                    disabled={!canRestore || deleteBusy || restoreBusy}
                    title={
                      !canRestore
                        ? "Upload direto bloqueado: requer escopo write/admin e ALLOW_RESTORE=True no servidor."
                        : "Enviar arquivo de save manualmente para o servidor"
                    }
                    onClick={() => setUploadDialogOpen(true)}
                  >
                    <TimelineIcon name="upload" size={15} />
                    Enviar save manual…
                  </Button>
                  <button
                    type="button"
                    className={[
                      styles.heroIconBtn,
                      detail.isFavorite ? styles.heroFavActive : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    disabled={!canWrite}
                    aria-label={detail.isFavorite ? "Remover dos favoritos" : "Favoritar jogo"}
                    title={detail.isFavorite ? "Remover dos favoritos" : "Favoritar jogo"}
                    onClick={() => void handleToggleFavorite()}
                  >
                    <TimelineIcon name={detail.isFavorite ? "star-filled" : "star"} size={16} />
                  </button>
                </div>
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

      {showGameDeleteConfirm && detail ? (
        <Panel>
          <div
            role="region"
            aria-label={`Confirmar exclusão completa de ${detail.name}`}
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 8,
              borderLeft: "3px solid var(--danger, #e5484d)",
              paddingLeft: 12,
            }}
          >
            <h3 style={{ fontSize: 14, fontWeight: 600, color: "var(--text-primary)" }}>
              Apagar todos os saves de &ldquo;{detail.name}&rdquo;
            </h3>
            <p className={styles.meta}>
              Esta ação é permanente: remove {detail.versions.length} versão(ões) do banco de dados,
              arquivos ativos no servidor, snapshots, conflitos, manifestos e cópias/estado de
              sincronização locais neste PC. Um tombstone será gravado para evitar que outros
              dispositivos reenviem o save.
            </p>
            {detail.versions.some((v) => v.pinned) ? (
              <Callout tone="warning">
                Atenção: este jogo possui{" "}
                {detail.versions.filter((v) => v.pinned).length} versão(ões) fixada(s) que também
                serão apagadas permanentemente.
              </Callout>
            ) : null}
            <p className={styles.meta}>
              Digite <code>CONFIRMAR</code> para apagar todos os saves deste jogo de todo o sistema.
            </p>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <input
                type="text"
                autoFocus
                placeholder="CONFIRMAR"
                value={gameDeleteConfirmText}
                onChange={(e) => setGameDeleteConfirmText(e.target.value)}
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    gameDeleteConfirmText.trim().toUpperCase() === "CONFIRMAR" &&
                    !deleteBusy
                  ) {
                    void handleDeleteGameConfirm();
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
                tone="danger"
                disabled={deleteBusy || gameDeleteConfirmText.trim().toUpperCase() !== "CONFIRMAR"}
                onClick={() => void handleDeleteGameConfirm()}
              >
                {deleteBusy ? "Apagando..." : "Apagar tudo permanentemente"}
              </Button>
              <Button
                disabled={deleteBusy}
                onClick={() => {
                  setShowGameDeleteConfirm(false);
                  setGameDeleteConfirmText("");
                }}
              >
                Cancelar
              </Button>
            </div>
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
        <SaveOriginComparisonCard
          comparison={syncComparison}
          loading={syncComparisonLoading}
          busy={syncActionBusy}
          canPush={canPushFromComparison}
          canPull={canPullFromComparison}
          onPush={() => void handleComparisonPush()}
          onPull={() => void handleComparisonPull()}
          onResolveConflict={() => navigate("/conflicts")}
        />
      ) : null}

      {detail && isPcGame && backend.isTauri && prefixSnapshot ? (
        <GamePrefixCard
          prefix={gamePrefixCtx?.activePrefix ?? null}
          binding={gamePrefixCtx?.binding ?? null}
          protonLabel={gamePrefixCtx?.protonLabel ?? "Padrão Steam"}
          isOverride={Boolean(gamePrefixCtx?.isOverride)}
          srmDefaultProton={prefixSnapshot.srmDefaultProton}
          protonTools={prefixSnapshot.protonTools}
          currentProtonTool={gamePrefixCtx?.binding?.protonTool ?? null}
          steamRunning={prefixSnapshot.steamRunning}
          busy={prefixBusy}
          onOpenDir={(p) => void handleOpenPrefixDir(p)}
          onRepair={(p) => void handleRepairPrefix(p)}
          onChangePrefix={() => setPrefixSheetOpen(true)}
          onQuickChangeProton={handleQuickChangeProton}
        />
      ) : null}

      {detail ? (
        <div className={styles.detailGrid}>
          <section className={styles.timelineSection}>
            <div className={styles.timelineHeader}>
              <h2 className={styles.versionsTitle}>
                Linha do tempo · {detail.versions.length} versão(ões)
              </h2>
              <p className={styles.meta}>
                Restaure uma versão ou fixe um save para protegê-lo da retenção automática.
              </p>
            </div>
            <div className={styles.timelineList}>
              {detail.versions.map((v, idx) => {
                const isCurrent = idx === 0;
                return (
                  <div
                    key={v.id}
                    className={[
                      styles.versionCard,
                      isCurrent ? styles.versionCardCurrent : "",
                      v.pinned ? styles.versionCardPinned : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                  >
                    {v.pinned ? <span className={styles.pinnedLeftBar} aria-hidden="true" /> : null}
                    <div className={styles.versionRow}>
                      <div className={styles.versionInfo}>
                        <div className={styles.versionHeadline}>
                          <span>{v.filename}</span>
                          {isCurrent ? (
                            <span className={styles.currentPill}>
                              <TimelineIcon name="check" size={12} />
                              Save atual
                            </span>
                          ) : null}
                          {isCurrent && syncComparison?.state === "synced" ? (
                            <SyncOriginBadge state="synced" />
                          ) : null}
                          {isCurrent && syncComparison?.state === "local_ahead" ? (
                            <SyncOriginBadge state="local_ahead" />
                          ) : null}
                          {isCurrent && syncComparison?.state === "server_ahead" ? (
                            <SyncOriginBadge state="server_ahead" />
                          ) : null}
                          {v.pinned ? (
                            <span className={styles.pinnedPill}>
                              <TimelineIcon name="pin-filled" size={12} />
                              Fixado
                            </span>
                          ) : null}
                          {v.integrityStatus !== "ok" ? (
                            <Tag tone="warning">{v.integrityStatus}</Tag>
                          ) : null}
                        </div>
                        <div className={styles.versionMeta}>
                          {v.device ?? "dispositivo desconhecido"} · {formatBytes(v.size)} ·{" "}
                          {formatShortTimestamp(v.modifiedAt) || "data indisponível"} · SHA{" "}
                          <code>{v.sha256.slice(0, 12)}</code>
                        </div>
                        {v.note ? (
                          <div
                            className={[
                              styles.versionNote,
                              v.pinned ? styles.versionNotePinned : "",
                            ]
                              .filter(Boolean)
                              .join(" ")}
                          >
                            &ldquo;{v.note}&rdquo;
                          </div>
                        ) : null}
                      </div>
                      <div className={styles.versionActions}>
                        <button
                          type="button"
                          className={styles.iconActionBtn}
                          disabled={!canWrite}
                          aria-label="Editar nota"
                          title="Editar nota"
                          onClick={() => {
                            setEditingNoteId(editingNoteId === v.id ? null : v.id);
                            setNoteDraft(v.note);
                          }}
                        >
                          <TimelineIcon name="pen" size={15} />
                        </button>
                        <button
                          type="button"
                          className={[
                            styles.iconActionBtn,
                            v.pinned ? styles.iconActionBtnPinActive : "",
                          ]
                            .filter(Boolean)
                            .join(" ")}
                          disabled={!canWrite}
                          aria-label={v.pinned ? "Desafixar versão" : "Fixar versão"}
                          title={v.pinned ? "Desafixar versão" : "Fixar versão"}
                          onClick={() => void handleTogglePin(v.id, v.pinned)}
                        >
                          <TimelineIcon name={v.pinned ? "pin-filled" : "pin"} size={15} />
                        </button>
                        <button
                          type="button"
                          className={styles.iconActionBtn}
                          aria-label="Baixar cópia (.zip)"
                          title="Baixar cópia (.zip)"
                          onClick={() => void handleDownload(v.id, v.sha256)}
                        >
                          <TimelineIcon name="download" size={15} />
                        </button>
                        <button
                          type="button"
                          className={[styles.iconActionBtn, styles.iconActionBtnDanger].join(" ")}
                          disabled={!canRestore || deleteBusy}
                          aria-label="Apagar versão"
                          title={
                            !canRestore
                              ? "Requer ALLOW_RESTORE=True no servidor e token com escopo write/admin."
                              : "Apagar versão permanentemente"
                          }
                          onClick={() => {
                            setDeleteVersionId(deleteVersionId === v.id ? null : v.id);
                            setRestoreVersionId(null);
                            setShowGameDeleteConfirm(false);
                            setDeleteConfirmText("");
                          }}
                        >
                          <TimelineIcon name="trash" size={15} />
                        </button>
                        {isCurrent ? (
                          <span
                            className={styles.inUsePill}
                            title="Esta já é a versão ativa no servidor"
                            aria-label="Em uso: esta já é a versão ativa no servidor"
                          >
                            <TimelineIcon name="check" size={14} />
                            Em uso
                          </span>
                        ) : (
                          <button
                            type="button"
                            className={styles.restoreSlotBtn}
                            disabled={!canRestore || deleteBusy}
                            aria-label="Restaurar"
                            title={
                              !canRestore
                                ? "Requer ALLOW_RESTORE=True no servidor e token com escopo write/admin."
                                : "Restaurar esta versão como save ativo no servidor"
                            }
                            onClick={() => {
                              setRestoreVersionId(restoreVersionId === v.id ? null : v.id);
                              setDeleteVersionId(null);
                              setConfirmText("");
                            }}
                          >
                            <TimelineIcon name="restore" size={14} />
                            Restaurar
                          </button>
                        )}
                      </div>
                    </div>
                    {editingNoteId === v.id ? (
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                        <input
                          type="text"
                          placeholder="Ex.: antes do chefe final"
                          value={noteDraft}
                          onChange={(e) => setNoteDraft(e.target.value)}
                          style={{ flex: "1 1 240px" }}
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
                        className={styles.confirmBox}
                      >
                        <h4 style={{ fontSize: 13.5, fontWeight: 600, color: "var(--text-primary)", margin: 0 }}>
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
                              fontSize: 12.5,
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
                    {deleteVersionId === v.id ? (
                      <div
                        role="region"
                        aria-label={`Confirmar exclusão de ${v.filename}`}
                        className={`${styles.confirmBox} ${styles.confirmBoxDanger}`}
                      >
                        <h4 style={{ fontSize: 13.5, fontWeight: 600, color: "var(--text-primary)", margin: 0 }}>
                          Confirmar exclusão permanente de {v.filename} (#{v.id})
                        </h4>
                        <p className={styles.meta}>
                          Este save será apagado permanentemente do servidor, snapshots, banco de dados
                          e cópias/estado de sincronização locais para evitar erros de sincronização.
                        </p>
                        {v.pinned ? (
                          <Callout tone="warning">
                            Esta versão está fixada (protegida contra retenção automática).
                          </Callout>
                        ) : null}
                        {detail.versions.length === 1 ? (
                          <Callout tone="warning">
                            Esta é a única versão deste jogo. Ao apagá-la, o jogo também será removido
                            do catálogo e um tombstone impedirá ressincronização automática.
                          </Callout>
                        ) : null}
                        <p className={styles.meta}>
                          Digite <code>CONFIRMAR</code> para apagar esta versão permanentemente.
                        </p>
                        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                          <input
                            type="text"
                            autoFocus
                            placeholder="CONFIRMAR"
                            value={deleteConfirmText}
                            onChange={(e) => setDeleteConfirmText(e.target.value)}
                            onKeyDown={(e) => {
                              if (
                                e.key === "Enter" &&
                                deleteConfirmText.trim().toUpperCase() === "CONFIRMAR" &&
                                !deleteBusy
                              ) {
                                void handleDeleteVersionConfirm(v.id);
                              }
                            }}
                          />
                          <Button
                            tone="danger"
                            disabled={
                              deleteBusy || deleteConfirmText.trim().toUpperCase() !== "CONFIRMAR"
                            }
                            onClick={() => void handleDeleteVersionConfirm(v.id)}
                          >
                            {deleteBusy ? "Apagando..." : "Apagar permanentemente"}
                          </Button>
                          <Button
                            disabled={deleteBusy}
                            onClick={() => {
                              setDeleteVersionId(null);
                              setDeleteConfirmText("");
                            }}
                          >
                            Cancelar
                          </Button>
                        </div>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>

          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <Panel className={styles.policyCard}>
              <h2 className={styles.versionsTitle}>Política deste jogo</h2>
              <p className={styles.meta}>
                {detail.retentionKeepOverride !== null
                  ? `Retenção personalizada: ${detail.retentionKeepOverride} versões.`
                  : "Usando o padrão global do servidor."}
              </p>
              <label className={styles.policyField}>
                <span className={styles.policyLabel}>Versões a manter (1–500)</span>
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
              <Button tone="accent" disabled={!canWrite} onClick={() => void handleSaveRetention()}>
                Salvar retenção
              </Button>
            </Panel>

            {jksvFolder ? (
              <Panel>
                <SwitchProfilePicker
                  jksvFolder={jksvFolder}
                  initialProfiles={jksvVersionProfiles}
                />
              </Panel>
            ) : null}
          </div>
        </div>
      ) : null}

      {detail ? (
        <ManualSaveUploadDialog
          open={uploadDialogOpen}
          gameName={detail.name}
          initialTargetPath={uploadTarget || detail.versions[0]?.relativePath || ""}
          busy={uploadBusy}
          onClose={() => setUploadDialogOpen(false)}
          onSubmit={handleUploadSubmit}
        />
      ) : null}

      {prefixSheetOpen && isPcGame && prefixSnapshot ? (
        <PrefixAssignSheet
          game={{
            gameName: localPcGameName,
            launcher: matchedPcGame?.launcher ?? "steam",
            appId: gamePrefixCtx?.binding?.appId ?? gamePrefixCtx?.activePrefix?.linkedGames[0]?.appId ?? null,
            isNonSteam: Boolean(matchedPcGame?.isNonSteam),
          }}
          snapshot={prefixSnapshot}
          currentPrefix={gamePrefixCtx?.activePrefix ?? null}
          initialProtonTool={gamePrefixCtx?.binding?.protonTool ?? null}
          busy={prefixBusy}
          onCancel={() => setPrefixSheetOpen(false)}
          onSubmit={handleAssignPrefix}
        />
      ) : null}
    </div>
  );
}
