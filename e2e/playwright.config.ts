import { defineConfig, devices } from "@playwright/test";

/**
 * Runs against the stack from e2e/docker-compose.yml: one origin serving the
 * CRM, /api and (test-only) the mail catcher under /__e2e/mock/.
 * E2E_BASE_URL overrides it, e.g. http://edge from a container on the compose
 * network.
 */
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:8095";

export default defineConfig({
  testDir: "./tests",
  // One flow builds on the previous step's data; the steps run in order.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL,
    locale: "en-US",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
