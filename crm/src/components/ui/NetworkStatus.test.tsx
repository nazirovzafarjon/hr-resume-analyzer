import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import NetworkStatus from "./NetworkStatus";
import Toaster from "./Toaster";
import { LanguageProvider } from "../../contexts/LanguageContext";
import { ToastProvider } from "../../contexts/ToastContext";

function setOnline(online: boolean) {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(online);
}

function goOffline() {
  setOnline(false);
  act(() => {
    window.dispatchEvent(new Event("offline"));
  });
}

function goOnline() {
  setOnline(true);
  act(() => {
    window.dispatchEvent(new Event("online"));
  });
}

function renderStatus() {
  render(
    <LanguageProvider>
      <ToastProvider>
        <NetworkStatus />
        <Toaster />
      </ToastProvider>
    </LanguageProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("NetworkStatus", () => {
  it("renders nothing while the connection is up", () => {
    setOnline(true);
    renderStatus();
    expect(document.querySelector(".network-banner")).toBeNull();
  });

  it("shows a banner while offline and confirms when the connection returns", async () => {
    setOnline(true);
    renderStatus();

    goOffline();
    expect(await screen.findByText("You're offline.")).toBeTruthy();
    expect(document.querySelector(".network-banner")?.getAttribute("role")).toBe("status");

    goOnline();
    expect(document.querySelector(".network-banner")).toBeNull();
    expect(await screen.findByText("You're back online")).toBeTruthy();
  });

  it("warns at once when the app starts without a connection", async () => {
    setOnline(false);
    renderStatus();
    expect(await screen.findByText("You're offline.")).toBeTruthy();
  });
});
