import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { SteamSrmPage } from "../SteamSrmPage";

function renderSteamSrmRoute(initialEntry = "/steam-srm") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <DialogProvider>
        <Routes>
          <Route path="/steam-srm" element={<SteamSrmPage variant="default" />} />
          <Route path="/steam-srm/closed" element={<SteamSrmPage variant="srm-closed" />} />
        </Routes>
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("SteamSrmPage", () => {
  it("renders default SRM-open state with all 7 steps and publish results table", () => {
    renderSteamSrmRoute("/steam-srm");

    expect(screen.getByText("SINCRONIZAÇÃO")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Biblioteca Steam" })).toBeInTheDocument();
    expect(screen.getByText("△ Bloqueada")).toBeInTheDocument();
    expect(
      screen.getByText(
        "O SRM está aberto. Feche-o para evitar que ele sobrescreva as mudanças e depois verifique novamente.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Verificar novamente" })).toHaveAttribute(
      "href",
      "/steam-srm/closed",
    );

    expect(
      screen.getByRole("table", { name: "Resultados da última publicação por jogo" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("367520")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("Zelda: Ocarina of Time")).toBeInTheDocument();
    expect(screen.getByText("△ Ausente")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.getByText("× Erro de rede")).toBeInTheDocument();
    expect(
      screen.getByText("Atalho anterior mantido · gerenciado pelo MemCard"),
    ).toBeInTheDocument();
  });

  it("opens mapped Figma dialogs in default state (parser blocked by open SRM)", async () => {
    const user = userEvent.setup();
    renderSteamSrmRoute("/steam-srm");

    const cases: Array<[string, string]> = [
      ["Detectar novamente", "2:3255"],
      ["Revisar diff do parser", "2:3263"],
      ["Abrir o SRM", "2:3273"],
      ["Revisar atalhos", "2:2943"],
      ["Confirmar publicação", "2:2959"],
    ];

    for (const [label, dialogId] of cases) {
      await user.click(screen.getByRole("button", { name: label }));
      expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", dialogId);
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    }
  });

  it("renders srm-closed state with step 02 completed and step 03 in progress", async () => {
    const user = userEvent.setup();
    renderSteamSrmRoute("/steam-srm/closed");

    expect(screen.getAllByText("✓ Concluída")).toHaveLength(2);
    expect(screen.getByText("◌ Em andamento")).toBeInTheDocument();
    expect(
      screen.getByText(
        "SRM fechado. Agora é possível revisar o diff e criar uma cópia de segurança do parser.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Verificar novamente" })).toHaveAttribute(
      "href",
      "/steam-srm",
    );

    await user.click(screen.getByRole("button", { name: "Revisar diff do parser" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2927");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("toggles between default and srm-closed routes via Verificar novamente", async () => {
    const user = userEvent.setup();
    renderSteamSrmRoute("/steam-srm");

    await user.click(screen.getByRole("link", { name: "Verificar novamente" }));
    expect(screen.getByText("◌ Em andamento")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Verificar novamente" }));
    expect(screen.getByText("△ Bloqueada")).toBeInTheDocument();
  });
});
