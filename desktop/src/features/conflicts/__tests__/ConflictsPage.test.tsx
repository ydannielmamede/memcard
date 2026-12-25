import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { ConflictsPage } from "../ConflictsPage";

function renderConflictsRoute(initialEntry = "/conflicts") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <DialogProvider>
        <Routes>
          <Route path="/conflicts" element={<ConflictsPage variant="default" />} />
          <Route
            path="/conflicts/restore-blocked"
            element={<ConflictsPage variant="restore-blocked" />}
          />
        </Routes>
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("ConflictsPage", () => {
  it("renders default state with inbox, candidate hashes, and manual actions", () => {
    renderConflictsRoute("/conflicts");

    expect(screen.getByText("REVISÃO MANUAL")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Conflitos" })).toBeInTheDocument();
    expect(screen.getByText("△ 2 aguardando revisão")).toBeInTheDocument();
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Aurora · PC Linux")).toBeInTheDocument();
    expect(screen.getByText("PC Nativo / Recomp")).toBeInTheDocument();
    expect(screen.getByText("49bed3268a2f71c039d44bfa7e10cc06")).toBeInTheDocument();
    expect(screen.getByText("d8b7c3a9f0e152647d61e45f489bbd19")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver restauração bloqueada" })).toHaveAttribute(
      "href",
      "/conflicts/restore-blocked",
    );
  });

  it("opens all mapped Figma dialogs from default state triggers", async () => {
    const user = userEvent.setup();
    renderConflictsRoute("/conflicts");

    const cases: Array<[RegExp | string, string]> = [
      [/Celeste/, "2:3323"],
      ["Baixar para testar", "2:2875"],
      ["Marcar como resolvido", "2:2891"],
      ["Restaurar", "2:2907"],
    ];

    for (const [label, dialogId] of cases) {
      await user.click(screen.getByRole("button", { name: label }));
      expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", dialogId);
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    }
  });

  it("renders restore-blocked state with policy banner and blocked restore trigger", async () => {
    const user = userEvent.setup();
    renderConflictsRoute("/conflicts/restore-blocked");

    expect(screen.getByRole("alert")).toHaveTextContent(
      "⛨ Restauração bloqueada por configuração segura",
    );
    expect(
      screen.getByText(
        "A política do servidor impede substituir saves ativos. Baixe a versão para testar ou registre a decisão sem alterar arquivos.",
      ),
    ).toBeInTheDocument();

    const blockedBtn = screen.getByRole("button", { name: "⛨ Restaurar" });
    expect(blockedBtn).toHaveAttribute("aria-disabled", "true");
    await user.click(blockedBtn);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3231");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    expect(screen.getByRole("link", { name: "Ver restauração bloqueada" })).toHaveAttribute(
      "href",
      "/conflicts",
    );
  });

  it("toggles between default and restore-blocked routes", async () => {
    const user = userEvent.setup();
    renderConflictsRoute("/conflicts");

    await user.click(screen.getByRole("link", { name: "Ver restauração bloqueada" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Ver restauração bloqueada" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
