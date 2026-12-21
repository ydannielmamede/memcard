import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { BackendProvider } from "../../../app/providers/BackendContext";
import { UiPrefsProvider } from "../../../app/providers/UiPrefs";
import { SwitchSyncPage } from "../SwitchSyncPage";

describe("SwitchSyncPage (browser preview mode)", () => {
  it("renders preview state with heading and agent summary", () => {
    render(
      <MemoryRouter>
        <UiPrefsProvider>
          <BackendProvider>
            <SwitchSyncPage />
          </BackendProvider>
        </UiPrefsProvider>
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Jogos no PC" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Switch Recomps/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByText("Switch Recomps (Nativos no PC)")).toBeInTheDocument();
    expect(screen.getByText("Modo preview")).toBeInTheDocument();
  });
});
