import { useEffect, useMemo, useState } from "react";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { Tag } from "../../components/ui/Tag";
import { pluralize } from "../../services/formatters";
import { tauriClient } from "../../services/tauriClient";
import type {
  PrefixAssignInputDto,
  PrefixEntryDto,
  PrefixHubSnapshotDto,
  PrefixMode,
  PrefixSaveStrategy,
} from "../../services/types";
import {
  formatPrefixBytes,
  isLibraryPrefixCompatible,
  protonDisplayLabel,
  resolveSmartPrefixLibrary,
  slugifyPrefixName,
} from "./prefixFormat";
import { ProtonToolPicker } from "./ProtonToolPicker";
import styles from "./PrefixAssignSheet.module.css";

export type PrefixAssignGameTarget = {
  gameName: string;
  launcher: string;
  appId?: string | null;
  isNonSteam?: boolean;
  installPath?: string | null;
};

type PrefixAssignSheetProps = {
  game: PrefixAssignGameTarget;
  snapshot: PrefixHubSnapshotDto;
  currentPrefix?: PrefixEntryDto | null;
  initialMode?: PrefixMode;
  initialProtonTool?: string | null;
  initialTargetPrefixPath?: string | null;
  initialSourcePrefixPath?: string | null;
  busy?: boolean;
  onCancel: () => void;
  onSubmit: (input: PrefixAssignInputDto) => Promise<void> | void;
};

const MODE_OPTIONS: Array<{ value: PrefixMode; title: string; desc: string }> = [
  {
    value: "steam_auto",
    title: "Automático da Steam",
    desc: "Usa compatdata/<appId> gerenciado pela própria Steam.",
  },
  {
    value: "isolated_library",
    title: "Isolado na MemCardLibrary",
    desc: "Sobrevive mesmo se o atalho SRM mudar de AppID.",
  },
  {
    value: "shared_existing",
    title: "Existente / compartilhado",
    desc: "Reutiliza outro prefixo da biblioteca, compatdata ou launcher externo.",
  },
  {
    value: "cloned",
    title: "Clonar / migrar",
    desc: "Cria um novo prefixo trazendo base e saves de outro.",
  },
];

