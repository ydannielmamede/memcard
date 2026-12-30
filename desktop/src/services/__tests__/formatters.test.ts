import { describe, expect, it } from "vitest";
import {
  earliestIsoTimestamp,
  formatCardSaveFooter,
  formatCleanBytes,
  formatDateTime,
  formatRelativeSaveDate,
  formatSaveMetaLine,
  formatSaveOrigin,
  formatTimeOnly,
  latestIsoTimestamp,
  pluralize,
} from "../formatters";

describe("formatters", () => {
  it("pluralizes counts properly for 0, 1, and multiple", () => {
    expect(pluralize(0, "versão", "versões")).toBe("0 versões");
    expect(pluralize(1, "versão", "versões")).toBe("1 versão");
    expect(pluralize(2, "versão", "versões")).toBe("2 versões");
    expect(pluralize(Number.NaN, "arquivo", "arquivos")).toBe("0 arquivos");
  });

  it("formats ISO dates and times and handles empty/invalid inputs", () => {
    expect(formatDateTime(null)).toBe("");
    expect(formatDateTime("")).toBe("");
    expect(formatDateTime("data-invalida")).toBe("data-invalida");
    expect(formatDateTime("2026-12-27T19:40:00Z")).toMatch(/\d{2}\/\d{2}/);

    expect(formatTimeOnly(undefined)).toBe("");
    expect(formatTimeOnly("invalido")).toBe("");
    expect(formatTimeOnly("2026-12-27T19:40:00Z")).toMatch(/\d{2}:\d{2}/);
  });

  it("picks the latest and earliest valid ISO timestamps", () => {
    expect(latestIsoTimestamp(null, undefined, "invalid")).toBeNull();
    expect(
      latestIsoTimestamp(
        "2026-12-27T19:30:00Z",
        "2026-12-27T19:48:00Z",
        "2026-12-27T19:40:00Z",
      ),
    ).toBe("2026-12-27T19:48:00Z");

    expect(earliestIsoTimestamp(null, undefined, "invalid")).toBeNull();
    expect(
      earliestIsoTimestamp(
        "2026-12-27T19:48:00Z",
        "2026-12-27T19:30:00Z",
        "2026-12-27T19:40:00Z",
      ),
    ).toBe("2026-12-27T19:30:00Z");
  });

  it("formats clean bytes without unnecessary .0 in KB", () => {
    expect(formatCleanBytes(512)).toBe("512 B");
    expect(formatCleanBytes(128 * 1024)).toBe("128 KB");
    expect(formatCleanBytes(2.4 * 1024 * 1024)).toBe("2,4 MB");
    expect(formatCleanBytes(62 * 1024 * 1024 * 1024)).toBe("62 GB");
    expect(formatCleanBytes(null)).toBe("");
  });

  it("normalizes save origins case-insensitively and omits configured local PC", () => {
    expect(formatSaveOrigin("switch", "Desktop-Daniel")).toBe("do Switch");
    expect(formatSaveOrigin("Nintendo Switch", "Desktop-Daniel")).toBe("do Switch");
    expect(formatSaveOrigin("JKSV", "Desktop-Daniel")).toBe("do Switch");
    expect(formatSaveOrigin("ANDROID", "Desktop-Daniel")).toBe("do Android");
    expect(formatSaveOrigin("pc", "Desktop-Daniel")).toBeNull();
    expect(formatSaveOrigin("desktop-daniel", "Desktop-Daniel")).toBeNull();
    expect(formatSaveOrigin("Notebook", "Desktop-Daniel")).toBe("de Notebook");
    expect(formatSaveOrigin("", "Desktop-Daniel")).toBeNull();
  });

  it("formats relative save dates and metadata lines", () => {
    const now = new Date(2026, 11, 29, 12, 0, 0);
    const todayIso = new Date(2026, 11, 29, 1, 44, 0).toISOString();
    const yesterdayIso = new Date(2026, 11, 28, 15, 20, 0).toISOString();
    const olderIso = new Date(2026, 11, 25, 18, 2, 0).toISOString();

    expect(formatRelativeSaveDate(todayIso, now)).toBe("hoje, 01:44");
    expect(formatRelativeSaveDate(yesterdayIso, now)).toBe("ontem, 15:20");
    expect(formatRelativeSaveDate(olderIso, now)).toMatch(/25\/12, 18:02/);

    expect(
      formatSaveMetaLine({
        lastModified: todayIso,
        size: 128 * 1024,
        latestDevice: "desktop-daniel",
        localDeviceName: "Desktop-Daniel",
        now,
      }),
    ).toBe("Save de hoje, 01:44 · 128 KB");

    expect(
      formatSaveMetaLine({
        lastModified: yesterdayIso,
        size: 2.4 * 1024 * 1024,
        latestDevice: "Switch",
        localDeviceName: "Desktop-Daniel",
        now,
      }),
    ).toBe("Save de ontem, 15:20 · 2,4 MB · do Switch");
  });

  it("formats compact card save footer for Games grid", () => {
    const now = new Date(2026, 11, 29, 19, 0, 0);
    const todayIso = new Date(2026, 11, 29, 18, 10, 0).toISOString();
    const yesterdayIso = new Date(2026, 11, 28, 15, 20, 0).toISOString();
    const olderIso = new Date(2026, 11, 24, 10, 0, 0).toISOString();

    expect(
      formatCardSaveFooter({ lastModified: todayIso, latestSize: 142 * 1024, now }),
    ).toBe("Hoje, 18:10 · 142 KB");
    expect(
      formatCardSaveFooter({ lastModified: yesterdayIso, latestSize: 2.4 * 1024 * 1024, now }),
    ).toBe("Ontem, 15:20 · 2,4 MB");
    expect(
      formatCardSaveFooter({ lastModified: olderIso, latestSize: 256 * 1024, now }),
    ).toBe("24 dez · 256 KB");
    expect(formatCardSaveFooter({ versionCount: 3, now })).toBe("3 versões");
    expect(formatCardSaveFooter({ now })).toBe("Sem saves ainda");
  });
});
