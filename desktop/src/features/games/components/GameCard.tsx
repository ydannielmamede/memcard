import { memo } from "react";
import { Link } from "react-router-dom";
import type { CatalogGame } from "../mocks/catalog";
import styles from "./GameCard.module.css";

export const GameCard = memo(function GameCard({ game }: { game: CatalogGame }) {
  const isConflict = game.badge.tone === "warning";
  return (
    <Link
      to={`/games/${game.slug}`}
      className={[styles.card, isConflict ? styles.conflict : ""].filter(Boolean).join(" ")}
    >
      <div className={styles.coverFrame}>
        <img className={styles.cover} src={game.cover} alt={`Capa de ${game.title}`} loading="lazy" decoding="async" />
        <div className={styles.scrim}>
          <h2 className={styles.title}>{game.title}</h2>
        </div>
      </div>
      <div className={styles.statusRow}>
        <span className={styles.statusDot}>
          <span className={isConflict ? styles.dotWarning : styles.dotOk} aria-hidden="true" />
          <span>{game.badge.label}</span>
        </span>
        <span className={styles.meta}>{game.lastActivityShort}</span>
      </div>
    </Link>
  );
});
