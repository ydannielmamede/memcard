import { Link } from "react-router-dom";
import { GAMES_DIALOG_IDS, type GamesVariant } from "../mocks/catalog";
import styles from "./GamesToolbar.module.css";

type GamesToolbarProps = {
  variant: GamesVariant;
  query: string;
  onQueryChange: (value: string) => void;
  onOpenDialog: (id: string) => void;
};

export function GamesToolbar({ variant, query, onQueryChange, onOpenDialog }: GamesToolbarProps) {
  const isTable = variant === "table";
  const isPlatformPc = variant === "platform-pc";
  const isFavorites = variant === "favorites";
  const isToday = variant === "today";

  return (
    <div className={styles.toolbar} role="search" aria-label="Pesquisa e filtros">
      <div className={styles.searchBox}>
        <button
          type="button"
          className={styles.searchTrigger}
          aria-label="Abrir busca avançada"
          onClick={() => onOpenDialog(GAMES_DIALOG_IDS.search)}
        >
          ⌕
        </button>
        <input
          type="search"
          className={styles.searchInput}
          placeholder="Buscar jogo…"
          aria-label="Buscar jogo"
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
        />
      </div>

      {isPlatformPc ? (
        <Link to="/games" className={`${styles.pill} ${styles.filterPill}`}>
          ✓ PC
        </Link>
      ) : (
        <button
          type="button"
          className={`${styles.pill} ${styles.filterPill}`}
          onClick={() => onOpenDialog(GAMES_DIALOG_IDS.platformFilter)}
        >
          Plataformas ▾
        </button>
      )}

      {isFavorites ? (
        <Link to="/games" className={`${styles.pill} ${styles.filterPill}`}>
          ★ Favoritos
        </Link>
      ) : (
        <button
          type="button"
          className={`${styles.pill} ${styles.filterPill}`}
          onClick={() => onOpenDialog(GAMES_DIALOG_IDS.favoritesFilter)}
        >
          ☆ Favoritos
        </button>
      )}

      {isToday ? (
        <Link to="/games" className={`${styles.pill} ${styles.filterPill}`}>
          ✓ Hoje
        </Link>
      ) : (
        <button
          type="button"
          className={`${styles.pill} ${styles.filterPill}`}
          onClick={() => onOpenDialog(GAMES_DIALOG_IDS.activityFilter)}
        >
          Atividade ▾
        </button>
      )}

      {isTable ? (
        <>
          <Link to="/games" className={`${styles.pill} ${styles.viewInactive}`}>
            ▦ Grade
          </Link>
          <span className={`${styles.pill} ${styles.viewActive}`}>
            ☷ Tabela
          </span>
        </>
      ) : (
        <>
          <span className={`${styles.pill} ${styles.viewActive}`}>
            ▦ Grade
          </span>
          <Link to="/games/table" className={`${styles.pill} ${styles.viewInactive}`}>
            ☷ Tabela
          </Link>
        </>
      )}
    </div>
  );
}
