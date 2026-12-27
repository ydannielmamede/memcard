import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  SrmParsersEditor,
  suggestParserTitle,
  type SrmParserDraft,
} from "../components/SrmParsersEditor";

const SAVED_HYDRA: SrmParserDraft = {
  key: "saved-1",
  parserId: "179768919582479927",
  configTitle: "MemCard — Windows (Proton)",
  romDirectory: "/home/dannielmamede/hydra-games",
  disabled: false,
  saved: {
    parserId: "179768919582479927",
    configTitle: "MemCard — Windows (Proton)",
    romDirectory: "/home/dannielmamede/hydra-games",
    compatToolName: "proton_experimental",
    disabled: false,
    directoryExists: true,
  },
};

describe("suggestParserTitle", () => {
  it("builds a title from folder basename and disambiguates collisions", () => {
    expect(suggestParserTitle("/mnt/hd2/Jogos/", [])).toBe("MemCard — Windows (Proton · Jogos)");
    expect(suggestParserTitle("/mnt/hd2/Jogos", ["MemCard — Windows (Proton · Jogos)"])).toBe(
      "MemCard — Windows (Proton · Jogos) (2)",
    );
    expect(
      suggestParserTitle("/mnt/hd2/Jogos", [
        "MemCard — Windows (Proton · Jogos)",
        "memcard — windows (proton · jogos) (2)",
      ]),
    ).toBe("MemCard — Windows (Proton · Jogos) (3)");
    expect(suggestParserTitle("", [])).toBe("MemCard — Windows (Proton)");
  });
});

