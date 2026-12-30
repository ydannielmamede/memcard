import { useEffect, useRef, useState } from "react";
import { usePresence } from "../../../styles/motion";
import { TimelineIcon } from "./TimelineIcons";
import styles from "./HeroMoreMenu.module.css";

export type HeroMoreMenuProps = {
  loading: boolean;
  mediaBusy: "cover" | "banner" | null;
  showMediaActions: boolean;
  hasCover: boolean;
  hasBanner: boolean;
  localSaveDir: string | null;
  canRestore: boolean;
  deleteBusy: boolean;
  showRefresh?: boolean;
  showForcePull?: boolean;
  forcePullBusy?: boolean;
  showTestAutosync?: boolean;
  testingAutosync?: boolean;
  showUninstall?: boolean;
  showDeleteAll?: boolean;
  onRefresh: () => void;
  onForcePull?: () => void;
  onTestAutosync?: () => void;
  onUpdateCover: () => void;
  onUpdateBanner: () => void;
  onOpenLocalDir: () => void;
  onUninstall?: () => void;
  onDeleteAllSaves: () => void;
};

export function HeroMoreMenu({
  loading,
  mediaBusy,
  showMediaActions,
  hasCover,
  hasBanner,
  localSaveDir,
  canRestore,
  deleteBusy,
  showRefresh = false,
  showForcePull = false,
  forcePullBusy = false,
  showTestAutosync = false,
  testingAutosync = false,
  showUninstall = false,
  showDeleteAll = true,
  onRefresh,
  onForcePull,
  onTestAutosync,
  onUpdateCover,
  onUpdateBanner,
  onOpenLocalDir,
  onUninstall,
  onDeleteAllSaves,
}: HeroMoreMenuProps) {
  const [open, setOpen] = useState(false);
  const presence = usePresence(open, 140);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const runItem = (fn: () => void) => {
    setOpen(false);
    fn();
  };

  return (
    <div className={styles.wrapper} ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className={styles.trigger}
        aria-label="Mais ações"
        title="Mais ações"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <TimelineIcon name="more-horizontal" size={16} />
      </button>

      {presence.mounted ? (
        <div
          className={[styles.menu, presence.state === "exiting" ? styles.menuExit : ""]
            .filter(Boolean)
            .join(" ")}
          role="menu"
          aria-label="Mais ações"
          onAnimationEnd={presence.onAnimationEnd}
        >
          {showForcePull && onForcePull ? (
            <button
              type="button"
              role="menuitem"
              className={styles.item}
              style={{ color: "var(--text-warning)" }}
              disabled={forcePullBusy || deleteBusy}
              onClick={() => runItem(onForcePull)}
            >
              <TimelineIcon name="download" size={14} />
              <span>{forcePullBusy ? "Baixando…" : "Baixar do servidor (sobrescrever)…"}</span>
            </button>
          ) : null}

          {showTestAutosync && onTestAutosync ? (
            <button
              type="button"
              role="menuitem"
              className={styles.item}
              disabled={testingAutosync || deleteBusy}
              onClick={() => runItem(onTestAutosync)}
            >
              <TimelineIcon name="check" size={14} />
              <span>{testingAutosync ? "Testando pasta…" : "Testar pasta de save"}</span>
            </button>
          ) : null}

          {showRefresh ? (
            <button
              type="button"
              role="menuitem"
              className={styles.item}
              disabled={loading}
              onClick={() => runItem(onRefresh)}
            >
              <TimelineIcon name="sync" size={14} />
              <span>{loading ? "Atualizando…" : "Atualizar dados"}</span>
            </button>
          ) : null}

          {showMediaActions ? (
            <>
              <button
                type="button"
                role="menuitem"
                className={styles.item}
                disabled={mediaBusy !== null}
                onClick={() => runItem(onUpdateCover)}
              >
                <TimelineIcon name="image" size={14} />
                <span>
                  {mediaBusy === "cover"
                    ? "Buscando capa…"
                    : hasCover
                      ? "Atualizar capa (SteamGridDB)"
                      : "Buscar capa (SteamGridDB)"}
                </span>
              </button>
              <button
                type="button"
                role="menuitem"
                className={styles.item}
                disabled={mediaBusy !== null}
                onClick={() => runItem(onUpdateBanner)}
              >
                <TimelineIcon name="banner" size={14} />
                <span>
                  {mediaBusy === "banner"
                    ? "Buscando banner…"
                    : hasBanner
                      ? "Atualizar banner (SteamGridDB)"
                      : "Buscar banner (SteamGridDB)"}
                </span>
              </button>
            </>
          ) : null}

          {localSaveDir ? (
            <button
              type="button"
              role="menuitem"
              className={styles.item}
              onClick={() => runItem(onOpenLocalDir)}
            >
              <TimelineIcon name="folder" size={14} />
              <span>Abrir pasta local do save</span>
            </button>
          ) : null}

          {showUninstall && onUninstall ? (
            <button
              type="button"
              role="menuitem"
              className={[styles.item, styles.itemDanger].join(" ")}
              disabled={deleteBusy}
              onClick={() => runItem(onUninstall)}
            >
              <TimelineIcon name="trash" size={14} />
              <span>Desinstalar deste PC…</span>
            </button>
          ) : null}

          {showDeleteAll ? (
            <>
              <div className={styles.divider} role="separator" />

              <button
                type="button"
                role="menuitem"
                className={[styles.item, styles.itemDanger].join(" ")}
                disabled={!canRestore || deleteBusy}
                title={
                  !canRestore
                    ? "Requer ALLOW_RESTORE=True no servidor e token com escopo write/admin."
                    : "Apagar todos os saves deste jogo em todo o sistema"
                }
                onClick={() => runItem(onDeleteAllSaves)}
              >
                <TimelineIcon name="trash" size={14} />
                <span>Apagar todos os saves…</span>
              </button>
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
