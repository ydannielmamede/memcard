import { Link } from "react-router-dom";
import type { CatalogGame } from "../mocks/catalog";
import styles from "./GameCard.module.css";

export function GameCard({ game }: { game: CatalogGame }) {
  return (
    <Link to={`/games/${game.slug}`} className={styles.card}>
      <img className={styles.cover} src={game.cover} alt={`Capa de ${game.title}`} />
      <h2 className={styles.title}>{game.title}</h2>
      <p className={styles.platforms}>{game.platformsLabel}</p>
      <p className={styles.meta}>{`${game.versionsSummary}  ·  ${game.lastActivityShort}`}</p>
      <span className={`${styles.badge} ${styles[game.badge.tone]}`}>{game.badge.label}</span>
    </Link>
  );
}
