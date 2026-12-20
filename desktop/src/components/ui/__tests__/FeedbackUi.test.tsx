import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BackendProvider } from "../../../app/providers/BackendContext";
import { ToastProvider, useToast } from "../../../app/providers/Toast";
import { ActivityProgressBar } from "../ActivityProgressBar";
import { Callout } from "../Callout";

function ToastDemo() {
  const toast = useToast();
  return (
    <div>
      <button type="button" onClick={() => toast.success("Save sincronizado!")}>
        Disparar sucesso
      </button>
      <button type="button" onClick={() => toast.error("Falha ao conectar.")}>
        Disparar erro
      </button>
    </div>
  );
}

describe("Feedback UI primitives", () => {
  it("renders Callout with semantic roles and dismiss button", async () => {
    const user = userEvent.setup();
    const onDismiss = vi.fn();

    const { rerender } = render(
      <Callout tone="success" title="Tudo pronto" onDismiss={onDismiss}>
        Sincronização concluída.
      </Callout>,
    );

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.getByText("Tudo pronto")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Fechar aviso" }));
    expect(onDismiss).toHaveBeenCalledTimes(1);

    rerender(
      <Callout tone="error">Erro de rede.</Callout>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Erro de rede.");
  });

  it("shows and dismisses floating toasts via ToastProvider", async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ToastDemo />
      </ToastProvider>,
    );

    await user.click(screen.getByRole("button", { name: "Disparar sucesso" }));
    expect(screen.getByRole("status")).toHaveTextContent("Save sincronizado!");

    await user.click(screen.getByRole("button", { name: "Disparar erro" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Falha ao conectar.");

    const closeButtons = screen.getAllByRole("button", { name: "Fechar notificação" });
    await user.click(closeButtons[0]);
    expect(screen.queryByText("Save sincronizado!")).not.toBeInTheDocument();
    expect(screen.getByText("Falha ao conectar.")).toBeInTheDocument();
  });

  it("renders ActivityProgressBar when active and hides when inactive", () => {
    const { rerender } = render(
      <BackendProvider>
        <ActivityProgressBar active={false} label="Ocioso" />
      </BackendProvider>,
    );
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();

    rerender(
      <BackendProvider>
        <ActivityProgressBar active progressPct={45} label="Sincronizando saves..." />
      </BackendProvider>,
    );
    const bar = screen.getByRole("progressbar", { name: "Sincronizando saves..." });
    expect(bar).toHaveAttribute("aria-valuenow", "45");
    expect(screen.getByText("Sincronizando saves...")).toBeInTheDocument();
  });
});
