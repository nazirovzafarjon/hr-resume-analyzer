import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/apiClient", () => ({ apiRequest: vi.fn() }));

import { apiRequest } from "../services/apiClient";
import { register, verifyEmail } from "../services/authService";
import { loginCandidate, verifyCandidateEmail } from "../services/candidatePortalService";
import { ApiError } from "../utils/apiError";
import { getRegistrationKey } from "./registrationKey";

const api = vi.mocked(apiRequest);

beforeEach(() => {
  api.mockReset();
  localStorage.clear();
});

describe("registration key", () => {
  it("goes back with the HR confirmation and is forgotten afterwards", async () => {
    api.mockResolvedValueOnce({ registration_key: "key-1" });
    await register({ email: "a@b.co", full_name: "A", password: "StrongPass123" });
    api.mockResolvedValueOnce({});
    await verifyEmail({ token: "t" });

    expect(api).toHaveBeenLastCalledWith("/auth/verify-email", {
      method: "POST",
      body: { token: "t", registration_key: "key-1" },
    });
    expect(getRegistrationKey("hr")).toBeUndefined();
  });

  it("is kept when the confirmation fails, so it can be retried", async () => {
    api.mockResolvedValueOnce({ registration_key: "key-1" });
    await register({ email: "a@b.co", full_name: "A", password: "StrongPass123" });
    api.mockRejectedValueOnce(new ApiError(400, "Invalid"));
    await expect(verifyEmail("a@b.co", "000000")).rejects.toThrow("Invalid");
    expect(getRegistrationKey("hr")).toBe("key-1");
  });

  it("keeps candidate and HR sign-ups apart", async () => {
    api.mockResolvedValueOnce({ registration_key: "cand" });
    await loginCandidate({ email: "a@b.co", password: "StrongPass123" });
    expect(getRegistrationKey("hr")).toBeUndefined();
    api.mockResolvedValueOnce({});
    await verifyCandidateEmail("t");
    expect(api).toHaveBeenLastCalledWith("/candidate/auth/verify-email", {
      method: "POST",
      body: { token: "t", password: undefined, registration_key: "cand" },
    });
  });
});
