import { useEffect, useMemo, useState } from "react";
import { useBackend } from "../../../app/providers/BackendContext";
import { useOptionalToast } from "../../../app/providers/Toast";
import { Button, LinkButton } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { SettingsRow } from "../../../components/ui/SettingsRow";
import { normalizeCommandError, tauriClient } from "../../../services/tauriClient";
import { findSelectedJksvProfile, mergeJksvProfiles } from "../jksvProfiles";
import styles from "./SwitchProfilePicker.module.css";

type SwitchProfilePickerProps = {
  jksvFolder: string;
  initialProfiles?: string[];
};

export function SwitchProfilePicker({
  jksvFolder,
  initialProfiles = [],
}: SwitchProfilePickerProps) {
  const backend = useBackend();
  const toast = useOptionalToast();
  const sw = backend.switchAgent;
  const globalProfile = sw?.jksvProfile ?? "";
  const savedSelected = findSelectedJksvProfile(sw, jksvFolder);
  const canSyncNow = Boolean(sw?.installed && sw.rcloneRemoteConfigured);

  const [remoteProfiles, setRemoteProfiles] = useState<string[]>([]);
  const [editing, setEditing] = useState(false);
  const [customProfile, setCustomProfile] = useState(savedSelected);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [statusTone, setStatusTone] = useState<"success" | "warning">("success");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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
        ? "Aplicando o perfil neste PC…"
        : "Salvando o perfil…",
    );
    try {
      const op = await tauriClient.setSwitchGameProfile(jksvFolder, clean, canSyncNow);
      await backend.refreshSwitchAgent();
      setEditing(false);
      const missingLocal =
        !canSyncNow || (op.stage ?? "").toLowerCase().includes("sem pasta local");
      const text =
        op.message ??
        (canSyncNow
          ? "Perfil aplicado neste PC."
          : "Perfil salvo. Conecte a sincronização para usá-lo.");
      setStatusTone(missingLocal ? "warning" : "success");
      setStatusMsg(text);
      if (missingLocal) {
        toast.warning(text);
      } else {
        toast.success(text);
      }
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setStatusMsg(null);
      setErrorMsg(text);
      toast.error(text);
    } finally {
      setBusy(false);
    }
  };

  const defaultLabel = globalProfile ? `Padrão (${globalProfile})` : "Automático";

  return (
    <div className={styles.picker} data-testid="switch-profile-picker">
      <SettingsRow
        title="Perfil de save"
        icon="user"
        actions={
          <Button
            disabled={busy}
            aria-expanded={editing}
            onClick={() => {
              setCustomProfile(savedSelected);
              setEditing(!editing);
            }}
          >
            {editing ? "Cancelar" : "Trocar perfil"}
          </Button>
        }
      >
        <p>{savedSelected || defaultLabel}</p>
      </SettingsRow>
      {editing && (
        <>
          <div className={styles.options} role="group" aria-label="Perfis disponíveis">
            <Button
              tone={!savedSelected ? "accent" : "default"}
              aria-pressed={!savedSelected}
              disabled={busy}
              onClick={() => void applyProfile("")}
            >
              {defaultLabel}
            </Button>
            {allProfiles.map((prof) => {
              const isActive = savedSelected.toLowerCase() === prof.toLowerCase();
              return (
                <Button
                  key={prof}
                  tone={isActive ? "accent" : "default"}
                  aria-pressed={isActive}
                  disabled={busy}
                  onClick={() => void applyProfile(prof)}
                >
                  {prof}
                </Button>
              );
            })}
          </div>
          <form
            className={styles.options}
            onSubmit={(event) => {
              event.preventDefault();
              if (!busy && customProfile.trim()) void applyProfile(customProfile);
            }}
          >
            <input
              type="text"
              aria-label="Outro perfil de save"
              placeholder="Outro perfil…"
              maxLength={80}
              disabled={busy}
              value={customProfile}
              onChange={(e) => setCustomProfile(e.target.value)}
            />
            <Button type="submit" disabled={busy || !customProfile.trim()}>
              Aplicar perfil
            </Button>
          </form>
        </>
      )}

      {!canSyncNow && !statusMsg && (
        <p>
          O perfil será usado quando você conectar a sincronização.{" "}
          <LinkButton to="/pc-sync?expand=recomps" tone="ghost">
            Configurar sincronização
          </LinkButton>
        </p>
      )}

      {errorMsg ? (
        <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
          {errorMsg}
        </Callout>
      ) : null}
      {statusMsg ? (
        <Callout
          tone={statusTone}
          onDismiss={() => setStatusMsg(null)}
          actions={
            statusTone === "warning" ? (
              <LinkButton to="/pc-sync?expand=recomps" tone="ghost">
                Configurar Nativos / Recompilados
              </LinkButton>
            ) : undefined
          }
        >
          {statusMsg}
        </Callout>
      ) : null}
    </div>
  );
}
