import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { PcSyncPage } from "../PcSyncPage";

function renderPcSyncRoute() {
  return render(
    <MemoryRouter initialEntries={["/pc-sync"]}>
      <DialogProvider>
        <Routes>
          <Route path="/pc-sync" element={<PcSyncPage />} />
          <Route path="/conflicts" element={<div>Fila de conflitos</div>} />
        </Routes>
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("PcSyncPage (Este PC)", () => {
  it("renders Este PC header, only 2 tabs (Geral & Prefixos), agent card, and automation items", () => {
    renderPcSyncRoute();

    expect(screen.getByText("SINCRONIZAÇÃO")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Este PC" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Geral/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: /Prefixos/ })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /Nativos \/ Recompilados/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/Biblioteca Steam/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/SRM/i)).not.toBeInTheDocument();

    expect(screen.getByText("Aurora · agente local")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Monitoramento de saves" })).toBeInTheDocument();
  });

  it("opens mapped Figma dialogs from agent and automation triggers and closes with Escape", async () => {
    const user = userEvent.setup();
    renderPcSyncRoute();

    const cases: Array<[string, string]> = [
      ["Scan manual", "2:2826"],
      ["Sincronizar agora", "2:2842"],
      ["Atualizar agente", "2:2858"],
      ["Ver falha", "2:3247"],
      ["Monitoramento de saves: Desligado", "2:3059"],
      ["Revogar Monitoramento de saves", "2:3075"],
    ];

    for (const [label, dialogId] of cases) {
      await user.click(screen.getByRole("button", { name: label }));
      expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", dialogId);
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    }
  });
});
