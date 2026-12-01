/**
 * Suffixes of the translation catalog files: each language has one
 * `<lang><suffix>.json` per entry, and LanguageContext deep-merges them in
 * this order. catalogs.test.ts checks every language against English for each
 * of them, so a new namespace file goes here.
 */
export const TRANSLATION_NAMESPACES = [
  "", // base: app name, nav
  "-ui", // shell, status labels, palette, toasts, settings extras
  "-auth",
  "-dashboard",
  "-jobs",
  "-applications",
  "-candidates",
  "-interviews",
  "-analytics",
  "-settings",
  "-common",
  "-admin", // admin console
  "-portal", // Candidate Portal
  "-support", // Help Center chat
] as const;
