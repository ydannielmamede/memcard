import { useEffect, useMemo, useState } from "react";
import { useBackend } from "../../../app/providers/BackendContext";
import { Button, LinkButton } from "../../../components/ui/Button";
import { Tag } from "../../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../../services/tauriClient";
import { findSelectedJksvProfile, mergeJksvProfiles } from "../jksvProfiles";
import styles from "../SwitchSyncPage.module.css";

type SwitchProfilePickerProps = {
  jksvFolder: string;
  initialProfiles?: string[];
  compact?: boolean;
};

export function SwitchProfilePicker({
  jksvFolder,
  initialProfiles = [],
  compact = false,
}: SwitchProfilePickerProps) {
  const backend = useBackend();
  const sw = backend.switchAgent;
  const globalProfile = sw?.jksvProfile ?? "";
  const savedSelected = findSelectedJksvProfile(sw, jksvFolder);
  const canSyncNow = Boolean(sw?.installed && sw.rcloneRemoteConfigured && sw.configExists);

  const [remoteProfiles, setRemoteProfiles] = useState<string[]>([]);
  const [customProfile, setCustomProfile] = useState(savedSelected);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setCustomProfile(savedSelected);
  }, [savedSelected]);

  useEffect(() => {
    let active = true;
    if (!backend.isTauri || !jksvFolder.trim() || !sw?.rcloneRemoteConfigured) {
      return;
    }
    void tauriClient
      .listSwitchGameProfiles(jksvFolder)
      .then((list) => {
        if (active && Array.isArray(list)) {
          setRemoteProfiles(list);
        }
      })
      .catch(() => {
        // Usa perfis extraídos das versões do catálogo se rclone lsf não estiver disponível.
      });
    return () => {
      active = false;
    };
  }, [backend.isTauri, jksvFolder, sw?.rcloneRemoteConfigured]);

  const allProfiles = useMemo(
    () =>
      mergeJksvProfiles(
        initialProfiles,
        remoteProfiles,
        savedSelected ? [savedSelected] : [],
      ),
    [initialProfiles, remoteProfiles, savedSelected],
  );

  const applyProfile = async (chosen: string) => {
    const clean = chosen.trim();
    if (clean.length > 80) {
      setErrorMsg("Nome do perfil excede 80 caracteres.");
      return;
    }
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(
      canSyncNow
        ? `Aplicando perfil ${clean ? `'${clean}'` : "padrão/auto"} no PC...`
        : "Salvando preferência de perfil...",
    );
    try {
      const op = await tauriClient.setSwitchGameProfile(jksvFolder, clean, canSyncNow);
      await backend.refreshSwitchAgent();
      setCustomProfile(clean);
      setStatusMsg(
        op.message ??
          (canSyncNow
            ? `Perfil ${clean ? `'${clean}'` : "mais recente"} aplicado neste PC.`
            : "Preferência salva. Conclua a conexão de arquivos para sincronizar."),
      );
    } catch (err) {
      setStatusMsg(null);
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className={styles.itemCard}
      style={compact ? { padding: "8px 10px", gap: 6 } : undefined}
      data-testid="switch-profile-picker"
    >
      <div className={styles.inlineRow} style={{ justifyContent: "space-between" }}>
        <strong style={{ fontSize: 13 }}>Perfil do Nintendo Switch neste PC</strong>
        <Tag tone="neutral">{jksvFolder}</Tag>
      </div>

      <div className={styles.inlineRow}>
        <Button
          tone={!savedSelected ? "accent" : "default"}
          disabled={busy}
          onClick={() => void applyProfile("")}
        >
          {globalProfile ? `Padrão (${globalProfile})` : "Auto"}
        </Button>
        {allProfiles.map((prof) => {
          const isActive = savedSelected.toLowerCase() === prof.toLowerCase();
          return (
            <Button
              key={prof}
              tone={isActive ? "accent" : "default"}
              disabled={busy}
              onClick={() => void applyProfile(prof)}
            >
              {prof}
            </Button>
          );
        })}
        <input
          type="text"
          aria-label="Outro perfil do Switch"
          className={styles.input}
          style={{ maxWidth: 160 }}
          placeholder="Outro perfil..."
          maxLength={80}
          value={customProfile}
          onChange={(e) => setCustomProfile(e.target.value)}
        />
        <Button disabled={busy} onClick={() => void applyProfile(customProfile)}>
          Aplicar perfil
        </Button>
      </div>

      {!canSyncNow ? (
        <div className={styles.inlineRow}>
          <span className={styles.sectionDescription}>
            A sincronização do Switch ainda não está conectada — a escolha ficará salva para
            quando conectar.
          </span>
          <LinkButton to="/switch-sync" className={styles.actionButton}>
            Ir para Nintendo Switch
          </LinkButton>
        </div>
      ) : null}

      {errorMsg ? (
        <p role="alert" className={styles.errorText}>
          {errorMsg}
        </p>
      ) : null}
      {statusMsg ? (
        <p role="status" className={styles.successText}>
          {statusMsg}
        </p>
      ) : null}
    </div>
  );
}
