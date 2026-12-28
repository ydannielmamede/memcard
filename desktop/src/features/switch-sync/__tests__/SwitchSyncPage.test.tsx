import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { BackendProvider } from "../../../app/providers/BackendContext";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { UiPrefsProvider } from "../../../app/providers/UiPrefs";
import { SwitchSyncPage } from "../SwitchSyncPage";

describe("SwitchSyncPage (legacy redirect to Este PC)", () => {
  it("renders Este PC preview state with heading and Geral tab selected", () => {
    render(
      <MemoryRouter>
        <UiPrefsProvider>
          <DialogProvider>
            <BackendProvider>
              <SwitchSyncPage />
            </BackendProvider>
          </DialogProvider>
        </UiPrefsProvider>
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Este PC" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Geral" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByText("Monitoramento de saves")).toBeInTheDocument();
  });
});
