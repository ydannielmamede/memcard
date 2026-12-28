import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BackendProvider, useBackend } from "../BackendContext";
import { DialogProvider } from "../Dialogs";
import { AutomationCard } from "../../../features/pc-sync/components/AutomationCard";
import { Topbar } from "../../../layouts/Topbar";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

function StatusProbe() {
  const { isTauri, ready, automations, connectionState, overview } = useBackend();
  return (
    <div>
      <span data-testid="mode">{isTauri ? "tauri" : "demo"}</span>
      <span data-testid="ready">{String(ready)}</span>
      <span data-testid="count">{automations.length}</span>
      <span data-testid="conn">{connectionState}</span>
      <span data-testid="games-count">{overview?.gamesCount ?? "-"}</span>
    </div>
  );
}

describe("BackendContext", () => {
  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    invokeMock.mockReset();
  });

  it("falls back safely to demo mode outside Tauri runtime", () => {
    render(
      <BackendProvider>
        <StatusProbe />
      </BackendProvider>,
    );
    expect(screen.getByTestId("mode")).toHaveTextContent("demo");
    expect(screen.getByTestId("ready")).toHaveTextContent("true");
    expect(screen.getByTestId("count")).toHaveTextContent("3");
  });

  it("updates AutomationCard state when confirming activation dialog", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <BackendProvider>
          <DialogProvider>
            <AutomationCard />
          </DialogProvider>
        </BackendProvider>
      </MemoryRouter>,
    );

    const toggle = screen.getByRole("button", { name: "Monitoramento de saves: Desligado" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");

    await user.click(toggle);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3059");
    await user.click(screen.getByRole("button", { name: "Aplicar" }));
    await user.click(screen.getByRole("button", { name: "Fechar" }));

    expect(
      screen.getByRole("button", { name: "Monitoramento de saves: Ligado" }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  it("revalidates live on boot with SWR cache hydration and no false offline", async () => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    invokeMock.mockImplementation(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "app_get_status") {
        return {
          appVersion: "0.4.0",
          dataDir: "/tmp/d",
          logPath: "/tmp/d/l",
          dbPath: "/tmp/d/db",
          keyring: { available: true, backend: "secret-service", message: "OK" },
          server: {
            baseUrl: "https://memcard.home.arpa",
            credentialRef: "memcard-server-token",
            allowInsecureLocalHttp: false,
            apiVersion: "memcard-v1",
            userName: "Admin",
            userRole: "admin",
            scopes: ["admin"],
            allowRestore: true,
            status: "connected",
          },
          hasCachedOverview: true,
          pcAgentInstalled: true,
          srmDetected: false,
          retroarchDetected: false,
          webdavConfigured: true,
        };
      }
      if (cmd === "settings_get") return { theme: "dark", compact: false, allowInsecureLocalHttp: false };
      if (cmd === "automations_list") return [];
      if (cmd === "pc_agent_status") return { installed: true, games: [], wrappedCount: 0 };
      if (cmd === "switch_agent_status") return null;
      if (cmd === "srm_detect") return { steamRoots: [], srmUserDataDirs: [], srmConfigExists: false, srmRunning: false, shortcutsFiles: [] };
      if (cmd === "webdav_get_profile") return null;
      if (cmd === "operations_list") return [];
      if (cmd === "server_fetch_me") {
        return { apiVersion: "memcard-v1", authType: "token", userName: "Admin", userRole: "admin", scopes: ["admin"], allowRestore: true, tokenPrefix: "mc_" };
      }
      if (cmd === "server_get_overview") {
        if (args?.cacheOnly) {
          return { gamesCount: 5, versionsCount: 10, openConflicts: 0, savesBytes: 1024, fromCache: true, fetchedAt: "2026-12-26T10:00:00Z" };
        }
        return { gamesCount: 12, versionsCount: 40, openConflicts: 0, savesBytes: 4096, fromCache: false, fetchedAt: "2026-12-26T12:00:00Z" };
      }
      return null;
    });

    render(
      <BackendProvider>
        <StatusProbe />
      </BackendProvider>,
    );

    await waitFor(() => expect(screen.getByTestId("conn")).toHaveTextContent("connected"));
    expect(screen.getByTestId("games-count")).toHaveTextContent("12");
    expect(invokeMock).toHaveBeenCalledWith("server_get_overview", { forceRefresh: true });
  });

  it("classifies KEYRING_UNAVAILABLE as keyring_locked and retries from Topbar popover", async () => {
    const user = userEvent.setup();
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    let locked = true;
    invokeMock.mockImplementation(async (cmd: string) => {
      if (cmd === "app_get_status") {
        return {
          appVersion: "0.4.0",
          dataDir: "/tmp/d",
          logPath: "/tmp/d/l",
          dbPath: "/tmp/d/db",
          keyring: { available: !locked, backend: "secret-service", message: "Locked" },
          server: {
            baseUrl: "https://memcard.home.arpa",
            credentialRef: "memcard-server-token",
            allowInsecureLocalHttp: false,
            apiVersion: "memcard-v1",
            userName: "Admin",
            userRole: "admin",
            scopes: ["admin"],
            allowRestore: true,
            status: "connected",
          },
          hasCachedOverview: false,
          pcAgentInstalled: true,
          srmDetected: false,
          retroarchDetected: false,
          webdavConfigured: true,
        };
      }
      if (cmd === "settings_get") return { theme: "dark", compact: false, allowInsecureLocalHttp: false };
      if (cmd === "automations_list") return [];
      if (cmd === "pc_agent_status") return { installed: true, games: [], wrappedCount: 0 };
      if (cmd === "switch_agent_status") return null;
      if (cmd === "srm_detect") return { steamRoots: [], srmUserDataDirs: [], srmConfigExists: false, srmRunning: false, shortcutsFiles: [] };
      if (cmd === "webdav_get_profile") return null;
      if (cmd === "operations_list") return [];
      if (cmd === "server_fetch_me") {
        if (locked) {
          throw { code: "KEYRING_UNAVAILABLE", message: "Chaveiro bloqueado.", retryable: false, details: null };
        }
        return { apiVersion: "memcard-v1", authType: "token", userName: "Admin", userRole: "admin", scopes: ["admin"], allowRestore: true, tokenPrefix: "mc_" };
      }
      if (cmd === "server_get_overview") {
        if (locked) {
          throw { code: "KEYRING_UNAVAILABLE", message: "Chaveiro bloqueado.", retryable: false, details: null };
        }
        return { gamesCount: 8, versionsCount: 15, openConflicts: 0, savesBytes: 2048, fromCache: false, fetchedAt: "2026-12-26T12:05:00Z" };
      }
      return null;
    });

    render(
      <MemoryRouter>
        <BackendProvider>
          <Topbar session="connected" />
          <StatusProbe />
        </BackendProvider>
      </MemoryRouter>,
    );

    await waitFor(() => expect(screen.getByTestId("conn")).toHaveTextContent("keyring_locked"));
    expect(screen.getByRole("button", { name: /Cofre bloqueado/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Cofre bloqueado/ }));
    expect(screen.getByRole("dialog", { name: "Estado da conexão" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Configurações de conexão" })).toHaveAttribute("href", "/integrations");

    locked = false;
    await user.click(screen.getByRole("button", { name: "Tentar agora" }));
    await waitFor(() => expect(screen.getByTestId("conn")).toHaveTextContent("connected"));
  });
});
