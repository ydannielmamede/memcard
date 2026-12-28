import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { UiPrefsProvider, useUiPrefs } from "../../../app/providers/UiPrefs";
import { prefersReducedMotion, shouldAnimateExit, usePresence } from "../../../styles/motion";
import { Collapsible } from "../Collapsible";
import { GameCardSkeletonGrid, Skeleton } from "../Skeleton";

function PresenceDemo({ open }: { open: boolean }) {
  const { mounted, state, onAnimationEnd } = usePresence(open, 180);
  if (!mounted) return <div data-testid="presence-empty">closed</div>;
  return (
    <div data-testid="presence-box" data-state={state} onAnimationEnd={onAnimationEnd}>
      overlay
    </div>
  );
}

function ReducedMotionToggle() {
  const { reducedMotion, toggleReducedMotion } = useUiPrefs();
  return (
    <button type="button" onClick={toggleReducedMotion}>
      {reducedMotion ? "reduced:on" : "reduced:off"}
    </button>
  );
}

describe("Motion primitives", () => {
  beforeEach(() => {
    window.localStorage.clear();
    delete document.documentElement.dataset.reducedMotion;
  });

  it("toggles data-open and aria-hidden in Collapsible", () => {
    const { rerender } = render(
      <Collapsible open={false}>
        <span>Conteúdo interno</span>
      </Collapsible>,
    );
    const content = screen.getByText("Conteúdo interno");
    const root = content.closest("[data-open]");
    expect(root).toHaveAttribute("data-open", "false");
    expect(root).toHaveAttribute("aria-hidden", "true");

    rerender(
      <Collapsible open>
        <span>Conteúdo interno</span>
      </Collapsible>,
    );
    expect(root).toHaveAttribute("data-open", "true");
    expect(root).toHaveAttribute("aria-hidden", "false");
  });

  it("unmounts immediately in jsdom via shouldAnimateExit guard", () => {
    expect(shouldAnimateExit()).toBe(false);
    const { rerender } = render(<PresenceDemo open />);
    expect(screen.getByTestId("presence-box")).toBeInTheDocument();

    rerender(<PresenceDemo open={false} />);
    expect(screen.getByTestId("presence-empty")).toBeInTheDocument();
  });

  it("renders Skeleton and GameCardSkeletonGrid", () => {
    render(
      <div>
        <Skeleton width={120} height={16} />
        <GameCardSkeletonGrid count={4} />
      </div>,
    );
    expect(screen.getByRole("status", { name: "Carregando jogos…" })).toBeInTheDocument();
  });

  it("persists reducedMotion preference in UiPrefsProvider", async () => {
    const user = userEvent.setup();
    render(
      <UiPrefsProvider>
        <ReducedMotionToggle />
      </UiPrefsProvider>,
    );

    expect(screen.getByRole("button", { name: "reduced:off" })).toBeInTheDocument();
    expect(document.documentElement.dataset.reducedMotion).toBe("false");
    expect(prefersReducedMotion()).toBe(false);

    await user.click(screen.getByRole("button", { name: "reduced:off" }));
    expect(screen.getByRole("button", { name: "reduced:on" })).toBeInTheDocument();
    expect(document.documentElement.dataset.reducedMotion).toBe("true");
    expect(window.localStorage.getItem("memcard.reducedMotion")).toBe("true");
    expect(prefersReducedMotion()).toBe(true);
  });
});
