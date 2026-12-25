import { Button } from "../../../components/ui/Button";
import { Tag } from "../../../components/ui/Tag";
import type { SrmParserEntryDto, SrmParserKind } from "../../../services/types";
import styles from "../SteamSrmPage.module.css";

export type SrmParserDraft = {
  key: string;
  parserId?: string | null;
  configTitle: string;
  romDirectory: string;
  parserKind?: SrmParserKind;
  disabled: boolean;
  saved?: SrmParserEntryDto;
};

export const DEFAULT_MEMCARD_PARSER_ID = "179768919582479927";
export const MAX_MEMCARD_PARSERS = 20;

export function normalizeDirKey(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  if (trimmed === "/") return "/";
  return trimmed.replace(/\/+$/, "");
}

function folderBasename(dirPath: string): string {
  const normalized = normalizeDirKey(dirPath);
  if (!normalized || normalized === "/") return "";
  const parts = normalized.split("/").filter(Boolean);
  return parts[parts.length - 1] ?? "";
}

/**
 * Sugere um título único começando com "MemCard" a partir do caminho da pasta.
 */
export function suggestParserTitle(
  dirPath: string,
  existingTitles: readonly string[],
  parserKind: SrmParserKind = "windows",
): string {
  const baseName = folderBasename(dirPath);
  const base =
    parserKind === "switch_recomp"
      ? baseName
        ? `MemCard — Nativos / Recompilados (${baseName})`
        : "MemCard — Nativos / Recompilados"
      : baseName
        ? `MemCard — Windows (Proton · ${baseName})`
        : "MemCard — Windows (Proton)";
  const taken = new Set(existingTitles.map((t) => t.trim().toLowerCase()));
  if (!taken.has(base.toLowerCase())) {
    return base;
  }
  let suffix = 2;
  while (taken.has(`${base} (${suffix})`.toLowerCase())) {
    suffix += 1;
  }
  return `${base} (${suffix})`;
}

export function validateParserDrafts(drafts: readonly SrmParserDraft[]): {
  errors: string[];
  rowErrors: Map<string, string[]>;
} {
  const errors: string[] = [];
  const rowErrors = new Map<string, string[]>();
  const addRowError = (key: string, msg: string) => {
    const current = rowErrors.get(key) ?? [];
    rowErrors.set(key, [...current, msg]);
  };

  if (drafts.length === 0) {
    errors.push("Configure ao menos 1 parser MemCard.");
  }
  if (drafts.length > MAX_MEMCARD_PARSERS) {
    errors.push(`Limite máximo de ${MAX_MEMCARD_PARSERS} parsers excedido.`);
  }

  const titleCounts = new Map<string, number>();
  const dirCounts = new Map<string, number>();

  for (const draft of drafts) {
    const titleKey = draft.configTitle.trim().toLowerCase();
    if (titleKey) {
      titleCounts.set(titleKey, (titleCounts.get(titleKey) ?? 0) + 1);
    }
    const dirKey = normalizeDirKey(draft.romDirectory);
    if (dirKey) {
      const kind = draft.parserKind ?? "windows";
      const scopedKey = `${kind}::${dirKey}`;
      dirCounts.set(scopedKey, (dirCounts.get(scopedKey) ?? 0) + 1);
    }
  }

  for (const draft of drafts) {
    const title = draft.configTitle.trim();
    const isLegacyDefaultId = (draft.parserId ?? "").trim() === DEFAULT_MEMCARD_PARSER_ID;
    if (!title) {
      const msg = "Informe o nome do parser.";
      addRowError(draft.key, msg);
      errors.push(msg);
    } else if (!title.toLowerCase().startsWith("memcard") && !isLegacyDefaultId) {
      const msg = `O nome "${title}" deve começar com "MemCard".`;
      addRowError(draft.key, msg);
      errors.push(msg);
    } else if ((titleCounts.get(title.toLowerCase()) ?? 0) > 1) {
      const msg = `Nome duplicado: "${title}".`;
      addRowError(draft.key, msg);
      errors.push(msg);
    }

    const dirKey = normalizeDirKey(draft.romDirectory);
    const kind = draft.parserKind ?? "windows";
    const scopedKey = `${kind}::${dirKey}`;
    if (dirKey && (dirCounts.get(scopedKey) ?? 0) > 1) {
      const msg = `Diretório duplicado: "${dirKey}".`;
      addRowError(draft.key, msg);
      errors.push(msg);
    }
  }

  return {
    errors: Array.from(new Set(errors)),
    rowErrors,
  };
}

