import type { ReactNode } from "react";
import styles from "./SegmentedControl.module.css";

export type SegmentedOption<T extends string> = {
  value: T;
  label: ReactNode;
  count?: number;
  disabled?: boolean;
};

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  mode = "tablist",
  className,
}: {
  options: readonly SegmentedOption<T>[];
  value: T;
  onChange: (next: T) => void;
  ariaLabel: string;
  mode?: "tablist" | "group";
  className?: string;
}) {
  return (
    <div
      className={[styles.container, className].filter(Boolean).join(" ")}
      role={mode}
      aria-label={ariaLabel}
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            role={mode === "tablist" ? "tab" : undefined}
            aria-selected={mode === "tablist" ? active : undefined}
            aria-pressed={mode === "group" ? active : undefined}
            disabled={opt.disabled}
            className={[styles.item, active ? styles.itemActive : ""].filter(Boolean).join(" ")}
            onClick={() => onChange(opt.value)}
          >
            {opt.label}
            {typeof opt.count === "number" ? (
              <span className={styles.count}>{opt.count}</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
