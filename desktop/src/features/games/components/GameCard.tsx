import { memo } from "react";
import { Link } from "react-router-dom";
import { ActionIcon } from "../../../components/ui/ActionIcon";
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
        <img
          className={styles.cover}
          src={game.cover}
          alt={`Capa de ${game.title}`}
          loading="lazy"
          decoding="async"
        />
      </div>
      <div className={styles.titleRow}>
        <span className={styles.title}>{game.title}</span>
        <span className={styles.moreGlyph} aria-hidden="true">
          <ActionIcon name="more-horizontal" size={16} />
        </span>
      </div>
      <div className={styles.metaRow}>
        <span className={styles.platformPill}>{game.platforms[0] ?? game.platformsLabel}</span>
        {isConflict ? (
          <span className={styles.statusPillConflict}>
            <ActionIcon name="alert" size={12} />
            <span>{game.badge.label}</span>
          </span>
        ) : (
          <span className={styles.statusCheck} aria-hidden="true">
            <ActionIcon name="check" size={15} />
          </span>
        )}
      </div>
      <div className={styles.footer}>{game.lastActivityShort}</div>
    </Link>
  );
});
