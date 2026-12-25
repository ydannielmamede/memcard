import styles from "./ToggleSwitch.module.css";

export type ToggleSwitchProps = {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label?: string;
  ariaLabel?: string;
  variant?: "default" | "pill";
  className?: string;
};

/** Switch pill acessível em Electric Lime (`role="switch"`). */
export function ToggleSwitch({
  checked,
  onChange,
  disabled = false,
  label,
  ariaLabel,
  variant = "default",
  className,
}: ToggleSwitchProps) {
  const button = (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel ?? label}
      disabled={disabled}
      className={[styles.switch, checked ? styles.checked : ""].filter(Boolean).join(" ")}
      onClick={() => onChange(!checked)}
    >
      <span className={styles.thumb} aria-hidden="true" />
    </button>
  );

  if (variant === "pill") {
    return (
      <div
        className={[styles.pill, checked ? styles.pillChecked : "", className]
          .filter(Boolean)
          .join(" ")}
      >
        {label ? <span>{label}</span> : null}
        {button}
      </div>
    );
  }

  return (
    <div className={[styles.wrapper, className].filter(Boolean).join(" ")}>
      {label ? <span className={styles.label}>{label}</span> : null}
      {button}
    </div>
  );
}
