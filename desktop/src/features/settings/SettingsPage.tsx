import { useCallback, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  AuditEventDto,
  ServerDeviceDto,
  ServerTokenDto,
  SharedServerSettingsDto,
} from "../../services/types";
import { ActionHistoryPanel } from "./components/ActionHistoryPanel";
import { ApiTokensPanel } from "./components/ApiTokensPanel";
import { DevicesPrefsRow } from "./components/DevicesPrefsRow";
import { SessionRolePanel } from "./components/SessionRolePanel";
import { READ_ONLY_ALERT, resolveSettingsVariant } from "./mocks/settingsData";
import styles from "./SettingsPage.module.css";

/**
 * Configurações e segurança. Frames Figma: 2:707 (default), 2:2478 (read-only).
 * Separa explicitamente:
 *  - Preferências locais do desktop (SQLite: tema, compacto, HTTP local)
 *  - Configurações e segurança compartilhadas do servidor (API v1)
 */
export function SettingsPage({ variant: rawVariant }: { variant?: string }) {
  const variant = resolveSettingsVariant(rawVariant);
  const backend = useBackend();
  const isReadOnly = variant === "read-only";
  const { openDialog } = useDialog();

  const [devices, setDevices] = useState<ServerDeviceDto[]>([]);
  const [tokens, setTokens] = useState<ServerTokenDto[]>([]);
  const [shared, setShared] = useState<SharedServerSettingsDto | null>(null);
  const [audit, setAudit] = useState<AuditEventDto[]>([]);
  const [newDeviceName, setNewDeviceName] = useState("");
  const [keepSaves, setKeepSaves] = useState("10");
  const [policy, setPolicy] = useState("gfs");
  const [msg, setMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadServerData = useCallback(async () => {
    if (!backend.isTauri || !backend.serverProfile) return;
    setErrMsg(null);
    try {
      const [devList, sharedCfg, auditList] = await Promise.all([
        tauriClient.listServerDevices(),
        tauriClient.getSharedServerSettings(),
        tauriClient.listAuditEvents(),
      ]);
      setDevices(devList);
      setShared(sharedCfg);
      setKeepSaves(String(sharedCfg.retentionKeepSaves));
      setPolicy(sharedCfg.retentionPolicy);
      setAudit(auditList);
      if (backend.isAdminSession) {
        const tokList = await tauriClient.listServerTokens();
        setTokens(tokList);
      } else {
        setTokens([]);
      }
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  }, [backend.isAdminSession, backend.isTauri, backend.serverProfile]);

  useEffect(() => {
    if (backend.isTauri && backend.serverProfile) void loadServerData();
  }, [backend.isTauri, backend.serverProfile, loadServerData]);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow="PREFERÊNCIAS DO SERVIDOR"
          title="Configurações e segurança"
          subtitle="Gerencie o acesso, as preferências e o histórico de ações."
        />
        <div className={styles.content}>
          {isReadOnly ? (
            <section className={styles.alertBanner} role="alert">
              <h2 className={styles.alertTitle}>{READ_ONLY_ALERT.title}</h2>
              <p className={styles.alertText}>{READ_ONLY_ALERT.description}</p>
            </section>
          ) : null}

          <SessionRolePanel variant={variant} />
          <ApiTokensPanel isReadOnly={isReadOnly} onOpenDialog={openDialog} />
          <DevicesPrefsRow isReadOnly={isReadOnly} onOpenDialog={openDialog} />
          <ActionHistoryPanel />
        </div>
      </>
    );
  }

  const handleLocalChange = async (patch: Partial<typeof backend.settings>) => {
    setMsg(null);
    setErrMsg(null);
    const saved = await backend.updateSettings({ ...backend.settings, ...patch });
    if (saved) setMsg("Preferência local salva no SQLite deste PC.");
  };

  const handleCreateDevice = async () => {
    if (!newDeviceName.trim()) return;
    setMsg(null);
    setErrMsg(null);
    try {
      await tauriClient.createServerDevice(newDeviceName.trim());
      setNewDeviceName("");
      setMsg("Dispositivo criado no servidor.");
      await loadServerData();
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  };

  const handleRevokeToken = async (id: number) => {
    setMsg(null);
    setErrMsg(null);
    try {
      await tauriClient.revokeServerToken(id);
      setMsg(`Token #${id} revogado no servidor.`);
      await loadServerData();
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  };

  const handleSaveShared = async () => {
    setMsg(null);
    setErrMsg(null);
    const parsed = Number.parseInt(keepSaves, 10);
    if (Number.isNaN(parsed) || parsed < 1 || parsed > 500) {
      setErrMsg("Informe um inteiro entre 1 e 500 para versões de save mantidas.");
      return;
    }
    try {
      const updated = await tauriClient.updateSharedServerSettings({
        retentionPolicy: policy,
        retentionKeepSaves: parsed,
      });
      setShared(updated);
      setMsg("Política de retenção compartilhada atualizada no servidor.");
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="PREFERÊNCIAS E SEGURANÇA"
        title="Configurações e segurança"
        subtitle="Preferências locais deste computador separadas das configurações compartilhadas do servidor."
      />
      <div className={styles.content}>
        {msg ? (
          <Panel>
            <p role="status" style={{ color: "var(--success, #4ade80)" }}>{msg}</p>
          </Panel>
        ) : null}
        {errMsg ? (
          <Panel>
            <p role="alert" style={{ color: "var(--danger, #f87171)" }}>{errMsg}</p>
          </Panel>
        ) : null}

        <Panel>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 className={styles.sectionTitle}>Preferências locais do desktop</h2>
            <Tag tone="neutral">No PC local (SQLite)</Tag>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 16, marginTop: 12 }}>
            <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
              Tema:
              <select
                value={backend.settings.theme}
                onChange={(e) =>
                  void handleLocalChange({ theme: e.target.value as "dark" | "light" })
                }
                style={{
                  padding: "6px 8px",
                  borderRadius: 6,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  color: "var(--text)",
                }}
              >
                <option value="dark">Escuro</option>
                <option value="light">Claro</option>
              </select>
            </label>
            <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
              <input
                type="checkbox"
                checked={backend.settings.compact}
                onChange={(e) => void handleLocalChange({ compact: e.target.checked })}
              />
              Layout compacto
            </label>
            <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
              <input
                type="checkbox"
                checked={backend.settings.allowInsecureLocalHttp}
                onChange={(e) =>
                  void handleLocalChange({ allowInsecureLocalHttp: e.target.checked })
                }
              />
              Permitir HTTP local (sem TLS)
            </label>
          </div>
        </Panel>

        <Panel>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 className={styles.sectionTitle}>Sessão e escopos no servidor</h2>
            <Tag tone="neutral">No servidor</Tag>
          </div>
          <p className={styles.sectionSubtitle}>
            {backend.whoAmI
              ? `${backend.whoAmI.userName} · papel: ${backend.whoAmI.userRole} · escopos: ${backend.whoAmI.scopes.join(", ")} · ALLOW_RESTORE: ${backend.whoAmI.allowRestore ? "habilitado" : "desativado"}`
              : "Conecte um servidor para carregar configurações compartilhadas."}
          </p>
        </Panel>

        {backend.serverProfile ? (
          <>
            <Panel>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h2 className={styles.sectionTitle}>Políticas de retenção compartilhadas</h2>
                <Tag tone={backend.isAdminSession ? "success" : "warning"}>
                  {backend.isAdminSession ? "Editável (admin)" : "Somente leitura"}
                </Tag>
              </div>
              {shared ? (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginTop: 12, alignItems: "center" }}>
                  <label style={{ fontSize: 13 }}>
                    Política:
                    <select
                      value={policy}
                      disabled={!backend.isAdminSession}
                      onChange={(e) => setPolicy(e.target.value)}
                      style={{
                        marginLeft: 6,
                        padding: "6px 8px",
                        borderRadius: 6,
                        border: "1px solid var(--border)",
                        background: "var(--bg)",
                        color: "var(--text)",
                      }}
                    >
                      <option value="gfs">GFS</option>
                      <option value="linear">Linear</option>
                    </select>
                  </label>
                  <label style={{ fontSize: 13 }}>
                    Saves mantidos:
                    <input
                      type="number"
                      min={1}
                      max={500}
                      value={keepSaves}
                      disabled={!backend.isAdminSession}
                      onChange={(e) => setKeepSaves(e.target.value)}
                      style={{
                        marginLeft: 6,
                        width: 80,
                        padding: "6px 8px",
                        borderRadius: 6,
                        border: "1px solid var(--border)",
                        background: "var(--bg)",
                        color: "var(--text)",
                      }}
                    />
                  </label>
                  <Button
                    tone="accent"
                    disabled={!backend.isAdminSession}
                    onClick={() => void handleSaveShared()}
                  >
                    Salvar no servidor
                  </Button>
                </div>
              ) : null}
            </Panel>

            <Panel>
              <h2 className={styles.sectionTitle}>Dispositivos conhecidos ({devices.length})</h2>
              {devices.map((d) => (
                <p key={d.id} className={styles.sectionSubtitle}>
                  {d.name}
                  {d.notes ? ` — ${d.notes}` : ""}
                </p>
              ))}
              {backend.isAdminSession ? (
                <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                  <input
                    type="text"
                    placeholder="Nome do novo dispositivo"
                    value={newDeviceName}
                    onChange={(e) => setNewDeviceName(e.target.value)}
                    style={{
                      padding: "6px 10px",
                      borderRadius: 6,
                      border: "1px solid var(--border)",
                      background: "var(--bg)",
                      color: "var(--text)",
                    }}
                  />
                  <Button disabled={!newDeviceName.trim()} onClick={() => void handleCreateDevice()}>
                    Adicionar
                  </Button>
                </div>
              ) : null}
            </Panel>

            {backend.isAdminSession ? (
              <Panel>
                <h2 className={styles.sectionTitle}>Tokens de API ({tokens.length})</h2>
                {tokens.map((t) => (
                  <div
                    key={t.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      padding: "8px 0",
                      borderTop: "1px solid var(--border)",
                    }}
                  >
                    <div>
                      <strong>{t.name}</strong> ({t.prefix}…) · escopos: {t.scopes.join(", ")}
                    </div>
                    {t.isActive ? (
                      <Button onClick={() => void handleRevokeToken(t.id)}>Revogar</Button>
                    ) : (
                      <Tag tone="warning">Revogado</Tag>
                    )}
                  </div>
                ))}
              </Panel>
            ) : null}

            <Panel>
              <h2 className={styles.sectionTitle}>Histórico de auditoria ({audit.length})</h2>
              {audit.slice(0, 15).map((ev) => (
                <p key={ev.id} className={styles.sectionSubtitle}>
                  [{ev.actionLabel}] {ev.actor}: {ev.target} {ev.detail ? `— ${ev.detail}` : ""}
                </p>
              ))}
            </Panel>
          </>
        ) : null}
      </div>
    </>
  );
}