describe("SrmParsersEditor", () => {
  it("renders saved parsers, external count and triggers add/remove/pick/reset callbacks", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const onAddEmpty = vi.fn();
    const onPickAndAdd = vi.fn();
    const onPickForRow = vi.fn();
    const onRemove = vi.fn();
    const onReset = vi.fn();

    render(
      <SrmParsersEditor
        drafts={[
          SAVED_HYDRA,
          {
            key: "new-2",
            parserId: null,
            configTitle: "MemCard — HD2",
            romDirectory: "/mnt/hd2/Jogos",
            disabled: false,
          },
        ]}
        externalParsersCount={2}
        srmUserDataDirs={["/home/dannielmamede/.config/steam-rom-manager/userData"]}
        disabled={false}
        isDirty={true}
        onChange={onChange}
        onAddEmpty={onAddEmpty}
        onPickAndAdd={onPickAndAdd}
        onPickForRow={onPickForRow}
        onRemove={onRemove}
        onReset={onReset}
      />,
    );

    expect(screen.getByDisplayValue("MemCard — Windows (Proton)")).toBeInTheDocument();
    expect(screen.getByDisplayValue("/home/dannielmamede/hydra-games")).toBeInTheDocument();
    expect(screen.getByText("Salvo")).toBeInTheDocument();
    expect(screen.getByText("Pasta acessível")).toBeInTheDocument();
    expect(screen.getByText("Novo")).toBeInTheDocument();
    expect(screen.getByText("2 parser(s) externo(s) serão preservados.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "+ Pasta Windows (Proton)" }));
    expect(onAddEmpty).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Alterar pasta para parser 2" }));
    expect(onPickForRow).toHaveBeenCalledWith("new-2", "/mnt/hd2/Jogos");

    await user.click(screen.getByRole("button", { name: "Remover parser MemCard — HD2" }));
    expect(onRemove).toHaveBeenCalledWith("new-2");

    await user.click(screen.getByRole("button", { name: "Restaurar salvos" }));
    expect(onReset).toHaveBeenCalledTimes(1);
    expect(onPickAndAdd).not.toHaveBeenCalled();
  });

  it("shows inline validation errors for missing MemCard prefix and duplicate entries", () => {
    render(
      <SrmParsersEditor
        drafts={[
          {
            key: "a",
            parserId: null,
            configTitle: "Jogos HD2",
            romDirectory: "/mnt/hd2/Jogos",
            disabled: false,
          },
          {
            key: "b",
            parserId: null,
            configTitle: "MemCard — Duplicado",
            romDirectory: "/mnt/hd2/Jogos/",
            disabled: false,
          },
          {
            key: "c",
            parserId: null,
            configTitle: "memcard — duplicado",
            romDirectory: "/mnt/hd3/Outros",
            disabled: false,
          },
        ]}
        externalParsersCount={0}
        srmUserDataDirs={["/home/user/.config/steam-rom-manager/userData"]}
        disabled={false}
        isDirty={true}
        onChange={vi.fn()}
        onAddEmpty={vi.fn()}
        onPickAndAdd={vi.fn()}
        onPickForRow={vi.fn()}
        onRemove={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    expect(
      screen.getAllByText(/O nome "Jogos HD2" deve começar com "MemCard"\./).length,
    ).toBeGreaterThanOrEqual(1);
    expect(
      screen.getAllByText(/Diretório duplicado: "\/mnt\/hd2\/Jogos"\./).length,
    ).toBeGreaterThanOrEqual(1);
    expect(
      screen.getAllByText(/Nome duplicado: "MemCard — Duplicado"\./).length,
    ).toBeGreaterThanOrEqual(1);
  });

  it("shows Flatpak mount hint when SRM is Flatpak and a directory is outside /home", () => {
    render(
      <SrmParsersEditor
        drafts={[
          {
            key: "flatpak-hd",
            parserId: null,
            configTitle: "MemCard — HD2",
            romDirectory: "/mnt/hd2/Jogos",
            disabled: false,
          },
        ]}
        externalParsersCount={0}
        srmUserDataDirs={[
          "/home/user/.var/app/com.steamgriddb.steam-rom-manager/config/steam-rom-manager/userData",
        ]}
        disabled={false}
        isDirty={false}
        onChange={vi.fn()}
        onAddEmpty={vi.fn()}
        onPickAndAdd={vi.fn()}
        onPickForRow={vi.fn()}
        onRemove={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    expect(screen.getByRole("note")).toHaveTextContent(/Flatpak/i);
    expect(screen.getByRole("note")).toHaveTextContent(/Flatseal/i);
  });

  it("allows renamed legacy default parserId without MemCard prefix", () => {
    render(
      <SrmParsersEditor
        drafts={[
          {
            key: "legacy",
            parserId: "179768919582479927",
            configTitle: "Hydra Principal",
            romDirectory: "/home/user/hydra-games",
            disabled: false,
            saved: {
              parserId: "179768919582479927",
              configTitle: "Hydra Principal",
              romDirectory: "/home/user/hydra-games",
              compatToolName: "proton_experimental",
              disabled: false,
              directoryExists: true,
            },
          },
          {
            key: "extra",
            parserId: null,
            configTitle: "MemCard — HD2",
            romDirectory: "/mnt/hd2/Jogos",
            disabled: false,
          },
        ]}
        externalParsersCount={0}
        srmUserDataDirs={["/home/user/.config/steam-rom-manager/userData"]}
        disabled={false}
        isDirty={true}
        onChange={vi.fn()}
        onAddEmpty={vi.fn()}
        onPickAndAdd={vi.fn()}
        onPickForRow={vi.fn()}
        onRemove={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("supports switching parser kind to switch_recomp and allows same folder across kinds", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const onAddRecomp = vi.fn();

    render(
      <SrmParsersEditor
        drafts={[
          {
            key: "win",
            parserId: null,
            configTitle: "MemCard — Windows (Proton)",
            romDirectory: "/mnt/hd500",
            parserKind: "windows",
            disabled: false,
          },
          {
            key: "recomp",
            parserId: null,
            configTitle: "MemCard — Nativos / Recompilados",
            romDirectory: "/mnt/hd500",
            parserKind: "switch_recomp",
            disabled: false,
          },
        ]}
        externalParsersCount={0}
        srmUserDataDirs={["/home/user/.config/steam-rom-manager/userData"]}
        disabled={false}
        isDirty={true}
        onChange={onChange}
        onAddEmpty={vi.fn()}
        onAddRecomp={onAddRecomp}
        onPickAndAdd={vi.fn()}
        onPickForRow={vi.fn()}
        onRemove={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    const firstGroup = screen.getByRole("group", { name: "Tipo de conteúdo do parser 1" });
    const recompBtn = Array.from(firstGroup.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Nativos / Recompilados",
    );
    expect(recompBtn).toBeDefined();
    await user.click(recompBtn!);
    expect(onChange).toHaveBeenCalledWith("win", { parserKind: "switch_recomp" });

    await user.click(screen.getByRole("button", { name: "+ Pasta Nativos / Recompilados" }));
    expect(onAddRecomp).toHaveBeenCalledTimes(1);
    expect(suggestParserTitle("/mnt/hd500", [], "switch_recomp")).toBe(
      "MemCard — Nativos / Recompilados (hd500)",
    );
  });

  it("shows Proton tool picker for windows parsers and native note for switch_recomp", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();

    render(
      <SrmParsersEditor
        drafts={[
          {
            key: "win",
            parserId: null,
            configTitle: "MemCard — Windows (Proton)",
            romDirectory: "/games/win",
            parserKind: "windows",
            compatToolName: "proton_experimental",
            disabled: false,
          },
          {
            key: "recomp",
            parserId: null,
            configTitle: "MemCard — Nativos / Recompilados",
            romDirectory: "/games/recomp",
            parserKind: "switch_recomp",
            disabled: false,
          },
        ]}
        protonTools={[
          {
            id: "proton_experimental",
            displayName: "Proton - Experimental",
            source: "steam",
            path: "/steam/common/Proton - Experimental",
            healthy: true,
            healthReason: null,
            isDefaultRecommended: true,
          },
          {
            id: "custom_tool",
            displayName: "Custom Proton Tool",
            source: "custom",
            path: "/steam/compatibilitytools.d/custom_tool",
            healthy: true,
            healthReason: null,
            isDefaultRecommended: false,
          },
        ]}
        externalParsersCount={0}
        srmUserDataDirs={["/home/user/.config/steam-rom-manager/userData"]}
        disabled={false}
        isDirty={true}
        onChange={onChange}
        onAddEmpty={vi.fn()}
        onPickAndAdd={vi.fn()}
        onPickForRow={vi.fn()}
        onRemove={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    expect(
      screen.getByText(/Jogos nativos e recompilados rodam diretamente no Linux, sem Proton/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Versão do Proton do parser 1" }));
    await user.click(screen.getByRole("option", { name: /Custom Proton Tool/i }));
    expect(onChange).toHaveBeenCalledWith("win", { compatToolName: "custom_tool" });
  });
});
