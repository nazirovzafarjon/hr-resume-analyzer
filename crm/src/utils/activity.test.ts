import { describe, expect, it, vi } from "vitest";
import { beginActivity, getActivityCount, subscribeActivity } from "./activity";

describe("activity counter", () => {
  it("counts work in flight and notifies subscribers on every change", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeActivity(listener);

    const first = beginActivity();
    const second = beginActivity();
    expect(getActivityCount()).toBe(2);

    first();
    second();
    expect(getActivityCount()).toBe(0);
    expect(listener).toHaveBeenCalledTimes(4);

    unsubscribe();
    beginActivity()();
    expect(listener).toHaveBeenCalledTimes(4);
  });

  it("ends each piece of work only once, however often its end runs", () => {
    const keep = beginActivity();
    const end = beginActivity();
    end();
    end();
    expect(getActivityCount()).toBe(1);
    keep();
    expect(getActivityCount()).toBe(0);
  });
});
