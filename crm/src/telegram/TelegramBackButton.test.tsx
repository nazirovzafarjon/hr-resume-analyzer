import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import TelegramBackButton from "./TelegramBackButton";
import { installMiniApp, removeMiniApp } from "../test/miniApp";
import { LocationProbe } from "../test/utils";

/** React Router's BrowserRouter keeps the entry number in history.state.idx. */
function atHistoryIndex(idx: number) {
  window.history.replaceState({ idx }, "");
}

function renderAt(entries: string[]) {
  render(
    <MemoryRouter initialEntries={entries} initialIndex={entries.length - 1}>
      <TelegramBackButton />
      <Routes>
        <Route path="*" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
  removeMiniApp();
  window.history.replaceState(null, "");
});

describe("TelegramBackButton", () => {
  it("is hidden on the page the app opened on", () => {
    const app = installMiniApp();
    atHistoryIndex(0);
    renderAt(["/dashboard"]);
    expect(app.BackButton.hide).toHaveBeenCalled();
    expect(app.BackButton.show).not.toHaveBeenCalled();
  });

  it("goes back in the app's history when Telegram's button is pressed", () => {
    const app = installMiniApp();
    atHistoryIndex(1);
    renderAt(["/applications", "/applications/5"]);
    expect(app.BackButton.show).toHaveBeenCalled();

    const goBack = vi.mocked(app.BackButton.onClick).mock.calls[0][0];
    atHistoryIndex(0);
    act(() => goBack());

    expect(screen.getByTestId("location").textContent).toBe("/applications");
    expect(app.BackButton.offClick).toHaveBeenCalledWith(goBack);
    expect(app.BackButton.hide).toHaveBeenCalled();
  });

  it("does nothing in a regular browser", () => {
    atHistoryIndex(3);
    expect(() => renderAt(["/a", "/b"])).not.toThrow();
  });
});
