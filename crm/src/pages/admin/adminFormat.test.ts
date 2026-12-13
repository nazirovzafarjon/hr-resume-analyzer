import { describe, expect, it } from "vitest";
import { formatTokens, formatUsd } from "./adminFormat";

describe("formatUsd", () => {
  it("shows an unknown cost as a dash, never as $0", () => {
    expect(formatUsd(null)).toBe("—");
    expect(formatUsd(undefined)).toBe("—");
  });

  it("keeps enough digits for per-CV amounts", () => {
    expect(formatUsd(0)).toBe("$0");
    expect(formatUsd(0.0021)).toBe("$0.002100");
    expect(formatUsd(0.0421)).toBe("$0.0421");
    expect(formatUsd(12.4)).toBe("$12.40");
  });
});

describe("formatTokens", () => {
  it("is compact for large counts", () => {
    expect(formatTokens(null)).toBe("—");
    expect(formatTokens(950)).toBe("950");
    expect(formatTokens(12_300)).toBe("12.3K");
    expect(formatTokens(4_100_000)).toBe("4.1M");
  });
});
