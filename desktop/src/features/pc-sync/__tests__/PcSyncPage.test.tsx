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

describe("PcSyncPage", () => {
  it("renders header, Aurora agent card, configured games table, and automation items", () => {
    renderPcSyncRoute();

    expect(screen.getByText("SINCRONIZAÇÃO")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Jogos no PC" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Windows \(Proton\)/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: /Nativos \/ Recompilados/ })).toBeInTheDocument();
    expect(screen.getByText("Aurora · agente local")).toBeInTheDocument();
    expect(screen.getByText("△ Atualização disponível · v1.7.2")).toBeInTheDocument();

    expect(screen.getByRole("table", { name: "Jogos configurados" })).toBeInTheDocument();
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("~/.config/unity3d/TeamCherry")).toBeInTheDocument();
    expect(screen.getByText("✓ Em dia · sincronizado às 14:42")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("~/.local/share/Celeste/Saves")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.getByText("~/.config/StardewValley/Saves")).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Monitoramento de saves" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Descoberta periódica" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Atualização automática do agente" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Desligado")).toHaveLength(3);
  });

  it("opens all mapped Figma dialogs from agent and automation triggers and closes with Escape", async () => {
    const user = userEvent.setup();
    renderPcSyncRoute();

    const cases: Array<[string, string]> = [
      ["Scan manual", "2:2826"],
      ["Sincronizar agora", "2:2842"],
      ["Atualizar agente", "2:2858"],
      ["Ver falha", "2:3247"],
      ["Monitoramento de saves: Desligado", "2:3059"],
      ["Revogar Monitoramento de saves", "2:3075"],
      ["Descoberta periódica: Desligado", "2:3091"],
      ["Revogar Descoberta periódica", "2:3107"],
      ["Atualização automática do agente: Desligado", "2:3123"],
      ["Revogar Atualização automática do agente", "2:3139"],
    ];

    for (const [label, dialogId] of cases) {
      await user.click(screen.getByRole("button", { name: label }));
      expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", dialogId);
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    }
  });

  it("navigates to conflicts queue from the configured games panel", async () => {
    const user = userEvent.setup();
    renderPcSyncRoute();

    const conflictsLink = screen.getByRole("link", { name: "Abrir fila de conflitos" });
    expect(conflictsLink).toHaveAttribute("href", "/conflicts");
    await user.click(conflictsLink);
    expect(screen.getByText("Fila de conflitos")).toBeInTheDocument();
  });
});
