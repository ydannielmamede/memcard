import { Fragment, memo } from "react";
import { Link } from "react-router-dom";
import { Panel } from "../../../components/ui/Panel";
import type { CatalogGame } from "../mocks/catalog";
import styles from "./GamesTable.module.css";

export const GamesTable = memo(function GamesTable({ games }: { games: readonly CatalogGame[] }) {
  return (
    <Panel className={styles.panel}>
      <div className={styles.headerRow} aria-hidden="true">
        <span className={styles.cell}>JOGO</span>
        <span className={styles.cell}>PLATAFORMA</span>
        <span className={styles.cell}>VERSÕES</span>
        <span className={styles.cell}>ÚLTIMA ATIVIDADE</span>
      </div>
      <div className={styles.divider} />

      {games.length === 0 ? (
        <p className={styles.empty}>Nenhum jogo corresponde à busca atual.</p>
      ) : (
        games.map((game) => (
          <Fragment key={game.slug}>
            <Link to={`/games/${game.slug}`} className={styles.row}>
              <span className={styles.cell}>{game.title}</span>
              <span className={styles.cell}>{game.platformsLabel}</span>
              <span className={styles.cell}>{game.versionsSummary}</span>
              <span className={styles.cell}>{game.lastActivityShort}</span>
            </Link>
            <div className={styles.divider} />
          </Fragment>
        ))
      )}
    </Panel>
  );
});
