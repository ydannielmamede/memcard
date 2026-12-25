import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { actionDialogs } from "../actionDialogs";
import { DialogHost } from "../DialogHost";
import { feedbackDialogs } from "../feedbackDialogs";
import { dialogRegistry, getDialogSpec } from "../registry";

const ACTION_IDS = [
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

const FEEDBACK_IDS = [
  "2:3155",
  "2:3165",
  "2:3173",
  "2:3183",
  "2:3191",
  "2:3199",
  "2:3207",
  "2:3215",
  "2:3223",
  "2:3231",
  "2:3239",
  "2:3247",
  "2:3255",
  "2:3263",
  "2:3273",
  "2:3281",
  "2:3289",
  "2:3297",
  "2:3305",
  "2:3313",
  "2:3323",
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
        <Route path="/storage" element={<div data-testid="route-storage">Storage</div>} />
        <Route path="/overview" element={<div data-testid="route-overview">Overview</div>} />
        <Route
          path="/steam-srm/closed"
          element={<div data-testid="route-srm-closed">SRM closed</div>}
        />
        <Route
          path="/games/platform-pc"
          element={<div data-testid="route-platform-pc">Platform PC</div>}
        />
        <Route path="/games/favorites" element={<div data-testid="route-favorites">Favorites</div>} />
        <Route path="/games/today" element={<div data-testid="route-today">Today</div>} />
        <Route
          path="/games/hollow-knight"
          element={<div data-testid="route-hollow-knight">Hollow Knight</div>}
        />
      </Routes>
    </MemoryRouter>
  );
  return { ...utils, onClose, onOpen };
}

describe("feedbackDialogs registry", () => {
  it("registers all 21 Wave 2 feedback/filter dialogs", () => {
    expect(Object.keys(feedbackDialogs)).toHaveLength(21);
    for (const id of FEEDBACK_IDS) {
      expect(feedbackDialogs[id]).toBeDefined();
      expect(getDialogSpec(id)).toBeDefined();
    }
  });

  it("ensures complete 42-dialog registry (21 action + 21 feedback, no missing IDs)", () => {
    const allIds = [...ACTION_IDS, ...FEEDBACK_IDS];
    expect(Object.keys(actionDialogs)).toHaveLength(21);
    expect(Object.keys(feedbackDialogs)).toHaveLength(21);
    expect(Object.keys(dialogRegistry)).toHaveLength(42);
    for (const id of allIds) {
      expect(dialogRegistry[id]).toBeDefined();
      expect(getDialogSpec(id)).toBeDefined();
    }
  });

  it("renders every feedback/filter dialog with exact title, scope, copy, and buttons", () => {
    for (const id of FEEDBACK_IDS) {
      const spec = feedbackDialogs[id];
      const { unmount } = renderDialog(id);

      expect(screen.getByRole("dialog", { name: spec.title })).toBeInTheDocument();
      expect(screen.getByRole("heading", { level: 2, name: spec.title })).toBeInTheDocument();
      if (spec.scope) {
        expect(screen.getByText(spec.scope)).toBeInTheDocument();
      }
      if (spec.description) {
        expect(screen.getByText(spec.description)).toBeInTheDocument();
      }
      for (const action of spec.actions) {
        expect(screen.getByRole("button", { name: action.label })).toBeInTheDocument();
      }

      unmount();
    }
  });

  it("renders multi-line body copy for Detecção concluída (2:3255) and Celeste · Slot 1 (2:3323)", () => {
    const detection = renderDialog("2:3255");
    expect(screen.getByText("Steam: ~/.local/share/Steam")).toBeInTheDocument();
    expect(screen.getByText("SRM: ~/.local/bin/steam-rom-manager")).toBeInTheDocument();
    detection.unmount();

    renderDialog("2:3323");
    expect(screen.getByText("Aurora · 19 dez, 12:30 · 28 KB")).toBeInTheDocument();
    expect(screen.getByText("PC Nativo / Recomp · 19 dez, 12:54 · 29 KB")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Use a comparação para decidir; nenhum save será modificado automaticamente."
      )
    ).toBeInTheDocument();
  });

  it("keeps button tones faithful to Figma (default on filter dialogs, accent on primary CTAs)", () => {
    expect(feedbackDialogs["2:3155"].actions[1]?.tone).toBe("accent");
    expect(feedbackDialogs["2:3173"].actions[1]?.tone).toBe("accent");
    expect(feedbackDialogs["2:3263"].actions[1]?.tone).toBe("accent");
    expect(feedbackDialogs["2:3313"].actions[1]?.tone).toBe("accent");

    expect(feedbackDialogs["2:3289"].actions[1]?.tone).toBe("default");
    expect(feedbackDialogs["2:3297"].actions[1]?.tone).toBe("default");
    expect(feedbackDialogs["2:3305"].actions[1]?.tone).toBe("default");
  });
});

describe("feedbackDialogs interactions and navigation transitions", () => {
  it.each([
    ["2:3155", "Ver fila", "route-storage"],
    ["2:3173", "Ir à visão geral", "route-overview"],
    ["2:3263", "Confirmar SRM fechado", "route-srm-closed"],
    ["2:3289", "Filtrar por PC", "route-platform-pc"],
    ["2:3297", "Mostrar favoritos", "route-favorites"],
    ["2:3305", "Mostrar atividade de hoje", "route-today"],
    ["2:3313", "Abrir Hollow Knight", "route-hollow-knight"],
  ])("navigates from %s via %s to %s", async (id, buttonLabel, routeTestId) => {
    const user = userEvent.setup();
    const { onClose } = renderDialog(id);

    await user.click(screen.getByRole("button", { name: buttonLabel }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId(routeTestId)).toBeInTheDocument();
  });

  it.each(["2:3155", "2:3173", "2:3263", "2:3313"])(
    "closes %s when clicking Voltar",
    async (id) => {
      const user = userEvent.setup();
      const { onClose } = renderDialog(id);

      await user.click(screen.getByRole("button", { name: "Voltar" }));
      expect(onClose).toHaveBeenCalledTimes(1);
    }
  );

  it.each([
    "2:3165",
    "2:3183",
    "2:3191",
    "2:3199",
    "2:3207",
    "2:3215",
    "2:3223",
    "2:3231",
    "2:3239",
    "2:3247",
    "2:3255",
    "2:3273",
    "2:3281",
    "2:3289",
    "2:3297",
    "2:3305",
    "2:3323",
  ])("closes %s when clicking Fechar", async (id) => {
    const user = userEvent.setup();
    const { onClose } = renderDialog(id);

    await user.click(screen.getByRole("button", { name: "Fechar" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("chains Wave 1 Verificar agora (2:2810) into Wave 2 Varredura solicitada (2:3155)", () => {
    const spec = getDialogSpec("2:2810");
    const apply = spec?.actions.find((action) => action.label === "Aplicar");
    expect(apply?.effect).toEqual({ kind: "openDialog", id: "2:3155" });
    expect(getDialogSpec("2:3155")?.title).toBe("✓ Varredura solicitada");
  });
});
