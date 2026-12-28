import { memo } from "react";
import { Link } from "react-router-dom";
import type { CatalogGame } from "../mocks/catalog";
import styles from "./GameCard.module.css";

export const GameCard = memo(function GameCard({ game }: { game: CatalogGame }) {
  const isConflict = game.badge.tone === "warning";
  return (
    <Link
      to={`/games/${game.slug}`}
      viewTransition
      title={game.title}
      aria-label={game.title}
      className={[styles.card, isConflict ? styles.conflict : ""].filter(Boolean).join(" ")}
    >
      <div className={styles.coverFrame}>
        <img className={styles.cover} src={game.cover} alt={`Capa de ${game.title}`} loading="lazy" decoding="async" />
      </div>
      <span className="sr-only">{game.title}</span>
      {isConflict ? (
        <div className={styles.statusRow}>
          <span className={styles.statusDot}>
            <span className={styles.dotWarning} aria-hidden="true" />
            <span>{game.badge.label}</span>
          </span>
          <span className={styles.meta}>{game.lastActivityShort}</span>
        </div>
      ) : null}
    </Link>
  );
});
