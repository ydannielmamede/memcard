import { useCallback, useEffect, useRef, useState } from "react";

export type PresenceState = "entering" | "entered" | "exiting";

/** Retorna true quando o usuário ou o sistema solicitou redução de animações. */
export function prefersReducedMotion(): boolean {
  if (typeof document !== "undefined") {
    if (document.documentElement.dataset.reducedMotion === "true") {
      return true;
    }
  }
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    try {
      return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch {
      return false;
    }
  }
  return false;
}

/**
 * Retorna true apenas em runtimes reais com suporte a Web Animations API e sem
 * preferência por movimento reduzido. Mantém testes síncronos em Vitest/jsdom
 * desmontando elementos imediatamente ao fechar.
 */
export function shouldAnimateExit(): boolean {
  if (typeof Element === "undefined" || typeof Element.prototype.getAnimations !== "function") {
    return false;
  }
  return !prefersReducedMotion();
}

/**
 * Controla montagem e estado visual de entrada/saída de overlays, modais e menus.
 * Quando `shouldAnimateExit()` é falso, desmonta imediatamente ao fechar.
 */
export function usePresence(
  open: boolean,
  exitMs = 180,
): {
  mounted: boolean;
  state: PresenceState;
  onAnimationEnd: () => void;
} {
  const [mounted, setMounted] = useState(open);
  const [state, setState] = useState<PresenceState>(open ? "entering" : "exiting");
  const timerRef = useRef<number | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null && typeof window !== "undefined") {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  useEffect(() => {
    clearTimer();
    if (open) {
      setMounted(true);
      setState("entering");
      return;
    }
    if (!mounted) return;
    if (!shouldAnimateExit() || exitMs <= 0) {
      setMounted(false);
      setState("exiting");
      return;
    }
    setState("exiting");
    timerRef.current = window.setTimeout(() => {
      setMounted(false);
      timerRef.current = null;
    }, exitMs);
    return clearTimer;
  }, [clearTimer, exitMs, mounted, open]);

  const onAnimationEnd = useCallback(() => {
    if (!open && state === "exiting") {
      clearTimer();
      setMounted(false);
    } else if (open && state === "entering") {
      setState("entered");
    }
  }, [clearTimer, open, state]);

  useEffect(() => clearTimer, [clearTimer]);

  if (!shouldAnimateExit()) {
    return {
      mounted: open,
      state: open ? "entered" : "exiting",
      onAnimationEnd,
    };
  }

  return { mounted, state, onAnimationEnd };
}
