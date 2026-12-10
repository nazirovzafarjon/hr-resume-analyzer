/*
 * Bootstrap that must run before first paint (loaded by index.html ahead of
 * the bundle):
 * - Theme: same storage keys and logic as the CRM (crm/public/theme-boot.js),
 *   so the first paint already uses the persisted theme and, when both apps
 *   share an origin, the preference carries over between them.
 * - Language: every language has its own URL (src/lib/routes.ts). A visitor
 *   who picked a language before (here or in the CRM) and lands on an
 *   unprefixed Uzbek page is sent to the same page in their language. Only an
 *   explicit stored choice redirects — never the browser locale — so crawlers
 *   always get the page at the URL they asked for.
 *
 * A separate file, not an inline <script>: the Content-Security-Policy
 * (landing/security-headers.conf) allows scripts from this origin only.
 */
(function () {
  try {
    var stored = localStorage.getItem("resume-analyzer-theme");
    var theme =
      stored === "light" || stored === "dark" || stored === "system"
        ? stored
        : "system";
    var resolved = theme;
    if (theme === "system") {
      resolved = window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light";
    }
    document.documentElement.setAttribute("data-theme", resolved);

    var prefixes = { ru: "/ru", en: "/en", kiril: "/uz-cyrl" };
    var prefix = prefixes[localStorage.getItem("resume-analyzer-language")];
    var path = location.pathname.replace(/\/+$/, "") || "/";
    if (prefix && (path === "/" || path === "/privacy" || path === "/terms")) {
      location.replace(prefix + (path === "/" ? "/" : path) + location.search + location.hash);
    }
  } catch (e) {
    /* localStorage can throw in private mode — fall back to defaults. */
  }
})();
