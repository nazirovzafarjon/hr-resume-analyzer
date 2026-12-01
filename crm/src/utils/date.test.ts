import { describe, expect, it } from "vitest";
import { formatChartDay } from "./date";

describe("formatChartDay", () => {
  it("uses Uzbek month names instead of ICU's M11 fallback", () => {
    expect(formatChartDay("2026-11-03", "uz")).toBe("3-noy");
    expect(formatChartDay("2026-01-30", "uz")).toBe("30-yan");
    expect(formatChartDay("2026-11-03", "kiril")).toBe("3-ноя");
  });

  it("reads the day in UTC and accepts full timestamps", () => {
    expect(formatChartDay("2026-12-01T23:30:00Z", "uz")).toBe("1-dek");
  });

  it("falls back to Intl for Russian and English", () => {
    expect(formatChartDay("2026-11-03", "en")).toBe("Nov 3");
    expect(formatChartDay("2026-11-03", "ru")).toMatch(/^3 ноя/);
  });
});
