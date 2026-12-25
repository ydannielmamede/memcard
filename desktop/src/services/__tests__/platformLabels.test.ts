import { describe, expect, it } from "vitest";
import { formatPlatformLabel, isRecompPlatform } from "../platformLabels";

describe("platformLabels", () => {
  it("maps legacy Nintendo Switch labels to Recompilados for display", () => {
    expect(formatPlatformLabel("Nintendo Switch")).toBe("Recompilados");
    expect(formatPlatformLabel(" switch ")).toBe("Recompilados");
    expect(formatPlatformLabel("PC")).toBe("PC");
    expect(formatPlatformLabel("N64")).toBe("N64");
  });

  it("detects recomp and legacy switch platforms", () => {
    expect(isRecompPlatform("Recompilados")).toBe(true);
    expect(isRecompPlatform("Nintendo Switch")).toBe(true);
    expect(isRecompPlatform("PC")).toBe(false);
    expect(isRecompPlatform("SNES")).toBe(false);
  });
});
