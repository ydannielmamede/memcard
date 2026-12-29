import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, test, vi } from "vitest";
import { BackendProvider } from "../../../app/providers/BackendContext";
import { DialogProvider } from "../../../app/providers/Dialogs";
import { GamesPage } from "../GamesPage";

const invokeMock = vi.fn();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (...args: unknown[]) => invokeMock(...args),
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn().mockResolvedValue(() => {}),
}));

function renderGames(initialPath: string, variant?: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <DialogProvider>
        <Routes>
          <Route path="/games" element={<GamesPage variant={variant ?? "cards"} />} />
          <Route path="/games/table" element={<GamesPage variant="table" />} />
          <Route path="/games/platform-pc" element={<GamesPage variant="platform-pc" />} />
          <Route path="/games/favorites" element={<GamesPage variant="favorites" />} />
          <Route path="/games/today" element={<GamesPage variant="today" />} />
          <Route path="/games/:slug" element={<div>Detalhe</div>} />
        </Routes>
      </DialogProvider>
    </MemoryRouter>,
  );
}

describe("GamesPage", () => {
  test("renders default cards variant with all 4 games and notice", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    expect(screen.getByRole("heading", { name: "Jogos" })).toBeInTheDocument();
    expect(screen.getByText(/4 jogos catalogados/)).toBeInTheDocument();
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("Zelda: Ocarina of Time")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Sobre a biblioteca" }));
    expect(screen.getByRole("dialog", { name: "A biblioteca não executa jogos" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "☷ Tabela" })).toHaveAttribute("href", "/games/table");
  });

  test("renders table variant with columns and 4 game links", () => {
    renderGames("/games/table", "table");

    expect(screen.getByText("JOGO")).toBeInTheDocument();
    expect(screen.getByText("PLATAFORMA")).toBeInTheDocument();
    expect(screen.getByText("VERSÕES")).toBeInTheDocument();
    expect(screen.getByText("ÚLTIMA ATIVIDADE")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Hollow Knight/ })).toHaveAttribute(
      "href",
      "/games/hollow-knight",
    );
    expect(screen.getByRole("link", { name: "▦ Grade" })).toHaveAttribute("href", "/games");
    expect(screen.queryByText(/A biblioteca não executa jogos/)).not.toBeInTheDocument();
  });

  test("renders platform-pc variant with 3 PC games and active filter pill", () => {
    renderGames("/games/platform-pc", "platform-pc");

    expect(screen.getByText(/3 jogos na plataforma PC/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "✓ PC" })).toHaveAttribute("href", "/games");
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.queryByText("Zelda: Ocarina of Time")).not.toBeInTheDocument();
  });

  test("renders favorites variant with 2 favorite games", () => {
    renderGames("/games/favorites", "favorites");

    expect(screen.getByText(/2 jogos marcados como favoritos/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "★ Favoritos" })).toHaveAttribute("href", "/games");
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.queryByText("Celeste")).not.toBeInTheDocument();
    expect(screen.queryByText("Zelda: Ocarina of Time")).not.toBeInTheDocument();
  });

  test("renders today variant with 3 games updated today", () => {
    renderGames("/games/today", "today");

    expect(screen.getByText(/3 jogos com atividade hoje/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "✓ Hoje" })).toHaveAttribute("href", "/games");
    expect(screen.getByText("Hollow Knight")).toBeInTheDocument();
    expect(screen.getByText("Celeste")).toBeInTheDocument();
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument();
    expect(screen.queryByText("Zelda: Ocarina of Time")).not.toBeInTheDocument();
  });

  test("filters catalog locally with search input and shows empty state", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    const input = screen.getByRole("searchbox", { name: "Buscar jogo" });
    await user.type(input, "zelda");

    expect(screen.getByText("Zelda: Ocarina of Time")).toBeInTheDocument();
    expect(screen.queryByText("Hollow Knight")).not.toBeInTheDocument();
    expect(screen.getByText(/1 jogo encontrado/)).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, "inexistente");
    expect(screen.getByText("Nenhum jogo encontrado")).toBeInTheDocument();
  });

  test("navigates between cards and table views", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    await user.click(screen.getByRole("link", { name: "☷ Tabela" }));
    expect(screen.getByText("PLATAFORMA")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "▦ Grade" }));
    expect(screen.getByText(/4 jogos catalogados/)).toBeInTheDocument();
  });

  test("opens expected Figma dialog IDs from toolbar triggers", async () => {
    const user = userEvent.setup();
    renderGames("/games", "cards");

    await user.click(screen.getByRole("button", { name: "Abrir busca avançada" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3313");
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Plataformas ▾" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3289");
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "☆ Favoritos" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3297");
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Atividade ▾" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("data-dialog-id", "2:3305");
  });
});

