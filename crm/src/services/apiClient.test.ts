import { afterEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "./apiClient";
import { getRefreshToken, getToken, saveTokens } from "../auth/tokenStorage";
import { getActivityCount } from "../utils/activity";

type Reply = [number, unknown];
type Step = Reply | "network-error" | (() => Reply);

/** Replay `steps` in order; a function step runs a side effect and returns its reply. */
function stubFetch(steps: Step[]) {
  const calls: { url: string; auth?: string }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, auth: (init?.headers as Record<string, string> | undefined)?.Authorization });
      const step = steps.shift() ?? [500, {}];
      if (step === "network-error") throw new TypeError("Failed to fetch");
      const [status, body] = typeof step === "function" ? step() : step;
      return new Response(JSON.stringify(body), { status });
    }),
  );
  return calls;
}

function listenForSignOut() {
  const events: string[] = [];
  const handler = () => events.push("signed-out");
  window.addEventListener("auth:unauthorized", handler);
  return { events, stop: () => window.removeEventListener("auth:unauthorized", handler) };
}

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("API errors", () => {
  it("carries the server's Retry-After so a batch can pause instead of failing", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ detail: "Too many uploads." }), {
          status: 429,
          headers: { "Retry-After": "7" },
        }),
      ),
    );
    await expect(apiRequest("/applications/parse-cv")).rejects.toMatchObject({
      status: 429,
      message: "Too many uploads.",
      retryAfterSeconds: 7,
    });
  });

  it("leaves the wait unset when the server gave none", async () => {
    stubFetch([[422, { detail: "Bad file." }]]);
    const error = await apiRequest("/applications/parse-cv").catch((err: unknown) => err);
    expect(error).toMatchObject({ status: 422 });
    expect((error as { retryAfterSeconds?: number }).retryAfterSeconds).toBeUndefined();
  });
});

describe("token refresh in the API client", () => {
  it("keeps the session when the refresh request cannot reach the server", async () => {
    saveTokens("old-access", "old-refresh");
    stubFetch([[401, { detail: "expired" }], "network-error"]);
    const signOut = listenForSignOut();

    await expect(apiRequest("/jobs", { auth: true })).rejects.toMatchObject({ status: 0 });

    signOut.stop();
    expect(signOut.events).toEqual([]);
    expect([getToken(), getRefreshToken()]).toEqual(["old-access", "old-refresh"]);
  });

  it("keeps the session when the refresh endpoint answers 5xx", async () => {
    saveTokens("old-access", "old-refresh");
    stubFetch([[401, {}], [503, {}]]);
    const signOut = listenForSignOut();

    await expect(apiRequest("/jobs", { auth: true })).rejects.toMatchObject({ status: 0 });

    signOut.stop();
    expect(signOut.events).toEqual([]);
    expect(getToken()).toBe("old-access");
  });

  it("signs out when the server rejects the refresh token", async () => {
    saveTokens("old-access", "old-refresh");
    stubFetch([[401, {}], [401, {}]]);
    const signOut = listenForSignOut();

    await expect(apiRequest("/jobs", { auth: true })).rejects.toMatchObject({ status: 401 });

    signOut.stop();
    expect(signOut.events).toEqual(["signed-out"]);
    expect(getToken()).toBeNull();
  });

  it("uses a token another tab already refreshed instead of spending the refresh token", async () => {
    saveTokens("old-access", "old-refresh");
    // While the first request is in flight another tab rotates the pair, so
    // this tab's token comes back 401 although a valid one is now stored.
    const calls = stubFetch([
      () => {
        saveTokens("tab2-access", "tab2-refresh");
        return [401, { detail: "expired" }];
      },
      [200, { ok: true }],
    ]);

    await expect(apiRequest("/jobs", { auth: true })).resolves.toEqual({ ok: true });

    expect(calls.map((call) => call.url).some((url) => url.endsWith("/auth/refresh"))).toBe(false);
    expect(calls[1].auth).toBe("Bearer tab2-access");
    expect(getRefreshToken()).toBe("tab2-refresh");
  });
});

describe("refresh token in an HttpOnly cookie", () => {
  function recordInits() {
    const inits: { url: string; init: RequestInit }[] = [];
    const replies: Reply[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        inits.push({ url, init });
        const [status, body] = replies.shift() ?? [500, {}];
        return new Response(JSON.stringify(body), { status });
      }),
    );
    return { inits, replies };
  }

  it("asks for the cookie on every request and lets the browser send it", async () => {
    const { inits, replies } = recordInits();
    replies.push([200, {}]);
    await apiRequest("/auth/me", { auth: true });
    expect(inits[0].init.credentials).toBe("include");
    expect((inits[0].init.headers as Record<string, string>)["X-Refresh-Token-Transport"]).toBe("cookie");
  });

  it("refreshes from the cookie without sending a token from page storage", async () => {
    saveTokens("old-access", null);
    const { inits, replies } = recordInits();
    replies.push([401, {}], [200, { access_token: "new-access", refresh_token: null }], [200, { ok: true }]);

    await expect(apiRequest("/jobs", { auth: true })).resolves.toEqual({ ok: true });

    const refresh = inits[1];
    expect(refresh.url).toMatch(/\/auth\/refresh$/);
    expect(refresh.init.credentials).toBe("include");
    expect(JSON.parse(refresh.init.body as string)).toEqual({});
    expect(getToken()).toBe("new-access");
    expect(getRefreshToken()).toBeNull();
  });

  it("spends a refresh token left in storage once, then keeps only the cookie", async () => {
    saveTokens("old-access", "legacy-refresh");
    const { inits, replies } = recordInits();
    replies.push([401, {}], [200, { access_token: "new-access", refresh_token: null }], [200, { ok: true }]);

    await apiRequest("/jobs", { auth: true });

    expect(JSON.parse(inits[1].init.body as string)).toEqual({ refresh_token: "legacy-refresh" });
    expect(getRefreshToken()).toBeNull();
  });
});

describe("global loading activity", () => {
  /** A fetch that stays pending until the test settles it. */
  function pendingFetch() {
    let settle: (reply: Response | Error) => void = () => undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((resolve, reject) => {
            settle = (reply) => (reply instanceof Error ? reject(reply) : resolve(reply));
          }),
      ),
    );
    return (reply: Response | Error) => settle(reply);
  }

  it("reports a request as in flight until its body has been read", async () => {
    const settle = pendingFetch();
    const request = apiRequest("/jobs");
    expect(getActivityCount()).toBe(1);

    settle(new Response(JSON.stringify([]), { status: 200 }));
    await request;
    expect(getActivityCount()).toBe(0);
  });

  it("ends the activity when the request fails", async () => {
    const settle = pendingFetch();
    const request = apiRequest("/jobs");
    expect(getActivityCount()).toBe(1);

    settle(new TypeError("Failed to fetch"));
    await expect(request).rejects.toMatchObject({ status: 0 });
    expect(getActivityCount()).toBe(0);
  });

  it("does not report background requests (polling, badges)", async () => {
    const settle = pendingFetch();
    const request = apiRequest("/notifications/summary", { background: true });
    expect(getActivityCount()).toBe(0);

    settle(new Response(JSON.stringify({}), { status: 200 }));
    await request;
    expect(getActivityCount()).toBe(0);
  });
});
