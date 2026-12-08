import { describe, expect, it } from "vitest";
import { ApiError, getAiErrorMessage, getErrorMessage, parseRetryAfter } from "./apiError";

const GENERIC = "Something went wrong. Please try again.";
const KEY_REJECTED =
  "Your AI provider rejected the API key. Check it in Settings. Provider's response: API key expired.";

describe("getAiErrorMessage", () => {
  it("shows why the AI provider failed instead of a generic error", () => {
    expect(getAiErrorMessage(new ApiError(502, KEY_REJECTED))).toBe(KEY_REJECTED);
    expect(getAiErrorMessage(new ApiError(503, "AI service did not respond in time."))).toBe(
      "AI service did not respond in time.",
    );
  });

  it("keeps our own crashes generic", () => {
    expect(getAiErrorMessage(new ApiError(500, "Internal Server Error"))).toBe(GENERIC);
  });

  it("stays generic when the gateway sent no detail", () => {
    // apiClient turns a body without `detail` (a proxy's HTML page) into GENERIC.
    expect(getAiErrorMessage(new ApiError(502, GENERIC))).toBe(GENERIC);
  });

  it("behaves like getErrorMessage for everything else", () => {
    const notConfigured = new ApiError(400, "AI is not set up for your account yet.");
    expect(getAiErrorMessage(notConfigured)).toBe(getErrorMessage(notConfigured));
    expect(getAiErrorMessage(new ApiError(0, "x"))).toBe(getErrorMessage(new ApiError(0, "x")));
    expect(getAiErrorMessage(new Error("boom"), "Analysis failed.")).toBe("Analysis failed.");
  });
});

describe("getErrorMessage", () => {
  it("still hides 5xx details outside AI endpoints", () => {
    expect(getErrorMessage(new ApiError(502, KEY_REJECTED))).toBe(GENERIC);
  });
});

describe("parseRetryAfter", () => {
  it("reads a wait in seconds and ignores anything else", () => {
    expect(parseRetryAfter("12")).toBe(12);
    expect(parseRetryAfter(" 3 ")).toBe(3);
    expect(parseRetryAfter("Wed, 21 Oct 2026 07:28:00 GMT")).toBeUndefined();
    expect(parseRetryAfter("-1")).toBeUndefined();
    expect(parseRetryAfter("1e9")).toBeUndefined();
    expect(parseRetryAfter("")).toBeUndefined();
    expect(parseRetryAfter(null)).toBeUndefined();
  });
});
