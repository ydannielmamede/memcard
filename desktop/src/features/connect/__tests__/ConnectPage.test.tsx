import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { ConnectPage } from "../ConnectPage";

function renderConnectRoute(initialEntry = "/connect") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <DialogProvider>
        <Routes>
          <Route path="/connect" element={<ConnectPage variant="default" />} />
          <Route path="/connect/connected" element={<ConnectPage variant="connected" />} />
          <Route path="/connect/connecting" element={<ConnectPage variant="connecting" />} />
          <Route path="/overview" element={<div>Visão geral mock</div>} />
        </Routes>
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("ConnectPage", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders default state with editable fields, diagnostic prompt, and secret storage panel", async () => {
    const user = userEvent.setup();
    renderConnectRoute("/connect");

    expect(screen.getByText("ACESSO AO SERVIDOR")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Conectar ao MemCard" })).toBeInTheDocument();
    expect(
      screen.getByText("○ Nenhum teste executado. Use Testar conexão para verificar o acesso."),
    ).toBeInTheDocument();
    expect(screen.getByText("✓ Cofre do sistema encontrado")).toBeInTheDocument();

    const urlInput = screen.getByLabelText("URL do servidor");
    expect(urlInput).toHaveValue("https://memcard.home.arpa");
    await user.clear(urlInput);
    await user.type(urlInput, "https://saves.local");
    expect(urlInput).toHaveValue("https://saves.local");

    const testLink = screen.getByRole("link", { name: "Testar conexão" });
    expect(testLink).toHaveAttribute("href", "/connect/connecting");
    expect(screen.queryByRole("link", { name: "Ir à visão geral" })).not.toBeInTheDocument();
  });

  it("opens all mapped Figma dialogs from default state triggers", async () => {
    const user = userEvent.setup();
    renderConnectRoute("/connect");

    const cases: Array<[string, string]> = [
      ["Mostrar", "2:3207"],
      ["Token inválido", "2:3183"],
      ["Incompatível", "2:3191"],
      ["Sem HTTPS", "2:3199"],
      ["Ver opção com senha mestra", "2:3215"],
    ];

    for (const [label, dialogId] of cases) {
      await user.click(screen.getByRole("button", { name: label }));
      expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", dialogId);
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    }
  });

  it("renders connected state with diagnostic rows and overview link", () => {
    renderConnectRoute("/connect/connected");

    expect(screen.getByText("✓ HTTPS válido")).toBeInTheDocument();
    expect(screen.getByText("Versão da API")).toBeInTheDocument();
    expect(screen.getByText("v1.8.4")).toBeInTheDocument();
    expect(screen.getByText("Usuário identificado")).toBeInTheDocument();
    expect(screen.getAllByText("Rafa Lima").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Papel")).toBeInTheDocument();
    expect(screen.getByText("Administrador")).toBeInTheDocument();
    expect(screen.getByText("Escopos")).toBeInTheDocument();
    expect(screen.getByText("readonly · scan · agent")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ir à visão geral" })).toHaveAttribute(
      "href",
      "/overview",
    );
  });

  it("renders connecting state and advances to connected after delay", () => {
    vi.useFakeTimers();
    renderConnectRoute("/connect/connecting");

    expect(screen.getByRole("button", { name: "Testando…" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent(
      "◌ Verificando HTTPS, versão da API e escopos…",
    );

    act(() => {
      vi.advanceTimersByTime(3000);
    });

    expect(screen.getByText("✓ HTTPS válido")).toBeInTheDocument();
  });

  it("navigates from Testar conexão to connecting state", async () => {
    const user = userEvent.setup();
    renderConnectRoute("/connect");

    await user.click(screen.getByRole("link", { name: "Testar conexão" }));
    expect(screen.getByRole("button", { name: "Testando…" })).toBeDisabled();
  });
});
