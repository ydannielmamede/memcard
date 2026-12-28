import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from "react";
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
  const containerRef = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [thumb, setThumb] = useState<{ left: number; width: number; ready: boolean }>({
    left: 0,
    width: 0,
    ready: false,
  });

  const activeIdx = options.findIndex((opt) => opt.value === value);

  const measure = useCallback(() => {
    const activeEl = activeIdx >= 0 ? itemRefs.current[activeIdx] : null;
    if (!activeEl || activeEl.offsetWidth === 0) {
      setThumb((prev) => (prev.ready ? { left: 0, width: 0, ready: false } : prev));
      return;
    }
    setThumb({
      left: activeEl.offsetLeft,
      width: activeEl.offsetWidth,
      ready: true,
    });
  }, [activeIdx]);

  useLayoutEffect(() => {
    measure();
    const container = containerRef.current;
    if (!container || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(container);
    return () => ro.disconnect();
  }, [measure, options.length]);

  return (
    <div
      ref={containerRef}
      className={[styles.container, thumb.ready ? styles.hasThumb : "", className]
        .filter(Boolean)
        .join(" ")}
      role={mode}
      aria-label={ariaLabel}
    >
      {thumb.ready ? (
        <span
          className={styles.thumb}
          aria-hidden="true"
          style={{
            width: thumb.width,
            transform: `translateX(${thumb.left}px)`,
          }}
        />
      ) : null}
      {options.map((opt, idx) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            ref={(el) => {
              itemRefs.current[idx] = el;
            }}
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
