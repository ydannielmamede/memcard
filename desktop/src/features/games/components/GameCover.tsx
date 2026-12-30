import { memo, useEffect, useState } from "react";
import { isTauriRuntime, tauriClient } from "../../../services/tauriClient";
import styles from "./GameCover.module.css";

const MAX_MEDIA_CACHE_ENTRIES = 150;
const mediaCache = new Map<string, string | null>();
const mediaGen = new Map<string, number>();
const objectUrlKeys = new Set<string>();
const inflight = new Map<string, Promise<string | null>>();

function revokeCachedObjectUrl(key: string) {
  if (!objectUrlKeys.has(key)) return;
  const url = mediaCache.get(key);
  if (url && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
    URL.revokeObjectURL(url);
  }
  objectUrlKeys.delete(key);
}

function maybeToBlobUrl(key: string, dataUrl: string | null): string | null {
  if (!dataUrl || !isTauriRuntime()) return dataUrl;
  if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") return dataUrl;
  // Convert only large base64 images to Blob URLs to avoid giant DOM strings while keeping unit tests fast.
  if (!dataUrl.startsWith("data:image/") || dataUrl.length < 2048) return dataUrl;
  const commaIdx = dataUrl.indexOf(",");
  if (commaIdx === -1) return dataUrl;
  const meta = dataUrl.slice(5, commaIdx);
  const b64 = dataUrl.slice(commaIdx + 1);
  if (!meta.includes(";base64")) return dataUrl;
  try {
    const mime = meta.split(";")[0] || "image/png";
    const binary = atob(b64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    const blobUrl = URL.createObjectURL(new Blob([bytes], { type: mime }));
    objectUrlKeys.add(key);
    return blobUrl;
  } catch {
    return dataUrl;
  }
}

export function clearGameMediaCache() {
  for (const key of Array.from(objectUrlKeys)) {
    revokeCachedObjectUrl(key);
  }
  mediaCache.clear();
  inflight.clear();
}

export function invalidateGameMedia(gameId: number, kind: "cover" | "banner") {
  const key = `${kind}:${gameId}`;
  mediaGen.set(key, (mediaGen.get(key) ?? 0) + 1);
  revokeCachedObjectUrl(key);
  mediaCache.delete(key);
  inflight.delete(key);
}

function setCacheLru(key: string, value: string | null) {
  if (mediaCache.has(key)) {
    mediaCache.delete(key);
  }
  mediaCache.set(key, value);
  while (mediaCache.size > MAX_MEDIA_CACHE_ENTRIES) {
    const oldestKey = mediaCache.keys().next().value;
    if (!oldestKey) break;
    revokeCachedObjectUrl(oldestKey);
    mediaCache.delete(oldestKey);
  }
}

const FALLBACK_PALETTES = [
  { bg: "linear-gradient(135deg, #2a2146 0%, #141926 100%)", orb: "rgba(104, 114, 94, 0.42)" },
  { bg: "linear-gradient(135deg, #1b314b 0%, #121826 100%)", orb: "rgba(69, 109, 141, 0.44)" },
  { bg: "linear-gradient(135deg, #1d4a35 0%, #10201a 100%)", orb: "rgba(57, 117, 81, 0.45)" },
  { bg: "linear-gradient(135deg, #4b1d2b 0%, #1e1319 100%)", orb: "rgba(133, 66, 78, 0.44)" },
];

export function pickFallbackPalette(name: string) {
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  }
  return FALLBACK_PALETTES[hash % FALLBACK_PALETTES.length];
}

export function shortCoverLabel(name: string): string {
  const clean = name.trim();
  if (!clean) return "MC";
  const words = clean.split(/\s+/).filter(Boolean);
  if (words.length >= 2 && words[0].length <= 6 && words[1].length <= 3) {
    return `${words[0]} ${words[1]}`.toUpperCase();
  }
  if (words.length >= 3) {
    const colon = clean.split(":");
    if (colon.length > 1 && colon[0].trim().length <= 10) {
      return colon[0].trim().toUpperCase();
    }
    return words[0].slice(0, 10).toUpperCase();
  }
  return words[0].slice(0, 10).toUpperCase();
}

