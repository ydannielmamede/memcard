import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";
import { useNavigate } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import type { DialogId } from "../../app/providers/Dialogs";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import { getDialogSpec } from "./registry";
import type { DialogActionEffect, DialogBlock, DialogSpec } from "./types";
import styles from "./DialogHost.module.css";

type DialogHostProps = {
  id: DialogId;
  onClose: () => void;
  onOpen: (id: DialogId) => void;
};

const FOCUSABLE_SELECTOR = [
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "a[href]",
  "[tabindex]:not([tabindex='-1'])",
].join(", ");

function renderBlock(block: DialogBlock, index: number) {
  switch (block.kind) {
    case "section":
      return (
        <Fragment key={`${block.label}-${index}`}>
          <p className={styles.sectionLabel}>{block.label}</p>
          <p className={styles.sectionValue}>{block.value}</p>
        </Fragment>
      );
    case "lines":
      return (
        <Fragment key={`${block.label ?? "lines"}-${index}`}>
          {block.label ? <p className={styles.sectionLabel}>{block.label}</p> : null}
          <div className={styles.linesGroup}>
            {block.lines.map((line, lineIdx) => (
              <p
                key={lineIdx}
                className={[
                  styles.lineItem,
                  block.tone === "secondary" ? styles.lineItemSecondary : null,
                  block.mono ? styles.mono : null,
                ]
                  .filter(Boolean)
                  .join(" ")}
              >
                {line}
              </p>
            ))}
          </div>
        </Fragment>
      );
    case "mono":
      return (
        <div key={`${block.label}-${index}`} className={styles.monoBlock}>
          <p>{block.label}</p>
          <p>{block.value}</p>
        </div>
      );
    case "keyValue":
      return (
        <dl key={`kv-${index}`} className={styles.keyValueList}>
          {block.rows.map((row) => (
            <div key={row.key} className={styles.keyValueRow}>
              <dt className={styles.keyValueKey}>{row.key}</dt>
              <dd className={row.mono ? `${styles.keyValueVal} ${styles.mono}` : styles.keyValueVal}>
                {row.value}
              </dd>
            </div>
          ))}
        </dl>
      );
    case "bullets":
      return (
        <Fragment key={`${block.label ?? "bullets"}-${index}`}>
          {block.label ? <p className={styles.sectionLabel}>{block.label}</p> : null}
          <ul className={block.checklist ? `${styles.bullets} ${styles.checklist}` : styles.bullets}>
            {block.items.map((item, itemIdx) => (
              <li key={itemIdx}>{item}</li>
            ))}
          </ul>
        </Fragment>
      );
    case "code":
      return (
        <Fragment key={`${block.label ?? "code"}-${index}`}>
          {block.label ? <p className={styles.sectionLabel}>{block.label}</p> : null}
          <pre className={styles.codeBlock}>{block.content}</pre>
        </Fragment>
      );
    case "callout":
      return (
        <div key={`callout-${index}`} className={`${styles.callout} ${styles[`callout_${block.tone}`]}`}>
          {block.title ? <p className={styles.calloutTitle}>{block.title}</p> : null}
          <p>{block.text}</p>
        </div>
      );
    case "searchPreview":
      return (
        <div key={`search-${index}`} className={styles.searchPreview}>
          {block.label ? <p className={styles.sectionLabel}>{block.label}</p> : null}
          <input
            type="search"
            readOnly
            className={styles.searchInput}
            placeholder={block.placeholder}
            defaultValue={block.value}
            aria-label={block.label ?? block.placeholder}
          />
          {block.chips && block.chips.length > 0 ? (
            <div className={styles.chipRow}>
              {block.chips.map((chip) => (
                <span key={chip} className={styles.chip}>
                  {chip}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      );
    case "text":
      return (
        <p key={`text-${index}`} className={styles[`text_${block.tone ?? "primary"}`]}>
          {block.text}
        </p>
      );
  }
}

function getEyebrowClass(tone: DialogSpec["tone"]): string {
  switch (tone) {
    case "warning":
    case "restricted":
      return `${styles.eyebrow} ${styles.eyebrow_warning}`;
    case "error":
      return `${styles.eyebrow} ${styles.eyebrow_error}`;
    case "success":
      return `${styles.eyebrow} ${styles.eyebrow_success}`;
    case "default":
      return `${styles.eyebrow} ${styles.eyebrow_default}`;
    default:
      return styles.eyebrow;
  }
}

function fallbackSpec(id: DialogId): DialogSpec {
  return {
    id,
    name: `Diálogo ${id}`,
    badge: { label: "Pendente", tone: "default" },
    title: `Diálogo ${id}`,
    description: "Conteúdo deste diálogo ainda não está registrado neste build.",
    actions: [{ label: "Fechar", tone: "default", effect: { kind: "close" } }],
  };
}

const AUTOMATION_SNAKE_KEY: Record<string, string> = {
  saveMonitoring: "save_monitoring",
  periodicDiscovery: "periodic_discovery",
  agentAutoUpdate: "agent_auto_update",
};

/**
 * Host modal reutilizável (480px) dirigido pelo registro em `registry.ts`.
 * Trata Escape, clique no backdrop, armadilha de foco Tab, foco inicial e restauração ao fechar.
 */
export function DialogHost({ id, onClose, onOpen }: DialogHostProps) {
  const navigate = useNavigate();
  const backend = useBackend();
  const titleId = useId();
  const descriptionId = useId();
  const confirmInputId = useId();
  const confirmHelperId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const confirmInputRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const [confirmValue, setConfirmValue] = useState("");

  const spec = getDialogSpec(id) ?? fallbackSpec(id);
  const isConfirmed = spec.confirmInput ? confirmValue === spec.confirmInput.expectedValue : true;

  const dispatchNativeIfApplicable = useCallback(
    async (dialogId: DialogId): Promise<string | null> => {
      if (!backend.isTauri) return null;
      try {
        switch (dialogId) {
          case "2:2810":
            await tauriClient.triggerScan();
            return null;
          case "2:2826":
            await tauriClient.runPcAgentScan();
            return null;
          case "2:2842":
            await tauriClient.runPcAgentSync();
            return null;
          case "2:2927":
            await tauriClient.applySrmParser();
            return null;
          case "2:2943":
          case "2:2959":
            await tauriClient.applySrmDesktopLaunchers();
            return null;
          default:
            return null;
        }
      } catch (err) {
        const normalized = normalizeCommandError(err);
        return mapErrorCodeToDialogId(normalized.code);
      }
    },
    [backend.isTauri],
  );

  const runEffect = useCallback(
    (effect: DialogActionEffect, isConfirmAction = false) => {
      if (isConfirmAction && spec.automationEffect) {
        const key = AUTOMATION_SNAKE_KEY[spec.automationEffect.key];
        if (key) {
          void backend.setAutomation(key, spec.automationEffect.enabled);
        }
      }
      if (isConfirmAction && backend.isTauri) {
        void dispatchNativeIfApplicable(spec.id).then((errorDialogId) => {
          if (errorDialogId) {
            onOpen(errorDialogId);
          } else if (effect.kind === "close") {
            onClose();
          } else if (effect.kind === "openDialog") {
            onOpen(effect.id);
          } else {
            onClose();
            navigate(effect.to);
          }
        });
        return;
      }
      if (effect.kind === "close") {
        onClose();
      } else if (effect.kind === "openDialog") {
        onOpen(effect.id);
      } else {
        onClose();
        navigate(effect.to);
      }
    },
    [backend, dispatchNativeIfApplicable, navigate, onClose, onOpen, spec]
  );

  // Captura o elemento focado ao abrir e restaura ao desmontar (fechar).
  useEffect(() => {
    const active = document.activeElement;
    previousFocusRef.current = active instanceof HTMLElement ? active : null;
    return () => {
      const prev = previousFocusRef.current;
      if (prev && prev.isConnected) {
        prev.focus();
      }
    };
  }, []);

  // Ao montar um novo diálogo (key={openId}), posiciona foco inicial dentro do modal.
  useEffect(() => {
    if (confirmInputRef.current) {
      confirmInputRef.current.focus();
      return;
    }
    const container = dialogRef.current;
    if (!container) return;
    const firstFocusable = container.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
    if (firstFocusable) {
      firstFocusable.focus();
    } else {
      container.focus();
    }
  }, [id]);

  // Tecla Escape fecha e Tab/Shift+Tab permanece preso dentro do diálogo.
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      const container = dialogRef.current;
      if (!container) return;
      const focusables = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
      if (focusables.length === 0) {
        event.preventDefault();
        container.focus();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      if (event.shiftKey && (active === first || !container.contains(active))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || !container.contains(active))) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  const handleBackdropClick = (event: ReactMouseEvent<HTMLDivElement>) => {
    if (event.target === event.currentTarget) {
      onClose();
    }
  };

  const handleConfirmKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && isConfirmed && spec.confirmInput?.submitEffect) {
      event.preventDefault();
      runEffect(spec.confirmInput.submitEffect);
    }
  };

  const badgeLabel = spec.scope ?? spec.badge?.label;
  const badgeTone = spec.scope ? "accent" : (spec.badge?.tone ?? "default");

  return (
    <div
      className={styles.backdrop}
      data-testid="dialog-backdrop"
      onClick={handleBackdropClick}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={spec.description ? descriptionId : undefined}
        tabIndex={-1}
        className={styles.dialog}
        data-dialog-id={spec.id}
      >
        {badgeLabel || spec.icon ? (
          <div className={styles.headerRow}>
            {badgeLabel ? (
              <span className={`${styles.badge} ${styles[`badge_${badgeTone}`]}`}>
                {spec.icon ? (
                  <span className={styles.icon} aria-hidden="true">
                    {spec.icon}
                  </span>
                ) : null}
                {badgeLabel}
              </span>
            ) : (
              <span className={styles.icon} aria-hidden="true">
                {spec.icon}
              </span>
            )}
          </div>
        ) : null}

        {spec.eyebrow ? <p className={getEyebrowClass(spec.tone)}>{spec.eyebrow}</p> : null}

        <h2 id={titleId} className={styles.title}>
          {spec.title}
        </h2>

        {spec.description ? (
          <p id={descriptionId} className={styles.description}>
            {spec.description}
          </p>
        ) : null}

        {spec.blocks?.map((block, index) => renderBlock(block, index))}

        {spec.confirmInput ? (
          <>
            <label htmlFor={confirmInputId} className={styles.confirmPrompt}>
              {spec.confirmInput.prompt}
            </label>
            <input
              ref={confirmInputRef}
              id={confirmInputId}
              type="text"
              className={styles.confirmInput}
              placeholder={spec.confirmInput.placeholder}
              value={confirmValue}
              onChange={(event) => setConfirmValue(event.target.value)}
              onKeyDown={handleConfirmKeyDown}
              aria-describedby={spec.confirmInput.helperText ? confirmHelperId : undefined}
              autoComplete="off"
              spellCheck={false}
            />
            {spec.confirmInput.helperText ? (
              <p id={confirmHelperId} className={styles.confirmHelper}>
                {spec.confirmInput.helperText}
              </p>
            ) : null}
          </>
        ) : null}

        <div className={styles.actions}>
          {spec.actions.map((action) => {
            const disabled = Boolean(action.requiresConfirmation && !isConfirmed);
            return (
              <button
                key={`${action.label}-${action.figmaName ?? action.effect.kind}`}
                type="button"
                disabled={disabled}
                className={`${styles.button} ${styles[`button_${action.tone}`]}`}
                onClick={() => runEffect(action.effect, action.effect.kind !== "close")}
              >
                {action.label}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
