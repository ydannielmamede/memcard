import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useFocusTrap } from "../../hooks/useFocusTrap";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { Tag } from "../../components/ui/Tag";
import { ToggleSwitch } from "../../components/ui/ToggleSwitch";
import { pluralize } from "../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  DetectedLibraryGameDto,
  ExecutableCandidateDto,
  GameCommitPipelineResultDto,
  GameExecutionKind,
  GameSourceInspectionDto,
  InstallProgressEventDto,
  LudusaviMatchDto,
  ProtonToolDto,
  SgdbArtworkBundleDto,
  StorageLibraryDto,
} from "../../services/types";
import {
  findLibraryForPath,
  isLibraryPrefixCompatible,
} from "../prefixes/prefixFormat";
import { formatBytes, formatEta, gameInitials } from "./formatBytes";
import styles from "./AddGameSheet.module.css";

type SourceTab = "folder" | "archive" | "installer";

type AddGameSheetProps = {
  steamRunning: boolean;
  libraries: StorageLibraryDto[];
  protonTools: ProtonToolDto[];
  createDesktopIconsOnDesktop?: boolean;
  initialDetectedGame?: DetectedLibraryGameDto | null;
  onClose: () => void;
  onCompleted: (result: GameCommitPipelineResultDto) => void;
};

