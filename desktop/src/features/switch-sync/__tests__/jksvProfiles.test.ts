import { describe, expect, it } from "vitest";
import {
  extractJksvFolderFromVersions,
  extractJksvProfileFromRelPath,
  extractJksvProfilesFromVersions,
  mergeJksvProfiles,
} from "../jksvProfiles";

describe("jksvProfiles helpers", () => {
  it("extracts profiles from filenames and subfolders while skipping AUTO and deleted", () => {
    expect(extractJksvProfileFromRelPath("jksv/Zelda BOTW/Daniel - 2026-12-13.zip")).toBe("Daniel");
    expect(extractJksvProfileFromRelPath("jksv/Zelda BOTW/PC - Daniel.zip")).toBe("Daniel");
    expect(extractJksvProfileFromRelPath("jksv/Zelda BOTW/Android - Maria - 2026.zip")).toBe("Maria");
    expect(extractJksvProfileFromRelPath("jksv/Zelda BOTW/Rafa/save-2026.zip")).toBe("Rafa");
    expect(extractJksvProfileFromRelPath("jksv/Zelda BOTW/AUTO - Daniel - 2026.zip")).toBeNull();
    expect(extractJksvProfileFromRelPath("jksv/Zelda BOTW/deleted/old.zip")).toBeNull();
    expect(extractJksvProfileFromRelPath("pc/Hollow Knight/save.zip")).toBeNull();
  });

  it("extracts JKSV folder and deduplicates merged profile lists", () => {
    const versions = [
      { relativePath: "jksv/Super Mario Bros. Wonder/Daniel - 2026-12-13.zip" },
      { relativePath: "jksv/Super Mario Bros. Wonder/MarioWonde - 2026-12-13.zip" },
      { relativePath: "jksv/Super Mario Bros. Wonder/PC - daniel.zip" },
    ];
    expect(extractJksvFolderFromVersions(versions)).toBe("Super Mario Bros. Wonder");
    expect(extractJksvProfilesFromVersions(versions)).toEqual(["Daniel", "MarioWonde"]);
    expect(mergeJksvProfiles(["Daniel"], ["maria", "daniel"], ["Ana"])).toEqual([
      "Ana",
      "Daniel",
      "maria",
    ]);
  });
});
