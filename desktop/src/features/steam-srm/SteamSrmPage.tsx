import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { AddGameSheet } from "../game-onboarding/AddGameSheet";
import { AutoDesktopLaunchersPanel } from "../game-onboarding/AutoDesktopLaunchersPanel";
import { DetectedGamesBanner } from "../game-onboarding/DetectedGamesBanner";
import { PendingSteamQueueCard } from "../game-onboarding/PendingSteamQueueCard";
import { pluralize } from "../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  AutomationSettingsSnapshotDto,
  DesktopLauncherPreviewDto,
  DetectedLibraryGameDto,
  GameCommitPipelineResultDto,
  ParserApplyResultDto,
  ParserDiffDto,
  PendingSteamShortcutDto,
  ProtonHealthReportDto,
  ProtonToolDto,
  SrmDetectionDto,
  SrmLibrarySuggestionDto,
  SrmParserEntryDto,
  SrmParserSpecDto,
  StorageLibraryDto,
} from "../../services/types";
import { SetupStepRow } from "./components/SetupStepRow";
import {
  normalizeDirKey,
  SrmParsersEditor,
  suggestParserTitle,
  validateParserDrafts,
  type SrmParserDraft,
} from "./components/SrmParsersEditor";
import {
  getSteamSrmSteps,
  STEAM_SRM_HEADER,
  type SteamSrmVariant,
} from "./mocks/steamSrmData";
import styles from "./SteamSrmPage.module.css";

const DEFAULT_PARSER_TITLE = "MemCard — Windows (Proton)";

function draftsFromEntries(entries: readonly SrmParserEntryDto[]): SrmParserDraft[] {
  if (entries.length === 0) {
    return [
      {
        key: "default-memcard",
        parserId: null,
        configTitle: DEFAULT_PARSER_TITLE,
        romDirectory: "",
        parserKind: "windows",
        compatToolName: "",
        disabled: false,
      },
    ];
  }
  return entries.map((entry, idx) => ({
    key: entry.parserId ? `saved-${entry.parserId}-${idx}` : `saved-idx-${idx}`,
    parserId: entry.parserId || null,
    configTitle: entry.configTitle,
    romDirectory: entry.romDirectory,
    parserKind: entry.parserKind ?? "windows",
    compatToolName: entry.compatToolName ?? "",
    disabled: entry.disabled,
    saved: entry,
  }));
}

function specsFromDrafts(drafts: readonly SrmParserDraft[]): SrmParserSpecDto[] {
  return drafts.map((draft) => ({
    parserId: draft.parserId ?? null,
    configTitle: draft.configTitle.trim(),
    romDirectory: draft.romDirectory.trim(),
    parserKind: draft.parserKind ?? "windows",
    compatToolName:
      (draft.parserKind ?? "windows") === "switch_recomp"
        ? ""
        : (draft.compatToolName ?? draft.saved?.compatToolName ?? ""),
    disabled: draft.disabled,
  }));
}

function areDraftsEqualToSaved(
  drafts: readonly SrmParserDraft[],
  saved: readonly SrmParserEntryDto[],
): boolean {
  if (drafts.length !== saved.length) return false;
  return drafts.every((draft, index) => {
    const entry = saved[index];
    if (!entry) return false;
    const sameCompat =
      (draft.parserKind ?? "windows") === "switch_recomp" ||
      (draft.compatToolName ?? entry.compatToolName ?? "").trim() ===
        (entry.compatToolName ?? "").trim();
    return (
      (draft.parserId ?? "") === entry.parserId &&
      draft.configTitle.trim() === entry.configTitle.trim() &&
      normalizeDirKey(draft.romDirectory) === normalizeDirKey(entry.romDirectory) &&
      (draft.parserKind ?? "windows") === (entry.parserKind ?? "windows") &&
      sameCompat &&
      draft.disabled === entry.disabled
    );
  });
}

function diffLineColor(op: string): string {
  switch (op) {
    case "+":
      return "var(--text-success)";
    case "~":
      return "var(--text-warning)";
    case "-":
      return "var(--text-error)";
    default:
      return "var(--text-muted-soft)";
  }
}

function normalizeVariant(variant?: string): SteamSrmVariant {
  return variant === "srm-closed" ? "srm-closed" : "default";
}

/**
 * Biblioteca Steam — fluxo único refinado segundo o frame aprovado `55:90` (Apple HIG).
 */
