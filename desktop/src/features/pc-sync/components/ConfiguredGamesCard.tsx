import { Fragment } from "react";
import { LinkButton } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { CONFIGURED_GAMES } from "../mocks/pcSyncData";
import styles from "../PcSyncPage.module.css";

/** Tabela de caminhos locais de saves configurados no agente Aurora. */
export function ConfiguredGamesCard() {
  return (
    <Panel className={styles.listPanel}>
      <h2 className={styles.sectionTitle}>Jogos configurados</h2>

      <div className={styles.table} role="table" aria-label="Jogos configurados">
        <div className={styles.tableHeaderSimple} role="row">
          <span role="columnheader">JOGO</span>
          <span role="columnheader">CAMINHO LOCAL</span>
          <span role="columnheader">ESTADO E PRÓXIMO PASSO</span>
        </div>

        {CONFIGURED_GAMES.map((row) => (
          <Fragment key={row.id}>
            <div className={styles.divider} aria-hidden="true" />
            <div className={styles.tableRowSimple} role="row">
              <span className={styles.cellPrimary} role="cell">
                {row.game}
              </span>
              <span className={styles.cellMono} role="cell">
                {row.localPath}
              </span>
              <span className={styles[`status_${row.tone}`]} role="cell">
                {row.statusText}
              </span>
            </div>
          </Fragment>
        ))}
      </div>

      <div className={styles.actionGroup}>
        <LinkButton to="/conflicts" className={styles.actionButton}>
          Abrir fila de conflitos
        </LinkButton>
        <Tag tone="neutral">No servidor</Tag>
      </div>
    </Panel>
  );
}
