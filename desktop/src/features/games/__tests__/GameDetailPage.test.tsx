import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { GameDetailPage } from "../GameDetailPage";

function renderDetail(slug: string, readOnly = false) {
  return render(
    <MemoryRouter initialEntries={[`/games/${slug}`]}>
      <DialogProvider>
        <Routes>
          <Route path="/games" element={<div>Catálogo</div>} />
          <Route path="/games/:slug" element={<GameDetailPage readOnly={readOnly} />} />
        </Routes>
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("GameDetailPage", () => {
  test("renders Hollow Knight detail with Slot 1 and pin triggers", () => {
    renderDetail("hollow-knight");

    expect(screen.getByRole("heading", { name: "Hollow Knight" })).toBeInTheDocument();
    expect(screen.getByText("24 versões catalogadas")).toBeInTheDocument();
    expect(screen.getByText(/Slot 1/)).toBeInTheDocument();
    expect(screen.getByText("Palácio Branco · antes do chefe")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "◇ Fixar" })).toHaveLength(2);
    expect(screen.getByText("◆ Fixada")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← Voltar aos jogos" })).toHaveAttribute("href", "/games");
  });

  test("renders Celeste detail", () => {
    renderDetail("celeste");

    expect(screen.getByRole("heading", { name: "Celeste" })).toBeInTheDocument();
    expect(screen.getByText("16 versões catalogadas")).toBeInTheDocument();
    expect(screen.getByText("Capítulo 7 · antes do último trecho")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "◇ Fixar" })).not.toBeInTheDocument();
  });

  test("renders Zelda: Ocarina of Time detail", () => {
    renderDetail("zelda-ocarina-of-time");

    expect(screen.getByRole("heading", { name: "Zelda: Ocarina of Time" })).toBeInTheDocument();
    expect(screen.getByText("12 versões catalogadas")).toBeInTheDocument();
    expect(screen.getByText("Templo da Floresta · entrada")).toBeInTheDocument();
  });

  test("renders Stardew Valley detail", () => {
    renderDetail("stardew-valley");

    expect(screen.getByRole("heading", { name: "Stardew Valley" })).toBeInTheDocument();
    expect(screen.getByText("32 versões catalogadas")).toBeInTheDocument();
    expect(screen.getByText("Fazenda Ipê · outono, dia 14")).toBeInTheDocument();
  });

  test("renders graceful not-found state for unknown slug", () => {
    renderDetail("jogo-desconhecido");

    expect(screen.getByRole("heading", { name: "Jogo não encontrado" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← Voltar aos jogos" })).toHaveAttribute("href", "/games");
    expect(screen.getByText(/jogo-desconhecido/)).toBeInTheDocument();
  });

  test("opens pin dialog 2:2995 by default and 2:3223 in read-only mode", async () => {
    const user = userEvent.setup();
    const { unmount } = renderDetail("hollow-knight", false);

    await user.click(screen.getAllByRole("button", { name: "◇ Fixar" })[0]);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2995");
    unmount();

    renderDetail("hollow-knight", true);
    await user.click(screen.getAllByRole("button", { name: "◇ Fixar" })[0]);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3223");
  });
});
