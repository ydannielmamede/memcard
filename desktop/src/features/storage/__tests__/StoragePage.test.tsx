import { render, screen, within } from "@testing-library/react";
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
      screen.getByRole("heading", { level: 1, name: "Armazenamento" }),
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

  it("renderiza bibliotecas online, offline e degradada com badges e alerta de pouco espaço", () => {
    renderPage();

    expect(
      screen.getByRole("heading", { level: 2, name: "Bibliotecas Locais (Discos)" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Biblioteca SSD Sistema" })).toBeInTheDocument();
    expect(screen.getByText("/home/MemCardLibrary/heroic/")).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Biblioteca HD 500GB" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Biblioteca HD Externo" })).toBeInTheDocument();
    expect(
      screen.getByRole("article", { name: "Biblioteca Disco Secundário" }),
    ).toBeInTheDocument();

    expect(screen.getAllByText("Ativo").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Pouco espaço")).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
    expect(screen.getByText("Degradada")).toBeInTheDocument();
    expect(screen.getAllByText(/SSD/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/HDD/).length).toBeGreaterThanOrEqual(1);
  });

  it("abre diálogo Adicionar disco, detecta biblioteca existente e bloqueia prefixos em NTFS sem confirmação", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole("button", { name: "+ Adicionar disco" }));
    const dialog = screen.getByRole("dialog", {
      name: "Adicionar disco ou pasta como biblioteca",
    });
    expect(dialog).toBeInTheDocument();

    // Seleciona disco HDD com biblioteca existente (adoção).
    await user.click(within(dialog).getByRole("radio", { name: /\/mnt\/hd500/i }));
    expect(within(dialog).getByRole("button", { name: "Adotar biblioteca" })).toBeInTheDocument();

    // Seleciona disco removível NTFS: prefixos é desmarcado e exige confirmação explícita se marcado.
    await user.click(within(dialog).getByRole("radio", { name: /USB_NTFS/i }));
    const prefixesCheckbox = within(dialog).getByRole("checkbox", { name: /prefixes\//i });
    expect(prefixesCheckbox).not.toBeChecked();

    await user.click(prefixesCheckbox);
    const submitBtn = within(dialog).getByRole("button", { name: "Criar biblioteca" });
    expect(submitBtn).toBeDisabled();

    await user.click(
      within(dialog).getByRole("checkbox", {
        name: /Confirmo que desejo habilitar prefixos mesmo em ntfs3/i,
      }),
    );
    expect(submitBtn).not.toBeDisabled();

    await user.click(submitBtn);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("confirma desvinculação avisando que nenhum arquivo é apagado do disco", async () => {
    const user = userEvent.setup();
    renderPage();

    const card = screen.getByRole("article", { name: "Biblioteca HD 500GB" });
    await user.click(within(card).getByRole("button", { name: "Mais ações para HD 500GB" }));
    await user.click(screen.getByRole("menuitem", { name: /Desvincular disco/i }));
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText(/nenhum arquivo.*apagado/i)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Desvincular disco" }));
    expect(screen.queryByRole("article", { name: "Biblioteca HD 500GB" })).not.toBeInTheDocument();
  });

  it("executa scan rápido nível-1 sob demanda na biblioteca", async () => {
    const user = userEvent.setup();
    renderPage();

    const card = screen.getByRole("article", { name: "Biblioteca SSD Sistema" });
    await user.click(within(card).getByRole("button", { name: "Escanear" }));
    expect(within(card).getByText(/Scan rápido \(\d+ ms\)/i)).toBeInTheDocument();
    expect(within(card).getByText(/2 jogos Windows/i)).toBeInTheDocument();
    expect(within(card).getByText(/1 pasta do Heroic/i)).toBeInTheDocument();
  });

  it("exibe ação para gerenciar ambientes na biblioteca POSIX online", async () => {
    const user = userEvent.setup();
    renderPage();

    const card = screen.getByRole("article", { name: "Biblioteca SSD Sistema" });
    await user.click(within(card).getByRole("button", { name: "Mais ações para SSD Sistema" }));
    expect(screen.getByRole("menuitem", { name: "Gerenciar ambientes" })).toBeInTheDocument();
  });

  it("detecta pastas legadas em modo somente leitura e exibe destino sugerido", async () => {
    const user = userEvent.setup();
    renderPage();

    expect(
      screen.getByText(/Somente leitura: nenhum arquivo é movido ou apagado automaticamente/i),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Detectar pastas antigas" }));
    expect(screen.getByText("/home/usuario/hydra-games")).toBeInTheDocument();
    expect(screen.getByText("/home/MemCardLibrary/pc-games")).toBeInTheDocument();
    expect(screen.getByText("/mnt/hd500/recomps")).toBeInTheDocument();
    expect(screen.getByText("/home/MemCardLibrary/recomps")).toBeInTheDocument();
  });
});
