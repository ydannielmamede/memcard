import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { UiPrefsProvider } from "../../../app/providers/UiPrefs";
import { routes } from "../../../app/router";

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return render(
    <UiPrefsProvider>
      <RouterProvider router={router} />
    </UiPrefsProvider>,
  );
}

describe("OverviewPage & Shell", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.dataset.theme = "dark";
    document.documentElement.dataset.compact = "false";
  });

  it("renders default overview KPI cards, conflict banner, recent activity, and links", () => {
    renderAt("/overview");

    expect(screen.getByRole("heading", { level: 1, name: "Visão geral" })).toBeInTheDocument();
    expect(screen.getAllByText("Jogos").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("128")).toBeInTheDocument();
    expect(screen.getByText("1.904")).toBeInTheDocument();
    expect(screen.getByText("62 GB")).toBeInTheDocument();
    expect(screen.getByText("2 jogos precisam da sua decisão")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Resolver" })).toHaveAttribute("href", "/conflicts");
    expect(screen.getByRole("heading", { level: 2, name: "Atividade recente" })).toBeInTheDocument();
    expect(screen.getByText("Hades II")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.getByText("Metroid Dread")).toBeInTheDocument();

    expect(screen.getByRole("link", { name: "Modo offline" })).toHaveAttribute("href", "/overview/offline");
    expect(screen.getByRole("link", { name: "Sessão expirada" })).toHaveAttribute("href", "/overview/expired");
    expect(screen.getByText("Conectado")).toBeInTheDocument();
  });

  it("opens scan confirmation dialog (2:2810) when clicking Verificar agora in default state", async () => {
    const user = userEvent.setup();
    renderAt("/overview");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2810");
  });

  it("renders offline variant with exact topbar copy, banner, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/offline");

    expect(screen.getByText("Desconectado")).toBeInTheDocument();
    expect(screen.getByText("Dados atualizados há 12 min")).toBeInTheDocument();
    expect(screen.getByText("△ Modo offline · Mostrando dados de há 12 min")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Testar conexão · No servidor" })).toHaveAttribute("href", "/connect");

    expect(screen.queryByRole("link", { name: "Modo offline" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sessão expirada" })).toHaveAttribute("href", "/overview/expired");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("renders expired variant with exact topbar copy, banner, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/expired");

    expect(screen.getAllByText("Sessão expirada").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("Dados atualizados há 2 min")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reconectar · No servidor" })).toHaveAttribute("href", "/connect");
    expect(screen.getByRole("link", { name: "Modo offline" })).toHaveAttribute("href", "/overview/offline");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("toggles theme and compact window preferences via Settings controls", async () => {
    const user = userEvent.setup();
    renderAt("/settings");

    await user.click(screen.getByRole("button", { name: "Claro" }));
    expect(document.documentElement.dataset.theme).toBe("light");

    const compactSwitch = screen.getByRole("switch", { name: "Layout compacto" });
    await user.click(compactSwitch);
    expect(document.documentElement.dataset.compact).toBe("true");
    expect(compactSwitch).toHaveAttribute("aria-checked", "true");
  });
});
