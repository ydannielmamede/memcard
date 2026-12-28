import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { GamesPage } from "../GamesPage";

function renderGames(initialPath: string, variant?: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <DialogProvider>
        <Routes>
          <Route path="/games" element={<GamesPage variant={variant ?? "cards"} />} />
          <Route path="/games/table" element={<GamesPage variant="table" />} />
          <Route path="/games/platform-pc" element={<GamesPage variant="platform-pc" />} />
          <Route path="/games/favorites" element={<GamesPage variant="favorites" />} />
          <Route path="/games/today" element={<GamesPage variant="today" />} />
          <Route path="/games/:slug" element={<div>Detalhe</div>} />
        </Routes>
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("GamesPage", () => {
  test("renders default cards variant with all 4 games and notice", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    expect(screen.getByRole("heading", { name: "Jogos" })).toBeInTheDocument();
    expect(screen.getByText(/4 jogos catalogados/)).toBeInTheDocument();
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("Zelda: Ocarina of Time")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Sobre a biblioteca" }));
    expect(screen.getByRole("dialog", { name: "A biblioteca não executa jogos" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "☷ Tabela" })).toHaveAttribute("href", "/games/table");
  });

  test("renders table variant with columns and 4 game links", () => {
    renderGames("/games/table", "table");

    expect(screen.getByText("JOGO")).toBeInTheDocument();
    expect(screen.getByText("PLATAFORMA")).toBeInTheDocument();
    expect(screen.getByText("VERSÕES")).toBeInTheDocument();
    expect(screen.getByText("ÚLTIMA ATIVIDADE")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Hollow Knight/ })).toHaveAttribute(
      "href",
      "/games/hollow-knight",
    );
    expect(screen.getByRole("link", { name: "▦ Grade" })).toHaveAttribute("href", "/games");
    expect(screen.queryByText(/A biblioteca não executa jogos/)).not.toBeInTheDocument();
  });

  test("renders platform-pc variant with 3 PC games and active filter pill", () => {
    renderGames("/games/platform-pc", "platform-pc");

    expect(screen.getByText(/3 jogos na plataforma PC/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "✓ PC" })).toHaveAttribute("href", "/games");
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.queryByText("Zelda: Ocarina of Time")).not.toBeInTheDocument();
  });

  test("renders favorites variant with 2 favorite games", () => {
    renderGames("/games/favorites", "favorites");

    expect(screen.getByText(/2 jogos marcados como favoritos/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "★ Favoritos" })).toHaveAttribute("href", "/games");
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.queryByText("Celeste")).not.toBeInTheDocument();
    expect(screen.queryByText("Zelda: Ocarina of Time")).not.toBeInTheDocument();
  });

  test("renders today variant with 3 games updated today", () => {
    renderGames("/games/today", "today");

    expect(screen.getByText(/3 jogos com atividade hoje/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "✓ Hoje" })).toHaveAttribute("href", "/games");
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.queryByText("Zelda: Ocarina of Time")).not.toBeInTheDocument();
  });

  test("filters catalog locally with search input and shows empty state", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    const input = screen.getByRole("searchbox", { name: "Buscar jogo" });
    await user.type(input, "zelda");

    expect(screen.getByText("Zelda: Ocarina of Time")).toBeInTheDocument();
    expect(screen.queryByText("Hollow Knight")).not.toBeInTheDocument();
    expect(screen.getByText(/1 jogo encontrado/)).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, "inexistente");
    expect(screen.getByText("Nenhum jogo encontrado")).toBeInTheDocument();
  });

  test("navigates between cards and table views", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    await user.click(screen.getByRole("link", { name: "☷ Tabela" }));
    expect(screen.getByText("PLATAFORMA")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "▦ Grade" }));
    expect(screen.getByText(/4 jogos catalogados/)).toBeInTheDocument();
  });

  test("opens expected Figma dialog IDs from toolbar triggers", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    await user.click(screen.getByRole("button", { name: "Abrir busca avançada" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3313");
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Plataformas ▾" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3289");
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "☆ Favoritos" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3297");
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Atividade ▾" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3305");
  });
});