function fetchMediaCached(gameId: number, kind: "cover" | "banner"): Promise<string | null> {
  const key = `${kind}:${gameId}`;
  if (mediaCache.has(key)) {
    const hit = mediaCache.get(key) ?? null;
    // Promote LRU recency
    mediaCache.delete(key);
    mediaCache.set(key, hit);
    return Promise.resolve(hit);
  }
  const existing = inflight.get(key);
  if (existing) return existing;

  const gen = mediaGen.get(key) ?? 0;
  const promise = tauriClient
    .getGameMedia(gameId, kind)
    .then((dataUrl) => {
      if ((mediaGen.get(key) ?? 0) !== gen) {
        return null;
      }
      const resolved = maybeToBlobUrl(key, dataUrl);
      setCacheLru(key, resolved);
      inflight.delete(key);
      return resolved;
    })
    .catch(() => {
      if ((mediaGen.get(key) ?? 0) === gen) {
        inflight.delete(key);
      }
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
  fit?: "contain" | "cover";
  hasMedia?: boolean;
  refreshKey?: number;
  className?: string;
};

/**
 * Exibe capa (padrão `contain` 2:3 sem distorção) ou banner (`cover`) real do jogo
 * via IPC `server_get_game_media` (data URL compatível com CSP estrita) e cache em memória.
 */
export const GameCover = memo(function GameCover({
  gameId,
  name,
  kind = "cover",
  fit,
  hasMedia = true,
  refreshKey = 0,
  className,
}: GameCoverProps) {
  const cacheKey = `${kind}:${gameId}`;
  const effectiveFit = fit ?? (kind === "banner" ? "cover" : "contain");
  const [src, setSrc] = useState<string | null>(() =>
    hasMedia ? (mediaCache.get(cacheKey) ?? null) : null,
  );
  const [isLandscape, setIsLandscape] = useState(false);

  useEffect(() => {
    setIsLandscape(false);
  }, [src]);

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
  }, [cacheKey, gameId, hasMedia, kind, refreshKey]);

  if (src) {
    const adaptWide = kind === "cover" && effectiveFit === "cover" && isLandscape;
    const fitClass =
      effectiveFit === "cover" && !adaptWide ? styles.coverImgCover : styles.coverImgContain;
    const handleLoad = (e: React.SyntheticEvent<HTMLImageElement>) => {
      if (kind !== "cover" || effectiveFit !== "cover") return;
      const img = e.currentTarget;
      if (img.naturalWidth > 0 && img.naturalHeight > 0) {
        setIsLandscape(img.naturalWidth / img.naturalHeight > 1.05);
      }
    };

    if (adaptWide) {
      return (
        <div className={styles.coverAdaptiveWrap}>
          <img
            src={src}
            alt=""
            aria-hidden="true"
            className={styles.coverBackdrop}
            decoding="async"
          />
          <img
            src={src}
            alt={`Capa de ${name}`}
            className={`${styles.coverImg} ${styles.coverImgContain} ${styles.coverForeground} ${className ?? ""}`}
            loading="lazy"
            decoding="async"
            onLoad={handleLoad}
          />
        </div>
      );
    }

    return (
      <img
        src={src}
        alt={kind === "banner" ? "" : `Capa de ${name}`}
        className={`${styles.coverImg} ${fitClass} ${className ?? ""}`}
        loading="lazy"
        decoding="async"
        onLoad={handleLoad}
      />
    );
  }

  if (kind === "banner") {
    return null;
  }

  const palette = pickFallbackPalette(name);
  return (
    <div
      className={`${styles.fallback} ${className ?? ""}`}
      style={{ background: palette.bg }}
      aria-hidden="true"
    >
      <span
        className={styles.fallbackOrb}
        style={{ background: palette.orb }}
        aria-hidden="true"
      />
      <span className={styles.fallbackLabel}>{shortCoverLabel(name)}</span>
    </div>
  );
});
