import { useEffect, useState } from "react";
import { tauriClient } from "../../../services/tauriClient";
import styles from "./GameCover.module.css";

const mediaCache = new Map<string, string | null>();
const inflight = new Map<string, Promise<string | null>>();

export function clearGameMediaCache() {
  mediaCache.clear();
  inflight.clear();
}

function initialsFor(name: string): string {
  const words = name
    .trim()
    .split(/\s+/)
    .filter((w) => w.length > 0 && /[A-Za-z0-9]/.test(w));
  if (words.length === 0) return "MC";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return `${words[0][0]}${words[1][0]}`.toUpperCase();
}

function fetchMediaCached(gameId: number, kind: "cover" | "banner"): Promise<string | null> {
  const key = `${kind}:${gameId}`;
  if (mediaCache.has(key)) {
    return Promise.resolve(mediaCache.get(key) ?? null);
  }
  const existing = inflight.get(key);
  if (existing) return existing;

  const promise = tauriClient
    .getGameMedia(gameId, kind)
    .then((dataUrl) => {
      mediaCache.set(key, dataUrl);
      inflight.delete(key);
      return dataUrl;
    })
    .catch(() => {
      inflight.delete(key);
      return null;
    });
  inflight.set(key, promise);
  return promise;
}

export type GameCoverProps = {
  gameId: number;
  name: string;
  platform?: string;
  kind?: "cover" | "banner";
  hasMedia?: boolean;
  className?: string;
};

/**
 * Exibe capa ou banner real do jogo via IPC `server_get_game_media` (data URL compatível
 * com CSP estrita) e cache em memória, com fallback estilizado quando ausente.
 */
export function GameCover({
  gameId,
  name,
  platform,
  kind = "cover",
  hasMedia = true,
  className,
}: GameCoverProps) {
  const cacheKey = `${kind}:${gameId}`;
  const [src, setSrc] = useState<string | null>(() =>
    hasMedia ? (mediaCache.get(cacheKey) ?? null) : null,
  );

  useEffect(() => {
    if (!hasMedia) {
      setSrc(null);
      return;
    }
    if (mediaCache.has(cacheKey)) {
      setSrc(mediaCache.get(cacheKey) ?? null);
      return;
    }
    let active = true;
    void fetchMediaCached(gameId, kind).then((url) => {
      if (active) setSrc(url);
    });
    return () => {
      active = false;
    };
  }, [cacheKey, gameId, hasMedia, kind]);

  if (src) {
    return (
      <img
        src={src}
        alt={kind === "banner" ? "" : `Capa de ${name}`}
        className={`${styles.coverImg} ${className ?? ""}`}
        loading="lazy"
      />
    );
  }

  if (kind === "banner") {
    return null;
  }

  return (
    <div className={`${styles.fallback} ${className ?? ""}`} aria-hidden="true">
      <span className={styles.initials}>{initialsFor(name)}</span>
      {platform ? <span className={styles.platform}>{platform}</span> : null}
    </div>
  );
}
