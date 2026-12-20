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
  ["/connect", "Conectar ao MemCard"],
  ["/connect/connected", "Conectar ao MemCard"],
  ["/connect/connecting", "Conectar ao MemCard"],
  ["/games", "Jogos"],
  ["/games/table", "Jogos"],
  ["/games/platform-pc", "Jogos"],
  ["/games/favorites", "Jogos"],
  ["/games/today", "Jogos"],
  ["/games/hollow-knight", "Hollow Knight"],
  ["/games/celeste", "Celeste"],
  ["/games/zelda-ocarina-of-time", "Zelda: Ocarina of Time"],
  ["/games/stardew-valley", "Stardew Valley"],
  ["/conflicts", "Conflitos"],
  ["/conflicts/restore-blocked", "Conflitos"],
  ["/pc-sync", "PC e sincronização"],
  ["/switch-sync", "Switch e JKSV"],
  ["/steam-srm", "Steam e SRM"],
  ["/steam-srm/closed", "Steam e SRM"],
  ["/integrations", "Outras integrações"],
  ["/storage", "Armazenamento e tarefas"],
  ["/settings", "Configurações e segurança"],
  ["/settings/read-only", "Configurações e segurança"],
] as const;

describe("AppNavigation integration", () => {
  it.each(allRoutes)("renders route %s with heading %s", (path, heading) => {
    renderApp(path);
    expect(screen.getByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
  });

  it("switches Topbar session state and profile label across routes", () => {
    const { unmount } = renderApp("/connect");
    expect(screen.getByText("○ Desconectado")).toBeInTheDocument();
    expect(screen.getByText("Dados ainda não atualizados")).toBeInTheDocument();
    unmount();

    const { unmount: unmount2 } = renderApp("/connect/connecting");
    expect(screen.getByText("◌ Conectando")).toBeInTheDocument();
    unmount2();

    const { unmount: unmount3 } = renderApp("/connect/connected");
    expect(screen.getByText("Dados atualizados há 0 min")).toBeInTheDocument();
    unmount3();

    renderApp("/settings/read-only");
    expect(screen.getByRole("button", { name: /Rafa Lima\s+·\s+Somente leitura/ })).toBeInTheDocument();
  });

  it("toggles theme, compact mode, and sidebar navigation", async () => {
    const user = userEvent.setup();
    renderApp("/overview");

    expect(document.documentElement.dataset.theme).toBe("dark");
    await user.click(screen.getByRole("button", { name: "Tema escuro" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(screen.getByRole("button", { name: "Tema claro" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Tema claro" }));

    expect(document.documentElement.dataset.compact).toBe("false");
    await user.click(screen.getByRole("button", { name: /Janela de 1100/ }));
    expect(document.documentElement.dataset.compact).toBe("true");
    await user.click(screen.getByRole("button", { name: /Janela de 1440/ }));

    await user.click(screen.getByRole("link", { name: /Armazenamento e tarefas/ }));
    expect(screen.getByRole("heading", { level: 1, name: "Armazenamento e tarefas" })).toBeInTheDocument();
  });

  it("navigates from a dialog action across routes", async () => {
    const user = userEvent.setup();
    renderApp("/overview");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:2810");
    await user.click(screen.getByRole("button", { name: "Aplicar" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3155");
    await user.click(screen.getByRole("button", { name: "Ver fila" }));
    expect(screen.getByRole("heading", { level: 1, name: "Armazenamento e tarefas" })).toBeInTheDocument();
  });
});
