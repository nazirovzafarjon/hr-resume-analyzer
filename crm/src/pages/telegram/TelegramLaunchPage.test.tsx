import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import TelegramLaunchPage from "./TelegramLaunchPage";
import { launchDestination as destination } from "../../telegram/launchDestination";
import { getCandidateToken, getToken, saveCandidateTokens, saveTokens } from "../../auth/tokenStorage";
import { ApiError } from "../../utils/apiError";
import { fakeJwt, renderWithProviders } from "../../test/utils";
import { installMiniApp, removeMiniApp } from "../../test/miniApp";

vi.mock("../../services/telegramService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/telegramService")>()),
  openTelegramSession: vi.fn(),
}));

import { openTelegramSession } from "../../services/telegramService";

const openSession = vi.mocked(openTelegramSession);

function session(kind: "hr" | "candidate") {
  return { kind, access_token: fakeJwt({ role: "user" }), refresh_token: "refresh", token_type: "bearer" };
}

function renderLaunch(search = "") {
  renderWithProviders(<TelegramLaunchPage />, { path: `/tg${search}` });
}

async function landedOn(path: string) {
  await waitFor(() => expect(screen.getByTestId("location").textContent).toBe(path));
}

beforeEach(() => {
  window.localStorage.clear();
  openSession.mockReset();
});

afterEach(() => removeMiniApp());

describe("destination", () => {
  it.each([
    ["hr", null, "/dashboard"],
    ["hr", "/applications/5", "/applications/5"],
    ["hr", "/candidate/applications/5", "/dashboard"],
    ["candidate", "/candidate/applications/5", "/candidate/applications/5"],
    ["candidate", "/applications/5", "/candidate"],
    ["hr", "https://evil.example/x", "/dashboard"],
    ["hr", "//evil.example/x", "/dashboard"],
    ["hr", "/\\evil.example", "/dashboard"],
  ] as const)("%s + %s -> %s", (kind, next, expected) => {
    expect(destination(kind, next)).toBe(expected);
  });
});

describe("TelegramLaunchPage", () => {
  it("sends a regular browser home", async () => {
    renderLaunch("?as=hr");
    await landedOn("/");
    expect(openSession).not.toHaveBeenCalled();
  });

  it("asks to reopen the app when Telegram's launch data was lost on the way", async () => {
    Object.assign(window, { TelegramWebviewProxy: { postEvent: vi.fn() } });
    try {
      renderLaunch("?as=hr");
      expect(await screen.findByText("Please reopen the app")).toBeTruthy();
      expect(screen.queryByText("Close")).toBeNull();
      expect(openSession).not.toHaveBeenCalled();
    } finally {
      delete (window as { TelegramWebviewProxy?: unknown }).TelegramWebviewProxy;
    }
  });

  it("signs an HR user in and opens the requested page", async () => {
    const app = installMiniApp();
    openSession.mockResolvedValue(session("hr"));

    renderLaunch("?as=hr&next=%2Fapplications%2F5");

    await landedOn("/applications/5");
    expect(openSession).toHaveBeenCalledTimes(1);
    expect(openSession).toHaveBeenCalledWith(app.initData, "hr");
    expect(getToken()).toBe(session("hr").access_token);
  });

  it("signs a candidate in to the Candidate Portal", async () => {
    installMiniApp();
    openSession.mockResolvedValue(session("candidate"));

    renderLaunch();

    await landedOn("/candidate");
    expect(openSession).toHaveBeenCalledWith(expect.any(String), null);
    expect(getCandidateToken()).toBe(session("candidate").access_token);
    expect(getToken()).toBeNull();
  });

  it("explains how to connect an unlinked Telegram account", async () => {
    installMiniApp();
    openSession.mockRejectedValue(new ApiError(404, "not linked"));

    renderLaunch("?as=hr");

    expect(await screen.findByText("Telegram is not connected yet")).toBeTruthy();
    expect(screen.queryByText("Sign in as a candidate")).toBeNull();
    fireEvent.click(screen.getByText("Sign in as HR"));
    await landedOn("/login");
  });

  it("offers both sign-ins when the bot did not say which account", async () => {
    installMiniApp();
    openSession.mockRejectedValue(new ApiError(404, "not linked"));

    renderLaunch();

    expect(await screen.findByText("Sign in as HR")).toBeTruthy();
    fireEvent.click(screen.getByText("Sign in as a candidate"));
    await landedOn("/candidate/login");
  });

  it("keeps a stored session when Telegram's launch data is too old", async () => {
    installMiniApp();
    saveTokens(fakeJwt({ role: "user" }), "refresh");
    openSession.mockRejectedValue(new ApiError(401, "expired"));

    renderLaunch("?as=hr&next=%2Finterviews");

    await landedOn("/interviews");
  });

  it("asks to reopen the app when there is no session to fall back on", async () => {
    const app = installMiniApp();
    saveCandidateTokens(fakeJwt({}), "refresh");
    openSession.mockRejectedValue(new ApiError(401, "expired"));

    renderLaunch("?as=hr");

    expect(await screen.findByText("Please reopen the app")).toBeTruthy();
    fireEvent.click(screen.getByText("Close"));
    expect(app.close).toHaveBeenCalled();
  });

  it("can try again after a network error", async () => {
    installMiniApp();
    openSession.mockRejectedValueOnce(new ApiError(0, "offline")).mockResolvedValueOnce(session("hr"));

    renderLaunch("?as=hr");

    fireEvent.click(await screen.findByText("Try again"));
    await landedOn("/dashboard");
    expect(openSession).toHaveBeenCalledTimes(2);
  });
});