export function AddGameSheet({
  steamRunning,
  libraries,
  protonTools,
  createDesktopIconsOnDesktop = true,
  initialDetectedGame = null,
  onClose,
  onCompleted,
}: AddGameSheetProps) {
  const defaultLibrary = useMemo(() => {
    const online = libraries.filter((l) => l.status === "online");
    return (
      online.find((l) => l.isDefault && l.supportsLinuxPrefixes) ??
      online.find((l) => l.supportsLinuxPrefixes) ??
      online[0] ??
      null
    );
  }, [libraries]);

  const defaultProton = useMemo(() => {
    return (
      protonTools.find((t) => t.isDefaultRecommended && t.healthy) ??
      protonTools.find((t) => t.healthy) ??
      protonTools[0] ??
      null
    );
  }, [protonTools]);

  const [step, setStep] = useState<1 | 2>(initialDetectedGame ? 2 : 1);
  const [sourceTab, setSourceTab] = useState<SourceTab>("archive");
  const [sourcePath, setSourcePath] = useState(initialDetectedGame?.folderPath ?? "");
  const [inspection, setInspection] = useState<GameSourceInspectionDto | null>(null);
  const [targetLibraryId, setTargetLibraryId] = useState(
    initialDetectedGame?.libraryId ?? defaultLibrary?.id ?? "",
  );
  const [moveToLibrary, setMoveToLibrary] = useState(false);
  const [deleteArchiveAfter, setDeleteArchiveAfter] = useState(false);
  const [installerProtonId, setInstallerProtonId] = useState(defaultProton?.id ?? "");
  const [ensureVcredist, setEnsureVcredist] = useState(true);

  const [progress, setProgress] = useState<InstallProgressEventDto | null>(null);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Step 2 state
  const [gameName, setGameName] = useState(initialDetectedGame?.folderName ?? "");
  const [gameKind, setGameKind] = useState<GameExecutionKind>(
    initialDetectedGame?.gameKind === "native_recomp" ? "native_recomp" : "windows",
  );
  const [selectedExe, setSelectedExe] = useState(initialDetectedGame?.candidateExe ?? "");
  const [prefixMode, setPrefixMode] = useState<"isolated_library" | "steam_auto" | "shared_existing" | "none">(
    defaultLibrary?.supportsLinuxPrefixes && defaultLibrary.subdirs.prefixes
      ? "isolated_library"
      : "steam_auto",
  );
  const [prefixLibraryId, setPrefixLibraryId] = useState(
    initialDetectedGame?.libraryId ?? defaultLibrary?.id ?? "",
  );
  const [prefixLibraryManuallyChosen, setPrefixLibraryManuallyChosen] = useState(false);
  const [protonToolId, setProtonToolId] = useState(defaultProton?.id ?? "");
  const [editingPrefix, setEditingPrefix] = useState(false);

  const [ludusaviMatches, setLudusaviMatches] = useState<LudusaviMatchDto[]>([]);
  const [ludusaviTitle, setLudusaviTitle] = useState(initialDetectedGame?.ludusaviTitle ?? "");
  const [customSavePaths, setCustomSavePaths] = useState<string[]>([]);
  const [switchJksvFolder, setSwitchJksvFolder] = useState(initialDetectedGame?.folderName ?? "");
  const [armAutoSync, setArmAutoSync] = useState(true);

  const [sgdbBundle, setSgdbBundle] = useState<SgdbArtworkBundleDto | null>(null);
  const [selectedCoverUrl, setSelectedCoverUrl] = useState<string | null>(null);
  const [selectedIconUrl, setSelectedIconUrl] = useState<string | null>(null);
  const [localCoverPath, setLocalCoverPath] = useState<string | null>(null);
  const [localIconPath, setLocalIconPath] = useState<string | null>(null);
  const [coverPreviewDataUrl, setCoverPreviewDataUrl] = useState<string | null>(null);
  const [iconPreviewDataUrl, setIconPreviewDataUrl] = useState<string | null>(null);
  const [thumbPreviews, setThumbPreviews] = useState<Record<string, string>>({});
  const [showArtPicker, setShowArtPicker] = useState(false);
  const [installedPrefixPath, setInstalledPrefixPath] = useState<string | null>(null);

  const previewCacheRef = useMemo(() => new Map<string, string>(), []);
  const sgdbRequestIdRef = useRef(0);
  const lastSearchedSgdbNameRef = useRef("");
  const localCoverPathRef = useRef<string | null>(null);
  const localIconPathRef = useRef<string | null>(null);
  localCoverPathRef.current = localCoverPath;
  localIconPathRef.current = localIconPath;

  const coverSource = localCoverPath ?? selectedCoverUrl;
  const iconSource = localIconPath ?? selectedIconUrl;

  useEffect(() => {
    let active = true;
    if (!coverSource) {
      setCoverPreviewDataUrl(null);
      return;
    }
    const cached = previewCacheRef.get(coverSource);
    if (cached) {
      setCoverPreviewDataUrl(cached);
      return;
    }
    setCoverPreviewDataUrl(null);
    void tauriClient
      .gameFetchImagePreview(coverSource)
      .then((dataUrl) => {
        if (!active || !dataUrl) return;
        previewCacheRef.set(coverSource, dataUrl);
        setCoverPreviewDataUrl(dataUrl);
      })
      .catch(() => {
        if (active) setCoverPreviewDataUrl(null);
      });
    return () => {
      active = false;
    };
  }, [coverSource, previewCacheRef]);

  useEffect(() => {
    let active = true;
    if (!iconSource) {
      setIconPreviewDataUrl(null);
      return;
    }
    const cached = previewCacheRef.get(iconSource);
    if (cached) {
      setIconPreviewDataUrl(cached);
      return;
    }
    setIconPreviewDataUrl(null);
    void tauriClient
      .gameFetchImagePreview(iconSource)
      .then((dataUrl) => {
        if (!active || !dataUrl) return;
        previewCacheRef.set(iconSource, dataUrl);
        setIconPreviewDataUrl(dataUrl);
      })
      .catch(() => {
        if (active) setIconPreviewDataUrl(null);
      });
    return () => {
      active = false;
    };
  }, [iconSource, previewCacheRef]);

  const fetchedThumbsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (!showArtPicker || !sgdbBundle?.verticalGrids.length) return;
    let active = true;
    for (const g of sgdbBundle.verticalGrids) {
      const src = g.thumb || g.url;
      if (!src || fetchedThumbsRef.current.has(g.url)) continue;
      fetchedThumbsRef.current.add(g.url);
      const cached = previewCacheRef.get(src);
      if (cached) {
        setThumbPreviews((prev) => ({ ...prev, [g.url]: cached }));
        continue;
      }
      void tauriClient
        .gameFetchImagePreview(src)
        .then((dataUrl) => {
          if (!active || !dataUrl) return;
          previewCacheRef.set(src, dataUrl);
          setThumbPreviews((prev) => ({ ...prev, [g.url]: dataUrl }));
        })
        .catch(() => {
          fetchedThumbsRef.current.delete(g.url);
        });
    }
    return () => {
      active = false;
    };
  }, [showArtPicker, sgdbBundle, previewCacheRef]);

  const gameInstallLibrary = useMemo(() => {
    const movingIntoTarget =
      sourceTab !== "folder" || (moveToLibrary && !initialDetectedGame);
    if (movingIntoTarget && targetLibraryId) {
      return libraries.find((l) => l.id === targetLibraryId) ?? null;
    }
    if (initialDetectedGame?.libraryId) {
      return libraries.find((l) => l.id === initialDetectedGame.libraryId) ?? null;
    }
    return findLibraryForPath(selectedExe || sourcePath, libraries);
  }, [sourceTab, moveToLibrary, initialDetectedGame, targetLibraryId, libraries, selectedExe, sourcePath]);

  useEffect(() => {
    if (!targetLibraryId && defaultLibrary) {
      setTargetLibraryId(defaultLibrary.id);
    }
    if (!prefixLibraryManuallyChosen) {
      const preferred =
        gameInstallLibrary && isLibraryPrefixCompatible(gameInstallLibrary)
          ? gameInstallLibrary
          : defaultLibrary;
      if (preferred && preferred.id !== prefixLibraryId) {
        setPrefixLibraryId(preferred.id);
      }
    }
    if (!protonToolId && defaultProton) {
      setProtonToolId(defaultProton.id);
    }
    if (!installerProtonId && defaultProton) {
      setInstallerProtonId(defaultProton.id);
    }
  }, [
    defaultLibrary,
    defaultProton,
    gameInstallLibrary,
    installerProtonId,
    prefixLibraryId,
    prefixLibraryManuallyChosen,
    protonToolId,
    targetLibraryId,
  ]);

  const sheetRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();
  useFocusTrap(sheetRef, {
    active: true,
    onEscape: onClose,
    disableEscape: busy,
    autoFocus: true,
  });

  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void tauriClient
      .subscribeInstallProgress((payload) => {
        if (disposed) return;
        setProgress(payload);
      })
      .then((fn) => {
        if (disposed) fn();
        else unlisten = fn;
      })
      .catch(() => {});
    return () => {
      disposed = true;
      if (unlisten) unlisten();
    };
  }, []);

  const searchSgdbForName = async (name: string) => {
    const trimmed = name.trim();
    if (!trimmed) return;
    lastSearchedSgdbNameRef.current = trimmed;
    const reqId = ++sgdbRequestIdRef.current;
    try {
      const bundle = await tauriClient.gameSearchSgdbArtwork(trimmed);
      if (reqId !== sgdbRequestIdRef.current) return;
      if (bundle) {
        setSgdbBundle(bundle);
        setThumbPreviews({});
        if (!localCoverPathRef.current) {
          setSelectedCoverUrl(bundle.verticalGrids[0]?.url ?? null);
        }
        if (!localIconPathRef.current) {
          setSelectedIconUrl(bundle.icons[0]?.url ?? null);
        }
      }
    } catch {
      if (reqId !== sgdbRequestIdRef.current) return;
      setSgdbBundle(null);
    }
  };

  const hydrateReviewMetadata = async (name: string, kind: GameExecutionKind) => {
    const trimmed = name.trim();
    if (!trimmed) return;
    lastSearchedSgdbNameRef.current = trimmed;
    if (kind === "windows") {
      try {
        const matches = await tauriClient.gameLookupLudusaviTitles(trimmed);
        if (Array.isArray(matches)) {
          setLudusaviMatches(matches);
          if (matches.length > 0) {
            setLudusaviTitle((prev) => prev || matches[0].title);
          }
        }
      } catch {
        setLudusaviMatches([]);
      }
    }
    await searchSgdbForName(trimmed);
  };

  useEffect(() => {
    if (step !== 2) return;
    const trimmed = gameName.trim();
    if (!trimmed || trimmed === lastSearchedSgdbNameRef.current) return;
    const timer = window.setTimeout(() => {
      void searchSgdbForName(trimmed);
    }, 450);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, gameName]);

  useEffect(() => {
    if (!initialDetectedGame) return;
    let active = true;
    void (async () => {
      try {
        const insp = await tauriClient.gameInspectSource(
          initialDetectedGame.folderPath,
          initialDetectedGame.gameKind,
        );
        if (!active) return;
        if (insp) {
          setInspection(insp);
          setGameName(insp.suggestedName);
          const nextKind: GameExecutionKind =
            insp.suggestedKind === "native_recomp" ? "native_recomp" : "windows";
          setGameKind(nextKind);
          if (insp.candidates.length > 0) {
            setSelectedExe(insp.candidates[0].path);
          }
          setSwitchJksvFolder(insp.suggestedName);
          void hydrateReviewMetadata(insp.suggestedName, nextKind);
        }
      } catch (err) {
        if (active) setErrorMsg(normalizeCommandError(err).message);
      }
    })();
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialDetectedGame]);

  const selectedLibrary = useMemo(
    () => libraries.find((l) => l.id === targetLibraryId) ?? null,
    [libraries, targetLibraryId],
  );

  const selectedPrefixLibrary = useMemo(
    () => libraries.find((l) => l.id === prefixLibraryId) ?? defaultLibrary,
    [defaultLibrary, libraries, prefixLibraryId],
  );

  const handlePickSource = async () => {
    setErrorMsg(null);
    try {
      const picked =
        sourceTab === "folder"
          ? await tauriClient.pickLocalDirectory()
          : await tauriClient.gamePickSourceFile(sourceTab === "archive" ? "archive" : "installer");
      if (!picked) return;
      setSourcePath(picked);
      const insp = await tauriClient.gameInspectSource(
        picked,
        sourceTab === "installer" ? "installer" : undefined,
      );
      if (insp) {
        setInspection(insp);
        setGameName(insp.suggestedName);
        const nextKind: GameExecutionKind =
          insp.suggestedKind === "native_recomp" ? "native_recomp" : "windows";
        setGameKind(nextKind);
        setSelectedExe(insp.candidates[0]?.path ?? "");
        setSwitchJksvFolder(insp.suggestedName);
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    }
  };

  const handleStep1Advance = async () => {
    if (!sourcePath.trim()) {
      setErrorMsg("Escolha uma pasta ou arquivo antes de continuar.");
      return;
    }
    setErrorMsg(null);

    if (sourceTab === "folder") {
      setBusy(true);
      try {
        const insp = inspection ?? (await tauriClient.gameInspectSource(sourcePath));
        if (insp) {
          setInspection(insp);
          setGameName(insp.suggestedName);
          const nextKind: GameExecutionKind =
            insp.suggestedKind === "native_recomp" ? "native_recomp" : "windows";
          setGameKind(nextKind);
          setSelectedExe(insp.candidates[0]?.path ?? "");
          setSwitchJksvFolder(insp.suggestedName);
          setStep(2);
          void hydrateReviewMetadata(insp.suggestedName, nextKind);
        }
      } catch (err) {
        setErrorMsg(normalizeCommandError(err).message);
      } finally {
        setBusy(false);
      }
      return;
    }

    if (!targetLibraryId) {
      setErrorMsg("Selecione uma biblioteca MemCardLibrary de destino.");
      return;
    }

    if (sourceTab === "archive") {
      setBusy(true);
      setProgress(null);
      try {
        const folderName = (gameName.trim() || inspection?.suggestedName || "Jogo").trim();
        const res = await tauriClient.gameExtractArchive({
          archivePath: sourcePath,
          libraryId: targetLibraryId,
          gameKind,
          folderName,
          deleteArchiveAfter,
        });
        setInspection(res.inspection);
        setGameName(res.inspection.suggestedName);
        const nextKind: GameExecutionKind =
          res.inspection.suggestedKind === "native_recomp" ? "native_recomp" : "windows";
        setGameKind(nextKind);
        setSelectedExe(res.inspection.candidates[0]?.path ?? "");
        setSwitchJksvFolder(res.inspection.suggestedName);
        setStep(2);
        void hydrateReviewMetadata(res.inspection.suggestedName, nextKind);
      } catch (err) {
        setErrorMsg(normalizeCommandError(err).message);
      } finally {
        setBusy(false);
      }
      return;
    }

    // Installer mode
    setBusy(true);
    setProgress(null);
    try {
      const name = (gameName.trim() || inspection?.suggestedName || "Jogo").trim();
      const res = await tauriClient.gameRunWindowsInstaller({
        installerPath: sourcePath,
        libraryId: targetLibraryId,
        gameName: name,
        protonToolId: installerProtonId || null,
        ensureVcredist,
      });
      setInstalledPrefixPath(res.prefixPath);
      setPrefixMode("shared_existing");
      setInspection(res.inspection);
      setGameName(res.inspection.suggestedName || name);
      setGameKind("windows");
      setSelectedExe(res.inspection.candidates[0]?.path ?? "");
      setStep(2);
      void hydrateReviewMetadata(res.inspection.suggestedName || name, "windows");
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleCancelActiveOp = async () => {
    if (!progress?.operationId) return;
    try {
      await tauriClient.cancelOperation(progress.operationId);
    } catch {
      // ignore cancellation error if already finished
    }
  };

  const handlePickCustomSaveDir = async () => {
    try {
      const dir = await tauriClient.pickLocalDirectory();
      if (!dir) return;
      setCustomSavePaths((prev) => (prev.includes(dir) ? prev : [...prev, dir]));
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    }
  };

  const handlePickLocalCover = async () => {
    try {
      const img = await tauriClient.gamePickSourceFile("image");
      if (img) {
        setLocalCoverPath(img);
        setSelectedCoverUrl(null);
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    }
  };

  const handlePickLocalIcon = async () => {
    try {
      const img = await tauriClient.gamePickSourceFile("image");
      if (img) {
        setLocalIconPath(img);
        setSelectedIconUrl(null);
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    }
  };

  const handleCommit = async (closeSteamFirst: boolean) => {
    if (!gameName.trim() || !selectedExe.trim()) {
      setErrorMsg("Informe o nome do jogo e selecione o executável principal.");
      return;
    }
    setBusy(true);
    setErrorMsg(null);
    try {
      const result = await tauriClient.gameCommitPipeline({
        gameName: gameName.trim(),
        gameKind,
        exePath: selectedExe.trim(),
        startDir: null,
        moveToLibraryId:
          sourceTab === "folder" && moveToLibrary && !initialDetectedGame
            ? targetLibraryId || null
            : null,
        prefixMode: gameKind === "native_recomp" ? "none" : prefixMode,
        prefixLibraryId:
          gameKind === "windows" && prefixMode === "isolated_library"
            ? prefixLibraryId || null
            : null,
        existingPrefixPath:
          gameKind === "windows" && prefixMode === "shared_existing"
            ? installedPrefixPath
            : null,
        protonToolId: gameKind === "windows" ? protonToolId || null : null,
        ludusaviTitle: gameKind === "windows" ? ludusaviTitle.trim() || gameName.trim() : null,
        customSavePaths,
        switchJksvFolder: gameKind === "native_recomp" ? switchJksvFolder.trim() || gameName.trim() : null,
        armAutoSync,
        coverUrl: selectedCoverUrl,
        heroUrl: sgdbBundle?.heroes[0]?.url ?? null,
        logoUrl: sgdbBundle?.logos[0]?.url ?? null,
        horizontalGridUrl: sgdbBundle?.horizontalGrids[0]?.url ?? null,
        iconUrl: selectedIconUrl,
        localCoverPath,
        localIconPath,
        detectedGameId: initialDetectedGame?.id ?? null,
        closeSteamFirst,
        reopenSteam: false,
      });
      onCompleted(result);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const candidates: ExecutableCandidateDto[] = inspection?.candidates ?? [];
  const chosenProtonLabel =
    protonTools.find((t) => t.id === protonToolId)?.displayName ?? "Padrão Steam";
  const destSubdir = gameKind === "native_recomp" ? "recomps" : "pc-games";
  const sourceBaseName = sourcePath ? sourcePath.split("/").pop() ?? sourcePath : "";
  const activeCoverPreview = coverPreviewDataUrl;
  const activeIconPreview = iconPreviewDataUrl;
  const etaText = formatEta(progress?.etaSecs);

  return (
    <div
      className={styles.overlay}
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div
        ref={sheetRef}
        tabIndex={-1}
        className={styles.sheet}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <div className={styles.header}>
          <div className={styles.headerText}>
            <span className={styles.stepPill}>
              {step === 1 ? "Passo 1 de 2 · Origem e preparação" : "Passo 2 de 2 · Revisão inteligente"}
            </span>
            <h2 id={titleId} className={styles.title}>
              {step === 1 ? "Adicionar jogo" : `Revisar e finalizar — ${gameName || "Novo jogo"}`}
            </h2>
            <p className={styles.subtitle}>
              {step === 1
                ? "Escolha a origem do jogo. O MemCard prepara pasta, prefixo, Steam, Auto Sync e .desktop."
                : "Tudo foi detectado automaticamente. Ajuste o que quiser ou confirme em 1 clique."}
            </p>
          </div>
          <button
            type="button"
            className={styles.closeBtn}
            aria-label="Fechar"
            disabled={busy}
            onClick={onClose}
          >
            <ActionIcon name="x" size={16} />
          </button>
        </div>

        {errorMsg ? (
          <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
            {errorMsg}
          </Callout>
        ) : null}

        {step === 1 ? (
          <>
            <SegmentedControl<SourceTab>
              ariaLabel="Tipo de origem do jogo"
              value={sourceTab}
              onChange={(next) => {
                setSourceTab(next);
                setSourcePath("");
                setInspection(null);
                setErrorMsg(null);
              }}
              options={[
                { value: "folder", label: "Pasta pronta" },
                { value: "archive", label: "Arquivo compactado" },
                { value: "installer", label: "Instalador .exe (Proton)" },
              ]}
            />

            <div className={styles.sourcePickerBox}>
              <div className={styles.sourceInfo}>
                <span className={styles.sourceIcon} aria-hidden="true">
                  <ActionIcon
                    name={sourceTab === "archive" ? "archive" : sourceTab === "folder" ? "folder" : "monitor"}
                    size={18}
                  />
                </span>
                <div className={styles.sourceMeta}>
                  <span className={styles.sourceName}>
                    {sourceBaseName || (sourceTab === "folder" ? "Nenhuma pasta selecionada" : "Nenhum arquivo selecionado")}
                  </span>
                  <span className={styles.sourceSub}>
                    {sourcePath
                      ? [
                          inspection?.sizeBytes ? formatBytes(inspection.sizeBytes) : null,
                          inspection?.archiveFormat ? inspection.archiveFormat.toUpperCase() : null,
                          sourcePath,
                        ]
                          .filter(Boolean)
                          .join(" · ")
                      : sourceTab === "archive"
                        ? "Formatos aceitos: .zip, .7z, .rar, .tar.gz, .tar.xz, .tar.zst"
                        : sourceTab === "installer"
                          ? "Selecione um setup.exe ou install.exe para rodar via Proton"
                          : "Selecione a pasta já extraída do jogo"}
                  </span>
                </div>
              </div>
              <Button disabled={busy} onClick={() => void handlePickSource()}>
                {sourcePath
                  ? sourceTab === "folder"
                    ? "Trocar pasta…"
                    : "Trocar arquivo…"
                  : sourceTab === "folder"
                    ? "Escolher pasta…"
                    : "Escolher arquivo…"}
              </Button>
            </div>

            <div className={styles.field}>
              <label className={styles.fieldLabel} htmlFor="add-game-library-select">
                Biblioteca de destino (MemCardLibrary)
              </label>
              <select
                id="add-game-library-select"
                className={styles.select}
                value={targetLibraryId}
                disabled={busy}
                onChange={(e) => setTargetLibraryId(e.target.value)}
              >
                {libraries.length === 0 ? (
                  <option value="">Nenhuma biblioteca configurada</option>
                ) : (
                  libraries.map((lib) => (
                    <option key={lib.id} value={lib.id} disabled={lib.status !== "online"}>
                      {lib.label}
                      {lib.freeBytes != null ? ` · ${formatBytes(lib.freeBytes)} livres` : ""}
                      {lib.filesystem ? ` · ${lib.filesystem}` : ""}
                      {lib.supportsLinuxPrefixes ? " · POSIX OK" : " · sem POSIX"}
                    </option>
                  ))
                )}
              </select>
              {selectedLibrary && (sourceTab !== "folder" || moveToLibrary) ? (
                <span className={styles.destPreview}>
                  Destino final: {selectedLibrary.rootPath.replace(/\/+$/, "")}/{destSubdir}/
                  {gameName.trim() || inspection?.suggestedName || "<jogo>"}
                </span>
              ) : null}
            </div>

            {sourceTab === "folder" ? (
              <label className={styles.checkboxRow}>
                <input
                  type="checkbox"
                  checked={moveToLibrary}
                  onChange={(e) => setMoveToLibrary(e.target.checked)}
                />
                <span>Mover pasta para a biblioteca MemCardLibrary selecionada</span>
              </label>
            ) : null}

            {sourceTab === "archive" ? (
              <label className={styles.checkboxRow}>
                <input
                  type="checkbox"
                  checked={deleteArchiveAfter}
                  onChange={(e) => setDeleteArchiveAfter(e.target.checked)}
                />
                <span>Remover arquivo compactado após extrair com sucesso (opcional)</span>
              </label>
            ) : null}

            {sourceTab === "installer" ? (
              <div className={styles.twoCol}>
                <div className={styles.field}>
                  <label className={styles.fieldLabel} htmlFor="installer-game-name">
                    Nome do jogo
                  </label>
                  <input
                    id="installer-game-name"
                    className={styles.input}
                    value={gameName}
                    placeholder="Ex.: nome do jogo"
                    onChange={(e) => setGameName(e.target.value)}
                  />
                </div>
                <div className={styles.field}>
                  <label className={styles.fieldLabel} htmlFor="installer-proton">
                    Versão do Proton
                  </label>
                  <select
                    id="installer-proton"
                    className={styles.select}
                    value={installerProtonId}
                    onChange={(e) => setInstallerProtonId(e.target.value)}
                  >
                    {protonTools.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.displayName} {t.healthy ? "(Saudável)" : "(Alerta)"}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            ) : null}

            {sourceTab === "installer" ? (
              <label className={styles.checkboxRow}>
                <input
                  type="checkbox"
                  checked={ensureVcredist}
                  onChange={(e) => setEnsureVcredist(e.target.checked)}
                />
                <span>Preparar Visual C++ 2015-2022 (VC_redist.x64) automaticamente quando necessário</span>
              </label>
            ) : null}

            {busy && progress ? (
              <div className={styles.progressCard} role="status" aria-live="polite">
                <div className={styles.progressTop}>
                  <strong>{progress.stage}</strong>
                  <span className={styles.progressStats}>
                    {progress.pct}%
                    {progress.bytesTotal > 0
                      ? ` · ${formatBytes(progress.bytesDone)} / ${formatBytes(progress.bytesTotal)}`
                      : ""}
                    {etaText ? ` · ${etaText}` : ""}
                  </span>
                </div>
                <div className={styles.progressTrack}>
                  <div className={styles.progressFill} style={{ width: `${progress.pct}%` }} />
                </div>
                <span className={styles.progressMsg}>{progress.message}</span>
              </div>
            ) : null}

            <Callout tone="info">
              Dica: na aba &quot;Instalador .exe (Proton)&quot;, o MemCard executa o setup.exe dentro
              de um prefixo isolado e compara os executáveis antes/depois para sugerir o binário
              final.
            </Callout>

            <div className={styles.footer}>
              <div className={styles.footerLeft}>
                {busy && progress ? (
                  <Button onClick={() => void handleCancelActiveOp()}>
                    {sourceTab === "archive" ? "Cancelar extração" : "Cancelar instalação"}
                  </Button>
                ) : (
                  <Button disabled={busy} onClick={onClose}>
                    Cancelar
                  </Button>
                )}
              </div>
              <div className={styles.footerRight}>
                <Button
                  tone="accent"
                  disabled={busy || !sourcePath.trim()}
                  onClick={() => void handleStep1Advance()}
                >
                  {sourceTab === "archive"
                    ? "Extrair e revisar…"
                    : sourceTab === "installer"
                      ? "Executar instalador…"
                      : "Avançar para revisão…"}
                </Button>
              </div>
            </div>
          </>
        ) : (
          <>
            <div className={styles.reviewTop}>
              <div className={styles.artColumn}>
                <div className={styles.coverFrame}>
                  {activeCoverPreview ? (
                    <img
                      src={activeCoverPreview}
                      alt={`Capa de ${gameName}`}
                      className={styles.coverImg}
                      onError={() => setCoverPreviewDataUrl(null)}
                    />
                  ) : (
                    <>
                      <span className={styles.coverInitials}>{gameInitials(gameName || "Jogo")}</span>
                      <span className={styles.coverFallbackLabel}>
                        {localCoverPath
                          ? localCoverPath.split("/").pop()
                          : sgdbBundle?.source === "none"
                            ? "Sem arte SGDB"
                            : coverSource
                              ? "Carregando capa…"
                              : "Buscando arte…"}
                      </span>
                    </>
                  )}
                  {sgdbBundle && sgdbBundle.source !== "none" ? (
                    <span className={styles.coverBadge}>SGDB</span>
                  ) : null}
                </div>
                <div className={styles.iconPreviewRow}>
                  <div className={styles.iconThumb}>
                    {activeIconPreview ? (
                      <img
                        src={activeIconPreview}
                        alt="Ícone real"
                        className={styles.iconThumbImg}
                        onError={() => setIconPreviewDataUrl(null)}
                      />
                    ) : (
                      <ActionIcon name="image" size={16} />
                    )}
                  </div>
                  <div className={styles.iconMeta}>
                    <span>
                      {localIconPath
                        ? "Ícone local selecionado"
                        : activeIconPreview || selectedIconUrl
                          ? "Ícone real ✓"
                          : "Sem ícone ainda"}
                    </span>
                    <button
                      type="button"
                      className={styles.linkBtn}
                      onClick={() => setShowArtPicker((v) => !v)}
                    >
                      Trocar arte…
                    </button>
                  </div>
                </div>
              </div>

              <div className={styles.formColumn}>
                <div className={styles.field}>
                  <label className={styles.fieldLabel} htmlFor="review-game-name">
                    Nome na Steam
                  </label>
                  <input
                    id="review-game-name"
                    className={styles.input}
                    value={gameName}
                    onChange={(e) => setGameName(e.target.value)}
                  />
                </div>

                <div className={styles.field}>
                  <span className={styles.fieldLabel}>Tipo de execução</span>
                  <SegmentedControl<GameExecutionKind>
                    ariaLabel="Tipo de execução do jogo"
                    value={gameKind}
                    onChange={setGameKind}
                    options={[
                      { value: "windows", label: "Windows (Proton)" },
                      { value: "native_recomp", label: "Nativo / Recompilado" },
                    ]}
                  />
                </div>

                <div className={styles.field}>
                  <label className={styles.fieldLabel} htmlFor="review-exe-select">
                    Executável principal
                  </label>
                  {candidates.length > 0 ? (
                    <select
                      id="review-exe-select"
                      className={styles.select}
                      value={selectedExe}
                      onChange={(e) => setSelectedExe(e.target.value)}
                    >
                      {candidates.map((c) => (
                        <option key={c.path} value={c.path}>
                          {c.relativePath}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id="review-exe-select"
                      className={styles.input}
                      value={selectedExe}
                      onChange={(e) => setSelectedExe(e.target.value)}
                    />
                  )}
                  {(inspection?.ignoredAuxCount ?? 0) > 0 ? (
                    <span className={styles.auxHint}>
                      ✓ Melhor candidato selecionado · {pluralize(inspection?.ignoredAuxCount ?? 0, "auxiliar ignorado", "auxiliares ignorados")}
                      {inspection?.ignoredAuxSamples.length
                        ? ` (${inspection.ignoredAuxSamples.join(", ")})`
                        : ""}
                    </span>
                  ) : null}
                </div>
              </div>
            </div>

            {showArtPicker ? (
              <div className={styles.artPickerPanel}>
                {(sgdbBundle?.verticalGrids.length ?? 0) > 0 ? (
                  <div className={styles.artPickerGrid}>
                    {sgdbBundle?.verticalGrids.map((g) => (
                      <button
                        key={g.url}
                        type="button"
                        className={[
                          styles.artChoice,
                          selectedCoverUrl === g.url ? styles.artChoiceActive : "",
                        ]
                          .filter(Boolean)
                          .join(" ")}
                        onClick={() => {
                          setSelectedCoverUrl(g.url);
                          setLocalCoverPath(null);
                        }}
                      >
                        {thumbPreviews[g.url] ? (
                          <img src={thumbPreviews[g.url]} alt="Opção de capa" />
                        ) : (
                          <ActionIcon name="image" size={16} />
                        )}
                      </button>
                    ))}
                  </div>
                ) : (
                  <span className={styles.destPreview}>
                    Nenhuma arte encontrada no SteamGridDB para este título.
                  </span>
                )}
                <div className={styles.footerLeft}>
                  <Button
                    disabled={busy || !gameName.trim()}
                    onClick={() => void searchSgdbForName(gameName)}
                  >
                    Buscar novamente
                  </Button>
                  <Button onClick={() => void handlePickLocalCover()}>Capa local…</Button>
                  <Button onClick={() => void handlePickLocalIcon()}>Ícone local…</Button>
                </div>
              </div>
            ) : null}

            <div className={styles.twoCol}>
              <div className={styles.subCard}>
                <div className={styles.subCardHead}>
                  <span className={styles.subCardTitle}>
                    <ActionIcon name="layers" size={14} />
                    {gameKind === "windows" ? "Prefixo & Proton" : "Execução nativa"}
                  </span>
                  {gameKind === "windows" ? (
                    <button
                      type="button"
                      className={styles.linkBtn}
                      onClick={() => setEditingPrefix((v) => !v)}
                    >
                      Alterar…
                    </button>
                  ) : null}
                </div>
                {gameKind === "windows" ? (
                  <>
                    <span className={styles.subCardDetail}>
                      {prefixMode === "isolated_library"
                        ? `Isolado · ${selectedPrefixLibrary?.label ?? "MemCardLibrary"}/prefixes`
                        : prefixMode === "shared_existing"
                          ? `Existente · ${installedPrefixPath ?? "selecionado"}`
                          : "Automático da Steam"}
                    </span>
                    <div className={styles.iconPreviewRow}>
                      {selectedPrefixLibrary?.supportsLinuxPrefixes ? (
                        <Tag tone="success">
                          ✓ {selectedPrefixLibrary.filesystem ?? "POSIX"} · POSIX
                        </Tag>
                      ) : null}
                      {prefixMode === "isolated_library" &&
                      gameInstallLibrary &&
                      selectedPrefixLibrary?.id === gameInstallLibrary.id &&
                      isLibraryPrefixCompatible(gameInstallLibrary) ? (
                        <Tag tone="info">Mesma biblioteca do jogo</Tag>
                      ) : null}
                      {prefixMode === "isolated_library" &&
                      gameInstallLibrary &&
                      !isLibraryPrefixCompatible(gameInstallLibrary) ? (
                        <Tag tone="warning">
                          Redirecionado ({gameInstallLibrary.filesystem ?? "não-POSIX"})
                        </Tag>
                      ) : null}
                      <Tag tone="neutral">{chosenProtonLabel}</Tag>
                    </div>
                    {editingPrefix ? (
                      <>
                        <select
                          aria-label="Modo do prefixo"
                          className={styles.select}
                          value={prefixMode}
                          onChange={(e) =>
                            setPrefixMode(
                              e.target.value as "isolated_library" | "steam_auto" | "shared_existing",
                            )
                          }
                        >
                          <option value="isolated_library">Isolado na MemCardLibrary</option>
                          <option value="steam_auto">Automático da Steam</option>
                        </select>
                        {prefixMode === "isolated_library" ? (
                          <select
                            aria-label="Biblioteca do prefixo"
                            className={styles.select}
                            value={prefixLibraryId}
                            onChange={(e) => {
                              setPrefixLibraryManuallyChosen(true);
                              setPrefixLibraryId(e.target.value);
                            }}
                          >
                            {libraries
                              .filter(isLibraryPrefixCompatible)
                              .map((lib) => (
                                <option key={lib.id} value={lib.id}>
                                  {lib.label}
                                  {gameInstallLibrary?.id === lib.id ? " (mesma do jogo)" : ""}
                                </option>
                              ))}
                          </select>
                        ) : null}
                        <select
                          aria-label="Versão do Proton para o jogo"
                          className={styles.select}
                          value={protonToolId}
                          onChange={(e) => setProtonToolId(e.target.value)}
                        >
                          {protonTools.map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.displayName} {t.healthy ? "(Saudável)" : "(Alerta)"}
                            </option>
                          ))}
                        </select>
                      </>
                    ) : null}
                  </>
                ) : (
                  <span className={styles.subCardDetail}>
                    Roda nativamente no Linux via memcard-switch-sync (sem Proton).
                  </span>
                )}
              </div>

              <div className={styles.subCard}>
                <div className={styles.subCardHead}>
                  <span className={styles.subCardTitle}>
                    <ActionIcon name="check" size={14} />
                    Saves &amp; Auto Sync
                  </span>
                  <button
                    type="button"
                    className={styles.linkBtn}
                    onClick={() => void handlePickCustomSaveDir()}
                  >
                    Pasta manual…
                  </button>
                </div>
                {gameKind === "windows" ? (
                  <>
                    {ludusaviMatches.length > 0 ? (
                      <select
                        aria-label="Perfil Ludusavi"
                        className={styles.select}
                        value={ludusaviTitle}
                        onChange={(e) => setLudusaviTitle(e.target.value)}
                      >
                        {ludusaviMatches.map((m) => (
                          <option key={m.title} value={m.title}>
                            Ludusavi: {m.title}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <Tag tone="info">Aguardando 1º save · pré-registro ativo</Tag>
                    )}
                    {customSavePaths.length > 0 ? (
                      <span className={styles.destPreview}>
                        {pluralize(customSavePaths.length, "pasta manual vinculada", "pastas manuais vinculadas")}
                      </span>
                    ) : null}
                  </>
                ) : (
                  <input
                    aria-label="Pasta JKSV no servidor"
                    className={styles.input}
                    value={switchJksvFolder}
                    placeholder="Nome da pasta JKSV"
                    onChange={(e) => setSwitchJksvFolder(e.target.value)}
                  />
                )}
                <div className={styles.toggleRow}>
                  <span>Armar Auto Sync antes do 1º save</span>
                  <ToggleSwitch
                    ariaLabel="Armar Auto Sync antes do primeiro save"
                    checked={armAutoSync}
                    onChange={setArmAutoSync}
                  />
                </div>
              </div>
            </div>

            {/* Elemento assinatura: Resumo do pipeline automático */}
            <div className={styles.pipelineCard}>
              <div className={styles.pipelineHead}>
                <span className={styles.pipelineTitle}>Resumo do pipeline automático</span>
                <span className={styles.pipelineNote}>
                  Tudo será aplicado de forma atômica com backup .memcard.bak
                </span>
              </div>
              <div className={styles.pipelineGrid}>
                <div className={styles.pipelineChip}>
                  <span className={styles.pipelineChipTitle}>✓ 1. Steam</span>
                  <span className={styles.pipelineChipSub}>
                    {inspection?.computedAppId
                      ? `AppID ${inspection.computedAppId}`
                      : "AppID calculado ao salvar"}{" "}
                    {sgdbBundle && sgdbBundle.source !== "none" ? "· Artes SGDB" : "· Atalho direto"}
                  </span>
                </div>
                <div className={styles.pipelineChip}>
                  <span className={styles.pipelineChipTitle}>
                    {gameKind === "windows" ? "✓ 2. Prefixo" : "✓ 2. Runtime"}
                  </span>
                  <span className={styles.pipelineChipSub}>
                    {gameKind === "windows"
                      ? `${prefixMode === "isolated_library" ? "Isolado" : prefixMode === "shared_existing" ? "Existente" : "Steam auto"} · ${chosenProtonLabel}`
                      : "Nativo Linux · sem Proton"}
                  </span>
                </div>
                <div className={styles.pipelineChip}>
                  <span className={styles.pipelineChipTitle}>✓ 3. Auto Sync</span>
                  <span className={styles.pipelineChipSub}>
                    {armAutoSync
                      ? gameKind === "windows"
                        ? ludusaviTitle
                          ? `Pré-registrado · ${ludusaviTitle}`
                          : "Pré-registro ativo"
                        : `JKSV · ${switchJksvFolder || gameName}`
                      : "Desativado (manual)"}
                  </span>
                </div>
                <div className={styles.pipelineChip}>
                  <span className={styles.pipelineChipTitle}>✓ 4. Atalho .desktop</span>
                  <span className={styles.pipelineChipSub}>
                    {createDesktopIconsOnDesktop ? "Menu + Desktop" : "Menu"} ·{" "}
                    {activeIconPreview || localIconPath ? "Ícone real" : "Sem ícone local"}
                  </span>
                </div>
              </div>
            </div>

            {steamRunning ? (
              <Callout tone="warning">
                Steam aberta agora — escolha &quot;Salvar na fila&quot; para aplicar ao fechar ou
                &quot;Fechar Steam e finalizar&quot; para jogar já.
              </Callout>
            ) : null}

            <div className={styles.footer}>
              <div className={styles.footerLeft}>
                {!initialDetectedGame ? (
                  <Button disabled={busy} onClick={() => setStep(1)}>
                    Voltar
                  </Button>
                ) : null}
                <Button disabled={busy} onClick={onClose}>
                  Cancelar
                </Button>
              </div>
              <div className={styles.footerRight}>
                {steamRunning ? (
                  <>
                    <Button disabled={busy} onClick={() => void handleCommit(false)}>
                      Salvar na fila
                    </Button>
                    <Button
                      tone="accent"
                      disabled={busy}
                      onClick={() => void handleCommit(true)}
                    >
                      Fechar Steam e finalizar
                    </Button>
                  </>
                ) : (
                  <Button
                    tone="accent"
                    disabled={busy}
                    onClick={() => void handleCommit(false)}
                  >
                    Finalizar e aplicar
                  </Button>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
