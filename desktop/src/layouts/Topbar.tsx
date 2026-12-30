import { memo, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useBackend, type LiveConnectionState } from "../app/providers/BackendContext";
import { ActionIcon } from "../components/ui/ActionIcon";
import { LinkButton, Button } from "../components/ui/Button";
import { formatDateTime, formatTimeOnly } from "../services/formatters";
import { Tag, type TagTone } from "../components/ui/Tag";
import { usePresence } from "../styles/motion";
import { LiveGamePill } from "./LiveGamePill";
import { topbarStates, type SessionState } from "./topbarStates";
import styles from "./Topbar.module.css";

function mapLiveStatus(state: LiveConnectionState): { label: string; tone: TagTone; dot: boolean; neutral?: boolean } {
  switch (state) {
    case "connected":
      return { label: "Conectado", tone: "panel", dot: true, neutral: true };
    case "revalidating":
      return { label: "Sincronizando…", tone: "info", dot: true };
    case "connecting":
      return { label: "Conectando", tone: "panel", dot: true };
    case "offline":
      return { label: "Offline · reconectando", tone: "warning", dot: true };
    case "keyring_locked":
      return { label: "Cofre bloqueado", tone: "warning", dot: true };
    case "expired":
      return { label: "Sessão expirada", tone: "warning", dot: true };
    case "revoked":
      return { label: "Acesso revogado", tone: "error", dot: true };
    default:
      return { label: "Desconectado", tone: "panel", dot: true };
  }
}

function describeConnectionReason(
  state: LiveConnectionState,
  lastErrorMessage?: string | null,
): string {
  switch (state) {
    case "connected":
      return "Conexão ativa entre o app local e o servidor MemCard.";
    case "revalidating":
      return "Verificando resposta do servidor em segundo plano usando o último snapshot em cache.";
    case "connecting":
      return "Estabelecendo conexão com o servidor configurado.";
    case "keyring_locked":
      return "O chaveiro do sistema (Secret Service) está bloqueado ou indisponível. Desbloqueie-o para retomar a conexão.";
    case "offline":
      return (
        lastErrorMessage ??
        "Servidor sem resposta no momento. Nova tentativa automática em segundo plano."
      );
    case "expired":
      return "O token de acesso expirou ou foi invalidado. Renove a conexão para retomar.";
    case "revoked":
      return "Este dispositivo foi revogado no painel web. Remova a credencial local e pareie novamente.";
    default:
      return "Nenhum servidor MemCard conectado ainda.";
  }
}

