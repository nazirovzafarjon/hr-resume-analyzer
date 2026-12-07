/**
 * Global test setup: fill the gaps between jsdom and a real browser that the
 * app relies on, and start every test from a clean slate.
 */
import { afterEach, vi } from "vitest";
import { cleanup, configure } from "@testing-library/react";
import { preloadTranslations } from "../contexts/translationCatalog";

/**
 * LanguageProvider loads every translation catalog with dynamic imports. Load
 * them once here, before any test renders, so the provider starts translated.
 * Otherwise a test whose data (mocked, so instant) arrived before the
 * catalogs found raw keys such as `jobs.createJobShare` in place of labels,
 * and failed at random under a full parallel run.
 */
await preloadTranslations();

/**
 * Some pages still settle over several async steps (mocked requests, effects).
 * Under a full parallel run that can exceed Testing Library's default 1s
 * wait. 5s stays well under the test timeout (vite.config.ts), so a real miss
 * still reports Testing Library's own error rather than a bare timeout.
 */
configure({ asyncUtilTimeout: 5000 });

/**
 * Node >= 22 defines its own global `localStorage`/`sessionStorage`, which are
 * unusable unless Node is started with `--localstorage-file`, and they shadow
 * jsdom's working implementation. Install a small spec-compatible in-memory
 * Storage whenever the global one is missing or broken.
 */
class MemoryStorage implements Storage {
  private data = new Map<string, string>();
  get length() {
    return this.data.size;
  }
  clear() {
    this.data.clear();
  }
  getItem(key: string) {
    return this.data.has(key) ? (this.data.get(key) as string) : null;
  }
  key(index: number) {
    return Array.from(this.data.keys())[index] ?? null;
  }
  removeItem(key: string) {
    this.data.delete(key);
  }
  setItem(key: string, value: string) {
    this.data.set(key, String(value));
  }
}

function storageWorks(name: "localStorage" | "sessionStorage"): boolean {
  try {
    const storage = window[name];
    storage.setItem("__probe__", "1");
    storage.removeItem("__probe__");
    return true;
  } catch {
    return false;
  }
}

for (const name of ["localStorage", "sessionStorage"] as const) {
  if (!storageWorks(name)) {
    const storage = new MemoryStorage();
    Object.defineProperty(window, name, { value: storage, configurable: true });
    Object.defineProperty(globalThis, name, { value: storage, configurable: true });
  }
}

/**
 * Tests never reach a real server. Without this, a request a test did not
 * mock went to VITE_API_BASE_URL (localhost:8000). With no backend there it
 * failed as offline, as on CI. With a dev backend running, it got a real 401
 * for the fake test tokens instead. The API client then dropped the session
 * and fired `auth:unauthorized` / `candidate:unauthorized` on the shared
 * `window`, often after the test had ended. Whichever test was mounted at
 * that moment was signed out and redirected to a login page, so tests failed
 * at random, and only on machines with a backend running. Unmocked requests
 * now fail the way an offline browser's do, the same on every machine. A test
 * that needs a response stubs `fetch` itself (`vi.stubGlobal`, which
 * `afterEach` undoes, back to this).
 */
const offlineFetch: typeof fetch = (input) =>
  Promise.reject(new TypeError(`Network access is disabled in tests: ${String(input instanceof Request ? input.url : input)}`));
for (const target of [globalThis, window]) {
  Object.defineProperty(target, "fetch", { value: offlineFetch, configurable: true, writable: true });
}

// jsdom has no matchMedia (used by the theme provider for "system" theme).
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    }) as MediaQueryList;
}

// jsdom does no layout, so it has no scrollIntoView (pages scroll an error or
// an invalid field into view).
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => undefined;
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});
