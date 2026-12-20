import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { SettingsPage } from "../SettingsPage";

function renderPage(variant?: "default" | "read-only") {
  const initialPath = variant === "read-only" ? "/settings/read-only" : "/settings";
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <DialogProvider>
        <SettingsPage variant={variant} />
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("SettingsPage", () => {
  it("renderiza variante default (Administrador) com tokens, dispositivos e histórico", () => {
    renderPage("default");

    expect(
      screen.getByRole("heading", { level: 1, name: "Configurações e segurança" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 2, name: "Rafa Lima · Administrador" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver como somente leitura" })).toHaveAttribute(
      "href",
      "/settings/read-only",
    );
    expect(screen.getByText("Agente Aurora")).toBeInTheDocument();
    expect(screen.getByText("Leitura do tablet")).toBeInTheDocument();
    expect(screen.getByText("✓ Aurora · PC Linux")).toBeInTheDocument();
    expect(screen.getByText("Sincronizou Hollow Knight")).toBeInTheDocument();
  });

  it("abre diálogos 2:3011 e 2:3027 na variante default e fecha com Escape", async () => {
    const user = userEvent.setup();
    renderPage("default");

    const revokeButtons = screen.getAllByRole("button", { name: /Revogar/ });
    expect(revokeButtons).toHaveLength(2);

    await user.click(revokeButtons[0]);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3011");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await user.click(revokeButtons[1]);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3011");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Revisar preferências" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3027");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renderiza variante read-only com aviso e link de retorno para Administrador", () => {
    renderPage("read-only");

    expect(screen.getByRole("alert")).toHaveTextContent("Ações administrativas desabilitadas");
    expect(
      screen.getByRole("heading", { level: 2, name: "Rafa Lima · Somente leitura" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Voltar à visão de Administrador" })).toHaveAttribute(
      "href",
      "/settings",
    );
  });

  it("abre diálogo de restrição 2:3223 em todas as ações administrativas no modo read-only", async () => {
    const user = userEvent.setup();
    renderPage("read-only");

    const revokeButtons = screen.getAllByRole("button", { name: /Revogar/ });
    expect(revokeButtons).toHaveLength(2);

    for (const button of revokeButtons) {
      await user.click(button);
      expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3223");
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    }

    await user.click(
      screen.getByRole("button", { name: "Revisar preferências (requer Administrador)" }),
    );
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3223");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
