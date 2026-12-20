import { Button } from "./Button";
import { Tag } from "./Tag";
import styles from "./DataStateBanner.module.css";

export type DataStateBannerProps = {
  loading?: boolean;
  error?: string | null;
  fromCache?: boolean;
  fetchedAt?: string | null;
  onRefresh?: () => void;
  refreshLabel?: string;
  emptyText?: string | null;
};

export function formatShortTimestamp(iso?: string | null): string {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Faixa reutilizável de estado para telas conectadas ao backend real:
 * carregamento, erro com tentativa novamente, aviso de cache offline e ação Atualizar.
 */
export function DataStateBanner({
  loading = false,
  error = null,
  fromCache = false,
  fetchedAt = null,
  onRefresh,
  refreshLabel = "Atualizar",
  emptyText = null,
}: DataStateBannerProps) {
  const formattedTime = formatShortTimestamp(fetchedAt);

  if (error) {
    return (
      <section className={`${styles.banner} ${styles.error}`} role="alert">
        <div className={styles.body}>
          <span className={styles.title}>Falha ao consultar o servidor</span>
          <span className={styles.detail}>{error}</span>
        </div>
        {onRefresh ? (
          <div className={styles.actions}>
            <Button onClick={onRefresh} disabled={loading}>
              Tentar novamente
            </Button>
          </div>
        ) : null}
      </section>
    );
  }

  if (fromCache) {
    return (
      <section className={`${styles.banner} ${styles.warning}`} role="status" aria-live="polite">
        <div className={styles.body}>
          <span className={styles.title}>Exibindo dados do cache local (offline)</span>
          <span className={styles.detail}>
            {formattedTime
              ? `Última sincronização bem-sucedida em ${formattedTime}.`
              : "Servidor inacessível no momento; tente atualizar quando a conexão voltar."}
          </span>
        </div>
        <div className={styles.actions}>
          <Tag tone="warning">Cache</Tag>
          {onRefresh ? (
            <Button onClick={onRefresh} disabled={loading}>
              {loading ? "Atualizando…" : refreshLabel}
            </Button>
          ) : null}
        </div>
      </section>
    );
  }

  if (loading && !formattedTime) {
    return (
      <section className={`${styles.banner} ${styles.info}`} role="status" aria-live="polite">
        <div className={styles.body}>
          <span className={styles.title}>Carregando dados do servidor…</span>
        </div>
      </section>
    );
  }

  if (emptyText) {
    return (
      <section className={`${styles.banner} ${styles.info}`} role="status">
        <div className={styles.body}>
          <span className={styles.title}>{emptyText}</span>
        </div>
        {onRefresh ? (
          <div className={styles.actions}>
            <Button onClick={onRefresh} disabled={loading}>
              {loading ? "Atualizando…" : refreshLabel}
            </Button>
          </div>
        ) : null}
      </section>
    );
  }

  if (onRefresh || formattedTime) {
    return (
      <section className={`${styles.banner} ${styles.info}`}>
        <div className={styles.body}>
          <span className={styles.detail}>
            {loading
              ? "Atualizando dados…"
              : formattedTime
                ? `Atualizado em ${formattedTime}.`
                : "Conectado ao servidor MemCard."}
          </span>
        </div>
        {onRefresh ? (
          <div className={styles.actions}>
            <Button onClick={onRefresh} disabled={loading}>
              {loading ? "Atualizando…" : refreshLabel}
            </Button>
          </div>
        ) : null}
      </section>
    );
  }

  return null;
}