describe("GamesPage (live Tauri Switch vs Recompilados filter & discreet SyncOriginBadge)", () => {
  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    invokeMock.mockReset();
  });

  test("separates Switch and Recompilados pills and filters Recompilados strictly", async () => {
    const user = userEvent.setup();
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};

    const sampleGames = [
      {
        id: 1,
        name: "Mario Kart 8 Deluxe",
        platform: "Nintendo Switch",
        isFavorite: false,
        versionCount: 2,
        openConflicts: 0,
        lastModified: "2026-12-28T14:10:00Z",
        latestRelativePath: "jksv/Mario Kart 8 Deluxe/switch-01.zip",
      },
      {
        id: 2,
        name: "Tears of the Kingdom",
        platform: "Nintendo Switch",
        isFavorite: false,
        versionCount: 1,
        openConflicts: 0,
        lastModified: "2026-12-28T15:20:00Z",
        latestRelativePath: "jksv/Tears of the Kingdom/switch-02.zip",
      },
      {
        id: 3,
        name: "Super Mario Odyssey",
        platform: "Nintendo Switch",
        isFavorite: false,
        versionCount: 3,
        openConflicts: 0,
        lastModified: "2026-12-28T22:05:00Z",
        latestRelativePath: "jksv/SuperMarioOdyssey/pc-01.zip",
      },
    ];

    invokeMock.mockImplementation(async (cmd: string) => {
      if (cmd === "app_get_status") {
        return {
          appVersion: "0.4.0",
          dataDir: "/tmp/d",
          logPath: "/tmp/d/l",
          dbPath: "/tmp/d/db",
          keyring: { available: true, backend: "secret-service", message: "OK" },
          server: {
            baseUrl: "http://127.0.0.1:8000",
            credentialRef: "memcard-server-token",
            allowInsecureLocalHttp: true,
            apiVersion: "memcard-v1",
            userName: "daniel",
            userRole: "admin",
            scopes: ["read", "write"],
            allowRestore: true,
            status: "connected",
          },
          hasCachedOverview: false,
          pcAgentInstalled: true,
          steamDetected: false,
          retroarchDetected: false,
          webdavConfigured: true,
        };
      }
      if (cmd === "settings_get") return { theme: "dark", compact: false, allowInsecureLocalHttp: true };
      if (cmd === "automations_list") return [];
      if (cmd === "steam_detect") return { steamRoots: [], shortcutsFiles: [] };
      if (cmd === "webdav_get_profile") return null;
      if (cmd === "operations_list") return [];
      if (cmd === "pc_agent_status") return { installed: true, configPath: "", configExists: true, stateDir: "", games: [], message: "" };
      if (cmd === "switch_agent_status") {
        return {
          installed: true,
          configPath: "",
          configExists: true,
          rcloneRemoteConfigured: true,
          games: [
            { name: "Odyssey Port", jksvFolder: "SuperMarioOdyssey", source: "recomp", profile: "default", localDir: "", exists: true, wrapped: false },
          ],
          message: "",
        };
      }
      if (cmd === "server_fetch_me") return { apiVersion: "1", authType: "token", userName: "daniel", userRole: "admin", scopes: ["read", "write"], allowRestore: true, tokenPrefix: "abc" };
      if (cmd === "server_get_overview") return { gamesCount: 3, versionsCount: 6, openConflicts: 0, savesBytes: 1024, diskFreeBytes: 1024, dbOk: true, scannerAlive: true, agentsOnline: 1, agentsTotal: 1, pendingJobs: 0, fromCache: false, fetchedAt: "2026-12-29T01:44:00Z" };
      if (cmd === "server_list_games") {
        return { games: sampleGames, page: 1, numPages: 1, total: 3, fromCache: false, fetchedAt: "2026-12-29T01:44:00Z" };
      }
      if (cmd === "games_local_sync_statuses") {
        return sampleGames.map((g) => ({ gameId: g.id, state: "synced", recommendedAction: "none", reason: "ok", confidence: "exact_hash" }));
      }
      return null;
    });

    render(
      <BackendProvider>
        <DialogProvider>
          <MemoryRouter initialEntries={["/games"]}>
            <Routes>
              <Route path="/games" element={<GamesPage />} />
              <Route path="/games/:id" element={<div>Detalhe</div>} />
            </Routes>
          </MemoryRouter>
        </DialogProvider>
      </BackendProvider>,
    );

    const switchPill = await screen.findByRole("button", { name: "Switch" });
    const recompPill = screen.getByRole("button", { name: "Recompilados" });
    expect(switchPill).toBeInTheDocument();
    expect(recompPill).toBeInTheDocument();

    // Switch to table/list view to verify exact platform column labels
    await user.click(screen.getByRole("button", { name: "Lista" }));
    await waitFor(() => {
      expect(screen.getByText("Mario Kart 8 Deluxe")).toBeInTheDocument();
    });
    expect(screen.getAllByText("Switch").length).toBeGreaterThanOrEqual(2);

    // Filter strictly by Recompilados -> excludes Mario Kart and Tears of the Kingdom
    await user.click(recompPill);
    await waitFor(() => {
      expect(screen.queryByText("Mario Kart 8 Deluxe")).not.toBeInTheDocument();
    });
    expect(screen.queryByText("Tears of the Kingdom")).not.toBeInTheDocument();
    expect(screen.getByText("Super Mario Odyssey")).toBeInTheDocument();

    // Filter strictly by Switch -> excludes Super Mario Odyssey
    await user.click(switchPill);
    await waitFor(() => {
      expect(screen.getByText("Mario Kart 8 Deluxe")).toBeInTheDocument();
    });
    expect(screen.getByText("Tears of the Kingdom")).toBeInTheDocument();
    expect(screen.queryByText("Super Mario Odyssey")).not.toBeInTheDocument();
  });
});
