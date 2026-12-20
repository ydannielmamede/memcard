import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { BackendProvider, useBackend } from "../BackendContext";
import { DialogProvider } from "../Dialogs";
import { AutomationCard } from "../../../features/pc-sync/components/AutomationCard";

function StatusProbe() {
  const { isTauri, ready, automations } = useBackend();
  return (
    <div>
      <span data-testid="mode">{isTauri ? "tauri" : "demo"}</span>
      <span data-testid="ready">{String(ready)}</span>
      <span data-testid="count">{automations.length}</span>
    </div>
  );
}

describe("BackendContext", () => {
  it("falls back safely to demo mode outside Tauri runtime", () => {
    render(
      <BackendProvider>
        <StatusProbe />
      </BackendProvider>,
    );
    expect(screen.getByTestId("mode")).toHaveTextContent("demo");
    expect(screen.getByTestId("ready")).toHaveTextContent("true");
    expect(screen.getByTestId("count")).toHaveTextContent("3");
  });

  it("updates AutomationCard state when confirming activation dialog", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <BackendProvider>
          <DialogProvider>
            <AutomationCard />
          </DialogProvider>
        </BackendProvider>
      </MemoryRouter>,
    );

    const toggle = screen.getByRole("button", { name: "Monitoramento de saves: Desligado" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");

    await user.click(toggle);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3059");
    await user.click(screen.getByRole("button", { name: "Aplicar" }));
    await user.click(screen.getByRole("button", { name: "Fechar" }));

    expect(
      screen.getByRole("button", { name: "Monitoramento de saves: Ligado" }),
    ).toHaveAttribute("aria-pressed", "true");
  });
});
