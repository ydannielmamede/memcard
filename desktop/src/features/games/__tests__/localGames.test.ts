import { describe, expect, it } from "vitest";
import type { GameSummaryDto, PcConfiguredGameDto } from "../../../services/types";
import { buildLocalOnlyGames, catalogOrigins, hasReleaseNoise, normalizeGameKey, pcOrigin, pcOriginDetail } from "../localGames";

function makePcGame(overrides: Partial<PcConfiguredGameDto>): PcConfiguredGameDto {
  return {
    name: "Game",
    enabled: true,
    wrapped: false,
    launcher: "steam",
    path: null,
    accessible: false,
    conflictPolicy: "",
    isNonSteam: true,
    autoSyncDisabled: false,
    wrapperState: "inactive",
    lastSyncAt: null,
    lastError: null,
    preRegistered: false,
    customSavePaths: [],
    appId: null,
    ...overrides,
  };
}

function makeServerGame(id: number, name: string): GameSummaryDto {
  return {
    id,
    name,
    canonicalKey: name.toLowerCase(),
    platform: "PC",
    core: "Ludusavi",
    versionCount: 1,
    openConflicts: 0,
    isFavorite: false,
    retentionKeepOverride: null,
    lastModified: "2026-12-28T00:00:00Z",
    hasCover: false,
  };
}

describe("localGames deduplication", () => {
  it("normalizes release noise while preserving sequels and legitimate titles", () => {
    expect(normalizeGameKey("ULTRAKILL SteamRIP com")).toBe("ultrakill");
    expect(normalizeGameKey("ULTRAKILL-SteamRIP.com")).toBe("ultrakill");
    expect(normalizeGameKey("Ultrakill")).toBe("ultrakill");
    expect(normalizeGameKey("Hollow.Knight.v1.5-GOG")).toBe("hollow knight");
    expect(normalizeGameKey("Hades II [FitGirl Repack]")).toBe("hades ii");
    expect(normalizeGameKey("Celeste.Build.123456.GOG-Games.to.rar")).toBe("celeste");
    expect(normalizeGameKey("Rune Factory 4 Special")).toBe("rune factory 4 special");
    expect(normalizeGameKey("X-COM")).toBe("x com");
    expect(normalizeGameKey("Portal")).not.toBe(normalizeGameKey("Portal 2"));
    expect(normalizeGameKey("Hades")).not.toBe(normalizeGameKey("Hades II"));

    expect(hasReleaseNoise("ULTRAKILL SteamRIP com")).toBe(true);
    expect(hasReleaseNoise("Ultrakill")).toBe(false);
    expect(hasReleaseNoise("X-COM")).toBe(false);
  });

  it("keeps unrelated Steam and GOG numeric identifiers separate", () => {
    const out = buildLocalOnlyGames([], [
      makePcGame({ name: "Portal", appId: "123" }),
      makePcGame({ name: "Hades", launcher: "heroic", appId: "123", preRegistered: true }),
    ], []);
    expect(out.map((g) => g.name)).toEqual(["Portal", "Hades"]);
  });

  it("deduplicates noisy and clean local PC entries preferring the clean one", () => {
    const out = buildLocalOnlyGames(
      [],
      [
        makePcGame({ name: "ULTRAKILL SteamRIP com", preRegistered: true, appId: "111" }),
        makePcGame({ name: "Ultrakill", accessible: true, wrapped: true, appId: "222" }),
        makePcGame({ name: "Portal" }),
        makePcGame({ name: "Portal 2" }),
      ],
      [],
    );

    expect(out.map((g) => g.name)).toEqual(["Ultrakill", "Portal", "Portal 2"]);
    expect(out[0].accessible).toBe(true);
  });

  it("hides noisy local entry when clean counterpart exists on server", () => {
    const out = buildLocalOnlyGames(
      [makeServerGame(1, "Ultrakill")],
      [makePcGame({ name: "ULTRAKILL SteamRIP com" })],
      [],
    );
    expect(out).toHaveLength(0);
  });
});

describe("Origem da instalação", () => {
  it("distingue a instalação do atalho da Steam e reconhece as lojas do Heroic", () => {
    expect(pcOrigin(makePcGame({ isNonSteam: false }))).toBe("Steam");
    expect(pcOrigin(makePcGame({ isNonSteam: true }))).toBe("Standalone");
    expect(pcOrigin(makePcGame({ launcher: "desktop" }))).toBe("Standalone");
    expect(pcOrigin(makePcGame({ launcher: "ludusavi" }))).toBeNull();
    expect(pcOrigin(makePcGame({ launcher: "lutris" }))).toBe("Lutris");
    expect(pcOrigin(makePcGame({ launcher: "heroic" }))).toBe("Heroic");
    expect(pcOriginDetail(makePcGame({ heroicRunner: "legendary" }))).toBe("Heroic · Epic Games");
    expect(pcOriginDetail(makePcGame({ heroicRunner: "gog" }))).toBe("Heroic · GOG");
    expect(pcOriginDetail(makePcGame({ heroicRunner: "nile" }))).toBe("Heroic · Amazon Games");
  });

  it("associa o catálogo a registros locais sem atribuir origens a títulos ambíguos, outros sistemas ou jogos remotos", () => {
    const origins = catalogOrigins([
      makePcGame({ name: "Skywalker", heroicRunner: "legendary" }),
      makePcGame({ name: "Portal", isNonSteam: false }),
      makePcGame({ name: "Portal", launcher: "heroic" }),
    ], [
      makeServerGame(1, "Skywalker"),
      { ...makeServerGame(2, "Skywalker"), platform: "Switch" },
      makeServerGame(3, "Portal"),
      makeServerGame(4, "Portal 2"),
      { ...makeServerGame(5, "Game"), latestRelativePath: "pc/Skywalker/save.zip" },
    ]);
    expect([...origins]).toEqual([[1, "Heroic"], [5, "Heroic"]]);
  });
});
