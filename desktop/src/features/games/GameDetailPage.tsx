import { heroicPauseReason } from "./heroicStatus";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { ActionMenu } from "../../components/ui/ActionMenu";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { DataStateBanner, formatShortTimestamp } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Tag } from "../../components/ui/Tag";
import { formatCleanBytes, pluralize } from "../../services/formatters";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  GameDetailDto,
  GameSyncComparisonDto,
  PrefixAssignInputDto,
  PrefixHubSnapshotDto,
} from "../../services/types";
import { UninstallGameSheet } from "../game-onboarding/UninstallGameSheet";
import { GamePrefixCard } from "../prefixes/GamePrefixCard";
import { PrefixAssignSheet } from "../prefixes/PrefixAssignSheet";
import { resolveGamePrefixContext } from "../prefixes/prefixFormat";
import { GameCover, invalidateGameMedia } from "./components/GameCover";
import { HeroMoreMenu } from "./components/HeroMoreMenu";
import { ManualSaveUploadDialog } from "./components/ManualSaveUploadDialog";
import { SaveOriginComparisonCard } from "./components/SaveOriginComparisonCard";
import { LinkSaveSet } from "./components/LinkSaveSet";
import { TimelineIcon } from "./components/TimelineIcons";
import { resolveGamePlatformLabel } from "../../services/platformLabels";
import type { PendingSteamShortcutDto } from "../../services/types";
import { SwitchProfilePicker } from "../switch-sync/components/SwitchProfilePicker";
import {
  extractJksvFolderFromVersions,
  extractJksvProfilesFromVersions,
} from "../switch-sync/jksvProfiles";
import { normalizeGameKey, pcOrigin, pcOriginDetail, slugifyLocalGame } from "./localGames";
import { VersionTimeline } from "./components/VersionTimeline";
import { findGameBySlug, GAMES_DIALOG_IDS } from "./mocks/catalog";
import styles from "./GameDetailPage.module.css";

