import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { actionDialogs } from "../actionDialogs";
import { DialogHost } from "../DialogHost";
import { dialogRegistry, getDialogSpec } from "../registry";

const EXPECTED_IDS = [
  "2:2810",
  "2:2826",
  "2:2842",
  "2:2858",
  "2:2875",
  "2:2891",
  "2:2907",
  "2:2927",
  "2:2943",
  "2:2959",
  "2:2975",
  "2:2995",
  "2:3011",
  "2:3027",
  "2:3043",
  "2:3059",
  "2:3075",
  "2:3091",
  "2:3107",
  "2:3123",
  "2:3139",
] as const;

function renderDialog(
  id: string,
  overrides?: {
    onClose?: () => void;
    onOpen?: (nextId: string) => void;
    initialEntry?: string;
  }
) {
  const onClose = overrides?.onClose ?? vi.fn();
  const onOpen = overrides?.onOpen ?? vi.fn();
  const utils = render(
    <MemoryRouter initialEntries={[overrides?.initialEntry ?? "/"]}>
      <Routes>
        <Route path="/" element={<DialogHost id={id} onClose={onClose} onOpen={onOpen} />} />
        <Route path="/saves" element={<div data-testid="saves-route">Saves page</div>} />
      </Routes>
    </MemoryRouter>
  );
  return { ...utils, onClose, onOpen };
}

describe("actionDialogs registry", () => {
  it("registers all 21 Wave 1 action dialogs", () => {
    expect(Object.keys(actionDialogs)).toHaveLength(21);
    for (const id of EXPECTED_IDS) {
      expect(getDialogSpec(id)).toBeDefined();
    }
  });

  it("renders every action dialog with exact title, scope, eyebrow, and buttons", () => {
    for (const id of EXPECTED_IDS) {
      const spec = actionDialogs[id];
      const { unmount } = renderDialog(id);

      expect(screen.getByRole("dialog", { name: spec.title })).toBeInTheDocument();
      expect(screen.getByRole("heading", { level: 2, name: spec.title })).toBeInTheDocument();
      if (spec.scope) {
        expect(screen.getByText(spec.scope)).toBeInTheDocument();
      }
      if (spec.eyebrow) {
        expect(screen.getByText(/PRÉ-VISUALIZAÇÃO/)).toBeInTheDocument();
      }
      expect(screen.getByRole("button", { name: "Cancelar" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Aplicar" })).toBeInTheDocument();

      unmount();
    }
  });

  it("renders SHA-256 checksum block on Atualizar agente (2:2858)", () => {
    renderDialog("2:2858");
    expect(screen.getByText("Checksum SHA-256")).toBeInTheDocument();
    expect(
      screen.getByText("40f72b2c4e55aebf98b078810c56e9c3d42c2d1bc7975861e34b49ff184004f2")
    ).toBeInTheDocument();
  });

  it("renders diff lines on Revisar diff do parser (2:2927)", () => {
    renderDialog("2:2927");
    expect(screen.getByText("+ MemCard: incluir 4 jogos")).toBeInTheDocument();
    expect(screen.getByText("~ Diretório: ~/.local/share/memcard/atalhos")).toBeInTheDocument();
    expect(screen.getByText("= Outros parsers: nenhuma alteração")).toBeInTheDocument();
  });

  it("records automation effect metadata for local automation dialogs", () => {
    expect(actionDialogs["2:3059"].automationEffect).toEqual({ key: "saveMonitoring", enabled: true });
    expect(actionDialogs["2:3075"].automationEffect).toEqual({ key: "saveMonitoring", enabled: false });
    expect(actionDialogs["2:3091"].automationEffect).toEqual({ key: "periodicDiscovery", enabled: true });
    expect(actionDialogs["2:3107"].automationEffect).toEqual({ key: "periodicDiscovery", enabled: false });
    expect(actionDialogs["2:3123"].automationEffect).toEqual({ key: "agentAutoUpdate", enabled: true });
    expect(actionDialogs["2:3139"].automationEffect).toEqual({ key: "agentAutoUpdate", enabled: false });
  });
});

describe("DialogHost interactions", () => {
  it("closes on Escape key", async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog("2:2810");

    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on backdrop click but not on dialog body click", async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog("2:2826");

    await user.click(screen.getByRole("heading", { name: "Scan manual" }));
    expect(onClose).not.toHaveBeenCalled();

    await user.click(screen.getByTestId("dialog-backdrop"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("chains 2:2810 to scan result dialog 2:3155", async () => {
    const user = userEvent.setup();
    const { onOpen } = renderDialog("2:2810");

    await user.click(screen.getByRole("button", { name: "Aplicar" }));
    expect(onOpen).toHaveBeenCalledWith("2:3155");
  });

  it("chains standard action dialogs to done dialog 2:3165", async () => {
    const user = userEvent.setup();
    const { onOpen } = renderDialog("2:3011");

    await user.click(screen.getByRole("button", { name: "Aplicar" }));
    expect(onOpen).toHaveBeenCalledWith("2:3165");
  });

  it.each(["2:2907", "2:2975"])(
    "gates Aplicar behind exact game name confirmation on %s",
    async (id) => {
      const user = userEvent.setup();
      const { onOpen } = renderDialog(id);

      const applyButton = screen.getByRole("button", { name: "Aplicar" });
      const input = screen.getByPlaceholderText("Digite o nome do jogo");

      expect(applyButton).toBeDisabled();
      expect(input).toHaveFocus();

      await user.type(input, "Hollow");
      expect(applyButton).toBeDisabled();

      await user.type(input, " Knight");
      expect(applyButton).toBeEnabled();

      await user.click(applyButton);
      expect(onOpen).toHaveBeenCalledWith("2:3165");
    }
  );

  it("submits strong confirmation dialog on Enter once matched", async () => {
    const user = userEvent.setup();
    const { onOpen } = renderDialog("2:2907");

    const input = screen.getByPlaceholderText("Digite o nome do jogo");
    await user.type(input, "Hollow Knight{Enter}");
    expect(onOpen).toHaveBeenCalledWith("2:3165");
  });

  it("restores focus to the triggering element on close", () => {
    const trigger = document.createElement("button");
    trigger.textContent = "Abrir diálogo";
    document.body.appendChild(trigger);
    trigger.focus();

    const { unmount } = renderDialog("2:2842");
    expect(screen.getByRole("button", { name: "Cancelar" })).toHaveFocus();

    unmount();
    expect(trigger).toHaveFocus();
    trigger.remove();
  });

  it("supports navigate actions inside MemoryRouter", async () => {
    const user = userEvent.setup();
    const tempId = "test:nav-dialog";
    dialogRegistry[tempId] = {
      id: tempId,
      name: "Test Navigation",
      title: "Ir para saves",
      actions: [{ label: "Abrir saves", tone: "accent", effect: { kind: "navigate", to: "/saves" } }],
    };

    try {
      const { onClose } = renderDialog(tempId);
      await user.click(screen.getByRole("button", { name: "Abrir saves" }));
      expect(onClose).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId("saves-route")).toBeInTheDocument();
    } finally {
      delete dialogRegistry[tempId];
    }
  });

  it("renders a safe fallback for unregistered dialog IDs", async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog("999:999");

    expect(screen.getByRole("dialog", { name: "Diálogo 999:999" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Fechar" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
