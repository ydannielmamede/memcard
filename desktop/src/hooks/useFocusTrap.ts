import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(",");

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (el) => !el.hasAttribute("disabled") && el.getAttribute("aria-hidden") !== "true",
  );
}

export type UseFocusTrapOptions = {
  active: boolean;
  onEscape?: () => void;
  disableEscape?: boolean;
  autoFocus?: boolean;
};

/**
 * Focus trap acessível para modais, dialogs e sheets:
 * - Move o foco inicial para o primeiro controle (ou o próprio container).
 * - Mantém Tab / Shift+Tab presos dentro do diálogo.
 * - Fecha com Escape (respeitando disableEscape).
 * - Restaura o foco ao elemento que abriu o modal ao desmontar/fechar.
 */
export function useFocusTrap(
  containerRef: RefObject<HTMLElement | null>,
  { active, onEscape, disableEscape = false, autoFocus = true }: UseFocusTrapOptions,
) {
  const previousActiveRef = useRef<HTMLElement | null>(null);
  const onEscapeRef = useRef(onEscape);
  onEscapeRef.current = onEscape;

  useEffect(() => {
    if (!active || typeof document === "undefined") return;
    previousActiveRef.current = document.activeElement as HTMLElement | null;

    const container = containerRef.current;
    if (autoFocus && container) {
      const raf = window.requestAnimationFrame(() => {
        if (!container.contains(document.activeElement)) {
          const focusables = getFocusableElements(container);
          if (focusables.length > 0) {
            focusables[0].focus();
          } else {
            container.focus();
          }
        }
      });
      return () => window.cancelAnimationFrame(raf);
    }
    return undefined;
  }, [active, autoFocus, containerRef]);

  useEffect(() => {
    if (!active || typeof document === "undefined") return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !disableEscape && onEscapeRef.current) {
        event.preventDefault();
        event.stopPropagation();
        onEscapeRef.current();
        return;
      }
      if (event.key !== "Tab") return;
      const container = containerRef.current;
      if (!container) return;
      const focusables = getFocusableElements(container);
      if (focusables.length === 0) {
        event.preventDefault();
        container.focus();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const current = document.activeElement as HTMLElement | null;
      if (event.shiftKey) {
        if (!current || current === first || !container.contains(current)) {
          event.preventDefault();
          last.focus();
        }
      } else if (!current || current === last || !container.contains(current)) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("keydown", onKeyDown, true);
      const prev = previousActiveRef.current;
      if (prev && typeof prev.focus === "function" && document.contains(prev)) {
        prev.focus();
      }
    };
  }, [active, containerRef, disableEscape]);
}
