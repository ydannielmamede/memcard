import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { PcAgentStatusDto, PcConfiguredGameDto } from "../../../services/types";
import { tauriClient } from "../../../services/tauriClient";
import { ShortcutSetup } from "../components/ShortcutSetup";

vi.mock("../../../services/tauriClient", () => ({ tauriClient: { enableReviewedShortcut: vi.fn() } }));

function game(name: string, fields: Partial<PcConfiguredGameDto> = {}): PcConfiguredGameDto {
  return { name, enabled: true, path: "/saves/" + name, wrapped: false,
    accessible: true, launcher: "desktop", ...fields };
}
function agent(...games: PcConfiguredGameDto[]): PcAgentStatusDto {
  return { games, installed: true, configPath: "", configExists: true,
    binaryPath: null, stateDir: "", message: "" };
}

describe("Ativação de atalhos", () => {
  it("protege jogos manuais e separa falta de acesso e revisão de nuvem", async () => {
    const user = userEvent.setup();
    const first = game("Um");
    const second = game("Dois", { launcher: "steam", isNonSteam: true });
    const third = game("Três");
    const current = agent(first, second, third, game("Manual", { autoSyncDisabled: true }),
      game("Nuvem", { launcher: "steam" }), game("Bloqueado", { accessible: false }));
    const refresh = vi.fn().mockResolvedValue(agent({ ...first, wrapped: true },
      { ...second, wrapperState: "pending_steam_close" }, third));
    vi.mocked(tauriClient.enableReviewedShortcut).mockResolvedValue({ status: "completed" } as never);
    render(<ShortcutSetup agent={current} refresh={refresh} />);
    await user.click(screen.getByText(/Sincronizar ao abrir/));
    expect(screen.queryByText("Manual")).toBeNull();
    expect(screen.getByText(/acesso à pasta de Bloqueado/)).toBeVisible();
    expect(screen.getByText(/individualmente .* Nuvem/)).toBeVisible();
    await user.click(screen.getByLabelText("Selecionar todos"));
    const button = screen.getByRole("button", { name: /Ativar nos selecionados/ });
    expect(button).toBeDisabled();
    await user.click(screen.getByLabelText(/Conferi/));
    await user.click(screen.getByLabelText("Três"));
    expect(button).toBeDisabled();
    await user.click(screen.getByLabelText(/Conferi/));
    await user.click(button);
    expect(await screen.findByText(/Um · Atalho ativo/)).toBeVisible();
    expect(screen.getByText(/Dois · Feche a Steam/)).toBeVisible();
    expect(tauriClient.enableReviewedShortcut).toHaveBeenCalledTimes(2);
  });

  it("não apresenta atalhos ativos ou alterações pendentes para nova ativação", () => {
    const { container } = render(<ShortcutSetup agent={agent(
      game("Ativo", { wrapped: true }), game("Fila", { wrapperState: "pending_disable" })
    )} refresh={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
  it("explica a pausa do Heroic sem oferecer uma segunda sincronização", async () => {
    render(<ShortcutSetup agent={agent(
      game("Epic", { wrapperState: "heroic_cloud", preRegistered: true }),
      game("GOG", { wrapperState: "heroic_uninstalled" })
    )} refresh={vi.fn()} />);
    await userEvent.setup().click(screen.getByText(/Sincronizar ao abrir/));
    expect(screen.getByText(/Epic · A nuvem da loja/)).toBeVisible();
    expect(screen.getByText(/GOG · Jogo desinstalado/)).toBeVisible();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});
