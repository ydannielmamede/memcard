import { act, render, screen } from "@testing-library/react";
import { useSyncExternalStore } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { LiveGamePill } from "../LiveGamePill";

type MockBackend = {
  pcAgent: null | {
    activeGame?: string | null;
    recentEvents?: Array<{ game?: string; phase?: string; status?: string }>;
  };
};

const store = vi.hoisted(() => {
  let state: MockBackend = { pcAgent: null };
  const listeners = new Set<() => void>();
  return {
    get: () => state,
    set: (next: MockBackend) => {
      state = next;
      listeners.forEach((fn) => fn());
    },
    subscribe: (fn: () => void) => {
      listeners.add(fn);
      return () => {
        listeners.delete(fn);
      };
    },
  };
});

vi.mock("../../app/providers/BackendContext", () => ({
  useBackend: () => useSyncExternalStore(store.subscribe, store.get),
}));

function renderPill() {
  return render(
    <MemoryRouter>
      <LiveGamePill />
    </MemoryRouter>,
  );
}

describe("LiveGamePill", () => {
  it("stays hidden when no game is active", () => {
    store.set({ pcAgent: { activeGame: null, recentEvents: [] } });
    renderPill();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows pre_launch syncing state", () => {
    store.set({
      pcAgent: {
        activeGame: "Hollow Knight",
        recentEvents: [{ game: "Hollow Knight", phase: "pre_launch", status: "syncing" }],
      },
    });
    renderPill();
    expect(screen.getByRole("status")).toHaveTextContent("Baixando save · Hollow Knight");
  });

  it("shows running state and transitions to done flash when game closes", () => {
    store.set({
      pcAgent: {
        activeGame: "Hollow Knight",
        recentEvents: [{ game: "Hollow Knight", phase: "running", status: "ok" }],
      },
    });
    renderPill();
    expect(screen.getByRole("status")).toHaveTextContent("Jogando agora · Hollow Knight");

    act(() => {
      store.set({
        pcAgent: {
          activeGame: null,
          recentEvents: [{ game: "Hollow Knight", phase: "post_exit", status: "ok" }],
        },
      });
    });
    expect(screen.getByRole("status")).toHaveTextContent("Salvo na nuvem · Hollow Knight");
  });
});