function isFlatpakOutsideHome(dirPath: string, srmUserDataDirs: readonly string[]): boolean {
  const usesFlatpak = srmUserDataDirs.some((dir) =>
    dir.includes(".var/app/com.steamgriddb.steam-rom-manager"),
  );
  if (!usesFlatpak) return false;
  const trimmed = dirPath.trim();
  if (!trimmed.startsWith("/")) return false;
  return !trimmed.startsWith("/home/");
}

function draftStatus(draft: SrmParserDraft): { label: string; tone: "success" | "warning" | "neutral" } {
  if (!draft.saved) {
    return { label: "Novo", tone: "warning" };
  }
  const sameTitle = draft.configTitle.trim() === draft.saved.configTitle.trim();
  const sameDir = normalizeDirKey(draft.romDirectory) === normalizeDirKey(draft.saved.romDirectory);
  const sameKind = (draft.parserKind ?? "windows") === (draft.saved.parserKind ?? "windows");
  const sameDisabled = draft.disabled === draft.saved.disabled;
  if (sameTitle && sameDir && sameKind && sameDisabled) {
    return { label: "Salvo", tone: "success" };
  }
  return { label: "Editado", tone: "warning" };
}

type SrmParsersEditorProps = {
  drafts: readonly SrmParserDraft[];
  externalParsersCount: number;
  srmUserDataDirs: readonly string[];
  disabled: boolean;
  isDirty: boolean;
  onChange: (
    key: string,
    patch: Partial<Pick<SrmParserDraft, "configTitle" | "romDirectory" | "parserKind" | "disabled">>,
  ) => void;
  onAddEmpty: () => void;
  onAddRecomp?: () => void;
  onPickAndAdd: () => void;
  onPickForRow: (key: string, currentDir: string) => void;
  onRemove: (key: string) => void;
  onReset: () => void;
};

