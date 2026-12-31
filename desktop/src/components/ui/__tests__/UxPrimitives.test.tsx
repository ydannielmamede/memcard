import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ActionMenu } from "../ActionMenu";
import { ConfirmDialog } from "../ConfirmDialog";
import { SaveOriginComparisonCard } from "../../../features/games/components/SaveOriginComparisonCard";
import type { GameSyncComparisonDto } from "../../../services/types";

function makeComparison(overrides: Partial<GameSyncComparisonDto> = {}): GameSyncComparisonDto {
  return {
    gameId: 1,
    state: "synced",
    recommendedAction: "none",
    reason: "Em dia",
    confidence: "state_and_mtime",
    local: {
      exists: true,
      source: "pc_agent",
      path: "/saves/hollow",
      fileCount: 12,
      totalBytes: 4096,
      modifiedAt: "2026-12-27T19:40:00Z",
      lastSyncedAt: "2026-12-27T19:40:00Z",
      lastSyncedHash: null,
      lastRemoteZip: null,
      sha256: null,
    },
    server: {
      latestVersionId: 10,
      filename: "save.zip",
      modifiedAt: "2026-12-27T19:40:00Z",
      size: 4096,
      sha256: "abc123",
      device: "Linux",
      openConflicts: 0,
    },
    ...overrides,
  };
}

describe("ActionMenu", () => {
  it("renders floating menu inside document.body via portal and closes on Escape", async () => {
    const user = userEvent.setup();
    const onEdit = vi.fn();
    const onDelete = vi.fn();

    const { container } = render(
      <ActionMenu
        ariaLabel="Mais ações do jogo"
        items={[
          { id: "edit", label: "Editar nota", onSelect: onEdit },
          { id: "del", label: "Excluir…", danger: true, dividerBefore: true, onSelect: onDelete },
        ]}
      />,
    );

    const trigger = screen.getByRole("button", { name: "Mais ações do jogo" });
    await user.click(trigger);

    const menu = screen.getByRole("menu");
    expect(container.contains(menu)).toBe(false);
    expect(document.body.contains(menu)).toBe(true);
    expect(menu.style.top).not.toBe("");
    expect(menu.style.left).not.toBe("");

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    await user.click(trigger);
    await user.click(screen.getByRole("menuitem", { name: "Editar nota" }));
    expect(onEdit).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });
});

describe("ConfirmDialog", () => {
  it("renders alertdialog, shows consequence, and gates confirmation with requireKeyword", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();

    render(
      <ConfirmDialog
        open
        title="Excluir versão?"
        description="A versão será apagada."
        consequence="Não será possível desfazer esta exclusão."
        confirmLabel="Excluir versão"
        tone="danger"
        requireKeyword="CONFIRMAR"
        onCancel={onCancel}
        onConfirm={onConfirm}
      />,
    );

    const dialog = screen.getByRole("alertdialog", { name: "Excluir versão?" });
    expect(within(dialog).getByText("Não será possível desfazer esta exclusão.")).toBeInTheDocument();

    const confirmBtn = within(dialog).getByRole("button", { name: "Excluir versão" });
    expect(confirmBtn).toBeDisabled();

    await user.type(within(dialog).getByPlaceholderText("CONFIRMAR"), "CONFIRMAR");
    expect(confirmBtn).toBeEnabled();
    await user.click(confirmBtn);
    expect(onConfirm).toHaveBeenCalledTimes(1);

    await user.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});

describe("SaveOriginComparisonCard", () => {
  it("resume a sincronização e só revela os arquivos ao abrir os detalhes", async () => {
    const user = userEvent.setup();
    render(<SaveOriginComparisonCard comparison={makeComparison()} canPush canPull />);
    expect(screen.getByText("Saves em dia")).toBeVisible();
    expect(screen.getByText(/Última sincronização/)).toBeVisible();
    const disclosure = screen.getByText("Detalhes");
    expect(disclosure.closest("details")).not.toHaveAttribute("open");
    await user.click(disclosure);
    expect(screen.getByText("/saves/hollow")).toBeVisible();
    expect(screen.getByText("save.zip")).toBeVisible();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("expõe as duas versões e as ações quando os saves divergem", async () => {
    const user = userEvent.setup();
    const onPull = vi.fn();
    render(
      <SaveOriginComparisonCard
        comparison={makeComparison({ state: "diverged" })}
        canPush canPull onPush={vi.fn()} onPull={onPull}
      />,
    );
    expect(screen.getByText("Detalhes").closest("details")).toHaveAttribute("open");
    expect(screen.getByText("/saves/hollow")).toBeVisible();
    expect(screen.getByText("save.zip")).toBeVisible();
    expect(screen.getByRole("button", { name: "Enviar deste PC" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Baixar do servidor" }));
    expect(onPull).toHaveBeenCalledOnce();
  });

  it("renders honest 'Sem verificação local' instead of 'Sincronizado' when unverified", () => {
    render(
      <SaveOriginComparisonCard
        comparison={makeComparison({
          state: "unverified",
          confidence: "agent_only",
          recommendedAction: "none",
          local: {
            exists: false,
            source: "pc_agent",
            path: null,
            fileCount: 0,
            totalBytes: 0,
            modifiedAt: null,
            lastSyncedAt: null,
            lastSyncedHash: null,
            lastRemoteZip: null,
            sha256: null,
          },
        })}
      />,
    );

    expect(screen.getByText("Não foi possível verificar o save neste PC")).toBeVisible();
    expect(screen.queryByText("Saves em dia")).not.toBeInTheDocument();
  });
});
