import { useState } from "react";
import { useBackend, useOperationProgress } from "../../app/providers/BackendContext";
import { useOptionalToast } from "../../app/providers/Toast";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { ToolDiagnosticDto } from "../../services/types";
import { Button } from "./Button";
import { Callout } from "./Callout";
import { Tag } from "./Tag";

function originLabel(origin: string): string {
  switch (origin) {
    case "bundled":
      return "Embutido no AppImage";
    case "managed":
      return "Gerenciado pelo MemCard";
    case "host_path":
      return "Sistema (PATH)";
    default:
      return "Ausente";
  }
}

export function ToolsDiagnosticsList({
  tools,
  onChanged,
  onlyMissing = false,
}: {
  tools?: ToolDiagnosticDto[];
  onChanged?: () => Promise<unknown> | void;
  onlyMissing?: boolean;
}) {
  const backend = useBackend();
  const { activeProgress } = useOperationProgress();
  const toast = useOptionalToast();
  const [busyTool, setBusyTool] = useState<string | null>(null);
  const [activeOpId, setActiveOpId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  const items = (tools ?? []).filter((tool) => (!onlyMissing ? true : !tool.available));
  if (items.length === 0) return null;

  const isToolOpRunning = activeProgress?.kind === "tools_install";

  const handleInstall = async (toolName: string) => {
    if (toolName !== "rclone" && toolName !== "ludusavi") return;
    setBusyTool(toolName);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const op = await tauriClient.installOrRepairTool(toolName);
      setActiveOpId(op.operationId);
      const msg = op.message ?? `${toolName} instalado e verificado por SHA-256.`;
      setNoticeMsg(msg);
      toast.success(msg);
      if (onChanged) {
        await onChanged();
      } else {
        await backend.refresh();
      }
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setErrorMsg(normalized.message);
      toast.error(normalized.message);
    } finally {
      setBusyTool(null);
      setActiveOpId(null);
    }
  };

  const handleCancel = async () => {
    const id = activeProgress?.operationId ?? activeOpId;
    if (!id) return;
    try {
      await tauriClient.cancelOperation(id);
      setNoticeMsg("Instalação cancelada.");
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    }
  };

  return (
    <div style={{ display: "grid", gap: 8 }}>
      {errorMsg ? (
        <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
          {errorMsg}
        </Callout>
      ) : null}
      {noticeMsg ? (
        <Callout tone="success" onDismiss={() => setNoticeMsg(null)}>
          {noticeMsg}
        </Callout>
      ) : null}
      {isToolOpRunning && activeProgress ? (
        <Callout tone="info" title="Instalando ferramenta verificada">
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <span>
              {activeProgress.stage}
              {activeProgress.progressPct != null
                ? ` (${activeProgress.progressPct}%)`
                : ""}
            </span>
            <Button onClick={() => void handleCancel()}>Cancelar</Button>
          </div>
        </Callout>
      ) : null}
      {items.map((tool) => (
        <div
          key={tool.name}
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 10,
            flexWrap: "wrap",
            padding: "8px 10px",
            border: "1px solid var(--border)",
            borderRadius: 8,
          }}
        >
          <div style={{ display: "grid", gap: 2 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <strong>{tool.name}</strong>
              <Tag tone={tool.available ? "success" : "warning"}>
                {originLabel(tool.origin)}
              </Tag>
              {tool.license ? <Tag tone="neutral">{tool.license}</Tag> : null}
            </div>
            <span style={{ fontSize: 12, opacity: 0.85 }}>
              {tool.version ?? (tool.expectedVersion ? `Versão esperada: ${tool.expectedVersion}` : "Não detectada")}
              {tool.path ? ` · ${tool.path}` : ""}
            </span>
          </div>
          {tool.installable ? (
            <Button
              tone={tool.available ? "default" : "accent"}
              disabled={busyTool !== null}
              onClick={() => void handleInstall(tool.name)}
            >
              {busyTool === tool.name
                ? "Instalando…"
                : tool.available
                  ? "Reparar"
                  : "Instalar / Recuperar"}
            </Button>
          ) : null}
        </div>
      ))}
    </div>
  );
}
