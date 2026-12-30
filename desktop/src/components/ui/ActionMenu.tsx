import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { usePresence } from "../../styles/motion";
import { ActionIcon, type ActionIconName } from "./ActionIcon";
import styles from "./ActionMenu.module.css";

export type ActionMenuItem = {
  id: string;
  label: string;
  icon?: ActionIconName;
  onSelect: () => void;
  disabled?: boolean;
  danger?: boolean;
  warning?: boolean;
  dividerBefore?: boolean;
  description?: string;
  title?: string;
};

export type ActionMenuProps = {
  items: ActionMenuItem[];
  ariaLabel?: string;
  triggerLabel?: string;
  disabled?: boolean;
  className?: string;
};

type MenuCoords = { top: number; left: number; flipped: boolean };

/**
 * Menu de ações ("⋯") sempre flutuante via Portal (position: fixed + sombra + auto-flip vertical).
 * Nunca expande a altura da linha, cartão ou painel pai.
 */
export function ActionMenu({
  items,
  ariaLabel = "Mais ações",
  triggerLabel,
  disabled = false,
  className,
}: ActionMenuProps) {
  const [open, setOpen] = useState(false);
  const presence = usePresence(open, 140);
  const [coords, setCoords] = useState<MenuCoords>({ top: -9999, left: -9999, flipped: false });
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const visibleItems = items;

  const updatePosition = useCallback(() => {
    const trigger = triggerRef.current;
    const menu = menuRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const menuW = menu?.offsetWidth || 220;
    const menuH = menu?.offsetHeight || 160;
    const gap = 6;
    const margin = 8;

    let left = rect.right - menuW;
    if (left < margin) left = margin;
    if (left + menuW > window.innerWidth - margin) {
      left = Math.max(margin, window.innerWidth - menuW - margin);
    }

    const spaceBelow = window.innerHeight - rect.bottom - margin;
    const flipped = spaceBelow < menuH + gap && rect.top - margin >= menuH + gap;
    const top = flipped
      ? Math.max(margin, rect.top - menuH - gap)
      : Math.min(window.innerHeight - menuH - margin, rect.bottom + gap);

    setCoords({ top, left, flipped });
  }, []);

  useLayoutEffect(() => {
    if (open) updatePosition();
  }, [open, updatePosition]);

  useEffect(() => {
    if (!open) return;

    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (triggerRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Home" || e.key === "End") {
        const buttons = Array.from(
          menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? [],
        );
        if (buttons.length === 0) return;
        e.preventDefault();
        const cur = buttons.indexOf(document.activeElement as HTMLButtonElement);
        let next = 0;
        if (e.key === "ArrowDown") next = cur < 0 ? 0 : (cur + 1) % buttons.length;
        if (e.key === "ArrowUp") next = cur <= 0 ? buttons.length - 1 : cur - 1;
        if (e.key === "Home") next = 0;
        if (e.key === "End") next = buttons.length - 1;
        buttons[next]?.focus();
      }
    };
    const onScrollOrResize = () => setOpen(false);

    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    window.addEventListener("scroll", onScrollOrResize, true);
    window.addEventListener("resize", onScrollOrResize);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
    };
  }, [open]);

  if (visibleItems.length === 0) return null;

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        aria-label={ariaLabel}
        title={ariaLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        className={[styles.trigger, className].filter(Boolean).join(" ")}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
      >
        {triggerLabel ?? <ActionIcon name="more-horizontal" size={16} />}
      </button>

      {presence.mounted && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={menuRef}
              role="menu"
              aria-label={ariaLabel}
              className={[
                styles.portalMenu,
                presence.state === "exiting" ? styles.portalMenuExit : "",
              ]
                .filter(Boolean)
                .join(" ")}
              style={{
                top: coords.top,
                left: coords.left,
                transformOrigin: coords.flipped ? "bottom right" : "top right",
              }}
              onAnimationEnd={presence.onAnimationEnd}
              onClick={(e) => e.stopPropagation()}
            >
              {visibleItems.map((item) => (
                <Fragment key={item.id}>
                  {item.dividerBefore ? <div className={styles.divider} role="separator" /> : null}
                  <button
                    type="button"
                    role="menuitem"
                    disabled={item.disabled}
                    title={item.title}
                    className={[
                      styles.item,
                      item.danger ? styles.itemDanger : "",
                      item.warning ? styles.itemWarning : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    onClick={() => {
                      setOpen(false);
                      item.onSelect();
                    }}
                  >
                    <span className={styles.itemRow}>
                      {item.icon ? <ActionIcon name={item.icon} size={15} /> : null}
                      <span>{item.label}</span>
                    </span>
                    {item.description ? (
                      <span className={styles.itemDesc}>{item.description}</span>
                    ) : null}
                  </button>
                </Fragment>
              ))}
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