export function SteamSrmPage({ variant }: { variant?: string }) {
  const backend = useBackend();
  const toast = useOptionalToast();
  const nextDraftKeyRef = useRef(1);
  const selectedSrmDirRef = useRef<string | null>(null);
  const [detection, setDetection] = useState<SrmDetectionDto | null>(null);
  const [selectedSrmDir, setSelectedSrmDir] = useState<string | null>(null);
  const [activeConfigPath, setActiveConfigPath] = useState<string | null>(null);
  const [savedParsers, setSavedParsers] = useState<SrmParserEntryDto[]>([]);
  const [librarySuggestions, setLibrarySuggestions] = useState<SrmLibrarySuggestionDto[]>([]);
  const [externalParsersCount, setExternalParsersCount] = useState(0);
  const [parserDrafts, setParserDrafts] = useState<SrmParserDraft[]>(() => draftsFromEntries([]));
  const [parserDiff, setParserDiff] = useState<ParserDiffDto | null>(null);
  const [parserResult, setParserResult] = useState<ParserApplyResultDto | null>(null);
  const [launchersPreview, setLaunchersPreview] = useState<DesktopLauncherPreviewDto | null>(null);
  const [lastOrphansRemoved, setLastOrphansRemoved] = useState(0);
  const [detectedGames, setDetectedGames] = useState<DetectedLibraryGameDto[]>([]);
  const [pendingQueue, setPendingQueue] = useState<PendingSteamShortcutDto[]>([]);
  const [libraries, setLibraries] = useState<StorageLibraryDto[]>([]);
  const [automationSettings, setAutomationSettings] = useState<AutomationSettingsSnapshotDto | null>(null);
  const [addGameOpen, setAddGameOpen] = useState(false);
  const [configureDetectedGame, setConfigureDetectedGame] = useState<DetectedLibraryGameDto | null>(null);
  const [protonHealth, setProtonHealth] = useState<ProtonHealthReportDto | null>(null);
  const [protonTools, setProtonTools] = useState<ProtonToolDto[]>([]);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const loadParsersForDir = useCallback(async (targetDir: string | null) => {
    if (!targetDir) {
      setActiveConfigPath(null);
      setSavedParsers([]);
      setExternalParsersCount(0);
      setParserDrafts(draftsFromEntries([]));
      return;
    }
    const listed = await tauriClient.listSrmParsers(targetDir);
    if (listed) {
      setActiveConfigPath(listed.configPath);
      setSavedParsers(listed.parsers);
      setExternalParsersCount(listed.externalParsersCount);
      setParserDrafts(draftsFromEntries(listed.parsers));
    }
  }, []);

  const loadEnvironment = useCallback(
    async (preferredDir?: string) => {
      if (!backend.isTauri) return;
      setBusy(true);
      setErrorMsg(null);
      try {
        const det = await tauriClient.detectSrm();
        setDetection(det);

        const preferred = preferredDir ?? selectedSrmDirRef.current;
        const targetDir =
          preferred && det.srmUserDataDirs.includes(preferred)
            ? preferred
            : (det.srmUserDataDirs[0] ?? null);
        selectedSrmDirRef.current = targetDir;
        setSelectedSrmDir(targetDir);

        try {
          await loadParsersForDir(targetDir);
        } catch (err) {
          setErrorMsg(normalizeCommandError(err).message);
        }

        try {
          const suggestions = await tauriClient.listStorageSrmSuggestions();
          setLibrarySuggestions(Array.isArray(suggestions) ? suggestions : []);
        } catch {
          setLibrarySuggestions([]);
        }

        if (det.shortcutsFiles.length > 0) {
          try {
            const prev = await tauriClient.previewSrmDesktopLaunchers();
            setLaunchersPreview(prev);
          } catch (err) {
            setErrorMsg(normalizeCommandError(err).message);
          }
        } else {
          setLaunchersPreview(null);
        }

        try {
          const health = await tauriClient.inspectProtonHealth(undefined, targetDir ?? undefined);
          setProtonHealth(health);
        } catch {
          setProtonHealth(null);
        }

        try {
          const tools = await tauriClient.prefixListProtonTools();
          setProtonTools(Array.isArray(tools) ? tools : []);
        } catch {
          setProtonTools([]);
        }

        try {
          const detGames = await tauriClient.gameListDetected();
          setDetectedGames(Array.isArray(detGames) ? detGames : []);
        } catch {
          setDetectedGames([]);
        }

        try {
          const queue = await tauriClient.steamListPendingQueue();
          setPendingQueue(Array.isArray(queue) ? queue : []);
        } catch {
          setPendingQueue([]);
        }

        try {
          const libs = await tauriClient.listStorageLibraries();
          setLibraries(Array.isArray(libs) ? libs : []);
        } catch {
          setLibraries([]);
        }

        try {
          const autoCfg = await tauriClient.automationSettingsGet();
          if (autoCfg) setAutomationSettings(autoCfg);
        } catch {
          // keep current settings state
        }
      } catch (err) {
        setErrorMsg(normalizeCommandError(err).message);
      } finally {
        setBusy(false);
      }
    },
    [backend.isTauri, loadParsersForDir],
  );

  useEffect(() => {
    if (backend.isTauri) void loadEnvironment();
  }, [backend.isTauri, loadEnvironment]);

  useEffect(() => {
    if (!backend.isTauri) return;
    let unlistenDetected: (() => void) | undefined;
    let unlistenAutosync: (() => void) | undefined;
    void tauriClient
      .subscribeGameDetected(() => {
        void loadEnvironment(selectedSrmDirRef.current ?? undefined);
      })
      .then((fn) => {
        unlistenDetected = fn;
      });
    void tauriClient
      .subscribeAutosyncEvents(() => {
        void loadEnvironment(selectedSrmDirRef.current ?? undefined);
      })
      .then((fn) => {
        unlistenAutosync = fn;
      });
    return () => {
      if (unlistenDetected) unlistenDetected();
      if (unlistenAutosync) unlistenAutosync();
    };
  }, [backend.isTauri, loadEnvironment]);

  const draftValidation = useMemo(() => validateParserDrafts(parserDrafts), [parserDrafts]);
  const isDraftDirty = useMemo(
    () => !areDraftsEqualToSaved(parserDrafts, savedParsers),
    [parserDrafts, savedParsers],
  );

  const missingLibrarySuggestions = useMemo(() => {
    const existingKeys = new Set(
      parserDrafts.map(
        (d) => `${d.parserKind ?? "windows"}::${normalizeDirKey(d.romDirectory)}`,
      ),
    );
    return librarySuggestions.filter(
      (s) => !existingKeys.has(`${s.parserKind}::${normalizeDirKey(s.romDirectory)}`),
    );
  }, [librarySuggestions, parserDrafts]);

  if (!backend.isTauri) {
    const resolvedVariant = normalizeVariant(variant);
    const steps = getSteamSrmSteps(resolvedVariant);
    return (
      <>
        <PageHeader
          eyebrow={STEAM_SRM_HEADER.eyebrow}
          title={STEAM_SRM_HEADER.title}
          subtitle={STEAM_SRM_HEADER.subtitle}
        />
        <Panel className={styles.flowPanel}>
          {steps.map((step, index) => (
            <Fragment key={step.number}>
              {index > 0 ? <div className={styles.divider} aria-hidden="true" /> : null}
              <SetupStepRow step={step} />
            </Fragment>
          ))}
        </Panel>
      </>
    );
  }

  const allocateDraftKey = () => {
    const id = nextDraftKeyRef.current;
    nextDraftKeyRef.current += 1;
    return `new-${id}`;
  };

  const updateDrafts = (updater: (prev: SrmParserDraft[]) => SrmParserDraft[]) => {
    setParserDrafts(updater);
    setParserDiff(null);
    setParserResult(null);
  };

  const handleDraftChange = (
    key: string,
    patch: Partial<
      Pick<
        SrmParserDraft,
        "configTitle" | "romDirectory" | "parserKind" | "compatToolName" | "disabled"
      >
    >,
  ) => {
    updateDrafts((prev) =>
      prev.map((item) => {
        if (item.key !== key) return item;
        const nextKind = patch.parserKind ?? item.parserKind ?? "windows";
        const kindChanged = patch.parserKind && patch.parserKind !== (item.parserKind ?? "windows");
        const shouldUpdateTitle =
          kindChanged &&
          !item.saved &&
          (item.configTitle.startsWith("MemCard — Jogos") ||
            item.configTitle.startsWith("MemCard — Windows") ||
            item.configTitle.startsWith("MemCard — Switch Recomps") ||
            item.configTitle.startsWith("MemCard — Nativos / Recompilados"));
        const otherTitles = prev.filter((d) => d.key !== key).map((d) => d.configTitle);
        return {
          ...item,
          ...patch,
          configTitle: shouldUpdateTitle
            ? suggestParserTitle(patch.romDirectory ?? item.romDirectory, otherTitles, nextKind)
            : (patch.configTitle ?? item.configTitle),
        };
      }),
    );
  };

  const handleAddEmptyDraft = () => {
    updateDrafts((prev) => [
      ...prev,
      {
        key: allocateDraftKey(),
        parserId: null,
        configTitle: suggestParserTitle("", prev.map((d) => d.configTitle), "windows"),
        romDirectory: "",
        parserKind: "windows",
        disabled: false,
      },
    ]);
  };

  const handleImportLibrarySuggestions = () => {
    if (missingLibrarySuggestions.length === 0) return;
    updateDrafts((prev) => {
      const takenTitles = prev.map((d) => d.configTitle);
      const added: SrmParserDraft[] = missingLibrarySuggestions.map((s) => {
        const title = takenTitles.some(
          (t) => t.trim().toLowerCase() === s.configTitle.trim().toLowerCase(),
        )
          ? suggestParserTitle(
              s.romDirectory,
              takenTitles,
              s.parserKind === "switch_recomp" ? "switch_recomp" : "windows",
            )
          : s.configTitle;
        takenTitles.push(title);
        return {
          key: allocateDraftKey(),
          parserId: null,
          configTitle: title,
          romDirectory: s.romDirectory,
          parserKind: s.parserKind === "switch_recomp" ? "switch_recomp" : "windows",
          disabled: false,
        };
      });
      const base =
        prev.length === 1 && !prev[0].saved && prev[0].romDirectory.trim() === ""
          ? []
          : prev;
      return [...base, ...added];
    });
    setFeedback(
      `${pluralize(missingLibrarySuggestions.length, "sugestão importada", "sugestões importadas")} para o rascunho. Revise o diff antes de aplicar.`,
    );
  };

  const handleAddRecompDraft = () => {
    updateDrafts((prev) => [
      ...prev,
      {
        key: allocateDraftKey(),
        parserId: null,
        configTitle: suggestParserTitle("", prev.map((d) => d.configTitle), "switch_recomp"),
        romDirectory: "",
        parserKind: "switch_recomp",
        disabled: false,
      },
    ]);
  };

  const handlePickForRow = async (key: string, currentDir: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const selected = await tauriClient.pickSrmDirectory(currentDir.trim() || undefined);
      if (!selected) return;
      updateDrafts((prev) => {
        const otherTitles = prev.filter((item) => item.key !== key).map((item) => item.configTitle);
        return prev.map((item) => {
          if (item.key !== key) return item;
          const kind = item.parserKind ?? "windows";
          const shouldSuggestTitle =
            !item.saved &&
            (item.configTitle.trim() === "" ||
              item.configTitle.startsWith("MemCard — Jogos Adicionais") ||
              item.configTitle === "MemCard — Windows (Proton)" ||
              item.configTitle === "MemCard — Switch Recomps" ||
              item.configTitle === "MemCard — Nativos / Recompilados");
          return {
            ...item,
            romDirectory: selected,
            configTitle: shouldSuggestTitle
              ? suggestParserTitle(selected, otherTitles, kind)
              : item.configTitle,
          };
        });
      });
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handlePickAndAddDraft = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const selected = await tauriClient.pickSrmDirectory();
      if (!selected) return;
      updateDrafts((prev) => [
        ...prev,
        {
          key: allocateDraftKey(),
          parserId: null,
          configTitle: suggestParserTitle(selected, prev.map((d) => d.configTitle), "windows"),
          romDirectory: selected,
          parserKind: "windows",
          disabled: false,
        },
      ]);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveDraft = (key: string) => {
    updateDrafts((prev) => prev.filter((item) => item.key !== key));
  };

  const handleResetDrafts = () => {
    updateDrafts(() => draftsFromEntries(savedParsers));
  };

  const handleSelectSrmDir = async (nextDir: string) => {
    selectedSrmDirRef.current = nextDir;
    setSelectedSrmDir(nextDir);
    setParserDiff(null);
    setParserResult(null);
    setErrorMsg(null);
    setFeedback(null);
    setBusy(true);
    try {
      await loadParsersForDir(nextDir);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewParser = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const diff = await tauriClient.previewSrmParserDiff(
        selectedSrmDir ?? undefined,
        specsFromDrafts(parserDrafts),
      );
      setParserDiff(diff);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleApplyParser = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.applySrmParser(
        selectedSrmDir ?? undefined,
        specsFromDrafts(parserDrafts),
      );
      setParserResult(res);
      setParserDiff(null);
      const summaryParts: string[] = [];
      if (typeof res.createdCount === "number" && res.createdCount > 0) {
        summaryParts.push(pluralize(res.createdCount, "criado", "criados"));
      }
      if (typeof res.updatedCount === "number" && res.updatedCount > 0) {
        summaryParts.push(pluralize(res.updatedCount, "atualizado", "atualizados"));
      }
      if (typeof res.removedCount === "number" && res.removedCount > 0) {
        summaryParts.push(pluralize(res.removedCount, "removido", "removidos"));
      }
      const countsText = summaryParts.length > 0 ? ` (${summaryParts.join(", ")})` : ` (${res.action})`;
      const text = `Parsers aplicados: ${res.parserTitle}${countsText}${res.backupPath ? ` · backup em ${res.backupPath}` : "."}`;
      setFeedback(text);
      toast.success(`Pastas salvas: ${res.parserTitle}${countsText}`);
      await loadEnvironment(selectedSrmDir ?? undefined);
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleSyncLaunchersNow = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.desktopLaunchersSyncNow();
      if (res) {
        setLastOrphansRemoved(res.orphansRemoved ?? 0);
        setLaunchersPreview({
          items: res.items,
          totalFound: res.items.length,
          managedCount: res.items.filter((i) => i.action !== "preserve_external").length,
          preservedExternalCount: res.preservedExternal,
        });
        const text = `Atalhos .desktop sincronizados: ${pluralize(res.created, "criado", "criados")}, ${pluralize(res.updated, "atualizado", "atualizados")}, ${pluralize(res.orphansRemoved ?? 0, "órfão limpo", "órfãos limpos")}.`;
        setFeedback(text);
        toast.success(text);
      }
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleScanDetectedNow = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const found = await tauriClient.gameScanDetectedNow();
      setDetectedGames(Array.isArray(found) ? found : []);
      await loadEnvironment(selectedSrmDir ?? undefined);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleDismissDetected = async (id: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await tauriClient.gameDismissDetected(id);
      setDetectedGames((prev) => prev.filter((g) => g.id !== id));
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleApplySteamQueueNow = async (reopenSteam: boolean) => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.steamShutdownAndApplyQueue(reopenSteam);
      const summary = `Fila aplicada: ${pluralize(res?.appliedShortcuts ?? 0, "atalho", "atalhos")}, ${pluralize(res?.appliedPrefixes ?? 0, "prefixo", "prefixos")}, ${pluralize(res?.desktopLaunchersSynced ?? 0, ".desktop sincronizado", ".desktop sincronizados")}.`;
      setFeedback(summary);
      toast.success(summary);
      await loadEnvironment(selectedSrmDir ?? undefined);
      await backend.refreshPcAgent();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveQueueItem = async (id: string) => {
    setBusy(true);
    try {
      await tauriClient.steamRemovePendingQueueItem(id);
      setPendingQueue((prev) => prev.filter((q) => q.id !== id));
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleUpdateAutomationSetting = async (patch: {
    autoImportDetectedGames?: boolean;
    createDesktopIconsOnDesktop?: boolean;
    cleanOrphanDesktopLaunchers?: boolean;
  }) => {
    try {
      const updated = await tauriClient.automationSettingsSet(patch);
      if (updated) setAutomationSettings(updated);
    } catch (err) {
      toast.error(normalizeCommandError(err).message);
    }
  };

  const handlePipelineCompleted = async (result: GameCommitPipelineResultDto) => {
    setAddGameOpen(false);
    setConfigureDetectedGame(null);
    const msg = result.queuedForSteamClose
      ? `${result.gameName} preparado e adicionado à fila Steam (AppID ${result.appId}).`
      : `${result.gameName} configurado com sucesso (AppID ${result.appId}).`;
    setFeedback(msg);
    toast.success(msg);
    if (result.warnings.length > 0) {
      toast.warning(result.warnings.join(" · "));
    }
    await loadEnvironment(selectedSrmDir ?? undefined);
    await backend.refreshPcAgent();
  };

  const handleSyncAll = async () => {
    await handleScanDetectedNow();
    await handleSyncLaunchersNow();
  };

  const handleRepairProton = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.repairProtonHealth(undefined, selectedSrmDir ?? undefined);
      setProtonHealth(res.reportAfter);
      const text =
        `Proton reparado: ${pluralize(res.quarantinedTools.length, "ferramenta quarentenada", "ferramentas quarentenadas")}, ` +
        `${pluralize(res.repairedPrefixes.length, "prefixo reconstruído", "prefixos reconstruídos")}, ` +
        `${pluralize(res.remappedSteamEntries + res.remappedSrmParsers, "mapeamento atualizado", "mapeamentos atualizados")}, ` +
        `${pluralize(res.preservedUserFiles, "save preservado", "saves preservados")}.` +
        (res.warnings.length > 0 ? ` Avisos: ${res.warnings.join(" · ")}` : "");
      setFeedback(text);
      toast.success("Ferramentas e prefixos Proton reparados com segurança.");
      await loadEnvironment(selectedSrmDir ?? undefined);
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const hasSteam = (detection?.steamRoots.length ?? 0) > 0;
  const hasSrmDir = (detection?.srmUserDataDirs.length ?? 0) > 0;
  const srmRunning = Boolean(detection?.srmRunning);
  const steamRunning = Boolean(protonHealth?.steamRunning || backend.pcAgent?.steamRunning);
  const onlineLibsCount = libraries.filter((l) => l.status === "online").length;
  const canEditParser = hasSrmDir && !srmRunning && !busy;
  const readyParsersCount = parserDrafts.filter((d) => d.romDirectory.trim().length > 0).length;
  const hasPendingDiff = Boolean(parserDiff && parserDiff.action !== "noop");

  return (
    <>
      <PageHeader
        eyebrow="SINCRONIZAÇÃO"
        title="Biblioteca Steam"
        subtitle="Instale, reconheça e sincronize jogos com a Steam e atalhos .desktop automaticamente."
        actions={
          <>
            <Button disabled={busy} onClick={() => void handleSyncAll()}>
              <ActionIcon name="sync" size={14} />
              Sincronizar tudo
            </Button>
            <Button
              tone="accent"
              disabled={busy}
              onClick={() => {
                setConfigureDetectedGame(null);
                setAddGameOpen(true);
              }}
            >
              <ActionIcon name="plus" size={14} />
              Adicionar jogo
            </Button>
          </>
        }
      />
      <div className={styles.steamLayout}>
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

        {protonHealth && !protonHealth.healthy ? (
          <Callout tone="warning">
            <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
              <strong>Problema detectado no Proton/compatdata</strong>
              <span>
                {protonHealth.brokenTools.length > 0
                  ? `${protonHealth.brokenTools.length === 1 ? "Ferramenta corrompida" : "Ferramentas corrompidas"}: ${protonHealth.brokenTools.map((t) => `${t.name} (${pluralize(t.zeroByteCount, "arquivo 0-byte", "arquivos 0-byte")}, ${pluralize(t.brokenSymlinkCount, "link quebrado", "links quebrados")})`).join(", ")}. `
                  : null}
                {protonHealth.corruptedPrefixes.length > 0
                  ? `${protonHealth.corruptedPrefixes.length === 1 ? "Prefixo corrompido" : "Prefixos corrompidos"}: ${protonHealth.corruptedPrefixes.map((p) => `${p.gameName} [${p.appId}]`).join(", ")}. `
                  : null}
                {protonHealth.brokenToolMappings.length > 0
                  ? `${pluralize(protonHealth.brokenToolMappings.length, "mapeamento aponta", "mapeamentos apontam")} para ferramenta corrompida.`
                  : null}
              </span>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <Button
                  className={styles.compactBtn}
                  disabled={busy || protonHealth.steamRunning}
                  onClick={() => void handleRepairProton()}
                >
                  Reparar Proton e prefixos
                </Button>
                {protonHealth.steamRunning ? (
                  <span>Feche a Steam para aplicar o reparo automaticamente (saves preservados).</span>
                ) : (
                  <span>
                    Move ferramentas quebradas para quarentena, remapeia para{" "}
                    <code>{protonHealth.preferredHealthyTool}</code> e preserva todos os saves.
                  </span>
                )}
              </div>
            </div>
          </Callout>
        ) : null}

        {/* Dynamic status strip */}
        <div className={styles.statusStrip}>
          <div className={styles.statusStripLeft}>
            <span
              className={[
                styles.statusDot,
                !hasSteam || steamRunning || pendingQueue.length > 0
                  ? styles.statusDotWarn
                  : styles.statusDotOk,
              ].join(" ")}
              aria-hidden="true"
            />
            <span
              className={
                !hasSteam || steamRunning || pendingQueue.length > 0
                  ? styles.statusTextWarn
                  : styles.statusTextOk
              }
            >
              {busy
                ? "Verificando ambiente…"
                : !hasSteam
                  ? "Steam não encontrada"
                  : steamRunning
                    ? pendingQueue.length > 0
                      ? `Steam aberta · ${pluralize(pendingQueue.length, "alteração", "alterações")} na fila segura`
                      : "Steam aberta"
                    : pendingQueue.length > 0
                      ? `Steam fechada · ${pluralize(pendingQueue.length, "item pronto", "itens prontos")} na fila`
                      : "Steam fechada · pronto para gravar"}
            </span>
            <span className={styles.stripSep}>·</span>
            <span className={styles.statusTextOk}>Engine nativa ativa</span>
            {onlineLibsCount > 0 ? (
              <>
                <span className={styles.stripSep}>·</span>
                <span className={styles.stripHint}>
                  Monitorando {pluralize(onlineLibsCount, "biblioteca", "bibliotecas")} MemCardLibrary
                </span>
              </>
            ) : null}
          </div>
          <div className={styles.statusStripRight}>
            <Button
              className={styles.compactBtn}
              disabled={busy}
              onClick={() => void handleScanDetectedNow()}
            >
              Verificar pastas
            </Button>
          </div>
        </div>

        <PendingSteamQueueCard
          items={pendingQueue}
          busy={busy}
          onApplyNow={(reopen) => void handleApplySteamQueueNow(reopen)}
          onRemoveItem={(id) => void handleRemoveQueueItem(id)}
        />

        <DetectedGamesBanner
          games={detectedGames}
          mode="section"
          busy={busy}
          autoImportEnabled={automationSettings?.autoImportDetectedGames ?? false}
          onToggleAutoImport={(next) =>
            void handleUpdateAutomationSetting({ autoImportDetectedGames: next })
          }
          onConfigure={(game) => {
            setConfigureDetectedGame(game);
            setAddGameOpen(true);
          }}
          onDismiss={(id) => void handleDismissDetected(id)}
        />

        <AutoDesktopLaunchersPanel
          items={launchersPreview?.items ?? []}
          pendingQueue={pendingQueue}
          autoSyncEnabled={automationSettings?.autoSyncDesktopLaunchers ?? true}
          createOnDesktop={automationSettings?.createDesktopIconsOnDesktop ?? true}
          cleanOrphans={automationSettings?.cleanOrphanDesktopLaunchers ?? true}
          lastOrphansRemoved={lastOrphansRemoved}
          busy={busy}
          onToggleDesktop={(next) =>
            void handleUpdateAutomationSetting({ createDesktopIconsOnDesktop: next })
          }
          onToggleCleanOrphans={(next) =>
            void handleUpdateAutomationSetting({ cleanOrphanDesktopLaunchers: next })
          }
          onSyncNow={() => void handleSyncLaunchersNow()}
        />

        {/* Legacy SRM Parsers Editor preserved inside AdvancedDetails */}
        <AdvancedDetails
          title={`Parsers do Steam ROM Manager · Modo legado (${pluralize(readyParsersCount || parserDrafts.length, "parser preservado", "parsers preservados")})`}
        >
          <div className={styles.kpiRow}>
            <div className={styles.kpiCard}>
              <span className={styles.kpiEyebrow}>PASTAS CONFIGURADAS</span>
              <strong className={styles.kpiValue}>
                {readyParsersCount > 0
                  ? `${pluralize(readyParsersCount, "parser pronto", "parsers prontos")} para exportar`
                  : `${pluralize(parserDrafts.length, "parser", "parsers")} em configuração`}
              </strong>
              <span className={styles.kpiPath}>
                {activeConfigPath ?? (hasSrmDir ? selectedSrmDir : "SRM não detectado neste PC")}
              </span>
            </div>
            <div className={styles.statusStripRight}>
              {missingLibrarySuggestions.length > 0 ? (
                <Button
                  className={styles.compactBtn}
                  disabled={busy}
                  onClick={handleImportLibrarySuggestions}
                >
                  Importar de MemCardLibrary
                </Button>
              ) : null}
              <Button
                className={styles.primaryTopBtn}
                disabled={busy}
                onClick={() => void handlePickAndAddDraft()}
              >
                + Escolher e adicionar pasta
              </Button>
            </div>
          </div>

          <section className={styles.sectionBlock}>
            <div className={styles.sectionHeading}>
              <h2>Pastas adicionadas</h2>
              <p>
                Cada pasta gera um parser separado. Escolha o tipo de conteúdo para montar as regras
                corretas.
              </p>
            </div>

            <SrmParsersEditor
              drafts={parserDrafts}
              protonTools={protonTools}
              externalParsersCount={externalParsersCount}
              srmUserDataDirs={selectedSrmDir ? [selectedSrmDir] : (detection?.srmUserDataDirs ?? [])}
              disabled={busy}
              isDirty={isDraftDirty}
              onChange={handleDraftChange}
              onAddEmpty={handleAddEmptyDraft}
              onAddRecomp={handleAddRecompDraft}
              onPickAndAdd={() => void handlePickAndAddDraft()}
              onPickForRow={(key, currentDir) => void handlePickForRow(key, currentDir)}
              onRemove={handleRemoveDraft}
              onReset={handleResetDrafts}
            />
          </section>

          <section className={styles.diffCard} aria-label="Revisão de alterações dos parsers">
            <div className={styles.diffTopRow}>
              <span className={styles.diffPrompt}>
                {srmRunning
                  ? "O SRM está aberto. Você pode editar o rascunho agora, mas feche o SRM para revisar e aplicar."
                  : isDraftDirty
                    ? "Há alterações no rascunho local ainda não gravadas em userConfigurations.json."
                    : "Revise o diff para confirmar ou aplicar a configuração atual no SRM."}
              </span>
              <div className={styles.diffActions}>
                {(detection?.srmUserDataDirs.length ?? 0) > 1 ? (
                  <select
                    aria-label="Perfil userData do SRM"
                    className={`${styles.stripSelect} ${styles.monoInput}`}
                    value={selectedSrmDir ?? ""}
                    disabled={busy}
                    onChange={(e) => void handleSelectSrmDir(e.target.value)}
                  >
                    {(detection?.srmUserDataDirs ?? []).map((dir) => (
                      <option key={dir} value={dir}>
                        {dir}
                      </option>
                    ))}
                  </select>
                ) : null}
                <Button
                  className={styles.compactBtn}
                  disabled={!canEditParser || draftValidation.errors.length > 0}
                  onClick={() => void handlePreviewParser()}
                >
                  Revisar alterações
                </Button>
                {hasPendingDiff ? (
                  <Button
                    tone="accent"
                    className={styles.compactBtn}
                    disabled={!canEditParser}
                    onClick={() => void handleApplyParser()}
                  >
                    Aplicar parsers
                  </Button>
                ) : null}
              </div>
            </div>

            {parserDiff ? (
              <div className={styles.diffBox}>
                <span className={styles.diffMeta}>
                  Ação: <strong>{parserDiff.action}</strong> · Destino: {parserDiff.configPath}
                </span>
                {parserDiff.backupPreviewPath ? (
                  <span className={styles.diffMetaMuted}>
                    Backup: {parserDiff.backupPreviewPath}
                  </span>
                ) : null}
                <div className={styles.diffBadgeRow}>
                  {parserDiff.action === "noop" ? (
                    <Tag tone="success">Sem mudanças pendentes</Tag>
                  ) : (
                    <Tag tone="warning">
                      {pluralize(
                        (parserDiff.createdCount ?? 0) +
                          (parserDiff.updatedCount ?? 0) +
                          (parserDiff.removedCount ?? 0) || parserDiff.lines.length,
                        "alteração pendente",
                        "alterações pendentes",
                      )}
                    </Tag>
                  )}
                </div>
                {parserDiff.action === "noop" ? (
                  <p className={styles.diffNoopText}>
                    Nenhuma alteração pendente em <code>userConfigurations.json</code>.
                  </p>
                ) : null}
                {parserDiff.lines.map((line, idx) => (
                  <div key={`${line.field}-${idx}`} style={{ color: diffLineColor(line.op) }}>
                    {line.op} {line.field}: {line.detail}
                  </div>
                ))}
              </div>
            ) : parserResult ? (
              <p className={styles.diffNoopText}>
                Última aplicação: <strong>{parserResult.parserTitle}</strong> ({parserResult.action}).
              </p>
            ) : null}
          </section>
        </AdvancedDetails>
      </div>

      {addGameOpen ? (
        <AddGameSheet
          steamRunning={steamRunning}
          libraries={libraries}
          protonTools={protonTools}
          createDesktopIconsOnDesktop={automationSettings?.createDesktopIconsOnDesktop ?? true}
          initialDetectedGame={configureDetectedGame}
          onClose={() => {
            setAddGameOpen(false);
            setConfigureDetectedGame(null);
          }}
          onCompleted={(res) => void handlePipelineCompleted(res)}
        />
      ) : null}
    </>
  );
}
