import { useState } from "react";
import { Tag } from "../../components/ui/Tag";
import type { ProtonToolDto } from "../../services/types";
import styles from "./ProtonToolPicker.module.css";

type ProtonToolPickerProps = {
  tools: readonly ProtonToolDto[];
  /**
   * `null` = herdar do parser SRM / padrão Steam (quando `allowInherit` for true).
   * `""` = usar padrão global da Steam explicitamente.
   * Qualquer outro valor = ID da ferramenta Proton / GE-Proton.
   */
  value: string | null;
  onChange: (next: string | null) => void;
  ariaLabel?: string;
  disabled?: boolean;
  allowInherit?: boolean;
  inheritedLabel?: string | null;
  defaultOpen?: boolean;
};

export function ProtonToolPicker({
  tools,
  value,
  onChange,
  ariaLabel = "Versão do Proton",
  disabled = false,
  allowInherit = false,
  inheritedLabel,
  defaultOpen = false,
}: ProtonToolPickerProps) {
  const [open, setOpen] = useState(defaultOpen);

  const normalized = value === null ? null : value.trim();
  const selectedTool =
    normalized && normalized.length > 0
      ? tools.find((t) => t.id === normalized) ?? null
      : null;

  const isOverride = allowInherit && normalized !== null;

  const triggerText =
    normalized === null && allowInherit
      ? inheritedLabel
        ? `Herdar (${inheritedLabel})`
        : "Herdar padrão"
      : normalized === "" || normalized === null
        ? "Padrão global da Steam"
        : selectedTool
          ? selectedTool.displayName
          : normalized;

  const handleSelect = (next: string | null) => {
    onChange(next);
    setOpen(false);
  };

  return (
    <div className={styles.picker}>
      <button
        type="button"
        className={[
          styles.trigger,
          open ? styles.triggerOpen : "",
          isOverride ? styles.triggerOverride : "",
        ]
          .filter(Boolean)
          .join(" ")}
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        disabled={disabled}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className={styles.triggerMain}>
          <span className={styles.triggerLabel}>{triggerText}</span>
          {selectedTool ? (
            <Tag tone={selectedTool.healthy ? "success" : "warning"}>
              {selectedTool.healthy ? "✓ Saudável" : "⚠ Corrompido"}
            </Tag>
          ) : null}
          {isOverride ? <Tag tone="info">Sobrescrita</Tag> : null}
        </span>
        <svg
          width="14"
          height="14"
          viewBox="0 0 16 16"
          fill="none"
          aria-hidden="true"
          className={[styles.chevron, open ? styles.chevronOpen : ""].filter(Boolean).join(" ")}
        >
          <path
            d="M4 6l4 4 4-4"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>

      {open ? (
        <div className={styles.menu} role="listbox" aria-label={ariaLabel}>
          {allowInherit ? (
            <button
              type="button"
              role="option"
              aria-selected={normalized === null}
              className={[styles.option, normalized === null ? styles.optionSelected : ""]
                .filter(Boolean)
                .join(" ")}
              onClick={() => handleSelect(null)}
            >
              <span className={styles.optionMain}>
                <span className={styles.checkSlot} aria-hidden="true">
                  {normalized === null ? "✓" : ""}
                </span>
                <span className={styles.optionText}>
                  <span className={styles.optionTitle}>
                    {inheritedLabel
                      ? `Herdar do parser SRM (${inheritedLabel})`
                      : "Herdar padrão do parser SRM / Steam"}
                  </span>
                </span>
              </span>
            </button>
          ) : null}

          <button
            type="button"
            role="option"
            aria-selected={normalized === "" || (!allowInherit && normalized === null)}
            className={[
              styles.option,
              normalized === "" || (!allowInherit && normalized === null)
                ? styles.optionSelected
                : "",
            ]
              .filter(Boolean)
              .join(" ")}
            onClick={() => handleSelect("")}
          >
            <span className={styles.optionMain}>
              <span className={styles.checkSlot} aria-hidden="true">
                {normalized === "" || (!allowInherit && normalized === null) ? "✓" : ""}
              </span>
              <span className={styles.optionText}>
                <span className={styles.optionTitle}>Usar padrão global da Steam</span>
                <span className={styles.optionMetaMono}>compatToolName: &quot;&quot;</span>
              </span>
            </span>
          </button>

          {tools.length === 0 ? (
            <div className={styles.emptyNote}>
              Nenhuma versão de Proton ou GE-Proton detectada neste PC.
            </div>
          ) : (
            tools.map((tool) => {
              const isSelected = normalized === tool.id;
              return (
                <button
                  key={tool.id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={[
                    styles.option,
                    isSelected ? styles.optionSelected : "",
                    !tool.healthy ? styles.optionBroken : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  onClick={() => handleSelect(tool.id)}
                >
                  <span className={styles.optionMain}>
                    <span className={styles.checkSlot} aria-hidden="true">
                      {isSelected ? "✓" : ""}
                    </span>
                    <span className={styles.optionText}>
                      <span
                        className={
                          tool.healthy ? styles.optionTitle : styles.optionTitleBroken
                        }
                      >
                        {tool.displayName}
                      </span>
                      <span className={styles.optionMeta}>
                        {!tool.healthy
                          ? tool.healthReason ?? "DLLs inválidas · não recomendado"
                          : tool.source === "custom"
                            ? "compatibilitytools.d"
                            : "steamapps/common"}
                      </span>
                    </span>
                  </span>
                  <Tag tone={tool.healthy ? "success" : "warning"}>
                    {tool.healthy ? "✓ Saudável" : "⚠ Corrompido"}
                  </Tag>
                </button>
              );
            })
          )}
        </div>
      ) : null}
    </div>
  );
}
