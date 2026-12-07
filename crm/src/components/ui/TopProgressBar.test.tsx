import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import TopProgressBar, { PROGRESS_SHOW_DELAY_MS } from "./TopProgressBar";
import { beginActivity, getActivityCount } from "../../utils/activity";

function bar() {
  return screen.getByTestId("top-progress-bar");
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

function start(): () => void {
  let end: () => void = () => undefined;
  act(() => {
    end = beginActivity();
  });
  return () => act(() => end());
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  expect(getActivityCount()).toBe(0);
});

describe("TopProgressBar", () => {
  it("appears only once work has lasted past the delay, then fills and fades out", () => {
    render(<TopProgressBar />);
    expect(bar().dataset.state).toBe("idle");

    const end = start();
    advance(PROGRESS_SHOW_DELAY_MS - 1);
    expect(bar().dataset.state).toBe("idle");
    advance(1);
    expect(bar().dataset.state).toBe("active");

    // It creeps forward while the work runs, but never reaches the end.
    const before = bar().style.transform;
    advance(2000);
    expect(bar().style.transform).not.toBe(before);
    expect(bar().style.transform).not.toBe("translateX(0%)");

    end();
    expect(bar().dataset.state).toBe("done");
    expect(bar().style.transform).toBe("translateX(0%)");
    advance(1000);
    expect(bar().dataset.state).toBe("idle");
  });

  it("never shows for work that finishes before the delay", () => {
    render(<TopProgressBar />);
    const end = start();
    advance(PROGRESS_SHOW_DELAY_MS / 2);
    end();
    advance(2000);
    expect(bar().dataset.state).toBe("idle");
  });

  it("stays up until the last of several overlapping requests settles", () => {
    render(<TopProgressBar />);
    const first = start();
    const second = start();
    advance(PROGRESS_SHOW_DELAY_MS);
    first();
    expect(bar().dataset.state).toBe("active");
    second();
    expect(bar().dataset.state).toBe("done");
    advance(1000);
  });

  it("starts again when new work begins while it is finishing", () => {
    render(<TopProgressBar />);
    const first = start();
    advance(PROGRESS_SHOW_DELAY_MS);
    first();
    const second = start();
    advance(1000);
    advance(PROGRESS_SHOW_DELAY_MS);
    expect(bar().dataset.state).toBe("active");
    second();
    advance(1000);
    expect(bar().dataset.state).toBe("idle");
  });

  it("is hidden from assistive technology", () => {
    const { container } = render(<TopProgressBar />);
    expect(container.firstElementChild?.getAttribute("aria-hidden")).toBe("true");
  });
});
