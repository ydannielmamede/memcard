import { memo } from "react";
import type { SaveSyncOriginState } from "../../../services/types";
import styles from "./SyncOriginBadge.module.css";

export function isPendingSyncState(state?: SaveSyncOriginState | null): boolean {
  return (
    state === "local_ahead" ||
    state === "server_ahead" ||
    state === "diverged" ||
    state === "local_only"
  );
}

function getBadgeMeta(state: SaveSyncOriginState, longLabel: boolean) {
  switch (state) {
    case "synced":
      return {
        label: "Sincronizado",
        className: styles.synced,
        icon: (
          <svg className={styles.icon} viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <path
              d="M2.5 6.2 4.8 8.5 9.5 3.5"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        ),
      };
    case "local_ahead":
      return {
        label: longLabel ? "Novo no local" : "Novo no local",
        className: styles.localAhead,
        icon: (
          <svg className={styles.icon} viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <path
              d="M6 9.5v-7M3 5.2 6 2.2l3 3"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        ),
      };
    case "server_ahead":
      return {
        label: "Novo no servidor",
        className: styles.serverAhead,
        icon: (
          <svg className={styles.icon} viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <path
              d="M6 2.5v7M3 6.8 6 9.8l3-3"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        ),
      };
    case "diverged":
      return {
        label: "Conflito aberto",
        className: styles.diverged,
        icon: (
          <svg className={styles.icon} viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <path
              d="M6 2 10.6 10H1.4L6 2Z"
              stroke="currentColor"
              strokeWidth="1.3"
              strokeLinejoin="round"
            />
            <path
              d="M6 5v2.2M6 8.5v.1"
              stroke="currentColor"
              strokeWidth="1.3"
              strokeLinecap="round"
            />
          </svg>
        ),
      };
    case "local_only":
      return {
        label: "Só no local",
        className: styles.localOnly,
        icon: (
          <svg className={styles.icon} viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <path
              d="M6 9.5v-7M3 5.2 6 2.2l3 3"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        ),
      };
    case "server_only":
      return {
        label: "Só no servidor",
        className: styles.serverOnly,
        icon: (
          <svg className={styles.icon} viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <path
              d="M3.2 8.8h5.7a1.9 1.9 0 0 0 .2-3.8A2.8 2.8 0 0 0 3.7 4.4 2.2 2.2 0 0 0 3.2 8.8Z"
              stroke="currentColor"
              strokeWidth="1.2"
              strokeLinejoin="round"
            />
          </svg>
        ),
      };
    case "unverified":
      return {
        label: "Sem verificação local",
        className: styles.untracked,
        icon: (
          <svg className={styles.icon} viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <circle cx="6" cy="6" r="4" stroke="currentColor" strokeWidth="1.4" />
          </svg>
        ),
      };
    default:
      return {
        label: "Sem save",
        className: styles.untracked,
        icon: null,
      };
  }
}

export const SyncOriginBadge = memo(function SyncOriginBadge({
  state,
  long = false,
  labelOverride,
  className,
}: {
  state: SaveSyncOriginState;
  long?: boolean;
  labelOverride?: string;
  className?: string;
}) {
  if (state === "synced") {
    return (
      <span
        className={[styles.syncedCheck, className].filter(Boolean).join(" ")}
        role="img"
        aria-label="Sincronizado"
        title="Sincronizado"
      >
        <svg className={styles.checkIcon} viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M3.2 8.4 6.4 11.6 12.8 4.4"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
        <span className="sr-only">Sincronizado</span>
      </span>
    );
  }
  const meta = getBadgeMeta(state, long);
  return (
    <span className={[styles.badge, meta.className, className].filter(Boolean).join(" ")}>
      {meta.icon}
      <span>{labelOverride ?? meta.label}</span>
    </span>
  );
});
