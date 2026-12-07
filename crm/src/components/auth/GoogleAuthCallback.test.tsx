import { afterEach, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import GoogleAuthCallback from "./GoogleAuthCallback";
import { renderWithProviders } from "../../test/utils";
import { loginWithGoogle } from "../../services/authService";
import { ApiError } from "../../utils/apiError";

vi.mock("../../services/authService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/authService")>()),
  loginWithGoogle: vi.fn(),
}));

/** The component reads the real window URL, as Google's redirect sets it. */
function openCallback(search: string) {
  window.history.replaceState(null, "", `/oauth/callback${search}`);
  return renderWithProviders(<GoogleAuthCallback />, { path: "/oauth/callback" });
}

afterEach(() => {
  vi.mocked(loginWithGoogle).mockReset();
  window.history.replaceState(null, "", "/");
});

describe("GoogleAuthCallback", () => {
  it("never prints the error description from the URL", async () => {
    openCallback("?error=access_denied&error_description=Your+account+is+locked.+Call+us+now");

    expect(await screen.findByText("Google sign-in was cancelled.")).toBeTruthy();
    expect(screen.queryByText(/account is locked/i)).toBeNull();
    expect(loginWithGoogle).not.toHaveBeenCalled();
  });

  it("shows our own generic message for other OAuth errors", async () => {
    openCallback("?error=server_error&error_description=<b>pwned</b>");

    expect(await screen.findByText("Google sign-in failed. Please try again.")).toBeTruthy();
    expect(screen.queryByText(/pwned/)).toBeNull();
  });

  it("explains a missing authorization code", async () => {
    openCallback("");
    expect(await screen.findByText(/did not return a sign-in code/)).toBeTruthy();
  });

  it("shows the brand loader while the code is exchanged, then the backend's reason on failure", async () => {
    let reject: (error: unknown) => void = () => undefined;
    vi.mocked(loginWithGoogle).mockImplementation(
      () => new Promise((_, fail) => {
        reject = fail;
      }),
    );
    openCallback("?code=one-time-code");

    expect(await screen.findByText("Verifying your Google account…")).toBeTruthy();
    expect(screen.getByRole("status").className).toContain("brand-loader");
    // The single-use code is removed from the address bar at once.
    expect(window.location.search).toBe("");

    reject(new ApiError(400, "This Google account is not verified."));
    expect(await screen.findByText("This Google account is not verified.")).toBeTruthy();
    expect(screen.getByText("Back to sign in")).toBeTruthy();
  });
});
