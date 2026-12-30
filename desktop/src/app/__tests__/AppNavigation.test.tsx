import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { UiPrefsProvider } from "../providers/UiPrefs";
import { routes } from "../router";

function renderApp(initialPath = "/overview") {
  const router = createMemoryRouter(routes, { initialEntries: [initialPath] });
  return render(
    <UiPrefsProvider>
      <RouterProvider router={router} />
    </UiPrefsProvider>,
  );
}

const allRoutes = [
  ["/overview", "Visão geral"],
  ["/overview/offline", "Visão geral"],
  ["/overview/expired", "Visão geral"],
  ["/connect", "Conexões"],
  ["/connect/connected", "Conexões"],
  ["/connect/connecting", "Conexões"],
  ["/games", "Jogos"],
  ["/games/table", "Jogos"],
  ["/games/platform-pc", "Jogos"],
  ["/games/favorites", "Jogos"],
  ["/games/today", "Jogos"],
  ["/games/hollow-knight", "Hollow Knight"],
  ["/games/celeste", "Celeste"],
  ["/games/zelda-ocarina-of-time", "Zelda: Ocarina of Time"],
  ["/games/stardew-valley", "Stardew Valley"],
  ["/conflicts", "Pendências"],
  ["/conflicts/restore-blocked", "Pendências"],
  ["/pc-sync", "Este PC"],
  ["/switch-sync", "Este PC"],
  ["/steam-srm", "Este PC"],
  ["/steam-srm/closed", "Este PC"],
  ["/integrations", "Conexões"],
  ["/storage", "Armazenamento"],
  ["/settings", "Configurações"],
  ["/settings/read-only", "Configurações"],
] as const;

describe("AppNavigation integration", () => {
  it.each(allRoutes)("renders route %s with heading %s", async (path, heading) => {
    renderApp(path);
    expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
  });

  it("switches Topbar session state and profile label across routes", async () => {
    const { unmount } = renderApp("/overview/offline");
    expect(await screen.findByText("Desconectado")).toBeInTheDocument();
    unmount();

    const { unmount: unmount2 } = renderApp("/overview/expired");
    expect((await screen.findAllByText("Sessão expirada")).length).toBeGreaterThanOrEqual(1);
    unmount2();

    const { unmount: unmount3 } = renderApp("/overview");
    expect(await screen.findByText("Conectado")).toBeInTheDocument();
    unmount3();

    renderApp("/settings/read-only");
    expect(
      await screen.findByRole("link", { name: /Somente leitura/ }),
    ).toBeInTheDocument();
  });

  it("toggles theme, compact mode, and sidebar navigation", async () => {
    const user = userEvent.setup();
    renderApp("/settings");

    expect(document.documentElement.dataset.theme).toBe("dark");
    await user.click(await screen.findByRole("button", { name: "Claro" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    await user.click(screen.getByRole("button", { name: "Escuro" }));
    expect(document.documentElement.dataset.theme).toBe("dark");

    expect(document.documentElement.dataset.compact).toBe("false");
    await user.click(screen.getByRole("switch", { name: "Layout compacto" }));
    expect(document.documentElement.dataset.compact).toBe("true");
    await user.click(screen.getByRole("switch", { name: "Layout compacto" }));

    await user.click(screen.getByRole("link", { name: /Armazenamento/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Armazenamento" })).toBeInTheDocument();
  });

  it("navigates from a dialog action across routes", async () => {
    const user = userEvent.setup();
    renderApp("/overview");

    await user.click(await screen.findByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2810");
    await user.click(screen.getByRole("button", { name: "Aplicar" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3155");
    await user.click(screen.getByRole("button", { name: "Ver fila" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Armazenamento" })).toBeInTheDocument();
  });
});
