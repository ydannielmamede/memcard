import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import styles from "./SafeLibraryNotice.module.css";

/**
 * Ajuda discreta ("ⓘ") no cabeçalho da biblioteca com popover flutuante em Portal.
 * Nunca expande o cabeçalho nem polui o rodapé.
 */
export function SafeLibraryNotice() {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number }>({ top: -9999, left: -9999 });
  const btnRef = useRef<HTMLButtonElement | null>(null);
  const popRef = useRef<HTMLDivElement | null>(null);

  useLayoutEffect(() => {
    if (!open || !btnRef.current) return;
    const rect = btnRef.current.getBoundingClientRect();
    const popW = popRef.current?.offsetWidth || 300;
    const left = Math.max(8, Math.min(window.innerWidth - popW - 8, rect.left));
    setCoords({ top: rect.bottom + 8, left });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (btnRef.current?.contains(target) || popRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        btnRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        className={styles.helpButton}
        aria-label="Sobre a biblioteca"
        aria-expanded={open}
        title="A biblioteca não executa jogos"
        onClick={() => setOpen((prev) => !prev)}
      >
        <span aria-hidden="true">ⓘ</span>
      </button>
      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={popRef}
              role="dialog"
              aria-label="A biblioteca não executa jogos"
              className={styles.popover}
              style={{ top: coords.top, left: coords.left }}
            >
              <h2 className={styles.title}>A biblioteca não executa jogos</h2>
              <p className={styles.body}>
                Abrir um jogo aqui mostra apenas as versões salvas. Nenhum save ativo é iniciado,
                alterado ou sobrescrito.
              </p>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
