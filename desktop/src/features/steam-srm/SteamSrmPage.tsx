import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useOptionalToast } from "../../app/providers/Toast";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  DesktopLauncherApplyResultDto,
  DesktopLauncherPreviewDto,
  ParserApplyResultDto,
  ParserDiffDto,
  SrmDetectionDto,
  SrmLibrarySuggestionDto,
  SrmParserEntryDto,
  SrmParserSpecDto,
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

const DEFAULT_PARSER_TITLE = "MemCard — Jogos Windows";

function draftsFromEntries(entries: readonly SrmParserEntryDto[]): SrmParserDraft[] {
  if (entries.length === 0) {
    return [
      {
        key: "default-memcard",
        parserId: null,
        configTitle: DEFAULT_PARSER_TITLE,
        romDirectory: "",
        parserKind: "windows",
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
    return (
      (draft.parserId ?? "") === entry.parserId &&
      draft.configTitle.trim() === entry.configTitle.trim() &&
      normalizeDirKey(draft.romDirectory) === normalizeDirKey(entry.romDirectory) &&
      (draft.parserKind ?? "windows") === (entry.parserKind ?? "windows") &&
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
      return "var(--text-secondary)";
  }
}

function normalizeVariant(variant?: string): SteamSrmVariant {
  return variant === "srm-closed" ? "srm-closed" : "default";
}

function launcherActionLabel(action: string): { label: string; tone: "success" | "warning" | "neutral" } {
  switch (action) {
    case "create":
      return { label: "Criar", tone: "success" };
    case "update":
      return { label: "Atualizar", tone: "warning" };
    case "preserve_external":
      return { label: "Preservar externo", tone: "neutral" };
    default:
      return { label: action, tone: "neutral" };
  }
}

/**
 * Steam e SRM — Figma frames 2:470 (`/steam-srm`) e 2:2270 (`/steam-srm/closed`).
 * Em runtime Tauri, renderiza assistente real em 4 etapas sem dados mockados.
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
  const [launchersResult, setLaunchersResult] = useState<DesktopLauncherApplyResultDto | null>(null);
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

  const draftValidation = useMemo(() => validateParserDrafts(parserDrafts), [parserDrafts]);
  const isDraftDirty = useMemo(
    () => !areDraftsEqualToSaved(parserDrafts, savedParsers),
    [parserDrafts, savedParsers],
  );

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
    patch: Partial<Pick<SrmParserDraft, "configTitle" | "romDirectory" | "parserKind" | "disabled">>,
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
            item.configTitle.startsWith("MemCard — Switch Recomps"));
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
      `${missingLibrarySuggestions.length} sugestão(ões) importada(s) para o rascunho. Revise o diff antes de aplicar.`,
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
              item.configTitle === "MemCard — Switch Recomps");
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
        summaryParts.push(`${res.createdCount} criado(s)`);
      }
      if (typeof res.updatedCount === "number" && res.updatedCount > 0) {
        summaryParts.push(`${res.updatedCount} atualizado(s)`);
      }
      if (typeof res.removedCount === "number" && res.removedCount > 0) {
        summaryParts.push(`${res.removedCount} removido(s)`);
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

  const handlePublishLaunchers = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.applySrmDesktopLaunchers();
      setLaunchersResult(res);
      setLaunchersPreview({
        items: res.items,
        totalFound: res.items.length,
        managedCount: res.items.filter((i) => i.action !== "preserve_external").length,
        preservedExternalCount: res.preservedExternal,
      });
      const text = `Atalhos publicados: ${res.created} criado(s), ${res.updated} atualizado(s), ${res.preservedExternal} externo(s) preservado(s), ${res.iconsMissing} sem ícone local.`;
      setFeedback(text);
      toast.success(`Atalhos no menu prontos (${res.created} criado(s), ${res.updated} atualizado(s))!`);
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
  const canEditParser = hasSrmDir && !srmRunning && !busy;
  const shortcutsCount = launchersPreview?.totalFound ?? 0;

  return (
    <>
      <PageHeader
        eyebrow="SINCRONIZAÇÃO"
        title="Biblioteca Steam"
        subtitle="Adicione jogos de fora da Steam à sua biblioteca e crie atalhos no menu do sistema."
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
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

        <Panel className={styles.flowPanel}>
          {/* Etapa 01 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 className={styles.stepTitle ?? ""} style={{ fontSize: 16, fontWeight: 600 }}>
                  1 · Verificar instalações
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  {hasSteam ? "Steam encontrada" : "Steam não encontrada"} ·{" "}
                  {hasSrmDir ? "Gerenciador de atalhos encontrado" : "Gerenciador de atalhos não encontrado"}
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <Tag tone={!hasSteam ? "warning" : srmRunning ? "warning" : "success"}>
                  {!hasSteam
                    ? "Steam ausente"
                    : srmRunning
                      ? "△ Feche o Steam ROM Manager para editar"
                      : "✓ Pronto para editar"}
                </Tag>
                <Button disabled={busy} onClick={() => void loadEnvironment()}>
                  Verificar novamente
                </Button>
              </div>
            </div>
            <AdvancedDetails title="Detalhes técnicos da detecção">
              <p style={{ fontSize: 12 }}>
                Steam: <code>{detection?.steamRoots.join(", ") || "não encontrada"}</code>
              </p>
              <p style={{ fontSize: 12 }}>
                SRM: <code>{detection?.srmUserDataDirs.join(", ") || "não encontrado"}</code> ·{" "}
                shortcuts.vdf: {detection?.shortcutsFiles.length ?? 0}
              </p>
            </AdvancedDetails>
          </div>

          <div className={styles.divider} aria-hidden="true" />

          {/* Etapa 02 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600 }}>
                  2 · Pastas dos seus jogos
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  Adicione uma ou mais pastas (inclusive em outro HD) com seus jogos de fora da
                  Steam. Um backup é criado automaticamente antes de salvar.
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <Tag tone={parserResult ? "success" : srmRunning ? "warning" : hasSrmDir ? "neutral" : "warning"}>
                  {parserResult
                    ? "✓ Pastas salvas"
                    : srmRunning
                      ? "Bloqueado (gerenciador aberto)"
                      : hasSrmDir
                        ? `${parserDrafts.length} pasta(s)`
                        : "Gerenciador ausente"}
                </Tag>
              </div>
            </div>

            {hasSrmDir ? (
              <div className={styles.targetConfigBar}>
                {(detection?.srmUserDataDirs.length ?? 0) > 1 ? (
                  <label className={styles.srmDirSelector}>
                    <span className={styles.fieldLabel}>Pasta userData do SRM</span>
                    <select
                      aria-label="Pasta userData do SRM"
                      className={`${styles.textInput} ${styles.monoInput}`}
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
                  </label>
                ) : null}
                {activeConfigPath ? (
                  <p className={styles.targetConfigPath}>
                    Arquivo alvo: <code>{activeConfigPath}</code>
                  </p>
                ) : null}
              </div>
            ) : null}

            {missingLibrarySuggestions.length > 0 ? (
              <Callout tone="info">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 10,
                    flexWrap: "wrap",
                  }}
                >
                  <span>
                    {missingLibrarySuggestions.length} pasta(s) sugerida(s) das bibliotecas
                    locais (<code>MemCardLibrary/</code>) ainda não estão no rascunho.
                  </span>
                  <Button
                    disabled={busy}
                    onClick={handleImportLibrarySuggestions}
                  >
                    Importar sugestões das bibliotecas
                  </Button>
                </div>
              </Callout>
            ) : null}

            <SrmParsersEditor
              drafts={parserDrafts}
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

            <div
              className={isDraftDirty ? styles.draftActionBarDirty : styles.draftActionBar}
              role={isDraftDirty ? "status" : undefined}
            >
              <span className={styles.draftActionText}>
                {srmRunning
                  ? "O SRM está aberto. Você pode editar o rascunho agora, mas feche o SRM para revisar e aplicar."
                  : isDraftDirty
                    ? "Alterações ainda estão apenas no rascunho local e não foram gravadas em userConfigurations.json."
                    : "Revise o diff para confirmar ou aplicar a configuração atual no SRM."}
              </span>
              <Button
                disabled={!canEditParser || draftValidation.errors.length > 0}
                onClick={() => void handlePreviewParser()}
              >
                Revisar diff dos parsers
              </Button>
            </div>

            {parserDiff ? (
              <div className={styles.diffBox}>
                <div className={styles.diffHeader}>
                  <span style={{ color: "var(--text-secondary)" }}>
                    Ação: <strong>{parserDiff.action}</strong> · Destino: {parserDiff.configPath}
                    {parserDiff.backupPreviewPath ? ` · Backup: ${parserDiff.backupPreviewPath}` : ""}
                  </span>
                  {parserDiff.action === "noop" ? (
                    <Tag tone="success">Sem mudanças pendentes</Tag>
                  ) : (
                    <Button
                      tone="accent"
                      disabled={!canEditParser}
                      onClick={() => void handleApplyParser()}
                    >
                      Aplicar parsers com backup
                    </Button>
                  )}
                </div>
                {parserDiff.action === "noop" ? (
                  <p className={styles.diffNoopText}>
                    Nenhuma alteração pendente em <code>userConfigurations.json</code>.
                  </p>
                ) : null}
                {parserDiff.lines.map((line, idx) => (
                  <div
                    key={`${line.field}-${idx}`}
                    style={{ color: diffLineColor(line.op) }}
                  >
                    {line.op} {line.field}: {line.detail}
                  </div>
                ))}
              </div>
            ) : null}
          </div>

          <div className={styles.divider} aria-hidden="true" />

          {/* Etapa 03 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600 }}>
                  3 · Atualizar jogos na Steam
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  Abra o Steam ROM Manager, ative os grupos <strong>MemCard</strong>, clique em{" "}
                  <strong>Parse</strong> e depois em <strong>Save to Steam</strong>. Depois volte
                  aqui e clique em <strong>Atualizar lista</strong>.
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <Tag tone={shortcutsCount > 0 ? "success" : "neutral"}>
                  {shortcutsCount} jogo(s) encontrado(s)
                </Tag>
                <Button disabled={busy} onClick={() => void loadEnvironment()}>
                  Atualizar lista
                </Button>
              </div>
            </div>
          </div>

          <div className={styles.divider} aria-hidden="true" />

          {/* Etapa 04 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600 }}>
                  4 · Atalhos no menu do sistema
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  Cria atalhos no menu de aplicativos para abrir seus jogos direto pela Steam,
                  mantendo os atalhos que você já tinha antes.
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                {launchersResult ? (
                  <Tag tone="success">
                    {launchersResult.created} criado(s) · {launchersResult.updated} atualizado(s)
                  </Tag>
                ) : null}
                <Button
                  tone="accent"
                  disabled={busy || shortcutsCount === 0}
                  onClick={() => void handlePublishLaunchers()}
                >
                  Criar atalhos no menu
                </Button>
              </div>
            </div>

            {!launchersPreview || launchersPreview.items.length === 0 ? (
              <p style={{ fontSize: 13, color: "var(--text-secondary)" }}>
                Nenhum jogo encontrado ainda. Conclua o Passo 3 e clique em{" "}
                <strong>Atualizar lista</strong>.
              </p>
            ) : (
              <div role="table" aria-label="Atalhos .desktop detectados" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <div
                  role="row"
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1.4fr 1.5fr 0.9fr 1.6fr 1fr",
                    gap: 10,
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--text-secondary)",
                    padding: "6px 8px",
                    borderBottom: "1px solid var(--border-default)",
                  }}
                >
                  <span role="columnheader">JOGO</span>
                  <span role="columnheader">APPID / RUNGAMEID</span>
                  <span role="columnheader">ÍCONE</span>
                  <span role="columnheader">DESTINO</span>
                  <span role="columnheader">AÇÃO</span>
                </div>
                {launchersPreview.items.map((item) => {
                  const badge = launcherActionLabel(item.action);
                  return (
                    <div
                      key={item.appId}
                      role="row"
                      style={{
                        display: "grid",
                        gridTemplateColumns: "1.4fr 1.5fr 0.9fr 1.6fr 1fr",
                        gap: 10,
                        alignItems: "center",
                        fontSize: 12,
                        padding: "8px",
                        borderBottom: "1px solid var(--border-default)",
                      }}
                    >
                      <span role="cell" style={{ fontWeight: 600 }}>{item.name}</span>
                      <span role="cell" style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>
                        {item.appId}
                        {item.launchId ? ` → ${item.launchId}` : ""}
                      </span>
                      <span role="cell">
                        <Tag tone={item.iconStatus === "local" ? "success" : "warning"}>
                          {item.iconStatus === "local" ? "Local" : "Ausente"}
                        </Tag>
                      </span>
                      <span
                        role="cell"
                        style={{
                          fontFamily: "var(--font-mono)",
                          fontSize: 11,
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                        title={item.desktopPath}
                      >
                        {item.desktopPath}
                      </span>
                      <span role="cell">
                        <Tag tone={badge.tone}>{badge.label}</Tag>
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </Panel>
      </div>
    </>
  );
}
