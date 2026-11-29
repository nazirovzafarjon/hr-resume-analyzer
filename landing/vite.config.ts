import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

/**
 * Adds `?v=<content hash>` to the index.html links of these public/ files.
 *
 * Their names never change, and a browser keeps an icon for as long as its
 * URL is cached, so a new logo used to wait out the cache (the old one stayed
 * in the tab). The URL now changes exactly when the file does. The prerender
 * starts from the built index.html, so every language's page gets them too.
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

// Vite configuration for the YolLab landing site.
// Runs on 5174 so it can sit next to the CRM dev server (5173).
// The CRM origin is read from VITE_APP_URL (see .env.example).
//
// `npm run build` makes two builds — the browser bundle and, with --ssr, the
// server entry that scripts/prerender.mjs uses to write static HTML per
// language — and both need the public site URL for canonical, hreflang,
// Open Graph, JSON-LD and the sitemap.
export default defineConfig(({ command, mode, isSsrBuild }) => {
  if (command === "build") {
    const siteUrl = loadEnv(mode, process.cwd(), "VITE_").VITE_SITE_URL?.trim() ?? "";
    if (!/^https?:\/\/[^/\s]+/.test(siteUrl)) {
      throw new Error(
        "VITE_SITE_URL must be set to the site's public URL (e.g. https://example.com) for production builds. " +
          "It is used for canonical/hreflang links, Open Graph tags and sitemap.xml.",
      );
    }
  }

  return {
    plugins: [react(), versionPublicFiles(["favicon.svg", "apple-touch-icon.png", "manifest.webmanifest"])],
    server: { port: 5174 },
    preview: { port: 4174 },
    // public/ is copied once, by the browser build.
    build: { copyPublicDir: !isSsrBuild },
  };
});
