import { Fragment } from "react";
import { PUBLISH_RESULTS } from "../mocks/steamSrmData";
import styles from "../SteamSrmPage.module.css";

/** Tabela de resultados por jogo da última publicação (Etapa 06). */
export function PublishResultsTable() {
  return (
    <div
      className={styles.resultsTable}
      role="table"
      aria-label="Resultados da última publicação por jogo"
    >
      <div className={styles.resultsHeader} role="row">
        <span role="columnheader">JOGO</span>
        <span role="columnheader">APPID</span>
        <span role="columnheader">ORIGEM DO ÍCONE</span>
        <span role="columnheader">DESTINO E GESTÃO</span>
      </div>

      {PUBLISH_RESULTS.map((row) => (
        <Fragment key={row.id}>
          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.resultsRow} role="row">
            <span className={styles.cellPrimary} role="cell">
              {row.game}
            </span>
            <span className={styles.cellPrimary} role="cell">
              {row.appId}
            </span>
            <span className={styles[`origin_${row.iconTone}`]} role="cell">
              {row.iconOrigin}
            </span>
            <span
              className={row.destinationMono ? styles.cellMono : styles.cellPrimary}
              role="cell"
            >
              {row.destination}
            </span>
          </div>
        </Fragment>
      ))}
    </div>
  );
}