export function SrmParsersEditor({
  drafts,
  externalParsersCount,
  srmUserDataDirs,
  disabled,
  isDirty,
  onChange,
  onAddEmpty,
  onAddRecomp,
  onPickAndAdd,
  onPickForRow,
  onRemove,
  onReset,
}: SrmParsersEditorProps) {
  const { errors, rowErrors } = validateParserDrafts(drafts);
  const showFlatpakHint = drafts.some((d) => isFlatpakOutsideHome(d.romDirectory, srmUserDataDirs));

  return (
    <div className={styles.parsersEditor}>
      <div className={styles.parsersList}>
        {drafts.map((draft, index) => {
          const origin = draftStatus(draft);
          const isUnchangedSavedDir =
            draft.saved &&
            normalizeDirKey(draft.romDirectory) === normalizeDirKey(draft.saved.romDirectory);
          const hasDir = draft.romDirectory.trim().length > 0;
          const issues = rowErrors.get(draft.key) ?? [];

          return (
            <div key={draft.key} className={styles.parserCard}>
              <div className={styles.parserCardHeader}>
                <div className={styles.parserBadges}>
                  <span className={styles.parserIndex}>Parser {index + 1}</span>
                  <Tag tone={origin.tone}>{origin.label}</Tag>
                  {!hasDir ? (
                    <Tag tone="neutral">Sem pasta</Tag>
                  ) : isUnchangedSavedDir ? (
                    <Tag tone={draft.saved?.directoryExists ? "success" : "warning"}>
                      {draft.saved?.directoryExists ? "Pasta acessível" : "Pasta não encontrada"}
                    </Tag>
                  ) : null}
                </div>
                <Button
                  disabled={disabled || drafts.length <= 1}
                  aria-label={`Remover parser ${draft.configTitle || index + 1}`}
                  onClick={() => onRemove(draft.key)}
                >
                  Remover
                </Button>
              </div>

              <div className={styles.parserFields}>
                <label className={styles.fieldGroup}>
                  <span className={styles.fieldLabel}>Tipo de jogos</span>
                  <select
                    className={styles.textInput}
                    aria-label={`Tipo de jogos do parser ${index + 1}`}
                    value={draft.parserKind ?? "windows"}
                    disabled={disabled}
                    onChange={(e) =>
                      onChange(draft.key, {
                        parserKind: e.target.value as SrmParserKind,
                      })
                    }
                  >
                    <option value="windows">Windows (Proton) — executáveis .exe com Proton</option>
                    <option value="switch_recomp">
                      Nativos / Recompilados — Linux nativo (sem Proton)
                    </option>
                  </select>
                </label>

                <label className={styles.fieldGroup}>
                  <span className={styles.fieldLabel}>Nome do grupo de jogos</span>
                  <input
                    type="text"
                    className={styles.textInput}
                    aria-label={`Nome do parser ${index + 1}`}
                    value={draft.configTitle}
                    disabled={disabled}
                    placeholder={
                      (draft.parserKind ?? "windows") === "switch_recomp"
                        ? "MemCard — Nativos / Recompilados"
                        : "MemCard — Windows (Proton)"
                    }
                    onChange={(e) => onChange(draft.key, { configTitle: e.target.value })}
                  />
                </label>

                <label className={styles.fieldGroup}>
                  <span className={styles.fieldLabel}>Pasta dos jogos</span>
                  <div className={styles.dirInputRow}>
                    <input
                      type="text"
                      className={`${styles.textInput} ${styles.monoInput}`}
                      aria-label={`Diretório de jogos do parser ${index + 1}`}
                      value={draft.romDirectory}
                      disabled={disabled}
                      placeholder={
                        (draft.parserKind ?? "windows") === "switch_recomp"
                          ? "/home/usuario/MemCardLibrary/recomps"
                          : "/home/usuario/MemCardLibrary/pc-games"
                      }
                      onChange={(e) => onChange(draft.key, { romDirectory: e.target.value })}
                    />
                    <Button
                      disabled={disabled}
                      aria-label={`Escolher pasta para parser ${index + 1}`}
                      onClick={() => onPickForRow(draft.key, draft.romDirectory)}
                    >
                      Escolher pasta…
                    </Button>
                  </div>
                </label>
              </div>

              {issues.length > 0 ? (
                <p role="alert" className={styles.inlineError}>
                  {issues.join(" ")}
                </p>
              ) : null}
            </div>
          );
        })}
      </div>

      <div className={styles.parserToolbar}>
        <Button disabled={disabled || drafts.length >= MAX_MEMCARD_PARSERS} onClick={onAddEmpty}>
          + Adicionar pasta Windows (Proton)
        </Button>
        {onAddRecomp ? (
          <Button disabled={disabled || drafts.length >= MAX_MEMCARD_PARSERS} onClick={onAddRecomp}>
            + Adicionar pasta Nativos / Recompilados
          </Button>
        ) : null}
        <Button disabled={disabled || drafts.length >= MAX_MEMCARD_PARSERS} onClick={onPickAndAdd}>
          Escolher e adicionar pasta…
        </Button>
        {isDirty ? (
          <Button disabled={disabled} onClick={onReset}>
            Restaurar salvos
          </Button>
        ) : null}
        {externalParsersCount > 0 ? (
          <span className={styles.externalNote}>
            {externalParsersCount} parser(s) externo(s) serão preservados.
          </span>
        ) : null}
      </div>

      {showFlatpakHint ? (
        <div role="note" className={styles.flatpakHint}>
          O SRM está instalado via Flatpak. Para ler jogos fora de <code>/home</code> (como em{" "}
          <code>/mnt</code>, <code>/media</code> ou <code>/run/media</code>), libere o acesso ao
          ponto de montagem nas permissões do Flatpak/Flatseal.
        </div>
      ) : null}

      {errors.length > 0 ? (
        <p role="alert" className={styles.inlineError}>
          Corrija antes de revisar o diff: {errors.join(" ")}
        </p>
      ) : null}
    </div>
  );
}
