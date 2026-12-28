import { Button } from "../../../components/ui/Button";
import { SegmentedControl } from "../../../components/ui/SegmentedControl";
import { Tag } from "../../../components/ui/Tag";
import { pluralize } from "../../../services/formatters";
import type {
  ProtonToolDto,
  SrmParserEntryDto,
  SrmParserKind,
} from "../../../services/types";
import { ProtonToolPicker } from "../../prefixes/ProtonToolPicker";
import styles from "../SteamSrmPage.module.css";

export type SrmParserDraft = {
  key: string;
  parserId?: string | null;
  configTitle: string;
  romDirectory: string;
  parserKind?: SrmParserKind;
  compatToolName?: string;
  disabled: boolean;
  saved?: SrmParserEntryDto;
};

export const DEFAULT_MEMCARD_PARSER_ID = "179768919582479927";
export const MAX_MEMCARD_PARSERS = 20;

const PARSER_KIND_OPTIONS = [
  { value: "windows" as SrmParserKind, label: "Windows (Proton)" },
  { value: "switch_recomp" as SrmParserKind, label: "Nativos / Recompilados" },
];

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
  const sameCompat =
    (draft.parserKind ?? "windows") === "switch_recomp" ||
    draft.compatToolName === undefined ||
    draft.compatToolName.trim() === (draft.saved.compatToolName ?? "").trim();
  const sameDisabled = draft.disabled === draft.saved.disabled;
  if (sameTitle && sameDir && sameKind && sameCompat && sameDisabled) {
    return { label: "Salvo", tone: "success" };
  }
  return { label: "Editado", tone: "warning" };
}

