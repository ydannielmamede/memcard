import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useBackend } from "../app/providers/BackendContext";
import { ActionIcon } from "../components/ui/ActionIcon";
import { usePresence } from "../styles/motion";
import styles from "./LiveGamePill.module.css";

type LivePillMode = "idle" | "pre_launch" | "running" | "post_exit" | "done" | "conflict" | "error";

type LivePillState = {
  mode: LivePillMode;
  gameName: string;
  label: string;
};

function deriveModeFromEvents(
  activeGame: string,
  events: Array<{ game?: string; phase?: string; status?: string }> | undefined,
): LivePillState {
  const key = activeGame.trim().toLowerCase();
  const latest = (events ?? []).find((ev) => (ev.game ?? "").trim().toLowerCase() === key);
  const phase = (latest?.phase ?? "").toLowerCase();
  const status = (latest?.status ?? "").toLowerCase();

  if (status === "error") {
    return { mode: "error", gameName: activeGame, label: `Erro no sync · ${activeGame}` };
  }
  if (status === "conflict") {
    return { mode: "conflict", gameName: activeGame, label: `Conflito · ${activeGame}` };
  }
  if (phase === "pre_launch" && status === "syncing") {
    return { mode: "pre_launch", gameName: activeGame, label: `Baixando save · ${activeGame}` };
  }
  if (phase === "post_exit" && status === "syncing") {
    return { mode: "post_exit", gameName: activeGame, label: `Enviando save · ${activeGame}` };
  }
  return { mode: "running", gameName: activeGame, label: `Jogando agora · ${activeGame}` };
}

/**
 * Ilha compacta "Jogando agora" na Topbar conectada em tempo real a `pcAgent.activeGame`.
 * Exibe fases pré-abertura, execução, envio pós-saída e flash breve de conclusão.
 */
export const LiveGamePill = memo(function LiveGamePill() {
  const backend = useBackend();
  const activeGame = backend.pcAgent?.activeGame?.trim() || "";
  const recentEvents = backend.pcAgent?.recentEvents;

  const [doneFlash, setDoneFlash] = useState<string | null>(null);
  const prevActiveRef = useRef<string>("");
  const doneTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const prev = prevActiveRef.current;
    prevActiveRef.current = activeGame;

    if (prev && !activeGame) {
      setDoneFlash(prev);
      if (doneTimerRef.current !== null) window.clearTimeout(doneTimerRef.current);
      doneTimerRef.current = window.setTimeout(() => {
        setDoneFlash(null);
        doneTimerRef.current = null;
      }, 3500);
    } else if (activeGame && doneFlash) {
      if (doneTimerRef.current !== null) {
        window.clearTimeout(doneTimerRef.current);
        doneTimerRef.current = null;
      }
      setDoneFlash(null);
    }
  }, [activeGame, doneFlash]);

  useEffect(() => {
    return () => {
      if (doneTimerRef.current !== null) window.clearTimeout(doneTimerRef.current);
    };
  }, []);

  const state = useMemo<LivePillState>(() => {
    if (activeGame) {
      return deriveModeFromEvents(activeGame, recentEvents);
    }
    if (doneFlash) {
      return {
        mode: "done",
        gameName: doneFlash,
        label: `Salvo na nuvem · ${doneFlash}`,
      };
    }
    return { mode: "idle", gameName: "", label: "" };
  }, [activeGame, doneFlash, recentEvents]);

  const isVisible = state.mode !== "idle";
  const presence = usePresence(isVisible, 180);
  const lastStateRef = useRef<LivePillState>(state);
  if (isVisible) {
    lastStateRef.current = state;
  }
  const rendered = isVisible ? state : lastStateRef.current;

  if (!presence.mounted || rendered.mode === "idle") return null;

  const toneClass =
    rendered.mode === "running"
      ? styles.running
      : rendered.mode === "pre_launch" || rendered.mode === "post_exit"
        ? styles.syncing
        : rendered.mode === "done"
          ? styles.done
          : rendered.mode === "conflict"
            ? styles.conflict
            : styles.error;

  return (
    <Link
      to="/games"
      className={[
        styles.pill,
        toneClass,
        presence.state === "exiting" ? styles.exiting : "",
      ]
        .filter(Boolean)
        .join(" ")}
      role="status"
      aria-live="polite"
      title={rendered.label}
      onAnimationEnd={presence.onAnimationEnd}
    >
      <span className={styles.indicator} aria-hidden="true">
        {rendered.mode === "pre_launch" || rendered.mode === "post_exit" ? (
          <span className={styles.spinner} />
        ) : rendered.mode === "done" ? (
          <span className={styles.check}><ActionIcon name="check" size={12} /></span>
        ) : (
          <span className={styles.liveDot} />
        )}
      </span>
      <span className={styles.label}>{rendered.label}</span>
    </Link>
  );
});
