import { describe, expect, it, vi } from "vitest";

vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn(async () => () => {}),
}));

import { invoke } from "@tauri-apps/api/core";
import {
  isTauriRuntime,
  mapErrorCodeToDialogId,
  normalizeCommandError,
  tauriClient,
} from "../tauriClient";

describe("tauriClient", () => {
  it("reports non-Tauri runtime inside jsdom tests", () => {
    expect(isTauriRuntime()).toBe(false);
  });

  it("maps backend error codes to exact Figma feedback dialog IDs", () => {
    expect(mapErrorCodeToDialogId("AUTH_INVALID_TOKEN")).toBe("2:3183");
    expect(mapErrorCodeToDialogId("SERVER_INCOMPATIBLE")).toBe("2:3191");
    expect(mapErrorCodeToDialogId("TLS_REQUIRED")).toBe("2:3199");
    expect(mapErrorCodeToDialogId("KEYRING_UNAVAILABLE")).toBe("2:3215");
    expect(mapErrorCodeToDialogId("SRM_RUNNING")).toBe("2:3263");
    expect(mapErrorCodeToDialogId("AGENT_NOT_INSTALLED")).toBe("2:3247");
    expect(mapErrorCodeToDialogId("AUTH_EXPIRED")).toBe("2:3239");
    expect(mapErrorCodeToDialogId("SERVER_WRITE_API_UNAVAILABLE")).toBeNull();
  });

  it("normalizes structured and unknown IPC errors safely", () => {
    const structured = normalizeCommandError({
      code: "RATE_LIMITED",
      message: "Muitas requisições.",
      retryable: true,
      details: "Tente novamente após 10s.",
    });
    expect(structured.code).toBe("RATE_LIMITED");
    expect(structured.retryable).toBe(true);

    const unknown = normalizeCommandError(new Error("boom"));
    expect(unknown.code).toBe("UNEXPECTED_ERROR");
    expect(unknown.message).toBe("boom");
  });

  it("passes typed arguments to invoke and normalizes thrown CommandErrorDto", async () => {
    const mockInvoke = vi.mocked(invoke);
    mockInvoke.mockResolvedValueOnce({ key: "save_monitoring", label: "Monitoramento", enabled: true, updatedAt: "" });
    const res = await tauriClient.setAutomation("save_monitoring", true);
    expect(mockInvoke).toHaveBeenCalledWith("automation_set", {
      key: "save_monitoring",
      enabled: true,
    });
    expect(res.enabled).toBe(true);

    mockInvoke.mockRejectedValueOnce({
      code: "SERVER_WRITE_API_UNAVAILABLE",
      message: "Use o painel web.",
      retryable: false,
      details: null,
    });
    await expect(tauriClient.notifyWriteApiUnavailable("pin")).rejects.toMatchObject({
      code: "SERVER_WRITE_API_UNAVAILABLE",
    });
  });
});