type SrmParsersEditorProps = {
  drafts: readonly SrmParserDraft[];
  protonTools?: readonly ProtonToolDto[];
  externalParsersCount: number;
  srmUserDataDirs: readonly string[];
  disabled: boolean;
  isDirty: boolean;
  onChange: (
    key: string,
    patch: Partial<
      Pick<
        SrmParserDraft,
        "configTitle" | "romDirectory" | "parserKind" | "compatToolName" | "disabled"
      >
    >,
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
  protonTools = [],
  externalParsersCount,
  srmUserDataDirs,
  disabled,
  isDirty,
  onChange,
  onAddEmpty,
  onAddRecomp,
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
          const kind: SrmParserKind = draft.parserKind ?? "windows";
          const isReady = hasDir && issues.length === 0;

          return (
            <article key={draft.key} className={styles.parserCard}>
              <div className={styles.parserCardTop}>
                <div className={styles.parserIdentity}>
                  <span className={styles.folderIconBox} aria-hidden="true">
                    <svg width="18" height="18" viewBox="0 0 20 20" fill="none">
                      <path
                        d="M2.5 5.5A1.5 1.5 0 0 1 4 4h3.6l1.7 2H16a1.5 1.5 0 0 1 1.5 1.5v7A1.5 1.5 0 0 1 16 16H4a1.5 1.5 0 0 1-1.5-1.5v-9Z"
                        stroke="currentColor"
                        strokeWidth="1.4"
                        strokeLinejoin="round"
                      />
                    </svg>
                  </span>
                  <div className={styles.parserTitleBlock}>
                    <div className={styles.parserTitleRow}>
                      <input
                        type="text"
                        className={styles.titleInlineInput}
                        aria-label={`Nome do parser ${index + 1}`}
                        value={draft.configTitle}
                        disabled={disabled}
                        placeholder={
                          kind === "switch_recomp"
                            ? "MemCard — Nativos / Recompilados"
                            : "MemCard — Windows (Proton)"
                        }
                        onChange={(e) => onChange(draft.key, { configTitle: e.target.value })}
                      />
                      <Tag tone={origin.tone}>{origin.label}</Tag>
                      {!hasDir ? (
                        <Tag tone="neutral">Sem pasta</Tag>
                      ) : isUnchangedSavedDir ? (
                        <Tag tone={draft.saved?.directoryExists ? "success" : "warning"}>
                          {draft.saved?.directoryExists ? "Pasta acessível" : "Pasta não encontrada"}
                        </Tag>
                      ) : null}
                    </div>
                    <input
                      type="text"
                      className={`${styles.pathInlineInput} ${styles.monoInput}`}
                      aria-label={`Diretório de jogos do parser ${index + 1}`}
                      value={draft.romDirectory}
                      disabled={disabled}
                      placeholder={
                        kind === "switch_recomp"
                          ? "/home/usuario/MemCardLibrary/recomps"
                          : "/home/usuario/MemCardLibrary/pc-games"
                      }
                      onChange={(e) => onChange(draft.key, { romDirectory: e.target.value })}
                    />
                  </div>
                </div>

                <div className={styles.parserHeaderActions}>
                  <Button
                    className={styles.compactBtn}
                    disabled={disabled}
                    aria-label={`Alterar pasta para parser ${index + 1}`}
                    onClick={() => onPickForRow(draft.key, draft.romDirectory)}
                  >
                    Alterar pasta
                  </Button>
                  <Button
                    tone="danger"
                    className={styles.compactBtn}
                    disabled={disabled || drafts.length <= 1}
                    aria-label={`Remover parser ${draft.configTitle || index + 1}`}
                    onClick={() => onRemove(draft.key)}
                  >
                    Remover
                  </Button>
                </div>
              </div>

              <div className={styles.contentTypeRow}>
                <div className={styles.contentTypeMeta}>
                  <span className={styles.contentTypeLabel}>Tipo de conteúdo</span>
                  <span className={styles.contentTypeHint}>
                    Selecione o parser que corresponde a esta pasta.
                  </span>
                </div>
                <SegmentedControl<SrmParserKind>
                  mode="group"
                  ariaLabel={`Tipo de conteúdo do parser ${index + 1}`}
                  options={PARSER_KIND_OPTIONS}
                  value={kind}
                  onChange={(nextKind) => onChange(draft.key, { parserKind: nextKind })}
                />
              </div>

              {kind === "windows" ? (
                <div className={styles.protonSection}>
                  <div className={styles.protonSectionHeader}>
                    <span className={styles.contentTypeLabel}>
                      Versão do Proton padrão deste parser
                    </span>
                    <span className={styles.contentTypeHint}>
                      Jogos desta pasta herdam este Proton. Para isolar ou sobrescrever por jogo,
                      abra Jogos no PC → Prefixos.
                    </span>
                  </div>
                  <ProtonToolPicker
                    tools={protonTools}
                    value={draft.compatToolName ?? draft.saved?.compatToolName ?? ""}
                    disabled={disabled}
                    ariaLabel={`Versão do Proton do parser ${index + 1}`}
                    onChange={(nextTool) =>
                      onChange(draft.key, { compatToolName: nextTool ?? "" })
                    }
                  />
                </div>
              ) : (
                <p className={styles.protonSectionNote}>
                  Jogos nativos e recompilados rodam diretamente no Linux, sem Proton nem prefixo
                  Wine.
                </p>
              )}

              {issues.length > 0 ? (
                <p role="alert" className={styles.inlineError}>
                  {issues.join(" ")}
                </p>
              ) : isReady ? (
                <div className={styles.readyCallout}>
                  <span className={styles.readyCalloutTitle}>✓ Parser pronto para exportar</span>
                  <span className={styles.readyCalloutBody}>
                    {kind === "switch_recomp"
                      ? "O SRM usará esta pasta como diretório de jogos Linux nativos / recompilados (sem Proton)."
                      : "O SRM usará esta pasta como diretório de jogos Windows (Proton). Você poderá gerar a lista e salvar os atalhos na Steam."}
                  </span>
                </div>
              ) : null}
            </article>
          );
        })}
      </div>

      <div className={styles.parserToolbar}>
        <Button
          className={styles.compactBtn}
          disabled={disabled || drafts.length >= MAX_MEMCARD_PARSERS}
          onClick={onAddEmpty}
        >
          + Pasta Windows (Proton)
        </Button>
        {onAddRecomp ? (
          <Button
            className={styles.compactBtn}
            disabled={disabled || drafts.length >= MAX_MEMCARD_PARSERS}
            onClick={onAddRecomp}
          >
            + Pasta Nativos / Recompilados
          </Button>
        ) : null}
        {isDirty ? (
          <Button className={styles.compactBtn} disabled={disabled} onClick={onReset}>
            Restaurar salvos
          </Button>
        ) : null}
        {externalParsersCount > 0 ? (
          <span className={styles.externalNote}>
            {pluralize(
              externalParsersCount,
              "parser externo será preservado",
              "parsers externos serão preservados",
            )}.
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
