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

  it("renders default overview content, metrics, progress bars, and links", () => {
    renderAt("/overview");

    expect(screen.getByRole("heading", { level: 1, name: "Visão geral" })).toBeInTheDocument();
    expect(screen.getByText("Seu progresso, em casa.")).toBeInTheDocument();
    expect(screen.getByText(/memcard\.home\.arpa\s+·\s+MemCard Server v1\.8\.4/)).toBeInTheDocument();
    expect(screen.getByText("△ Scanner atrasado")).toBeInTheDocument();

    expect(screen.getByText("14:02")).toBeInTheDocument();
    expect(screen.getByText("02")).toBeInTheDocument();
    expect(screen.getByText("64%")).toBeInTheDocument();
    expect(screen.getByText("18,4 GB de 50 GB")).toBeInTheDocument();

    const progressBars = screen.getAllByRole("progressbar");
    expect(progressBars).toHaveLength(2);
    expect(progressBars[0]).toHaveAttribute("aria-valuenow", "64");
    expect(progressBars[1]).toHaveAttribute("aria-valuenow", "37");

    expect(screen.getByText("Aurora · PC Linux")).toBeInTheDocument();
    expect(screen.getByText("PC Nativo / Recomp")).toBeInTheDocument();
    expect(screen.getByText("Pixel 7 · Android")).toBeInTheDocument();

    expect(screen.getByRole("link", { name: "Detalhes da conexão ↗" })).toHaveAttribute("href", "/connect");
    expect(screen.getByRole("link", { name: "Ver histórico" })).toHaveAttribute("href", "/storage");
    expect(screen.getByRole("link", { name: "Abrir fila" })).toHaveAttribute("href", "/conflicts");
    expect(screen.getByRole("link", { name: "Ver tarefas" })).toHaveAttribute("href", "/storage");
    expect(screen.getByRole("link", { name: "Ver agente local" })).toHaveAttribute("href", "/pc-sync");
    expect(screen.getByRole("link", { name: "Analisar uso" })).toHaveAttribute("href", "/storage");

    expect(screen.getByRole("link", { name: "Modo offline" })).toHaveAttribute("href", "/overview/offline");
    expect(screen.getByRole("link", { name: "Sessão expirada" })).toHaveAttribute("href", "/overview/expired");
    expect(screen.getAllByText("✓ Conectado").length).toBeGreaterThanOrEqual(2);
  });

  it("opens scan confirmation dialog (2:2810) when clicking Verificar agora in default state", async () => {
    const user = userEvent.setup();
    renderAt("/overview");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAttribute("data-dialog-id", "2:2810");
  });

  it("renders offline variant with exact topbar copy, banner, cache badge, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/offline");

    expect(screen.getByText("○ Desconectado")).toBeInTheDocument();
    expect(screen.getByText("Dados atualizados há 12 min")).toBeInTheDocument();
    expect(screen.getByText("△ Modo offline · Mostrando dados de há 12 min")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Testar conexão · No servidor" })).toHaveAttribute("href", "/connect");
    expect(screen.getByText("○ Cache local")).toBeInTheDocument();

    expect(screen.queryByRole("link", { name: "Modo offline" })).not.toBeInTheDocument();
    expect(screen.getByText("Modo offline")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sessão expirada" })).toHaveAttribute("href", "/overview/expired");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("renders expired variant with exact topbar copy, banner, expired badge, and disabled-action dialog (2:3239)", async () => {
    const user = userEvent.setup();
    renderAt("/overview/expired");

    expect(screen.getAllByText("△ Sessão expirada").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("Dados atualizados há 2 min")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reconectar · No servidor" })).toHaveAttribute("href", "/connect");
    expect(screen.getByText("○ Acesso expirado")).toBeInTheDocument();

    expect(screen.queryByRole("link", { name: "Sessão expirada" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Modo offline" })).toHaveAttribute("href", "/overview/offline");

    await user.click(screen.getByRole("button", { name: "Verificar agora" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3239");
  });

  it("toggles theme and compact window preferences via Sidebar controls", async () => {
    const user = userEvent.setup();
    renderAt("/overview");

    const themeButton = screen.getByRole("button", { name: "Tema escuro" });
    await user.click(themeButton);
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(screen.getByRole("button", { name: "Tema claro" })).toBeInTheDocument();

    const compactButton = screen.getByRole("button", { name: "Janela de 1100 × 700" });
    await user.click(compactButton);
    expect(document.documentElement.dataset.compact).toBe("true");
    expect(compactButton).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Janela de 1440 × 900" })).toBeInTheDocument();
  });
});
