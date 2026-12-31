import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { tauriClient } from "../../../services/tauriClient";
import { LinkSaveSet } from "../components/LinkSaveSet";

vi.mock("../../../services/tauriClient", () => ({
  tauriClient: { listSaveSets: vi.fn().mockResolvedValue([]), linkSaveSet: vi.fn() },
}));

describe("Vincular pasta", () => {
  it("exige identificadores válidos, caminho revisado e confirmação", async () => {
    const user = userEvent.setup();
    const props = { game: "Demo", agent: "pc" as const, gameId: 17, root: "/examples/demo" };
    render(<LinkSaveSet {...props} />);
    await user.click(screen.getByText(/Vincular progresso/));
    const button = screen.getByRole("button", { name: "Vincular pasta…" });
    await waitFor(() => expect(button).toBeEnabled());
    const player = screen.getByLabelText("Jogador");
    await user.clear(player);
    await user.type(player, "../outra");
    expect(button).toBeDisabled();
    await user.clear(player);
    await user.type(player, "alex");
    await user.click(button);
    expect(tauriClient.linkSaveSet).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Vincular pasta" }));
    expect(tauriClient.linkSaveSet).toHaveBeenCalledWith({
      ...props, player: "alex", profile: "default", format: "raw-v1",
    });
    expect(await screen.findByText(/Vinculado a alex/)).toBeVisible();
  });
  it("confirma todas as pastas na ordem apresentada", async () => {
    const user = userEvent.setup();
    const props = { game: "Multi", agent: "pc" as const, gameId: 18, root: "/demo/b", extraRoots: ["/demo/a"] };
    render(<LinkSaveSet {...props} />);
    await user.click(screen.getByText(/Vincular progresso/));
    expect(screen.getAllByRole("listitem").map((node) => node.textContent)).toEqual(["/demo/b", "/demo/a"]);
    await user.click(screen.getByRole("button", { name: "Vincular pastas…" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("/demo/b · /demo/a");
    await user.click(screen.getByRole("button", { name: "Vincular pastas" }));
    expect(tauriClient.linkSaveSet).toHaveBeenCalledWith({
      ...props, player: "default", profile: "default", format: "raw-v1",
    });
  });
});
