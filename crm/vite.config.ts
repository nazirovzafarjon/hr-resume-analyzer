/// <reference types="vitest/config" />
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

/**
 * Adds `?v=<content hash>` to the index.html links of these public/ files.
 *
 * Their names never change, and a browser keeps an icon for as long as its
 * URL is cached, so a new logo used to wait out the cache (the old one stayed
 * in the tab). The URL now changes exactly when the file does.
 */
function versionPublicFiles(files: string[]): Plugin {
  return {
    name: "version-public-files",
    transformIndexHtml(html) {
      return files.reduce((out, file) => {
        const bytes = readFileSync(new URL(`./public/${file}`, import.meta.url));
        const hash = createHash("sha256").update(bytes).digest("hex").slice(0, 10);
        return out.replaceAll(`href="/${file}"`, `href="/${file}?v=${hash}"`);
      }, html);
    },
  };
}

// Vite configuration for the YolLab CRM.
// Runs on 5173; the landing site (landing/) runs next to it on 5174.
// The backend API base URL is read from VITE_API_BASE_URL (see .env.example).
export default defineConfig({
  plugins: [react(), versionPublicFiles(["favicon.svg", "apple-touch-icon.png", "manifest.webmanifest"])],
  // Unit/component tests (`npm test`): Vitest reuses this config, so tests
  // compile exactly like the app. jsdom provides the browser APIs.
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    // Page-level tests (Settings, the shell) wait for every translation
    // catalog to load. Under a full parallel run that alone can approach
    // the 5s default, which failed correct tests at random.
    testTimeout: 15_000,
  },
});
