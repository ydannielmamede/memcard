import { describe, expect, it } from "vitest";
import {
  formatDateTime,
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

  it("picks the latest valid ISO timestamp", () => {
    expect(latestIsoTimestamp(null, undefined, "invalid")).toBeNull();
    expect(
      latestIsoTimestamp(
        "2026-12-27T19:30:00Z",
        "2026-12-27T19:48:00Z",
        "2026-12-27T19:40:00Z",
      ),
    ).toBe("2026-12-27T19:48:00Z");
  });
});
