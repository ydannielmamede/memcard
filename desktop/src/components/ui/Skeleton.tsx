import type { CSSProperties } from "react";
import styles from "./Skeleton.module.css";

export type SkeletonProps = {
  width?: number | string;
  height?: number | string;
  radius?: number | string;
  className?: string;
  style?: CSSProperties;
};

/** Bloco skeleton com shimmer suave para estados de carregamento. */
export function Skeleton({ width, height = 14, radius, className, style }: SkeletonProps) {
  return (
    <span
      aria-hidden="true"
      className={[styles.block, "mc-shimmer", className].filter(Boolean).join(" ")}
      style={{
        width,
        height,
        borderRadius: radius,
        ...style,
      }}
    />
  );
}

/** Grade de placeholders com proporção 4:3 (Figma v3) para carregamento do catálogo de jogos. */
export function GameCardSkeletonGrid({ count = 12 }: { count?: number }) {
  return (
    <div className={styles.grid} role="status" aria-busy="true" aria-label="Carregando jogos…">
      {Array.from({ length: count }).map((_, index) => (
        <div
          key={index}
          className={styles.card}
          style={{ animationDelay: `${Math.min(index, 10) * 30}ms` }}
        >
          <span className={[styles.cover, "mc-shimmer"].join(" ")} aria-hidden="true" />
          <Skeleton width="68%" height={13} />
          <Skeleton width="38%" height={18} radius={6} />
          <Skeleton width="55%" height={10} />
        </div>
      ))}
    </div>
  );
}
