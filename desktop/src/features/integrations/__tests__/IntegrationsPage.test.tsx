import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { IntegrationsPage } from "../IntegrationsPage";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/integrations"]}>
      <DialogProvider>
        <IntegrationsPage />
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("IntegrationsPage", () => {
  it("renderiza cabeçalho e as três integrações opcionais", () => {
    renderPage();

    expect(screen.getByRole("heading", { level: 1, name: "Outras integrações" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Conexões opcionais" })).toBeInTheDocument();
    expect(screen.getByText("RetroArch")).toBeInTheDocument();
    expect(screen.getByText("WebDAV")).toBeInTheDocument();
    expect(screen.getByText("Android")).toBeInTheDocument();
    expect(screen.getByText("✓ Configurado")).toBeInTheDocument();
    expect(screen.getByText("○ Desligado")).toBeInTheDocument();
    expect(screen.getByText("✓ Dispositivo conhecido")).toBeInTheDocument();
  });

  it("aponta links de consulta para /games e /settings", () => {
    renderPage();

    const links = screen.getAllByRole("link", { name: "Consultar" });
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", "/games");
    expect(links[1]).toHaveAttribute("href", "/settings");
  });

  it("abre diálogo WebDAV (2:3043) ao clicar em Configurar e fecha com Escape", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole("button", { name: "Configurar" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAttribute("data-dialog-id", "2:3043");

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
