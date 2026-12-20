import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { StoragePage } from "../StoragePage";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/storage"]}>
      <DialogProvider>
        <StoragePage />
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("StoragePage", () => {
  it("renderiza fila de tarefas, retenção de versões e tipos de dados", () => {
    renderPage();

    expect(
      screen.getByRole("heading", { level: 1, name: "Armazenamento e tarefas" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Fila de tarefas" })).toBeInTheDocument();
    expect(screen.getByText("Snapshot do catálogo")).toBeInTheDocument();
    expect(screen.getByText("◌ Em execução · 64%")).toBeInTheDocument();
    expect(screen.getByText("✓ Concluída")).toBeInTheDocument();
    expect(screen.getByText("× Erro")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "64");

    expect(
      screen.getByRole("heading", { level: 2, name: "Retenção de versões" }),
    ).toBeInTheDocument();
    expect(screen.getByText("3,2 GB")).toBeInTheDocument();

    expect(
      screen.getByRole("heading", { level: 2, name: "O que ocupa espaço" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Save ativo/)).toBeInTheDocument();
    expect(screen.getByText(/Cache local do agente/)).toBeInTheDocument();
  });

  it("abre diálogo Simular retenção (2:3281) e fecha com Escape", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole("button", { name: "Simular retenção" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3281");

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("abre diálogo Revisar limpeza (2:2975) e fecha com Escape", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole("button", { name: "Revisar limpeza" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2975");

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
