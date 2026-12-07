import { describe, expect, it } from "vitest";
import { renderHook } from "@testing-library/react";
import { useUnsavedChangesWarning } from "./useUnsavedChangesWarning";

function leavePage(): Event {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event;
}

describe("useUnsavedChangesWarning", () => {
  it("asks the browser to confirm leaving while there are unsaved changes", () => {
    const { rerender, unmount } = renderHook(({ dirty }) => useUnsavedChangesWarning(dirty), {
      initialProps: { dirty: true },
    });
    expect(leavePage().defaultPrevented).toBe(true);

    rerender({ dirty: false });
    expect(leavePage().defaultPrevented).toBe(false);

    rerender({ dirty: true });
    unmount();
    expect(leavePage().defaultPrevented).toBe(false);
  });

  it("lets a clean form go without a prompt", () => {
    renderHook(() => useUnsavedChangesWarning(false));
    expect(leavePage().defaultPrevented).toBe(false);
  });
});
