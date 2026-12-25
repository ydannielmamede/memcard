import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { SystemDiskDto } from "../../../services/types";
import { AddLibraryDialog } from "../components/AddLibraryDialog";

const HOME_DISK: SystemDiskDto = {
  device: "/dev/nvme0n1p3",
  mountPoint: "/home",
  label: "home",
  filesystem: "ext4",
  diskKind: "ssd",
  totalBytes: 500 * 1024 ** 3,
  freeBytes: 184 * 1024 ** 3,
  usedPct: 63.2,
  writable: false,
  suggestedPath: "/home/dannielmamede",
  supportsLinuxPrefixes: true,
  lowSpaceWarning: false,
  existingLibraryPath: null,
  steamLibraryPaths: [],
};

const ROOT_DISK: SystemDiskDto = {
  device: "/dev/nvme0n1p2",
  mountPoint: "/",
  label: "Sistema (/)",
  filesystem: "ext4",
  diskKind: "ssd",
  totalBytes: 120 * 1024 ** 3,
  freeBytes: 42 * 1024 ** 3,
  usedPct: 65.0,
  writable: false,
  suggestedPath: null,
  supportsLinuxPrefixes: true,
  lowSpaceWarning: false,
  existingLibraryPath: null,
  steamLibraryPaths: [],
};

describe("AddLibraryDialog", () => {
  it("renders readable CommandErrorDto message instead of [object Object]", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockRejectedValue({
      code: "PERMISSION_DENIED",
      message: "Sem permissão em /mnt/protegido/MemCardLibrary.",
      retryable: false,
      details: null,
    });

    render(
      <AddLibraryDialog
        open
        disks={[HOME_DISK]}
        loadingDisks={false}
        submitting={false}
        onClose={vi.fn()}
        onSubmit={onSubmit}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Criar biblioteca" }));
    await waitFor(() =>
      expect(screen.getByText("Sem permissão em /mnt/protegido/MemCardLibrary.")).toBeInTheDocument(),
    );
    expect(screen.queryByText(/\[object Object\]/i)).not.toBeInTheDocument();
  });

  it("auto-selects /home with suggestedPath preview and submits resolved $HOME", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();

    render(
      <AddLibraryDialog
        open
        disks={[ROOT_DISK, HOME_DISK]}
        loadingDisks={false}
        submitting={false}
        onClose={onClose}
        onSubmit={onSubmit}
      />,
    );

    expect(screen.getByText("Pasta pessoal resolvida")).toBeInTheDocument();
    expect(screen.getByText(/\/home\/dannielmamede\/MemCardLibrary/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /\/home/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: /^\/ / })).toHaveAttribute("aria-checked", "false");

    await user.click(screen.getByRole("button", { name: "Criar biblioteca" }));
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({ parentPath: "/home/dannielmamede" }),
      ),
    );
  });

  it("does not auto-select readonly / and opens custom folder picker on click", async () => {
    const user = userEvent.setup();
    const onPickFolder = vi.fn().mockResolvedValue("/mnt/jogos");

    render(
      <AddLibraryDialog
        open
        disks={[ROOT_DISK]}
        loadingDisks={false}
        submitting={false}
        onClose={vi.fn()}
        onSubmit={vi.fn()}
        onPickFolder={onPickFolder}
      />,
    );

    expect(screen.getByText("Requer subpasta")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /^\/ / })).toHaveAttribute("aria-checked", "false");

    await user.click(screen.getByRole("radio", { name: /^\/ / }));
    await waitFor(() => expect(onPickFolder).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByDisplayValue("/mnt/jogos")).toBeInTheDocument());
  });

  it("shows readable error when onPickFolder rejects with CommandErrorDto", async () => {
    const user = userEvent.setup();
    const onPickFolder = vi.fn().mockRejectedValue({
      code: "UNEXPECTED_ERROR",
      message: "Seletor de pastas indisponível neste ambiente.",
      retryable: false,
      details: null,
    });

    render(
      <AddLibraryDialog
        open
        disks={[ROOT_DISK]}
        loadingDisks={false}
        submitting={false}
        onClose={vi.fn()}
        onSubmit={vi.fn()}
        onPickFolder={onPickFolder}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Escolher pasta…" }));
    await waitFor(() =>
      expect(
        screen.getByText("Seletor de pastas indisponível neste ambiente."),
      ).toBeInTheDocument(),
    );
  });
});
