import { Panel } from "../../../components/ui/Panel";
import styles from "./SafeLibraryNotice.module.css";

export function SafeLibraryNotice() {
  return (
    <Panel className={styles.notice}>
      <h2 className={styles.title}>ⓘ A biblioteca não executa jogos</h2>
      <p className={styles.body}>
        Abrir um jogo aqui mostra apenas as versões catalogadas. Nenhum save ativo é iniciado, alterado ou
        sobrescrito.
      </p>
    </Panel>
  );
}
