import { useParams } from "react-router-dom";
import { useDialog } from "../../app/providers/Dialogs";
import { LinkButton } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { VersionTimeline } from "./components/VersionTimeline";
import { findGameBySlug, GAMES_DIALOG_IDS } from "./mocks/catalog";
import styles from "./GameDetailPage.module.css";

/**
 * Detalhe do jogo. Frames Figma: 2:786, 2:3979, 2:4110, 2:4241.
 */
export function GameDetailPage({ readOnly = false }: { variant?: string; readOnly?: boolean }) {
  const { slug } = useParams<{ slug: string }>();
  const { openDialog } = useDialog();
  const game = findGameBySlug(slug);

  if (!game) {
    return (
      <>
        <PageHeader
          eyebrow="BIBLIOTECA  /  JOGOS"
          title="Jogo não encontrado"
          subtitle="O endereço solicitado não corresponde a nenhum jogo catalogado."
        />
        <div className={styles.content}>
          <div className={styles.actions}>
            <LinkButton to="/games">← Voltar aos jogos</LinkButton>
          </div>
          <Panel>
            <h2 className={styles.notFoundTitle}>Entrada inexistente no catálogo</h2>
            <p className={styles.notFoundBody}>
              Não encontramos saves catalogados para o identificador &ldquo;{slug ?? ""}&rdquo;. Retorne ao
              catálogo para consultar um dos jogos disponíveis.
            </p>
          </Panel>
        </div>
      </>
    );
  }

  const metaLine = game.slotLabel
    ? `${game.platformsLabel}   /   ${game.slotLabel}   /   ${game.lastActivityDetail}`
    : `${game.platformsLabel}  /  ${game.lastActivityDetail}`;

  const handlePinClick = () => {
    openDialog(readOnly ? GAMES_DIALOG_IDS.restrictedAction : GAMES_DIALOG_IDS.pinVersion);
  };

  return (
    <>
      <PageHeader
        eyebrow="BIBLIOTECA  /  JOGOS"
        title={game.title}
        subtitle="Consultar o histórico não inicia o jogo nem altera seus arquivos."
      />
      <div className={styles.content}>
        <div className={styles.actions}>
          <LinkButton to="/games">← Voltar aos jogos</LinkButton>
          <Tag tone="neutral">No servidor</Tag>
        </div>

        <Panel className={styles.hero}>
          <div className={styles.heroRow}>
            <div
              className={styles.coverFrame}
              style={game.coverBg ? { background: game.coverBg } : undefined}
            >
              <img className={styles.cover} src={game.cover} alt={`Capa de ${game.title}`} />
            </div>
            <div className={styles.heroInfo}>
              <p className={styles.gameEyebrow}>{game.eyebrow}</p>
              <h2 className={styles.versionsTitle}>{game.versionsDetailTitle}</h2>
              <p className={styles.meta}>{metaLine}</p>
              <span className={styles.infoPill}>ⓘ Consulta sem alterações</span>
            </div>
          </div>
        </Panel>

        <VersionTimeline entries={game.history} onPinClick={handlePinClick} />
      </div>
    </>
  );
}
