import { useState } from "react";
import { Button } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { Tag } from "../../../components/ui/Tag";
import { pluralize } from "../../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../../services/tauriClient";
import type { LegacyGameDirDto, StorageLibraryDto } from "../../../services/types";
import { MOCK_LEGACY_GAME_DIRS } from "../mocks/storageData";
import styles from "../StoragePage.module.css";

type LegacyMigrationPanelProps = {
  isTauri: boolean;
  defaultLibrary: StorageLibraryDto | null;
};

export function LegacyMigrationPanel({ isTauri, defaultLibrary }: LegacyMigrationPanelProps) {
  const [checked, setChecked] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [dirs, setDirs] = useState<LegacyGameDirDto[]>([]);

  const handleDetect = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        const res = await tauriClient.detectLegacyGameDirs();
        setDirs(Array.isArray(res) ? res : []);
      } else {
        setDirs(MOCK_LEGACY_GAME_DIRS);
      }
      setChecked(true);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  };

  const targetRoot = defaultLibrary?.rootPath ?? "<disco>/MemCardLibrary";

  return (
    <div className={styles.inlineBox} aria-label="Assistente de migração (somente leitura)">
      <div className={styles.librariesTopBar}>
        <div className={styles.sectionHeader}>
          <h3 className={styles.libraryTitle}>Assistente de migração (somente leitura)</h3>
          <p className={styles.sectionSubtitle}>
            Somente leitura: nenhum arquivo é movido ou apagado automaticamente.
          </p>
        </div>
        <Button
          className={styles.compactAction}
          disabled={loading}
          onClick={() => void handleDetect()}
        >
          {loading ? "Verificando…" : "Detectar pastas antigas"}
        </Button>
      </div>

      {errorMsg ? <Callout tone="error">{errorMsg}</Callout> : null}

      {checked && dirs.length === 0 ? (
        <Callout tone="success">
          Nenhuma pasta legada encontrada fora das bibliotecas cadastradas.
        </Callout>
      ) : null}

      {dirs.length > 0 ? (
        <div className={styles.librariesGrid}>
          {dirs.map((dir) => (
            <div key={dir.path} className={styles.libraryCard}>
              <div className={styles.libraryTitleRow}>
                <code className={styles.libraryPath}>{dir.path}</code>
                <Tag tone="info">{pluralize(dir.entryCount, "item", "itens")}</Tag>
                <Tag tone="neutral">{dir.suggestedSubdir}/</Tag>
              </div>
              <p className={styles.sectionSubtitle}>{dir.reason}</p>
              <p className={styles.sectionSubtitle}>
                Destino sugerido:{" "}
                <code>
                  {targetRoot}/{dir.suggestedSubdir}
                </code>
              </p>
              {dir.sampleEntries.length > 0 ? (
                <div className={styles.chipRow}>
                  {dir.sampleEntries.map((sample) => (
                    <Tag key={sample} tone="panel">
                      {sample}
                    </Tag>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