export const Topbar = memo(function Topbar({
  session,
  profileLabelOverride,
  onOpenSearch,
}: {
  session: SessionState;
  profileLabelOverride?: string;
  onOpenSearch?: () => void;
}) {
  const backend = useBackend();
  const location = useLocation();
  const [popoverOpen, setPopoverOpen] = useState(false);
  const popoverPresence = usePresence(popoverOpen, 140);
  const [retrying, setRetrying] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    setPopoverOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!popoverOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setPopoverOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setPopoverOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [popoverOpen]);

  if (backend.isTauri) {
    const serverUrl = backend.serverProfile?.baseUrl ?? "Servidor não configurado";
    const status = mapLiveStatus(backend.connectionState);
    const contactIso = backend.lastServerContactAt ?? backend.overview?.fetchedAt ?? null;
    const freshness = contactIso
      ? backend.overview?.fromCache && !backend.lastServerContactAt
        ? `Cache de ${formatDateTime(contactIso)}`
        : `Verificado às ${formatTimeOnly(contactIso)}`
      : backend.serverProfile
        ? backend.connectionState === "revalidating"
          ? "Verificando servidor…"
          : "Aguardando verificação"
        : "Nenhum servidor conectado";
    const showProfilePill =
      Boolean(profileLabelOverride) || (backend.whoAmI && backend.isReadOnlySession);
    const liveProfile =
      profileLabelOverride ??
      (backend.whoAmI ? `${backend.whoAmI.userName} · Somente leitura` : undefined);

    const handleRetryNow = async () => {
      setRetrying(true);
      try {
        await backend.revalidateServer();
      } finally {
        setRetrying(false);
      }
    };

    return (
      <header className={styles.topbar}>
        {onOpenSearch ? (
          <button
            type="button"
            className={styles.searchTrigger}
            onClick={onOpenSearch}
            aria-label="Buscar jogos, conflitos ou ações (Ctrl+K)"
            title="Busca rápida (Ctrl+K ou /)"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </svg>
            <span className={styles.searchTriggerText}>Buscar jogos, conflitos ou ações…</span>
            <span className={styles.searchTriggerKbd}>Ctrl+K</span>
          </button>
        ) : null}
        <LiveGamePill />
        <span className={styles.spacer} />
        {showProfilePill && liveProfile ? (
          <Link to="/settings" className={styles.profile}>
            {liveProfile}
          </Link>
        ) : null}
        <div className={styles.statusPopoverAnchor} ref={containerRef}>
          <button
            ref={triggerRef}
            type="button"
            className={[styles.statusButton, status.neutral ? styles.statusButtonNeutral : ""]
              .filter(Boolean)
              .join(" ")}
            aria-haspopup="dialog"
            aria-expanded={popoverOpen}
            aria-label={`Estado da conexão: ${status.label}`}
            onClick={() => setPopoverOpen((prev) => !prev)}
          >
            <Tag tone={status.tone} dot={status.dot}>
              {status.label}
              <span className={styles.statusChevron} aria-hidden="true">
                <ActionIcon name="chevron-down" size={13} />
              </span>
            </Tag>
          </button>

          {popoverPresence.mounted ? (
            <div
              className={[
                styles.popover,
                popoverPresence.state === "exiting" ? styles.popoverExit : "",
              ]
                .filter(Boolean)
                .join(" ")}
              role="dialog"
              aria-label="Estado da conexão"
              onAnimationEnd={popoverPresence.onAnimationEnd}
            >
              <div className={styles.popoverHeader}>
                <span className={styles.popoverTitle}>Estado da conexão</span>
                <Tag tone={status.tone} dot={status.dot}>
                  {status.label}
                </Tag>
              </div>
              <div className={styles.popoverMeta}>
                <span className={styles.popoverUrl}>{serverUrl}</span>
                <span className={styles.popoverFreshness}>{freshness}</span>
                <p className={styles.popoverReason}>
                  {describeConnectionReason(backend.connectionState, backend.lastError?.message)}
                </p>
              </div>
              <div className={styles.popoverActions}>
                {backend.serverProfile ? (
                  <Button
                    tone="accent"
                    disabled={retrying || backend.connectionState === "revalidating"}
                    onClick={() => void handleRetryNow()}
                  >
                    {retrying || backend.connectionState === "revalidating"
                      ? "Verificando…"
                      : "Tentar agora"}
                  </Button>
                ) : null}
                <LinkButton to="/integrations" onClick={() => setPopoverOpen(false)}>
                  Configurações de conexão
                </LinkButton>
              </div>
              <p className={styles.popoverHint}>Esc ou clique fora para fechar</p>
            </div>
          ) : null}
        </div>
      </header>
    );
  }

  const content = topbarStates[session];
  const displayLabel = content.statusLabel.replace(/^[✓○◌△●]\s*/, "");
  return (
    <header className={styles.topbar}>
      {onOpenSearch ? (
        <button
          type="button"
          className={styles.searchTrigger}
          onClick={onOpenSearch}
          aria-label="Buscar jogos, conflitos ou ações (Ctrl+K)"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
          <span className={styles.searchTriggerText}>Buscar jogos, conflitos ou ações…</span>
          <span className={styles.searchTriggerKbd}>Ctrl+K</span>
        </button>
      ) : null}
      <span className={styles.spacer} />
      {profileLabelOverride ? (
        <Link to="/settings" className={styles.profile}>
          {profileLabelOverride}
        </Link>
      ) : null}
      {content.statusInteractive === false ? (
        <div className={styles.statusLink} aria-label={displayLabel}>
          <Tag tone={content.statusTone} dot>
            {displayLabel}
          </Tag>
        </div>
      ) : (
        <Link to="/integrations" className={styles.statusLink}>
          <Tag tone={content.statusTone} dot>
            {displayLabel}
          </Tag>
        </Link>
      )}
    </header>
  );
});