export function PrefixAssignSheet({
  game,
  snapshot,
  currentPrefix = null,
  initialMode,
  initialProtonTool = null,
  initialTargetPrefixPath = null,
  initialSourcePrefixPath = null,
  busy = false,
  onCancel,
  onSubmit,
}: PrefixAssignSheetProps) {
  const smartLibrary = useMemo(
    () =>
      resolveSmartPrefixLibrary({
        libraries: snapshot.libraries,
        gameName: game.gameName,
        appId: game.appId,
        installPath: game.installPath,
        hints: snapshot.gameLibraryHints,
        currentPrefix,
      }),
    [snapshot.libraries, snapshot.gameLibraryHints, game.gameName, game.appId, game.installPath, currentPrefix],
  );

  const resolvedInitialMode: PrefixMode =
    initialMode ??
    (currentPrefix?.origin === "steam_compatdata"
      ? "steam_auto"
      : currentPrefix?.origin === "memcard_library"
        ? "isolated_library"
        : currentPrefix
          ? "shared_existing"
          : "isolated_library");

  const [mode, setMode] = useState<PrefixMode>(resolvedInitialMode);
  const [targetLibraryId, setTargetLibraryId] = useState<string>(
    smartLibrary.library?.id ?? "",
  );
  const [editingDestination, setEditingDestination] = useState<boolean>(
    () => !smartLibrary.library || smartLibrary.incompatibleGameLibrary !== null,
  );
  const [targetPrefixPath, setTargetPrefixPath] = useState<string>(
    initialTargetPrefixPath ?? currentPrefix?.path ?? snapshot.prefixes[0]?.path ?? "",
  );
  const [sourcePrefixPath, setSourcePrefixPath] = useState<string>(
    initialSourcePrefixPath ?? currentPrefix?.path ?? snapshot.prefixes[0]?.path ?? "",
  );
  const [customSlug, setCustomSlug] = useState<string>(slugifyPrefixName(game.gameName));
  const [protonTool, setProtonTool] = useState<string | null>(initialProtonTool);
  const initialProjectedPath = smartLibrary.library
    ? `${smartLibrary.library.rootPath.replace(/\/+$/, "")}/prefixes/${slugifyPrefixName(game.gameName)}`
    : "";
  const initialMatchesCurrent =
    resolvedInitialMode === "isolated_library" &&
    Boolean(currentPrefix?.path) &&
    currentPrefix!.path.replace(/\/+$/, "") === initialProjectedPath;
  const [saveStrategy, setSaveStrategy] = useState<PrefixSaveStrategy>(
    initialMatchesCurrent
      ? "point_only"
      : (currentPrefix?.saveFileCount ?? 0) > 0
        ? "copy_with_backup"
        : "point_only",
  );
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onCancel]);

  const selectedLibrary = useMemo(
    () => snapshot.libraries.find((l) => l.id === targetLibraryId) ?? null,
    [snapshot.libraries, targetLibraryId],
  );

  const selectedExistingPrefix = useMemo(
    () => snapshot.prefixes.find((p) => p.path === targetPrefixPath) ?? null,
    [snapshot.prefixes, targetPrefixPath],
  );

  const slugPreview = slugifyPrefixName(customSlug || game.gameName);
  const projectedPath = useMemo(() => {
    if (mode === "steam_auto") {
      return game.appId ? `compatdata/${game.appId}` : "compatdata/<appId>";
    }
    if (mode === "isolated_library" || mode === "cloned") {
      if (!selectedLibrary) return "Selecione uma biblioteca POSIX";
      return `${selectedLibrary.rootPath.replace(/\/+$/, "")}/prefixes/${slugPreview}`;
    }
    return targetPrefixPath || "Selecione um prefixo existente";
  }, [mode, game.appId, selectedLibrary, slugPreview, targetPrefixPath]);

  const isSameAsCurrentPrefix = useMemo(() => {
    if (!currentPrefix?.path) return false;
    const normCurrent = currentPrefix.path.replace(/\/+$/, "");
    return mode === "isolated_library" && projectedPath.replace(/\/+$/, "") === normCurrent;
  }, [currentPrefix?.path, mode, projectedPath]);

  const smartReasonLabel = useMemo(() => {
    if (smartLibrary.library?.id !== targetLibraryId) return null;
    if (smartLibrary.reason === "same_as_game") return "Mesma biblioteca do jogo";
    if (smartLibrary.reason === "current_prefix") return "Biblioteca do prefixo atual";
    if (smartLibrary.reason === "default_fallback") return "Biblioteca padrão";
    return null;
  }, [smartLibrary, targetLibraryId]);

  const destinationFsLabel = useMemo(() => {
    if (mode === "isolated_library" || mode === "cloned") {
      return selectedLibrary?.filesystem
        ? `${selectedLibrary.filesystem} ${selectedLibrary.supportsLinuxPrefixes ? "✓" : "⚠"}`
        : "POSIX";
    }
    if (mode === "shared_existing" && selectedExistingPrefix?.filesystem) {
      return `${selectedExistingPrefix.filesystem} ${selectedExistingPrefix.supportsPosix ? "✓" : "⚠"}`;
    }
    return "POSIX";
  }, [mode, selectedLibrary, selectedExistingPrefix]);

  const canApply = useMemo(() => {
    if (busy) return false;
    if (mode === "isolated_library") {
      return Boolean(
        selectedLibrary &&
          selectedLibrary.status === "online" &&
          selectedLibrary.supportsLinuxPrefixes &&
          selectedLibrary.subdirs.prefixes,
      );
    }
    if (mode === "cloned") {
      return Boolean(
        sourcePrefixPath &&
          selectedLibrary &&
          selectedLibrary.status === "online" &&
          selectedLibrary.supportsLinuxPrefixes &&
          selectedLibrary.subdirs.prefixes,
      );
    }
    if (mode === "shared_existing") {
      return Boolean(targetPrefixPath.trim());
    }
    return true;
  }, [busy, mode, selectedLibrary, sourcePrefixPath, targetPrefixPath]);

  const handlePickCustomFolder = async () => {
    try {
      const picked = await tauriClient.pickSrmDirectory(targetPrefixPath || undefined);
      if (picked) {
        setMode("shared_existing");
        setTargetPrefixPath(picked);
        setErrorMsg(null);
      }
    } catch {
      setErrorMsg("Não foi possível abrir o seletor de pastas.");
    }
  };

  const triggerSubmit = (closeSteamFirst: boolean) => {
    if (!canApply) return;
    setErrorMsg(null);
    void onSubmit({
      gameName: game.gameName,
      launcher: game.launcher,
      appId: game.appId ?? null,
      isNonSteam: Boolean(game.isNonSteam),
      mode,
      targetLibraryId:
        mode === "isolated_library" || mode === "cloned" ? targetLibraryId : null,
      targetPrefixPath: mode === "shared_existing" ? targetPrefixPath.trim() : null,
      sourcePrefixPath: mode === "cloned" ? sourcePrefixPath.trim() : null,
      customSlug: mode === "isolated_library" || mode === "cloned" ? slugPreview : null,
      protonTool,
      saveStrategy: mode === "cloned" ? "copy_with_backup" : saveStrategy,
      closeSteamFirst,
    });
  };

  const effectiveProtonText =
    protonTool === null
      ? snapshot.srmDefaultProton
        ? `${protonDisplayLabel(snapshot.srmDefaultProton, snapshot.protonTools)} (herdado SRM)`
        : "Padrão Steam"
      : protonDisplayLabel(protonTool, snapshot.protonTools);

  const saveSummaryText =
    mode === "cloned"
      ? "Saves e base serão clonados para o novo prefixo · Origem preservada."
      : saveStrategy === "copy_with_backup"
        ? (currentPrefix?.saveFileCount ?? 0) > 0
          ? `${pluralize(currentPrefix?.saveFileCount ?? 0, "arquivo será copiado", "arquivos serão copiados")} com backup · Prefixo antigo preservado.`
          : "Nenhum save detectado na origem · Prefixo antigo preservado."
        : saveStrategy === "pull_from_server"
          ? "Última versão da nuvem será restaurada no novo prefixo após trocar."
          : "Apenas apontará para o destino sem copiar arquivos agora.";

  return (
    <div
      className={styles.overlay}
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div
        className={styles.sheet}
        role="dialog"
        aria-modal="true"
        aria-labelledby="prefix-assign-title"
      >
        <div className={styles.header}>
          <div className={styles.headerText}>
            <div className={styles.titleRow}>
              <h2 id="prefix-assign-title" className={styles.title}>
                Prefixo e compatibilidade — {game.gameName}
              </h2>
              <Tag tone="neutral">
                {game.isNonSteam
                  ? "Non-Steam · SRM"
                  : game.launcher === "steam"
                    ? "Steam"
                    : game.launcher}
              </Tag>
            </div>
            <p className={styles.subtitle}>
              Escolha onde o jogo roda, qual Proton usa e o que acontece com os saves existentes.
            </p>
          </div>
          <button
            type="button"
            className={styles.closeBtn}
            aria-label="Fechar"
            disabled={busy}
            onClick={onCancel}
          >
            ✕
          </button>
        </div>

        <div className={styles.divider} aria-hidden="true" />

        {errorMsg ? (
          <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
            {errorMsg}
          </Callout>
        ) : null}

        <div className={styles.section}>
          <h3 className={styles.sectionLabel}>1. Modo de prefixo</h3>
          <div className={styles.modeGrid} role="radiogroup" aria-label="Modo de prefixo">
            {MODE_OPTIONS.map((opt) => {
              const active = mode === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  className={[styles.modeCard, active ? styles.modeCardActive : ""]
                    .filter(Boolean)
                    .join(" ")}
                  onClick={() => setMode(opt.value)}
                >
                  <span
                    className={[styles.radioDot, active ? styles.radioDotActive : ""]
                      .filter(Boolean)
                      .join(" ")}
                    aria-hidden="true"
                  />
                  <span className={styles.modeText}>
                    <span className={styles.modeTitle}>{opt.title}</span>
                    <span className={styles.modeDesc}>{opt.desc}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {mode === "isolated_library" || mode === "cloned" ? (
          <div className={styles.section}>
            <div className={styles.sectionHead}>
              <h3 className={styles.sectionLabel}>2. Biblioteca de destino</h3>
              <div className={styles.compactDestActions}>
                {mode === "isolated_library" &&
                selectedLibrary &&
                isLibraryPrefixCompatible(selectedLibrary) &&
                editingDestination ? (
                  <button
                    type="button"
                    className={styles.linkAction}
                    disabled={busy}
                    onClick={() => setEditingDestination(false)}
                  >
                    Ocultar opções
                  </button>
                ) : null}
                <button
                  type="button"
                  className={styles.linkAction}
                  disabled={busy}
                  onClick={() => void handlePickCustomFolder()}
                >
                  Escolher outra pasta…
                </button>
              </div>
            </div>

            {mode === "isolated_library" &&
            !editingDestination &&
            selectedLibrary &&
            isLibraryPrefixCompatible(selectedLibrary) ? (
              <div className={styles.compactDestCard}>
                <div className={styles.compactDestMain}>
                  <div className={styles.compactDestHeader}>
                    <span className={styles.targetTitle}>
                      {selectedLibrary.label}
                      {selectedLibrary.freeBytes !== null
                        ? ` · ${formatPrefixBytes(selectedLibrary.freeBytes)} livres`
                        : ""}
                    </span>
                    <div className={styles.compactDestTags}>
                      {smartReasonLabel ? (
                        <Tag tone={smartLibrary.reason === "same_as_game" ? "success" : "info"}>
                          {smartReasonLabel}
                        </Tag>
                      ) : null}
                      <Tag tone="success">
                        {`${selectedLibrary.filesystem ?? "POSIX"} · POSIX ✓`}
                      </Tag>
                    </div>
                  </div>
                  <span className={styles.targetPath}>
                    {`${selectedLibrary.rootPath.replace(/\/+$/, "")}/prefixes/${slugPreview}/pfx`}
                  </span>
                </div>
                <Button
                  className={styles.compactDestBtn}
                  disabled={busy}
                  onClick={() => setEditingDestination(true)}
                >
                  Alterar destino
                </Button>
              </div>
            ) : (
              <>
                {smartLibrary.incompatibleGameLibrary ? (
                  <Callout tone="warning">
                    O jogo está na biblioteca{" "}
                    <strong>{smartLibrary.incompatibleGameLibrary.label}</strong> (
                    {smartLibrary.incompatibleGameLibrary.status !== "online"
                      ? "offline"
                      : smartLibrary.incompatibleGameLibrary.filesystem ?? "não-POSIX"}
                    ), que não suporta prefixos Proton. Redirecionado automaticamente para uma
                    biblioteca POSIX compatível.
                  </Callout>
                ) : null}

                {mode === "cloned" ? (
                  <div className={styles.slugRow}>
                    <label className={styles.slugLabel} htmlFor="prefix-clone-source">
                      Prefixo de origem para clonar
                    </label>
                    <select
                      id="prefix-clone-source"
                      className={styles.textInput}
                      value={sourcePrefixPath}
                      onChange={(e) => setSourcePrefixPath(e.target.value)}
                    >
                      {snapshot.prefixes.length === 0 ? (
                        <option value="">Nenhum prefixo disponível</option>
                      ) : (
                        snapshot.prefixes.map((p) => (
                          <option key={p.id} value={p.path}>
                            {p.name} — {p.originLabel}
                          </option>
                        ))
                      )}
                    </select>
                  </div>
                ) : null}

                <div className={styles.optionList}>
                  {snapshot.libraries.length === 0 ? (
                    <div className={styles.emptyNote}>
                      Nenhuma biblioteca MemCardLibrary cadastrada ainda. Cadastre um disco em
                      Armazenamento ou use &ldquo;Escolher outra pasta…&rdquo;.
                    </div>
                  ) : (
                    snapshot.libraries.map((lib) => {
                      const compatible = isLibraryPrefixCompatible(lib);
                      const active = targetLibraryId === lib.id && compatible;
                      const isGameLib =
                        (smartLibrary.reason === "same_as_game" &&
                          smartLibrary.library?.id === lib.id) ||
                        smartLibrary.incompatibleGameLibrary?.id === lib.id;
                      return (
                        <button
                          key={lib.id}
                          type="button"
                          disabled={!compatible}
                          className={[
                            styles.targetCard,
                            active ? styles.targetCardActive : "",
                            !compatible ? styles.targetCardDisabled : "",
                          ]
                            .filter(Boolean)
                            .join(" ")}
                          onClick={() => setTargetLibraryId(lib.id)}
                        >
                          <span className={styles.targetMain}>
                            <span
                              className={[styles.radioDot, active ? styles.radioDotActive : ""]
                                .filter(Boolean)
                                .join(" ")}
                              aria-hidden="true"
                            />
                            <span className={styles.targetText}>
                              <span className={styles.targetTitle}>
                                {lib.label}
                                {lib.freeBytes !== null
                                  ? ` · ${formatPrefixBytes(lib.freeBytes)} livres`
                                  : ""}
                                {isGameLib ? " · biblioteca do jogo" : ""}
                              </span>
                              {compatible ? (
                                <span className={styles.targetPath}>
                                  {`${lib.rootPath.replace(/\/+$/, "")}/prefixes/${slugPreview}/pfx`}
                                </span>
                              ) : (
                                <span className={styles.targetWarn}>
                                  {lib.status !== "online"
                                    ? "Biblioteca offline ou inacessível."
                                    : !lib.supportsLinuxPrefixes
                                      ? `${lib.filesystem ?? "Filesystem"} não suporta symlinks/permissões POSIX exigidos pelo Proton.`
                                      : "Subpasta prefixes/ não habilitada nesta biblioteca."}
                                </span>
                              )}
                            </span>
                          </span>
                          <Tag tone={compatible ? "success" : "warning"}>
                            {compatible
                              ? `${lib.filesystem ?? "POSIX"} · POSIX ✓`
                              : `${lib.filesystem ?? "Incompatível"} · Bloqueado`}
                          </Tag>
                        </button>
                      );
                    })
                  )}
                </div>

                <div className={styles.slugRow}>
                  <label className={styles.slugLabel} htmlFor="prefix-slug-input">
                    Nome da pasta do prefixo (slug)
                  </label>
                  <input
                    id="prefix-slug-input"
                    type="text"
                    className={styles.textInput}
                    value={customSlug}
                    onChange={(e) => setCustomSlug(e.target.value)}
                    placeholder={slugifyPrefixName(game.gameName)}
                  />
                </div>
              </>
            )}
          </div>
        ) : null}

        {mode === "shared_existing" ? (
          <div className={styles.section}>
            <div className={styles.sectionHead}>
              <h3 className={styles.sectionLabel}>2. Escolher prefixo existente ou pasta</h3>
              <button
                type="button"
                className={styles.linkAction}
                disabled={busy}
                onClick={() => void handlePickCustomFolder()}
              >
                Escolher outra pasta…
              </button>
            </div>
            <div className={styles.optionList}>
              {snapshot.prefixes.map((p) => {
                const active = targetPrefixPath === p.path;
                return (
                  <button
                    key={p.id}
                    type="button"
                    disabled={!p.supportsPosix}
                    className={[
                      styles.targetCard,
                      active ? styles.targetCardActive : "",
                      !p.supportsPosix ? styles.targetCardDisabled : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    onClick={() => setTargetPrefixPath(p.path)}
                  >
                    <span className={styles.targetMain}>
                      <span
                        className={[styles.radioDot, active ? styles.radioDotActive : ""]
                          .filter(Boolean)
                          .join(" ")}
                        aria-hidden="true"
                      />
                      <span className={styles.targetText}>
                        <span className={styles.targetTitle}>{p.name}</span>
                        <span className={styles.targetPath}>{p.path}</span>
                      </span>
                    </span>
                    <Tag tone={p.readOnly ? "pinned" : p.supportsPosix ? "neutral" : "warning"}>
                      {p.originLabel}
                    </Tag>
                  </button>
                );
              })}
              {targetPrefixPath &&
              !snapshot.prefixes.some((p) => p.path === targetPrefixPath) ? (
                <div className={styles.targetCardActive}>
                  <span className={styles.targetText}>
                    <span className={styles.targetTitle}>Pasta personalizada selecionada</span>
                    <span className={styles.targetPath}>{targetPrefixPath}</span>
                  </span>
                  <Tag tone="info">Pasta externa</Tag>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}

        <div className={styles.section}>
          <h3 className={styles.sectionLabel}>3. Versão do Proton (CompatToolMapping)</h3>
          <ProtonToolPicker
            tools={snapshot.protonTools}
            value={protonTool}
            onChange={setProtonTool}
            allowInherit
            inheritedLabel={
              snapshot.srmDefaultProton
                ? protonDisplayLabel(snapshot.srmDefaultProton, snapshot.protonTools)
                : null
            }
            disabled={busy}
            ariaLabel={`Versão do Proton para ${game.gameName}`}
          />
        </div>

        {mode !== "cloned" ? (
          <div className={styles.section}>
            <h3 className={styles.sectionLabel}>4. Saves na troca de prefixo</h3>
            {isSameAsCurrentPrefix ? (
              <p className={styles.samePrefixNote}>
                Mesmo prefixo atual — seus saves permanecem intactos (nenhuma cópia necessária).
              </p>
            ) : null}
            <div className={styles.optionList} role="radiogroup" aria-label="Saves na troca de prefixo">
              <button
                type="button"
                role="radio"
                aria-checked={saveStrategy === "copy_with_backup"}
                className={[
                  styles.saveCard,
                  saveStrategy === "copy_with_backup" ? styles.saveCardActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setSaveStrategy("copy_with_backup")}
              >
                <span
                  className={[
                    styles.radioDot,
                    saveStrategy === "copy_with_backup" ? styles.radioDotActive : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  aria-hidden="true"
                />
                <span className={styles.saveText}>
                  <span className={styles.saveTitle}>
                    Copiar saves do prefixo atual para o novo (recomendado)
                  </span>
                  <span className={styles.saveDesc}>
                    {currentPrefix
                      ? `${pluralize(currentPrefix.saveFileCount, "arquivo detectado", "arquivos detectados")} em ${currentPrefix.name}. Cria backup automático antes e mantém o prefixo antigo intacto.`
                      : "Cria backup automático antes e nunca apaga o prefixo antigo."}
                  </span>
                </span>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={saveStrategy === "point_only"}
                className={[
                  styles.saveCard,
                  saveStrategy === "point_only" ? styles.saveCardActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setSaveStrategy("point_only")}
              >
                <span
                  className={[
                    styles.radioDot,
                    saveStrategy === "point_only" ? styles.radioDotActive : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  aria-hidden="true"
                />
                <span className={styles.saveText}>
                  <span className={styles.saveTitle}>Apenas apontar para o prefixo escolhido</span>
                  <span className={styles.saveDesc}>
                    Não copia arquivos agora; mantém os dados atuais do destino.
                  </span>
                </span>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={saveStrategy === "pull_from_server"}
                className={[
                  styles.saveCard,
                  saveStrategy === "pull_from_server" ? styles.saveCardActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setSaveStrategy("pull_from_server")}
              >
                <span
                  className={[
                    styles.radioDot,
                    saveStrategy === "pull_from_server" ? styles.radioDotActive : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  aria-hidden="true"
                />
                <span className={styles.saveText}>
                  <span className={styles.saveTitle}>
                    Puxar save mais recente do servidor após trocar
                  </span>
                  <span className={styles.saveDesc}>
                    Restaura a última versão salva na nuvem direto no novo prefixo.
                  </span>
                </span>
              </button>
            </div>
          </div>
        ) : null}

        <div className={styles.summaryBox} aria-label="Resumo de destino e guarda de saves">
          <div className={styles.summaryTitle}>
            <ActionIcon name="check" size={14} />
            <span>Resumo de destino e guarda de saves</span>
          </div>
          <p className={styles.summaryRoute}>
            {`${currentPrefix?.name ?? "Automático Steam"}  →  ${projectedPath} (${destinationFsLabel}) · ${effectiveProtonText}`}
          </p>
          <p className={styles.summaryMeta}>{saveSummaryText}</p>
          <p className={styles.summaryMeta}>
            Runtimes essenciais (Visual C++ 2015–2022 x64) são verificados e instalados automaticamente se ausentes.
          </p>
        </div>

        {snapshot.steamRunning ? (
          <Callout tone="warning">
            Steam aberta — a alteração será aplicada automaticamente ao fechar a Steam, ou use
            &ldquo;Fechar Steam e aplicar&rdquo;.
          </Callout>
        ) : null}

        <div className={styles.footer}>
          <Button disabled={busy} onClick={onCancel}>
            Cancelar
          </Button>
          <div className={styles.footerRight}>
            {snapshot.steamRunning ? (
              <>
                <Button disabled={!canApply} onClick={() => triggerSubmit(false)}>
                  Enfileirar na Steam
                </Button>
                <Button
                  tone="accent"
                  disabled={!canApply}
                  onClick={() => triggerSubmit(true)}
                >
                  {busy ? "Aplicando e preparando runtimes…" : "Fechar Steam e aplicar"}
                </Button>
              </>
            ) : (
              <Button tone="accent" disabled={!canApply} onClick={() => triggerSubmit(false)}>
                {busy ? "Aplicando e preparando runtimes…" : "Aplicar prefixo"}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