function formatBytes(bytes: number): string {
  return formatCleanBytes(bytes);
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
export function GameDetailPage({
  readOnly = false,
  localOnly = false,
}: {
  variant?: string;
  readOnly?: boolean;
  localOnly?: boolean;
}) {
  const { slug } = useParams<{ slug: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();

  const tabParam = searchParams.get("tab");
  const initialTab: "saves" | "pc" | "options" =
    tabParam === "pc" || tabParam === "options" ? tabParam : "saves";
  const [detailTab, setDetailTab] = useState<"saves" | "pc" | "options">(initialTab);
  const [uninstallOpen, setUninstallOpen] = useState(false);

  useEffect(() => {
    if (tabParam === "saves" || tabParam === "pc" || tabParam === "options") {
      setDetailTab(tabParam);
    }
  }, [tabParam]);

  const handleSelectDetailTab = (next: "saves" | "pc" | "options") => {
    setDetailTab(next);
    const params = new URLSearchParams(searchParams);
    params.set("tab", next);
    setSearchParams(params, { replace: true });
  };

  const numericId =
    !localOnly && slug && /^\d+$/.test(slug) ? Number.parseInt(slug, 10) : null;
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
  const [showGameDeleteConfirm, setShowGameDeleteConfirm] = useState(false);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [applyToPcAfterRestore, setApplyToPcAfterRestore] = useState(true);
  const [confirmLocalPull, setConfirmLocalPull] = useState(false);
  const [pullBusy, setPullBusy] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  // Freeze the reviewed revision while the dialog is open, including during background refreshes.
  const [uploadSnapshot, setUploadSnapshot] = useState<GameDetailDto | null>(null);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [coverRev, setCoverRev] = useState(0);
  const [bannerRev, setBannerRev] = useState(0);
  const [mediaBusy, setMediaBusy] = useState<"cover" | "banner" | null>(null);
  const [syncComparison, setSyncComparison] = useState<GameSyncComparisonDto | null>(null);
  const [syncComparisonLoading, setSyncComparisonLoading] = useState(false);
  const [syncActionBusy, setSyncActionBusy] = useState(false);
  const [autoSyncBusy, setAutoSyncBusy] = useState(false);
  const [testingAutosync, setTestingAutosync] = useState(false);
  const [autosyncTestResult, setAutosyncTestResult] = useState<{
    ok: boolean;
    wrapperOk: boolean;
    gameName: string;
    details: string[];
  } | null>(null);
  const [pendingQueue, setPendingQueue] = useState<PendingSteamShortcutDto[]>([]);
  const [prefixSnapshot, setPrefixSnapshot] = useState<PrefixHubSnapshotDto | null>(null);
  const [prefixSheetOpen, setPrefixSheetOpen] = useState(false);
  const [prefixExpanded, setPrefixExpanded] = useState(false);
  const [prefixBusy, setPrefixBusy] = useState(false);
  const autoFetchedRef = useRef<Set<string>>(new Set());

  const loadPendingQueue = useCallback(async () => {
    if (!backend.isTauri) return;
    try {
      const q = await tauriClient.steamListPendingQueue();
      setPendingQueue(Array.isArray(q) ? q : []);
    } catch {
      setPendingQueue([]);
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (backend.isTauri) {
      void loadPendingQueue();
    }
  }, [backend.isTauri, loadPendingQueue]);

  const loadDetail = useCallback(async () => {
    if (!backend.isTauri || !numericId) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.getGameDetail(numericId);
      setDetail(res);
      if (!res.fromCache) {
        backend.recordServerContact(res.fetchedAt);
      }
      setRetentionInput(
        res.retentionKeepOverride !== null ? String(res.retentionKeepOverride) : "",
      );
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [backend.isTauri, numericId]);

  useEffect(() => {
    if (backend.isTauri && numericId) {
      void loadDetail();
    }
  }, [backend.isTauri, numericId, loadDetail]);

  useEffect(() => {
    if (!backend.isTauri || !numericId) return;
    const onSilentRefresh = () => {
      void loadDetail();
    };
    window.addEventListener("memcard:silent-refresh", onSilentRefresh);
    return () => window.removeEventListener("memcard:silent-refresh", onSilentRefresh);
  }, [backend.isTauri, numericId, loadDetail]);

  const loadSyncComparison = useCallback(async (target: GameDetailDto) => {
    if (!backend.isTauri) return;
    setSyncComparisonLoading(true);
    try {
      const latest = target.versions[0];
      const openConflictsCount =
        (target as GameDetailDto & { openConflicts?: number }).openConflicts ?? 0;
      const cmp = await tauriClient.getGameLocalSyncStatus(target.id, {
        gameId: target.id,
        name: target.name,
        platform: target.platform,
        openConflicts: openConflictsCount,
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

  const localOnlyTarget = (() => {
    if (!localOnly || !slug) return null;
    const rawSlug = slug.trim().toLowerCase();
    const rawCanonSlug = slugifyLocalGame(normalizeGameKey(rawSlug.replace(/-(?:pc|recomp)$/, "")));
    const pcMatch =
      backend.pcAgent?.games.find(
        (g) => slugifyLocalGame(g.name) === rawSlug || `${slugifyLocalGame(g.name)}-pc` === rawSlug,
      ) ??
      (rawCanonSlug
        ? backend.pcAgent?.games.find(
            (g) => slugifyLocalGame(normalizeGameKey(g.name)) === rawCanonSlug,
          )
        : undefined) ??
      null;
    if (pcMatch) return { kind: "pc" as const, pcGame: pcMatch, switchGame: null, name: pcMatch.name };
    const swMatch =
      backend.switchAgent?.games.find(
        (g) =>
          slugifyLocalGame(g.name) === rawSlug || `${slugifyLocalGame(g.name)}-recomp` === rawSlug,
      ) ??
      (rawCanonSlug
        ? backend.switchAgent?.games.find(
            (g) => slugifyLocalGame(normalizeGameKey(g.name)) === rawCanonSlug,
          )
        : undefined) ??
      null;
    if (swMatch) return { kind: "recomp" as const, pcGame: null, switchGame: swMatch, name: swMatch.name };
    return null;
  })();

  const canWrite = !backend.isReadOnlySession && !readOnly;
  const canRestore = canWrite && backend.allowRestore;
  const versionPcFolder = detail ? extractPcFolderFromVersions(detail.versions) : null;
  const matchedPcGame = localOnly
    ? localOnlyTarget?.pcGame ?? null
    : detail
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
  const isPcGame = localOnly
    ? Boolean(localOnlyTarget?.kind === "pc" || matchedPcGame)
    : Boolean(detail && (matchedPcGame || detail.platform.trim().toLowerCase() === "pc"));
  const canForcePullLocal = Boolean(isPcGame && backend.pcAgent?.installed);
  const localPcGameName = matchedPcGame?.name ?? detail?.name ?? localOnlyTarget?.name ?? "";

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
          parts.push(pluralize(res.copiedSaveFiles, "save copiado com backup", "saves copiados com backup"));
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
      toast.success(`Prefixo reparado (${pluralize(res.preservedFiles, "save preservado", "saves preservados")}).`);
      await loadPrefixSnapshot();
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    } finally {
      setPrefixBusy(false);
    }
  };

  const versionJksvFolder = detail ? extractJksvFolderFromVersions(detail.versions) : null;
  const matchedSwitchGame = localOnly
    ? localOnlyTarget?.switchGame ?? null
    : detail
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
    if (!uploadSnapshot || uploadSnapshot.id !== numericId || uploadSnapshot.fromCache) return;
    const bases = uploadSnapshot.uploadBases;
    if (bases && !Object.prototype.hasOwnProperty.call(bases, targetPath)) return;
    setUploadBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.uploadGameSave(
        uploadSnapshot.id,
        targetPath,
        localFilePath.trim(),
        false,
        bases?.[targetPath] ?? null,
      );
      setUploadSnapshot(null);
      setFeedback(`Save enviado para ${res.targetPath} (integridade: ${res.integrityStatus}).`);
      toast.success("Save enviado para o servidor.");
      await loadDetail();
    } catch (err) {
      const error = normalizeCommandError(err);
      if (error.code === "CONFLICT") {
        setUploadSnapshot(null);
        await loadDetail();
        const message = "O save no servidor mudou. Seu arquivo local foi preservado. Confira o histórico antes de enviar de novo.";
        setErrorMsg(message);
        toast.error(message);
      } else {
        throw error;
      }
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

  const handleDeleteVersionConfirm = async (versionId: number, confirmation = "CONFIRMAR") => {
    if (!detail) return;
    setDeleteBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.deleteVersion(versionId, confirmation);
      setDeleteVersionId(null);
      await refreshAfterDelete();

      if (res.gameDeleted) {
        invalidateGameMedia(detail.id, "cover");
        invalidateGameMedia(detail.id, "banner");
        const deletedMessage = `Último save de "${res.gameName}" apagado de todo o sistema (${pluralize(res.deletedSnapshots, "snapshot liberado", "snapshots liberados")}). Jogo removido do catálogo.`;
        toast.success(`Saves de "${res.gameName}" apagados.`);
        navigate("/games", { replace: true, state: { deletedMessage } });
        return;
      }

      const parts = [
        `Versão #${versionId} apagada`,
        pluralize(res.deletedActiveFiles.length, "arquivo ativo", "arquivos ativos"),
        pluralize(res.deletedSnapshots, "snapshot", "snapshots"),
      ];
      if (res.manifestUpdated) parts.push("manifesto atualizado");
      if (res.tombstoneWritten) parts.push("registro de exclusão gravado para sincronização");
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
      const res = await tauriClient.deleteGame(detail.id, "CONFIRMAR");
      setShowGameDeleteConfirm(false);
      invalidateGameMedia(detail.id, "cover");
      invalidateGameMedia(detail.id, "banner");
      await refreshAfterDelete();
      const warningSuffix =
        res.warnings.length > 0 ? ` Avisos locais: ${res.warnings.join(" | ")}` : "";
      const deletedMessage =
        `"${res.gameName}" e ${pluralize(res.deletedVersionIds.length, "versão apagada", "versões apagadas")} de todo o sistema ` +
        `(${pluralize(res.deletedActiveFiles.length, "arquivo ativo", "arquivos ativos")}, ${pluralize(res.deletedSnapshots, "snapshot liberado", "snapshots liberados")}).` +
        warningSuffix;
      toast.success(`"${res.gameName}" apagado de todo o sistema.`);
      navigate("/games", { replace: true, state: { deletedMessage } });
    } catch (err) {
      handleActionError(err);
    } finally {
      setDeleteBusy(false);
    }
  };

  const canSyncFromHero = Boolean(
    (matchedSwitchGame && backend.switchAgent?.installed) ||
      (matchedPcGame && backend.pcAgent?.installed) ||
      (isPcGame && backend.pcAgent?.installed),
  );
  const autoSyncSupported = Boolean(
    (matchedPcGame && backend.pcAgent?.installed) ||
      (matchedSwitchGame && backend.switchAgent?.installed),
  );
  const autoSyncEnabled = matchedPcGame
    ? matchedPcGame.wrapperState === "pending_disable" || matchedPcGame.autoSyncDisabled
      ? false
      : Boolean(
          matchedPcGame.wrapped || matchedPcGame.wrapperState === "pending_steam_close",
        )
    : Boolean(matchedSwitchGame?.wrapped);
  const autoSyncPendingSteam = Boolean(
    matchedPcGame &&
      (matchedPcGame.wrapperState === "pending_steam_close" ||
        pendingQueue.some(
          (q) => q.gameName.toLowerCase() === matchedPcGame.name.toLowerCase(),
        )),
  );
  const autoSyncPendingDisable = Boolean(
    matchedPcGame && matchedPcGame.wrapperState === "pending_disable",
  );
  const autoSyncError =
    matchedPcGame && matchedPcGame.wrapperState === "error"
      ? matchedPcGame.lastError ?? "Falha ao aplicar automação."
      : null;

  const handleToggleAutoSync = async (next: boolean) => {
    setAutoSyncBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      if (matchedPcGame) {
        const op = await tauriClient.setPcGameWrapper(matchedPcGame.name, next);
        const msg =
          op.message ??
          (next
            ? `Auto sync ativado para "${matchedPcGame.name}".`
            : `Auto sync desativado para "${matchedPcGame.name}".`);
        setFeedback(msg);
        toast.success(msg);
        await backend.refreshPcAgent();
        await loadPendingQueue();
      } else if (matchedSwitchGame) {
        const op = next
          ? await tauriClient.installSwitchAgentWrappers(false)
          : await tauriClient.removeSwitchAgentWrappers();
        const msg =
          op.message ??
          (next
            ? "Auto sync ativado para Nativos / Recompilados."
            : "Auto sync removido dos atalhos.");
        setFeedback(msg);
        toast.success(msg);
        await backend.refreshSwitchAgent();
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      setAutoSyncBusy(false);
    }
  };

  const handleCloseSteamAndApply = async () => {
    setAutoSyncBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const op = await tauriClient.steamCloseAndApplyWrappers();
      const msg = op.message ?? "Alterações aplicadas na Steam.";
      setFeedback(msg);
      toast.success(msg);
      await backend.refreshPcAgent();
      await loadPendingQueue();
    } catch (err) {
      handleActionError(err);
    } finally {
      setAutoSyncBusy(false);
    }
  };

  const handleTestAutosync = async () => {
    if (!matchedPcGame) return;
    setTestingAutosync(true);
    setErrorMsg(null);
    setAutosyncTestResult(null);
    try {
      const res = await tauriClient.testPcGameAutosync(matchedPcGame.name);
      setAutosyncTestResult({
        ok: res.ok,
        wrapperOk: res.wrapperOk,
        gameName: res.gameName,
        details: res.details,
      });
      if (res.ok) {
        toast.success(`Pasta de save de "${res.gameName}" verificada!`);
      } else {
        toast.warning(`Teste de "${res.gameName}" encontrou avisos.`);
      }
      await backend.refreshPcAgent();
    } catch (err) {
      handleActionError(err);
    } finally {
      setTestingAutosync(false);
    }
  };

  const handleHeroSync = async () => {
    const targetName = localOnly
      ? localOnlyTarget?.name ?? ""
      : matchedSwitchGame?.name ?? matchedPcGame?.name ?? detail?.name ?? "";
    if (!targetName) return;
    setSyncActionBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      if (matchedSwitchGame && backend.switchAgent?.installed) {
        const op = await tauriClient.runSwitchAgentSync(matchedSwitchGame.name, "sync");
        const msg = op.message ?? `Sincronização de "${matchedSwitchGame.name}" concluída.`;
        setFeedback(msg);
        toast.success(msg);
        await backend.refreshSwitchAgent();
      } else {
        const op = await tauriClient.runPcAgentSync(localPcGameName || targetName);
        const msg = op.message ?? `Sincronização de "${targetName}" concluída.`;
        setFeedback(msg);
        toast.success(msg);
        await backend.refreshPcAgent();
      }
      if (localOnly) {
        try {
          const list = await tauriClient.listGames({ query: targetName, perPage: 10 });
          const targetKey = normalizeGameKey(targetName);
          const found = list.games.find((g) => normalizeGameKey(g.name) === targetKey);
          if (found) {
            navigate(`/games/${found.id}`, { replace: true });
            return;
          }
        } catch {
          // Permanece na rota local se o servidor ainda não catalogou.
        }
      } else if (detail) {
        await loadDetail();
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      setSyncActionBusy(false);
    }
  };

  const heroicPause = heroicPauseReason(matchedPcGame);
  const origin = localOnly || detail?.platform.trim().toLowerCase() === "pc"
    ? pcOriginDetail(matchedPcGame)
    : null;
  const heroicDescription = matchedPcGame && pcOrigin(matchedPcGame) === "Heroic"
    ? matchedPcGame.preRegistered
      ? "Jogo reconhecido. Salve uma partida e feche o jogo para o MemCard localizar o progresso."
      : "Sincroniza ao abrir e fechar pelo Heroic ou pelos atalhos que usam o Heroic."
    : null;
  const autoSyncConfig = autoSyncSupported
    ? {
        supported: true,
        enabled: autoSyncEnabled,
        busy: autoSyncBusy || syncActionBusy,
        disabled: matchedPcGame ? Boolean(heroicPause) || !backend.pcAgent?.installed : !backend.switchAgent?.installed,
        pendingSteamClose: autoSyncPendingSteam,
        pendingDisable: autoSyncPendingDisable,
        error: autoSyncError,
        description: heroicPause ?? heroicDescription ?? (matchedSwitchGame
          ? "Sincroniza automaticamente ao abrir e fechar jogos nativos/recompilados."
          : "Sincroniza automaticamente ao abrir e fechar o jogo pela Steam ou atalho .desktop."),
        onToggle: (next: boolean) => void handleToggleAutoSync(next),
        onCloseSteamAndApply: matchedPcGame ? () => void handleCloseSteamAndApply() : undefined,
      }
    : undefined;

  const syntheticLocalComparison: GameSyncComparisonDto | null =
    localOnly && localOnlyTarget
      ? {
          gameId: 0,
          state: localOnlyTarget.pcGame?.accessible === false && !localOnlyTarget.switchGame?.exists
            ? "unverified"
            : "local_only",
          confidence: "agent_only",
          reason:
            localOnlyTarget.kind === "recomp"
              ? "Este jogo nativo/recompilado ainda não possui histórico no servidor MemCard."
              : "Este jogo ainda não possui histórico no servidor MemCard.",
          recommendedAction: "push",
          local: {
            source: localOnlyTarget.kind === "recomp" ? "switch_agent" : "pc_agent",
            exists: Boolean(
              localOnlyTarget.pcGame?.accessible ?? localOnlyTarget.switchGame?.exists,
            ),
            path: localOnlyTarget.pcGame?.path ?? localOnlyTarget.switchGame?.localDir ?? null,
            fileCount: 0,
            totalBytes: 0,
            modifiedAt:
              localOnlyTarget.pcGame?.lastSyncAt ??
              localOnlyTarget.switchGame?.lastSyncAt ??
              null,
            sha256: null,
            lastSyncedAt:
              localOnlyTarget.pcGame?.lastSyncAt ??
              localOnlyTarget.switchGame?.lastSyncAt ??
              null,
            lastSyncedHash: null,
            lastRemoteZip: null,
          },
          server: null,
        }
      : null;

  const heroSyncIsPending = Boolean(
    localOnly ||
      syncComparison?.state === "local_ahead" ||
      syncComparison?.state === "local_only" ||
      syncComparison?.state === "server_ahead" ||
      syncComparison?.state === "server_only",
  );
  const detailOpenConflicts =
    (detail as (GameDetailDto & { openConflicts?: number }) | null)?.openConflicts ?? 0;
  const heroHasServerConflict = Boolean(
    detailOpenConflicts > 0 || (syncComparison?.server?.openConflicts ?? 0) > 0,
  );

  if (localOnly) {
    if (!localOnlyTarget) {
      return (
        <>
          <PageHeader
            eyebrow="BIBLIOTECA / JOGOS"
            title="Jogo local não encontrado"
            subtitle="Este jogo não está mais configurado neste computador."
          />
          <div className={styles.content}>
            <LinkButton to="/games">← Voltar aos jogos</LinkButton>
          </div>
        </>
      );
    }

    const monogram = localOnlyTarget.name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0]?.toUpperCase() ?? "")
      .join("") || "PC";

    return (
      <div className={styles.content}>
        <section
          className={styles.steamHero}
          style={{
            background: "var(--surface-panel)",
            borderColor: "var(--border-default)",
          }}
        >
          <div className={styles.steamHeroInner}>
            <div className={styles.steamHeroTopBar}>
              <LinkButton to="/games">← Voltar aos jogos</LinkButton>
              <HeroMoreMenu
                loading={false}
                mediaBusy={null}
                showMediaActions={false}
                hasCover={false}
                hasBanner={false}
                localSaveDir={localSaveDir}
                canRestore={false}
                deleteBusy={false}
                showRefresh={false}
                showTestAutosync={Boolean(matchedPcGame && !heroicPause)}
                testingAutosync={testingAutosync}
                showDeleteAll={false}
                onRefresh={() => {}}
                onTestAutosync={() => void handleTestAutosync()}
                onUpdateCover={() => {}}
                onUpdateBanner={() => {}}
                onOpenLocalDir={() => void handleOpenLocalSaveDir()}
                onDeleteAllSaves={() => {}}
              />
            </div>

            <div className={styles.steamHeroMain}>
              <div
                className={styles.liveCoverFrame}
                style={{
                  flexDirection: "column",
                  gap: 6,
                  background: "var(--surface-panel-elevated)",
                  borderColor: "var(--border-default)",
                }}
              >
                <span style={{ fontSize: 28, fontWeight: 700, color: "var(--text-primary)" }}>
                  {monogram}
                </span>
                <span style={{ fontSize: 11.5, fontWeight: 500, color: "var(--text-secondary)" }}>
                  Sem capa
                </span>
              </div>

              <div className={styles.heroInfo}>
                <h1 className={styles.steamHeroTitle}>{localOnlyTarget.name}</h1>
                <div className={styles.steamHeroMeta}>
                  <Tag tone="selection">
                    {localOnlyTarget.kind === "recomp" ? "Nativo / Recomp" : "PC (Windows)"}
                  </Tag>
                  {origin && <Tag tone="neutral">{origin}</Tag>}
                  <StatusBadge tone="info" label="Aguardando 1º save" />
                  <span className={styles.meta}>
                    Configurado neste PC · Sem versões no servidor
                  </span>
                </div>
                <div className={styles.steamHeroCtas}>
                  <Button
                    tone="accent"
                    disabled={syncActionBusy || !canSyncFromHero}
                    onClick={() => void handleHeroSync()}
                  >
                    <TimelineIcon name="sync" size={15} />
                    {syncActionBusy ? "Sincronizando…" : "Sincronizar"}
                  </Button>
                </div>
              </div>
            </div>
          </div>
        </section>

        {autosyncTestResult ? (
          <Callout
            tone={autosyncTestResult.ok ? "success" : "warning"}
            title={`Teste da pasta de save — ${autosyncTestResult.gameName}`}
            onDismiss={() => setAutosyncTestResult(null)}
          >
            {autosyncTestResult.details.join(" · ")}
          </Callout>
        ) : null}

        {errorMsg ? (
          <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
            {errorMsg}
          </Callout>
        ) : null}

        {feedback ? (
          <Callout tone="success" onDismiss={() => setFeedback(null)}>
            {feedback}
          </Callout>
        ) : null}

        <SaveOriginComparisonCard
          comparison={syntheticLocalComparison}
          busy={syncActionBusy}
          hideRecommendedActionButton
          autoSync={autoSyncConfig}
        />

        {isPcGame && backend.isTauri && prefixSnapshot ? (
          <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <button
              type="button"
              aria-expanded={prefixExpanded}
              onClick={() => setPrefixExpanded((v) => !v)}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 12,
                width: "100%",
                padding: "13px 18px",
                borderRadius: "var(--radius-lg)",
                border: "1px solid var(--border-default)",
                background: "var(--surface-panel)",
                color: "var(--text-primary)",
                fontSize: 13.5,
                fontWeight: 600,
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <span style={{ display: "inline-flex" }} aria-hidden="true">
                  <ActionIcon name={prefixExpanded ? "chevron-down" : "chevron-right"} size={14} />
                </span>
                <span>Ambiente Windows e compatibilidade</span>
                <StatusBadge
                  tone={
                    gamePrefixCtx?.activePrefix?.health === "corrupted"
                      ? "danger"
                      : gamePrefixCtx?.activePrefix
                        ? "success"
                        : "neutral"
                  }
                  label={
                    gamePrefixCtx?.activePrefix?.health === "corrupted"
                      ? "Corrompido"
                      : gamePrefixCtx?.activePrefix
                        ? "Ativo"
                        : "Não detectado"
                  }
                />
                <span style={{ fontSize: 12.5, fontWeight: 400, color: "var(--text-muted-soft)" }}>
                  {gamePrefixCtx?.protonLabel ?? "Padrão Steam"}
                  {matchedPcGame?.isNonSteam ? " · Atalho da Steam" : ""}
                </span>
              </span>
            </button>
            {prefixExpanded ? (
              <GamePrefixCard
                prefix={gamePrefixCtx?.activePrefix ?? null}
                binding={gamePrefixCtx?.binding ?? null}
                protonLabel={gamePrefixCtx?.protonLabel ?? "Padrão Steam"}
                isOverride={Boolean(gamePrefixCtx?.isOverride)}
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
          </section>
        ) : null}

        <div className={styles.detailGrid}>
          <section className={styles.timelineSection}>
            <h2 className={styles.versionsTitle}>Linha do tempo · 0 versões</h2>
            <Panel>
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  textAlign: "center",
                  gap: 10,
                  padding: "20px 16px",
                }}
              >
                <TimelineIcon name="upload" size={28} />
                <strong style={{ fontSize: 15, color: "var(--text-primary)" }}>
                  Nenhum save no servidor ainda
                </strong>
                <p className={styles.meta} style={{ maxWidth: 460 }}>
                  Salve uma partida e feche o jogo. Clique em &ldquo;Sincronizar&rdquo; para enviar
                  o primeiro backup e começar o histórico de versões.
                </p>
              </div>
            </Panel>
          </section>

          <Panel className={styles.policyCard}>
            <h2 className={styles.versionsTitle}>Política deste jogo</h2>
            <p className={styles.meta}>
              A retenção personalizada e os favoritos ficam disponíveis após a primeira
              sincronização com o servidor.
            </p>
            <Tag tone="neutral">Disponível após o 1º save</Tag>
          </Panel>
        </div>

        {prefixSheetOpen && isPcGame && prefixSnapshot ? (
          <PrefixAssignSheet
            game={{
              gameName: localPcGameName,
              launcher: matchedPcGame?.launcher ?? "steam",
              appId:
                gamePrefixCtx?.binding?.appId ??
                gamePrefixCtx?.activePrefix?.linkedGames[0]?.appId ??
                null,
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
                  showForcePull={canPullFromComparison}
                  forcePullBusy={pullBusy || syncActionBusy}
                  showTestAutosync={Boolean(matchedPcGame && !heroicPause)}
                  testingAutosync={testingAutosync}
                  showUninstall={Boolean(isPcGame || matchedPcGame)}
                  onRefresh={() => void loadDetail()}
                  onForcePull={() => setConfirmLocalPull(true)}
                  onTestAutosync={() => void handleTestAutosync()}
                  onUpdateCover={() => void fetchMediaFromSgdb(detail.id, "cover", true)}
                  onUpdateBanner={() => void fetchMediaFromSgdb(detail.id, "banner", true)}
                  onOpenLocalDir={() => void handleOpenLocalSaveDir()}
                  onUninstall={() => setUninstallOpen(true)}
                  onDeleteAllSaves={() => {
                    setShowGameDeleteConfirm((v) => !v);
                    setDeleteVersionId(null);
                    setRestoreVersionId(null);
                  }}
                />
              ) : null}
            </div>
          </div>

          <div className={styles.steamHeroMain}>
            <div
              className={styles.liveCoverFrame}
              style={{ viewTransitionName: `game-cover-${detail?.id ?? numericId}` }}
            >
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
                    <Tag tone="selection">
                      {resolveGamePlatformLabel(
                        {
                          platform: detail.platform,
                          latestRelativePath: detail.versions[0]?.relativePath ?? null,
                        },
                        backend.switchAgent?.games,
                      )}
                    </Tag>
                    {origin && <Tag tone="neutral">{origin}</Tag>}
                    {detail.core ? <Tag tone="neutral">{detail.core}</Tag> : null}
                    <span className={styles.meta}>
                      {pluralize(detail.versions.length, "versão", "versões")}
                      {detail.versions[0]?.modifiedAt
                        ? ` · Último save em ${formatShortTimestamp(detail.versions[0].modifiedAt)}`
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
                  {heroHasServerConflict ? (
                    <Button
                      tone="danger"
                      disabled={syncActionBusy || deleteBusy || restoreBusy}
                      onClick={() => navigate("/conflicts")}
                    >
                      <TimelineIcon name="alert" size={15} />
                      Resolver conflito
                    </Button>
                  ) : canSyncFromHero ? (
                    <Button
                      tone={heroSyncIsPending ? "accent" : "default"}
                      disabled={syncActionBusy || pullBusy || restoreBusy || deleteBusy}
                      onClick={() => void handleHeroSync()}
                    >
                      <TimelineIcon name="sync" size={15} />
                      {syncActionBusy ? "Sincronizando…" : "Sincronizar"}
                    </Button>
                  ) : null}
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

      {confirmLocalPull && canPullFromComparison ? (
        <Panel>
          <h3 style={{ fontSize: 14, fontWeight: 600, color: "var(--text-primary)" }}>
            Baixar save do servidor neste PC
          </h3>
          <p className={styles.meta} style={{ marginTop: 4 }}>
            Substituir o save local de &ldquo;{matchedSwitchGame?.name ?? localPcGameName}&rdquo;
            pela versão ativa do servidor? Um backup de segurança local é criado automaticamente
            pelo MemCard. Feche o jogo antes de confirmar.
          </p>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
            <Button
              tone="warning"
              disabled={pullBusy || syncActionBusy}
              onClick={() => {
                if (matchedSwitchGame && backend.switchAgent?.installed) {
                  setConfirmLocalPull(false);
                  void handleComparisonPull();
                } else {
                  void handleForcePullLocal();
                }
              }}
            >
              {pullBusy || syncActionBusy ? "Baixando no PC..." : "Baixar e substituir"}
            </Button>
            <Button disabled={pullBusy || syncActionBusy} onClick={() => setConfirmLocalPull(false)}>
              Cancelar
            </Button>
          </div>
        </Panel>
      ) : null}

      {detail ? (
        <ConfirmDialog
          open={showGameDeleteConfirm}
          title={`Excluir "${detail.name}" e todos os saves?`}
          description="Esta ação é permanente: remove o jogo do catálogo, versões do banco de dados, snapshots, conflitos e cria um registro de exclusão para sincronizar com outros dispositivos."
          consequence={
            detail.versions.some((v) => v.pinned)
              ? `Atenção: ${pluralize(detail.versions.length, "versão", "versões")} (${pluralize(detail.versions.filter((v) => v.pinned).length, "fixada", "fixadas")}) serão excluídas definitivamente. Os arquivos originais do jogo neste PC não são apagados.`
              : `${pluralize(detail.versions.length, "versão", "versões")} serão excluídas definitivamente. Os arquivos originais do jogo neste PC não são apagados.`
          }
          confirmLabel="Excluir definitivamente"
          tone="danger"
          requireKeyword="CONFIRMAR"
          busy={deleteBusy}
          onCancel={() => {
            setShowGameDeleteConfirm(false);
          }}
          onConfirm={() => void handleDeleteGameConfirm()}
        />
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

      {autosyncTestResult ? (
        <Callout
          tone={autosyncTestResult.ok ? "success" : "warning"}
          title={`Teste da pasta de save — ${autosyncTestResult.gameName}`}
          onDismiss={() => setAutosyncTestResult(null)}
          actions={
            !autosyncTestResult.ok && !autosyncTestResult.wrapperOk && matchedPcGame ? (
              <Button
                disabled={autoSyncBusy}
                onClick={() => void handleToggleAutoSync(true)}
              >
                Ativar auto sync
              </Button>
            ) : undefined
          }
        >
          {autosyncTestResult.details.join(" · ")}
        </Callout>
      ) : null}

      {feedback ? (
        <Callout tone="success" onDismiss={() => setFeedback(null)}>
          {feedback}
        </Callout>
      ) : null}

      {detail ? (
        <SegmentedControl<"saves" | "pc" | "options">
          ariaLabel="Seções do jogo"
          value={detailTab}
          onChange={handleSelectDetailTab}
          options={[
            { value: "saves", label: "Saves e histórico" },
            { value: "pc", label: "Este PC e compatibilidade" },
            { value: "options", label: "Opções" },
          ]}
        />
      ) : null}

      {detail && detailTab === "saves" ? (
        <SaveOriginComparisonCard
          comparison={syncComparison}
          loading={syncComparisonLoading}
          busy={syncActionBusy}
          canPush={canPushFromComparison}
          canPull={canPullFromComparison}
          hideRecommendedActionButton={
            heroHasServerConflict || (canSyncFromHero && syncComparison?.state !== "diverged")
          }
          autoSync={autoSyncConfig}
          onPush={() => void handleComparisonPush()}
          onPull={() => void handleComparisonPull()}
          onResolveConflict={heroHasServerConflict ? () => navigate("/conflicts") : undefined}
          onUploadManual={canRestore ? () => setUploadSnapshot(detail) : undefined}
          onDownloadLatest={
            detail.versions[0]
              ? () => void handleDownload(detail.versions[0].id, detail.versions[0].sha256)
              : undefined
          }
        />
      ) : null}

      {detail && detailTab === "pc" ? (
        <section style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {isPcGame && backend.isTauri && prefixSnapshot ? (
            <GamePrefixCard
              prefix={gamePrefixCtx?.activePrefix ?? null}
              binding={gamePrefixCtx?.binding ?? null}
              protonLabel={gamePrefixCtx?.protonLabel ?? "Padrão Steam"}
              isOverride={Boolean(gamePrefixCtx?.isOverride)}
              protonTools={prefixSnapshot.protonTools}
              currentProtonTool={gamePrefixCtx?.binding?.protonTool ?? null}
              steamRunning={prefixSnapshot.steamRunning}
              busy={prefixBusy}
              onOpenDir={(p) => void handleOpenPrefixDir(p)}
              onRepair={(p) => void handleRepairPrefix(p)}
              onChangePrefix={() => setPrefixSheetOpen(true)}
              onQuickChangeProton={handleQuickChangeProton}
            />
          ) : !jksvFolder ? (
            <Panel>
              <h2 className={styles.versionsTitle}>Sem configuração local necessária</h2>
              <p className={styles.meta}>
                Este jogo sincroniza diretamente pelo servidor ou emulador (ex.: RetroArch), sem prefixo Proton vinculado.
              </p>
            </Panel>
          ) : null}
          {jksvFolder ? (
            <Panel>
              <SwitchProfilePicker
                jksvFolder={jksvFolder}
                initialProfiles={jksvVersionProfiles}
              />
            </Panel>
          ) : null}
        </section>
      ) : null}

      {detail && detailTab === "saves" ? (
        <div className={styles.detailGridSingle}>
          <section className={styles.timelineSection}>
            <div className={styles.timelineHeader} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 className={styles.versionsTitle}>
                  Linha do tempo · {pluralize(detail.versions.length, "versão", "versões")}
                </h2>
                <p className={styles.meta}>
                  Restaure uma versão ou fixe um save para protegê-lo da retenção automática.
                </p>
              </div>
              <Button
                disabled={!canRestore || deleteBusy || restoreBusy}
                title={
                  !canRestore
                    ? "Upload direto protegido: requer permissão de escrita e restauração habilitada no servidor."
                    : "Enviar arquivo de save manualmente para o servidor"
                }
                onClick={() => setUploadSnapshot(detail)}
              >
                <TimelineIcon name="upload" size={14} />
                Enviar save manual…
              </Button>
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
                              Atual
                            </span>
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
                        <Button
                          aria-label="Baixar cópia (.zip)"
                          title="Baixar cópia (.zip)"
                          onClick={() => void handleDownload(v.id, v.sha256)}
                        >
                          <TimelineIcon name="download" size={14} />
                          Baixar
                        </Button>
                        {!isCurrent ? (
                          <button
                            type="button"
                            className={styles.restoreSlotBtn}
                            disabled={!canRestore || deleteBusy}
                            aria-label="Restaurar"
                            title={
                              !canRestore
                                ? "Requer permissão de restauração no servidor."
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
                        ) : null}
                        <ActionMenu
                          ariaLabel={`Mais ações para ${v.filename}`}
                          items={[
                            {
                              id: "note",
                              label: "Editar nota",
                              disabled: !canWrite,
                              onSelect: () => {
                                setEditingNoteId(editingNoteId === v.id ? null : v.id);
                                setNoteDraft(v.note);
                              },
                            },
                            {
                              id: "pin",
                              label: v.pinned ? "Desafixar versão" : "Fixar versão",
                              disabled: !canWrite,
                              onSelect: () => void handleTogglePin(v.id, v.pinned),
                            },
                            {
                              id: "delete",
                              label: "Excluir versão…",
                              danger: true,
                              dividerBefore: true,
                              disabled: !canRestore || deleteBusy,
                              description: v.pinned ? "Versão fixada" : undefined,
                              onSelect: () => {
                                setDeleteVersionId(v.id);
                                setRestoreVersionId(null);
                                setShowGameDeleteConfirm(false);
                              },
                            },
                          ]}
                        />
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
                            aria-label="Digite CONFIRMAR para aplicar restauração"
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
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      ) : null}

      {detail && detailTab === "options" ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {canRestore && backend.isTauri && <>
            {matchedPcGame?.accessible && matchedPcGame.path && matchedPcGame.enabled && (
              <LinkSaveSet key={`pc-${detail.id}`} agent="pc" game={matchedPcGame.name}
                gameId={detail.id} root={matchedPcGame.path} />
            )}
            {matchedSwitchGame?.exists && (
              <LinkSaveSet key={`switch-${detail.id}`} agent="switch" game={matchedSwitchGame.name}
                gameId={detail.id} root={matchedSwitchGame.localDir} />
            )}
          </>}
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
            <Button disabled={!canWrite} onClick={() => void handleSaveRetention()}>
              Salvar retenção
            </Button>
          </Panel>

          {isPcGame || matchedPcGame ? (
            <Panel>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
                <div>
                  <h2 className={styles.versionsTitle}>Desinstalar deste PC</h2>
                  <p className={styles.meta}>
                    Remove pasta local, atalho Steam, arquivos .desktop e prefixo Proton. Seus saves no servidor permanecem intactos.
                  </p>
                </div>
                <Button tone="danger" onClick={() => setUninstallOpen(true)}>
                  Desinstalar deste PC…
                </Button>
              </div>
            </Panel>
          ) : null}

          <Panel>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
              <div>
                <h2 className={styles.versionsTitle}>Zona de perigo</h2>
                <p className={styles.meta}>
                  Apaga definitivamente todas as versões e snapshots deste jogo no servidor.
                </p>
              </div>
              <Button
                tone="danger"
                disabled={!canRestore || deleteBusy}
                onClick={() => {
                  setShowGameDeleteConfirm(true);
                  setDeleteVersionId(null);
                  setRestoreVersionId(null);
                }}
              >
                Apagar todos os saves…
              </Button>
            </div>
          </Panel>
        </div>
      ) : null}

      {detail ? (
        <ConfirmDialog
          open={deleteVersionId !== null}
          title={(() => {
            const target = detail.versions.find((item) => item.id === deleteVersionId);
            return target ? `Excluir ${target.filename}?` : "Excluir versão?";
          })()}
          description="Esta versão será removida permanentemente do servidor, dos snapshots e do histórico deste computador."
          consequence={(() => {
            const target = detail.versions.find((item) => item.id === deleteVersionId);
            if (!target) return undefined;
            if (detail.versions.length === 1) {
              return "Esta é a única versão deste jogo. Ao excluí-la, o jogo também será removido da biblioteca.";
            }
            if (target.pinned) {
              return "Esta versão está fixada (protegida contra limpeza automática) e mesmo assim será apagada.";
            }
            return "Não será possível desfazer esta exclusão.";
          })()}
          confirmLabel="Excluir versão"
          tone="danger"
          requireKeyword="CONFIRMAR"
          busy={deleteBusy}
          onCancel={() => {
            setDeleteVersionId(null);
          }}
          onConfirm={() => {
            if (deleteVersionId !== null) void handleDeleteVersionConfirm(deleteVersionId, "CONFIRMAR");
          }}
        />
      ) : null}

      {detail ? (
        <ManualSaveUploadDialog
          open={Boolean(uploadSnapshot && uploadSnapshot.id === numericId)}
          gameName={detail.name}
          initialTargetPath={uploadSnapshot?.versions[0]?.relativePath ?? ""}
          uploadBases={uploadSnapshot?.uploadBases}
          fromCache={Boolean(uploadSnapshot?.fromCache)}
          busy={uploadBusy}
          onClose={() => setUploadSnapshot(null)}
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

      {detail ? (
        <UninstallGameSheet
          open={uninstallOpen}
          gameName={localPcGameName || detail.name}
          appId={
            gamePrefixCtx?.binding?.appId ??
            gamePrefixCtx?.activePrefix?.linkedGames[0]?.appId ??
            null
          }
          onClose={() => setUninstallOpen(false)}
          onOpenPcSync={() => {
            setUninstallOpen(false);
            navigate("/pc-sync");
          }}
          onDeleteFromServer={
            canRestore
              ? () => {
                  setUninstallOpen(false);
                  setShowGameDeleteConfirm(true);
                }
              : undefined
          }
          onUninstalled={(res) => {
            setUninstallOpen(false);
            toast.success(
              res.warnings.length > 0
                ? `"${res.gameName}" limpo com aviso: ${res.warnings.join(" · ")}`
                : `"${res.gameName}" removido deste PC (saves preservados no servidor).`,
            );
            void backend.refreshPcAgent();
            void loadDetail();
          }}
        />
      ) : null}
    </div>
  );
}
