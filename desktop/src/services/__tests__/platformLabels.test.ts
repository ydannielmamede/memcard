import { describe, expect, it } from "vitest";
import {
  extractJksvFolder,
  formatPlatformLabel,
  isRecompPlatform,
  resolveGamePlatformLabel,
} from "../platformLabels";

describe("platformLabels", () => {
  it("formats Nintendo Switch labels as short Switch instead of Recompilados", () => {
    expect(formatPlatformLabel("Nintendo Switch")).toBe("Switch");
    expect(formatPlatformLabel(" switch ")).toBe("Switch");
    expect(formatPlatformLabel("PC")).toBe("PC");
    expect(formatPlatformLabel("N64")).toBe("N64");
    expect(formatPlatformLabel("Recompilados")).toBe("Recompilados");
  });

  it("keeps isRecompPlatform unchanged for legacy compatibility", () => {
    expect(isRecompPlatform("Recompilados")).toBe(true);
    expect(isRecompPlatform("Nintendo Switch")).toBe(true);
    expect(isRecompPlatform("PC")).toBe(false);
    expect(isRecompPlatform("SNES")).toBe(false);
  });

  it("extracts stable jksvFolder ID from latestRelativePath", () => {
    expect(extractJksvFolder("jksv/Super Mario Odyssey/pc-2026.zip")).toBe("Super Mario Odyssey");
    expect(extractJksvFolder("JKSV\\TOTK\\save.zip")).toBe("TOTK");
    expect(extractJksvFolder("pc/Hades II/save.zip")).toBeNull();
    expect(extractJksvFolder(null)).toBeNull();
  });

  it("distinguishes Switch vs Recompilados using stable jksvFolder match (not display name)", () => {
    const switchGames = [
      { jksvFolder: "SuperMarioOdyssey", source: "recomp" },
      { jksvFolder: "Mario Kart 8 Deluxe", source: "manual" },
    ];

    // Switch games remain "Switch"
    expect(
      resolveGamePlatformLabel(
        {
          platform: "Nintendo Switch",
          latestRelativePath: "jksv/Mario Kart 8 Deluxe/switch-01.zip",
        },
        switchGames,
      ),
    ).toBe("Switch");
    expect(
      resolveGamePlatformLabel(
        {
          platform: "Nintendo Switch",
          latestRelativePath: "jksv/Tears of the Kingdom/switch-02.zip",
        },
        switchGames,
      ),
    ).toBe("Switch");

    // Recomp port matched by stable jksvFolder -> "Recompilados"
    expect(
      resolveGamePlatformLabel(
        {
          platform: "Nintendo Switch",
          latestRelativePath: "jksv/SuperMarioOdyssey/pc-01.zip",
        },
        switchGames,
      ),
    ).toBe("Recompilados");

    // Explicit platform="Recompilados" -> "Recompilados"
    expect(resolveGamePlatformLabel({ platform: "Recompilados" }, [])).toBe("Recompilados");
  });
});
