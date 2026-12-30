import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BackendProvider } from "../../../app/providers/BackendContext";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { UninstallGameSheet } from "../UninstallGameSheet";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

function renderSheet(props: {
  open?: boolean;
  gameName?: string;
  appId?: string | null;
  onClose?: () => void;
  onUninstalled?: (res: unknown) => void;
  onDeleteFromServer?: () => void;
  onOpenPcSync?: () => void;
}) {
  return render(
    <BackendProvider>
      <DialogProvider>
        <UninstallGameSheet
          open={props.open ?? true}
          gameName={props.gameName ?? "Hades"}
          appId={props.appId ?? "1145360"}
          onClose={props.onClose ?? vi.fn()}
          onUninstalled={props.onUninstalled ?? vi.fn()}
          onDeleteFromServer={props.onDeleteFromServer}
          onOpenPcSync={props.onOpenPcSync}
        />
      </DialogProvider>
    </BackendProvider>,
  );
}

describe("UninstallGameSheet (Desktop v3 Apple HIG)", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    invokeMock.mockReset();
    invokeMock.mockImplementation(async (cmd: string) => {
      switch (cmd) {
        case "app_get_status":
          return {
            appVersion: "0.1.0",
            dataDir: "/tmp/data",
            logPath: "/tmp/data/logs/memcard.log",
            dbPath: "/tmp/data/memcard.db",
            keyring: { available: true, backend: "secret-service", message: "Cofre pronto." },
            server: null,
            hasCachedOverview: false,
            pcAgentInstalled: true,
            srmDetected: false,
            retroarchDetected: false,
            webdavConfigured: false,
          };
        case "settings_get":
          return { theme: "dark", compact: false, allowInsecureLocalHttp: false };
        case "automations_list":
          return [];
        case "game_inspect_uninstall":
          return {
            gameName: "Hades",
            folderPath: "pc-games/Hades",
            folderExists: true,
            folderSizeBytes: 15_000_000_000,
            appId: "1145360",
            hasSteamShortcut: true,
            hasDesktopLauncher: true,
            prefixPath: "/home/user/MemCardLibrary/prefixes/Hades",
            prefixSizeBytes: 420_000_000,
            inPcConfig: true,
            steamRunning: true,
          };
        case "game_uninstall_from_pc":
          return {
            gameName: "Hades",
            folderDeleted: true,
            bytesFreed: 15_000_000_000,
            shortcutsRemoved: 1,
            desktopLaunchersRemoved: 1,
            prefixQuarantined: true,
            pcConfigRemoved: true,
            warnings: [],
          };
        default:
          return null;
      }
    });
  });

  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  });

  it("inspects game, shows green saves-preserved callout, checklist, Steam option, and submits game_uninstall_from_pc", async () => {
    const user = userEvent.setup();
    const onUninstalled = vi.fn();
    renderSheet({ onUninstalled });

    expect(
      await screen.findByRole("dialog", { name: "Desinstalar Hades deste PC" }),
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("game_inspect_uninstall", {
        gameName: "Hades",
        appId: "1145360",
      });
    });

    expect(
      screen.getByText("Seus saves no servidor não serão apagados."),
    ).toBeInTheDocument();

    expect(await screen.findByText("Apagar pasta do jogo")).toBeInTheDocument();
    expect(screen.getByText(/pc-games\/Hades/)).toBeInTheDocument();
    expect(screen.getByText("Remover atalho Non-Steam da Steam")).toBeInTheDocument();
    expect(screen.getByText("Remover atalhos .desktop gerenciados")).toBeInTheDocument();
    expect(screen.getByText("Mover prefixo Proton para quarentena")).toBeInTheDocument();
    expect(screen.getByText("Remover do monitoramento local")).toBeInTheDocument();

    const closeSteamCheckbox = screen.getByLabelText(
      /Fechar a Steam automaticamente para remover o atalho agora/,
    );
    expect(closeSteamCheckbox).toBeChecked();

    await user.click(screen.getByLabelText(/Remover do monitoramento local/));

    const confirmBtn = screen.getByRole("button", { name: "Desinstalar deste PC" });
    await user.click(confirmBtn);

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith("game_uninstall_from_pc", {
        input: {
          gameName: "Hades",
          appId: "1145360",
          deleteGameFolder: true,
          removeSteamShortcut: true,
          removeDesktopLaunchers: true,
          quarantinePrefix: true,
          removeFromPcConfig: true,
          closeSteamFirst: true,
        },
      });
    });

    expect(onUninstalled).toHaveBeenCalledWith(
      expect.objectContaining({
        gameName: "Hades",
        folderDeleted: true,
        shortcutsRemoved: 1,
      }),
    );
  });

  it("shows clear empty-local state with server delete and PcSync actions when no local traces exist", async () => {
    const prevImpl = invokeMock.getMockImplementation();
    invokeMock.mockImplementation(async (cmd: string, args?: unknown) => {
      if (cmd === "game_inspect_uninstall") {
        return {
          gameName: "Stardew Valley",
          folderPath: null,
          folderExists: false,
          folderSizeBytes: 0,
          appId: null,
          hasSteamShortcut: false,
          hasDesktopLauncher: false,
          prefixPath: null,
          prefixSizeBytes: null,
          inPcConfig: false,
          steamRunning: false,
        };
      }
      return prevImpl?.(cmd, args);
    });

    const user = userEvent.setup();
    const onDeleteFromServer = vi.fn();
    const onOpenPcSync = vi.fn();
    renderSheet({
      gameName: "Stardew Valley",
      appId: null,
      onDeleteFromServer,
      onOpenPcSync,
    });

    expect(
      await screen.findByText("Nenhum arquivo ou atalho local encontrado neste PC"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/seus saves continuam guardados no servidor MemCard/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Desinstalar deste PC" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Verificar em Este PC" }));
    expect(onOpenPcSync).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Apagar saves do servidor…" }));
    expect(onDeleteFromServer).toHaveBeenCalledTimes(1);
  });
});
