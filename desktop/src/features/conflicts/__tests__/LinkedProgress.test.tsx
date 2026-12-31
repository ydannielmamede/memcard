import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { tauriClient, type LinkedSaveSet } from "../../../services/tauriClient";
import { LinkedProgress } from "../components/LinkedProgress";

vi.mock("../../../services/tauriClient", () => ({
  tauriClient: { pickLocalDirectory: vi.fn(), reviewExternalSave: vi.fn(), importExternalSave: vi.fn(), listSaveSets: vi.fn(), reviewSaveSet: vi.fn(), chooseSaveSet: vi.fn() },
  normalizeCommandError: (error: Error) => error,
}));

const game: LinkedSaveSet = { agent: "pc", game: "Piloto", profile: "main", player: "alex" };
const review = {
  review: "a".repeat(64), action: "conflict", remote: 7,
  local_modified: 1700000000, uploaded: "2026-12-29T15:00:00Z",
  local_bytes: 4096, remote_bytes: 8096, undo: false,
};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(tauriClient.listSaveSets).mockResolvedValue([game]);
  vi.mocked(tauriClient.reviewSaveSet).mockResolvedValue(review);
});

describe("Progresso vinculado", () => {
  it("pede confirmação e descarta uma comparação vencida", async () => {
    const user = userEvent.setup();
    vi.mocked(tauriClient.chooseSaveSet).mockRejectedValue(new Error("As versões mudaram."));
    render(<LinkedProgress canWrite />);
    await user.click(await screen.findByText("Comparar progresso"));
    expect(await screen.findByText(/Nuvem · Aparelho 7/)).toBeVisible();
    await user.click(screen.getByText("Continuar da nuvem"));
    expect(tauriClient.chooseSaveSet).not.toHaveBeenCalled();
    await user.click(await screen.findByText("Confirmar escolha"));
    expect(tauriClient.chooseSaveSet).toHaveBeenCalledWith(game, "remote", review.review);
    expect(await screen.findByText("As versões mudaram.")).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Continuar da nuvem" })).toBeNull());
  });

  it("só permite desfazer após outra comparação validada", async () => {
    const user = userEvent.setup();
    vi.mocked(tauriClient.reviewSaveSet).mockResolvedValue({ ...review, action: "confirm", undo: true });
    render(<LinkedProgress canWrite />);
    await user.click(await screen.findByText("Comparar progresso"));
    await user.click(await screen.findByText("Desfazer escolha"));
    await user.click(await screen.findByText("Confirmar escolha"));
    expect(tauriClient.chooseSaveSet).toHaveBeenCalledWith(game, "undo", review.review);
    expect(await screen.findByText(/Versão confirmada neste PC/)).toBeVisible();
  });

  it("confirma a cópia externa pela identidade revisada e descarta a comparação após importar", async () => {
    const user = userEvent.setup();
    vi.mocked(tauriClient.reviewSaveSet).mockResolvedValue({ ...review, action: "confirm", confirmed_here: true });
    vi.mocked(tauriClient.pickLocalDirectory).mockResolvedValue("/mnt/copy");
    vi.mocked(tauriClient.reviewExternalSave).mockResolvedValue({ review: "b".repeat(64), files: 2, bytes: 300, changed: 1 });
    render(<LinkedProgress canWrite />);
    await user.click(await screen.findByText("Comparar progresso"));
    await user.click(await screen.findByText("Importar uma cópia externa"));
    await user.click(screen.getByText("Comparar pasta…"));
    expect(await screen.findByText(/1 de 2 arquivos diferentes/)).toBeVisible();
    expect(tauriClient.importExternalSave).not.toHaveBeenCalled();
    await user.click(screen.getByText("Importar e sincronizar"));
    expect(tauriClient.importExternalSave).toHaveBeenCalledWith(game, "/mnt/copy", "b".repeat(64));
    expect(await screen.findByText(/Cópia confirmada neste PC/)).toBeVisible();
    expect(screen.queryByText("Comparar pasta…")).toBeNull();
  });

  it("preserva a consulta em modo de leitura", async () => {
    const user = userEvent.setup();
    render(<LinkedProgress canWrite={false} />);
    await user.click(await screen.findByText("Comparar progresso"));
    expect(await screen.findByText(/Este PC ·/)).toBeVisible();
    expect(screen.queryByText("Continuar deste PC")).toBeNull();
    expect(screen.queryByText("Continuar da nuvem")).toBeNull();
  });
});
