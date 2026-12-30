import { useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { formatCleanBytes } from "../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { GameUninstallInspectDto, GameUninstallResultDto } from "../../services/types";
import styles from "./UninstallGameSheet.module.css";

export type UninstallGameSheetProps = {
  open: boolean;
  gameName: string;
  appId?: string | null;
  onClose: () => void;
  onUninstalled: (result: GameUninstallResultDto) => void;
  onDeleteFromServer?: () => void;
  onOpenPcSync?: () => void;
};

/**
 * Sheet modal "Desinstalar jogo deste PC" — fiel ao Figma `Desktop v3 · Apple HIG` (03 · Escuro/Claro).
 * Nunca apaga saves no servidor; permite escolher exatamente quais rastros locais remover.
 */
export function UninstallGameSheet({
  open,
  gameName,
  appId,
  onClose,
  onUninstalled,
  onDeleteFromServer,
  onOpenPcSync,
}: UninstallGameSheetProps) {
  const backend = useBackend();
  const [info, setInfo] = useState<GameUninstallInspectDto | null>(null);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [deleteFolder, setDeleteFolder] = useState(false);
  const [removeSteam, setRemoveSteam] = useState(false);
  const [removeDesktop, setRemoveDesktop] = useState(false);
  const [quarantinePrefix, setQuarantinePrefix] = useState(false);
  const [removeConfig, setRemoveConfig] = useState(false);
  const [closeSteamFirst, setCloseSteamFirst] = useState(false);

  useEffect(() => {
    if (!open) return;
    setErrorMsg(null);
    setSubmitting(false);

    if (!backend.isTauri) {
      const mock: GameUninstallInspectDto = {
        gameName,
        folderPath: `pc-games/${gameName}`,
        folderExists: true,
        folderSizeBytes: 4_800_000_000,
        appId: appId ?? "123456789",
        hasSteamShortcut: true,
        hasDesktopLauncher: true,
        prefixPath: `/home/user/MemCardLibrary/prefixes/${gameName}`,
        prefixSizeBytes: 420_000_000,
        inPcConfig: true,
        steamRunning: false,
      };
      setInfo(mock);
      setDeleteFolder(true);
      setRemoveSteam(true);
      setRemoveDesktop(true);
      setQuarantinePrefix(true);
      setRemoveConfig(false);
      setCloseSteamFirst(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    tauriClient
      .gameInspectUninstall(gameName, appId)
      .then((res) => {
        if (cancelled) return;
        setInfo(res);
        setDeleteFolder(Boolean(res.folderExists));
        setRemoveSteam(Boolean(res.hasSteamShortcut));
        setRemoveDesktop(Boolean(res.hasDesktopLauncher || res.hasSteamShortcut));
        setQuarantinePrefix(Boolean(res.prefixPath));
        setRemoveConfig(!res.folderExists && Boolean(res.inPcConfig));
        setCloseSteamFirst(Boolean(res.steamRunning && res.hasSteamShortcut));
      })
      .catch((err) => {
        if (cancelled) return;
        setErrorMsg(normalizeCommandError(err).message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, gameName, appId, backend.isTauri]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, submitting, onClose]);

  if (!open) return null;

  const hasAnyLocalItem = Boolean(
    info &&
      (info.folderExists ||
        info.hasSteamShortcut ||
        info.hasDesktopLauncher ||
        info.prefixPath ||
        info.inPcConfig),
  );
  const anySelected =
    deleteFolder || removeSteam || removeDesktop || quarantinePrefix || removeConfig;

  const handleConfirm = async () => {
    if (!anySelected || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = backend.isTauri
        ? await tauriClient.gameUninstallFromPc({
            gameName,
            appId: info?.appId ?? appId ?? null,
            deleteGameFolder: deleteFolder,
            removeSteamShortcut: removeSteam,
            removeDesktopLaunchers: removeDesktop,
            quarantinePrefix,
            removeFromPcConfig: removeConfig,
            closeSteamFirst,
          })
        : {
            gameName,
            folderDeleted: deleteFolder,
            bytesFreed: deleteFolder ? (info?.folderSizeBytes ?? 0) : 0,
            shortcutsRemoved: removeSteam ? 1 : 0,
            desktopLaunchersRemoved: removeDesktop ? 1 : 0,
            prefixQuarantined: quarantinePrefix,
            pcConfigRemoved: removeConfig,
            warnings: [],
          };
      onUninstalled(res);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
      setSubmitting(false);
    }
  };

  return (
    <div
      className={styles.overlay}
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) onClose();
      }}
    >
      <div
        className={styles.sheet}
        role="dialog"
        aria-modal="true"
        aria-labelledby="uninstall-game-title"
      >
        <div className={styles.header}>
          <h2 id="uninstall-game-title" className={styles.title}>
            Desinstalar {gameName} deste PC
          </h2>
          <button
            type="button"
            className={styles.closeBtn}
            aria-label="Fechar"
            disabled={submitting}
            onClick={onClose}
          >
            <ActionIcon name="x" size={16} />
          </button>
        </div>

        <div className={styles.callout} role="status">
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
            className={styles.calloutIcon}
          >
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            <path d="m9 12 2 2 4-4" />
          </svg>
          <div className={styles.calloutText}>
            <strong className={styles.calloutTitle}>
              Seus saves no servidor não serão apagados.
            </strong>
            <span className={styles.calloutBody}>
              Ao reinstalar o jogo depois, basta sincronizar para recuperar todo o progresso.
            </span>
          </div>
        </div>

        {loading ? (
          <p className={styles.loadingText}>Verificando arquivos e atalhos deste jogo…</p>
        ) : info && !hasAnyLocalItem ? (
          <div className={styles.allCleanBox} role="status">
            <strong className={styles.allCleanTitle}>
              Nenhum arquivo ou atalho local encontrado neste PC
            </strong>
            <p className={styles.allCleanBody}>
              A pasta de {gameName} já não existe em disco e não foram encontrados atalhos na Steam,
              lançadores .desktop gerenciados, prefixo Proton ou entrada no config.json.
            </p>
            <p className={styles.allCleanNote}>
              O jogo ainda aparece na biblioteca porque seus saves continuam guardados no servidor
              MemCard.
            </p>
          </div>
        ) : (
          <div className={styles.checklist}>
            <p className={styles.sectionLabel}>Escolha o que remover deste computador:</p>

            <label
              className={[
                styles.checkRow,
                deleteFolder ? styles.checkRowActive : "",
                !info?.folderExists ? styles.checkRowDisabled : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              <input
                type="checkbox"
                className={styles.checkbox}
                checked={deleteFolder}
                disabled={submitting || !info?.folderExists}
                onChange={(e) => setDeleteFolder(e.target.checked)}
              />
              <span className={styles.checkCopy}>
                <span className={styles.checkTitle}>Apagar pasta do jogo</span>
                <span className={styles.checkDesc}>
                  {info?.folderExists
                    ? `${info.folderPath ?? `pc-games/${gameName}`} · ${formatCleanBytes(info.folderSizeBytes)} serão liberados`
                    : "Pasta já removida em disco"}
                </span>
              </span>
            </label>

            <label
              className={[
                styles.checkRow,
                removeSteam ? styles.checkRowActive : "",
                !info?.hasSteamShortcut ? styles.checkRowDisabled : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              <input
                type="checkbox"
                className={styles.checkbox}
                checked={removeSteam}
                disabled={submitting || !info?.hasSteamShortcut}
                onChange={(e) => setRemoveSteam(e.target.checked)}
              />
              <span className={styles.checkCopy}>
                <span className={styles.checkTitle}>Remover atalho Non-Steam da Steam</span>
                <span className={styles.checkDesc}>
                  {info?.hasSteamShortcut
                    ? info.steamRunning
                      ? "A Steam está aberta — marque abaixo para fechá-la antes de atualizar shortcuts.vdf"
                      : "Atualiza shortcuts.vdf com backup automático"
                    : "Nenhum atalho encontrado em shortcuts.vdf"}
                </span>
              </span>
            </label>

            {info?.steamRunning && removeSteam ? (
              <label className={styles.inlineOption}>
                <input
                  type="checkbox"
                  checked={closeSteamFirst}
                  disabled={submitting}
                  onChange={(e) => setCloseSteamFirst(e.target.checked)}
                />
                <span>Fechar a Steam automaticamente para remover o atalho agora</span>
              </label>
            ) : null}

            <label
              className={[
                styles.checkRow,
                removeDesktop ? styles.checkRowActive : "",
                !info?.hasDesktopLauncher && !info?.hasSteamShortcut ? styles.checkRowDisabled : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              <input
                type="checkbox"
                className={styles.checkbox}
                checked={removeDesktop}
                disabled={submitting || (!info?.hasDesktopLauncher && !info?.hasSteamShortcut)}
                onChange={(e) => setRemoveDesktop(e.target.checked)}
              />
              <span className={styles.checkCopy}>
                <span className={styles.checkTitle}>Remover atalhos .desktop gerenciados</span>
                <span className={styles.checkDesc}>
                  Limpa Menu de Aplicativos e Área de Trabalho
                </span>
              </span>
            </label>

            <label
              className={[
                styles.checkRow,
                quarantinePrefix ? styles.checkRowActive : "",
                !info?.prefixPath ? styles.checkRowDisabled : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              <input
                type="checkbox"
                className={styles.checkbox}
                checked={quarantinePrefix}
                disabled={submitting || !info?.prefixPath}
                onChange={(e) => setQuarantinePrefix(e.target.checked)}
              />
              <span className={styles.checkCopy}>
                <span className={styles.checkTitle}>Mover prefixo Proton para quarentena</span>
                <span className={styles.checkDesc}>
                  {info?.prefixPath
                    ? `${info.prefixSizeBytes ? `${formatCleanBytes(info.prefixSizeBytes)} · ` : ""}recuperável em Armazenamento`
                    : "Nenhum prefixo vinculado a este jogo"}
                </span>
              </span>
            </label>

            <label
              className={[
                styles.checkRow,
                removeConfig ? styles.checkRowActive : "",
                !info?.inPcConfig ? styles.checkRowDisabled : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              <input
                type="checkbox"
                className={styles.checkbox}
                checked={removeConfig}
                disabled={submitting || !info?.inPcConfig}
                onChange={(e) => setRemoveConfig(e.target.checked)}
              />
              <span className={styles.checkCopy}>
                <span className={styles.checkTitle}>Remover do monitoramento local</span>
                <span className={styles.checkDesc}>
                  {info?.inPcConfig
                    ? "Apaga apenas a entrada em config.json"
                    : "Jogo não está listado em config.json"}
                </span>
              </span>
            </label>
          </div>
        )}

        {errorMsg ? (
          <p className={styles.errorText} role="alert">
            {errorMsg}
          </p>
        ) : null}

        <div className={styles.footer}>
          {!loading && info && !hasAnyLocalItem ? (
            <>
              <Button disabled={submitting} onClick={onClose}>
                Fechar
              </Button>
              {onOpenPcSync ? (
                <Button disabled={submitting} onClick={onOpenPcSync}>
                  Verificar em Este PC
                </Button>
              ) : null}
              {onDeleteFromServer ? (
                <Button tone="danger" disabled={submitting} onClick={onDeleteFromServer}>
                  Apagar saves do servidor…
                </Button>
              ) : null}
            </>
          ) : (
            <>
              <Button disabled={submitting} onClick={onClose}>
                Cancelar
              </Button>
              <Button
                tone="danger"
                disabled={loading || submitting || !anySelected}
                onClick={() => void handleConfirm()}
              >
                {submitting ? "Removendo…" : "Desinstalar deste PC"}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
