import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import Toaster from "./Toaster";
import { LanguageProvider } from "../../contexts/LanguageContext";
import { TOAST_EXIT_MS, ToastProvider, useToast } from "../../contexts/ToastContext";

let toast: ReturnType<typeof useToast>;

function Probe() {
  toast = useToast();
  return null;
}

function renderToaster() {
  render(
    <LanguageProvider>
      <ToastProvider>
        <Probe />
        <Toaster />
      </ToastProvider>
    </LanguageProvider>,
  );
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

function show(title: string, duration = 1000) {
  act(() => {
    toast.notify({ title, duration, tone: "success" });
  });
  return screen.getByText(title).closest(".toast") as HTMLElement;
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("Toaster", () => {
  it("auto-dismisses after its duration, playing an exit animation first", () => {
    renderToaster();
    const element = show("Job created");
    expect(element.querySelector(".toast-timer")).not.toBeNull();

    advance(999);
    expect(element.className).not.toContain("toast--leaving");
    advance(1);
    expect(element.className).toContain("toast--leaving");
    expect(screen.getByText("Job created")).toBeTruthy();

    advance(TOAST_EXIT_MS);
    expect(screen.queryByText("Job created")).toBeNull();
  });

  it("does not disappear while the pointer is over it, and resumes with the time left", () => {
    renderToaster();
    const element = show("Settings saved");

    advance(600);
    fireEvent.mouseEnter(element);
    advance(10_000);
    expect(element.className).not.toContain("toast--leaving");

    fireEvent.mouseLeave(element);
    advance(399);
    expect(element.className).not.toContain("toast--leaving");
    advance(1);
    expect(element.className).toContain("toast--leaving");
  });

  it("does not disappear while keyboard focus is inside it", () => {
    renderToaster();
    const element = show("Status updated");
    const close = element.querySelector("button") as HTMLButtonElement;

    fireEvent.focus(close);
    advance(10_000);
    expect(element.className).not.toContain("toast--leaving");

    fireEvent.blur(close, { relatedTarget: document.body });
    advance(1000);
    expect(element.className).toContain("toast--leaving");
  });

  it("stays paused while the pointer leaves but focus is still inside", () => {
    renderToaster();
    const element = show("Copied to clipboard");
    fireEvent.mouseEnter(element);
    fireEvent.focus(element.querySelector("button") as HTMLButtonElement);
    fireEvent.mouseLeave(element);
    advance(10_000);
    expect(element.className).not.toContain("toast--leaving");
  });

  it("closes from its dismiss button", () => {
    renderToaster();
    const element = show("Profile updated", 0);
    expect(element.querySelector(".toast-timer")).toBeNull();

    fireEvent.click(element.querySelector("button") as HTMLButtonElement);
    expect(element.className).toContain("toast--leaving");
    advance(TOAST_EXIT_MS);
    expect(screen.queryByText("Profile updated")).toBeNull();
  });

  it("keeps at most four visible toasts, dropping the oldest", () => {
    renderToaster();
    for (const title of ["One", "Two", "Three", "Four", "Five"]) show(title, 0);
    expect(screen.queryByText("One")).toBeNull();
    expect(screen.getByText("Five")).toBeTruthy();
    expect(document.querySelectorAll(".toast")).toHaveLength(4);
  });
});
