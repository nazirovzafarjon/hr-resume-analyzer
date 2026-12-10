/*
 * Theme bootstrap, loaded by index.html before the CSS/JS bundle so the very
 * first paint already uses the persisted theme (or the OS preference when the
 * user chose "System"). Without it the app would render light for one frame
 * and then flip to dark, which looks like a flash/bug.
 *
 * A separate file, not an inline <script>: the Content-Security-Policy
 * (crm/nginx.conf) allows scripts from this origin only, never inline ones, so
 * injected markup cannot run code. Keep it dependency-free.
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
    document.documentElement.setAttribute("data-theme-preference", theme);
    var lang = localStorage.getItem("resume-analyzer-language");
    if (lang) {
      document.documentElement.lang =
        lang === "kiril" ? "uz-Cyrl" : lang === "uz" ? "uz" : lang;
    }
  } catch (e) {
    /* localStorage can throw in private mode — fall back to CSS defaults. */
  }
})();
