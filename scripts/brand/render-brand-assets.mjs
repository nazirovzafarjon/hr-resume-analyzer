// Renders every derived YolLab brand file from the mark geometry
// below: the logo kit in docs/brand/, the favicons and app icons of both
// frontends, and the landing's Open Graph image. Text is converted to
// outlines, so no output depends on fonts installed where it is displayed.
//
// The host has no Node, so this runs in a throwaway container; see
// docs/brand/README.md for the exact command. Usage: node render-brand-assets.mjs <repo root>

import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import opentype from "opentype.js";
import { Resvg } from "@resvg/resvg-js";

const ROOT = resolve(process.argv[2] ?? ".");
const require = createRequire(import.meta.url);

// --- Brand constants -------------------------------------------------------

const ORANGE = "#f97316"; // --color-primary
const DEEP = "#c2410c"; // --color-primary-active: the fold on the plain mark
const PEACH = "#fed7aa"; // --color-primary-border: the fold on the orange tile
const INK = "#18181b";
const PAPER = "#fafaf9";
const MUTED = "#a1a1aa";

// "Folded page": a resume page whose top-right corner is folded over,
// with a Y cut out of it (fill-rule evenodd).
// 64-unit grid; the page spans x 14..50, y 10..54 (centred on 32,32), with
// r4 corners. The Y has 9-unit strokes, arms at slope 2 meeting at x 32 and
// a stem down to y 49; it sits low so the fold stays clear of its right arm.
// Keep in sync with BrandMark.tsx in crm/ and landing/ and crm/index.html.
const LETTER =
  "M18 10H41L50 19V50C50 52.21 48.21 54 46 54H18C15.79 54 14 52.21 14 50V14C14 11.79 15.79 10 18 10Z" +
  "M19 21H28L32 29L36 21H45L36.5 38V49H27.5V38Z";
const FOLD = "M41 10V19H50Z";
const TILE_SCALE = 0.8; // page size inside the app-icon tile

// --- SVG helpers -----------------------------------------------------------

const svg = (w, h, body, viewBox = `0 0 ${w} ${h}`) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" width="${w}" height="${h}">\n${body}\n</svg>\n`;

const mark = (letter, fold, transform = "") =>
  `<g${transform ? ` transform="${transform}"` : ""}>` +
  `<path fill="${letter}" fill-rule="evenodd" d="${LETTER}"/>` +
  `<path fill="${fold}" d="${FOLD}"/></g>`;

// One-colour version: the fold is cut out of the page by a thin gap, so it
// still reads when the mark can only be printed or engraved in one colour.
const monoMark = (color) =>
  `<defs><mask id="fold-gap" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64">` +
  `<rect width="64" height="64" fill="#fff"/>` +
  `<path d="${FOLD}" fill="#000" stroke="#000" stroke-width="3" stroke-linejoin="round"/></mask></defs>` +
  `<path fill="${color}" fill-rule="evenodd" d="${LETTER}" mask="url(#fold-gap)"/>` +
  `<path fill="${color}" d="${FOLD}"/>`;

const tileTransform = (size) => {
  const s = (size / 64) * TILE_SCALE;
  const offset = (size - 64 * s) / 2;
  return `translate(${offset} ${offset}) scale(${s})`;
};

// Rounded tile for favicons and the logo kit (transparent corners).
const roundedTile = (size) =>
  `<rect width="${size}" height="${size}" rx="${size * 0.22}" fill="${ORANGE}"/>` +
  mark("#ffffff", PEACH, tileTransform(size));

// Full-bleed square for PNG app icons: iOS rounds apple-touch icons itself and
// Android masks manifest icons, so they must not carry their own corners. The
// page stays inside the central 80% circle that maskable icons guarantee.
const squareTile = (size) =>
  `<rect width="${size}" height="${size}" fill="${ORANGE}"/>` + mark("#ffffff", PEACH, tileTransform(size));

// --- Text to outlines ------------------------------------------------------

const fontCache = new Map();
function font(pkg, file) {
  const key = `${pkg}/${file}`;
  if (!fontCache.has(key)) {
    const dir = dirname(require.resolve(`${pkg}/package.json`));
    const buf = readFileSync(join(dir, "files", file));
    fontCache.set(key, opentype.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength)));
  }
  return fontCache.get(key);
}

const manrope = (weight) => [font("@fontsource/manrope", `manrope-latin-${weight}-normal.woff`)];
const inter = (weight) => [
  font("@fontsource/inter", `inter-latin-${weight}-normal.woff`),
  font("@fontsource/inter", `inter-cyrillic-${weight}-normal.woff`),
];

/** Lays out runs of { text, fonts, size, tracking (em) } on one baseline. */
function layout(runs, x, baseline) {
  let pen = x;
  let lastTracking = 0;
  const parts = [];
  for (const { text, fonts, size, tracking = 0, fill } of runs) {
    lastTracking = tracking * size;
    let prev = null;
    const d = [];
    for (const ch of text) {
      const f = fonts.find((candidate) => candidate.charToGlyphIndex(ch) > 0) ?? fonts[0];
      const glyph = f.charToGlyph(ch);
      if (prev && prev.font === f) pen += (f.getKerningValue(prev.glyph, glyph) * size) / f.unitsPerEm;
      d.push(glyph.getPath(pen, baseline, size).toPathData(2));
      pen += (glyph.advanceWidth * size) / f.unitsPerEm + tracking * size;
      prev = { font: f, glyph };
    }
    parts.push(`<path fill="${fill}" d="${d.join("")}"/>`);
  }
  return { svg: parts.join(""), width: pen - lastTracking - x }; // no tracking after the last letter
}

const capHeight = (f) => f.tables.os2.sCapHeight / f.unitsPerEm;

// --- Lockup: mark + "YolLab" in Manrope, "Lab" in the brand orange ----------------------------

function lockup(textColor) {
  const size = 100;
  const bold = manrope(800);
  const cap = capHeight(bold[0]) * size;
  const markScale = (cap * 1.5) / 44; // the page stands 1.5x the cap height
  const pad = 8;
  const markLeft = pad - 14 * markScale;
  const capTop = pad + (44 * markScale - cap) / 2;
  const baseline = capTop + cap;
  const textX = pad + 36 * markScale + 0.5 * size;
  const text = layout(
    [
      { text: "Yol", fonts: bold, size, tracking: -0.02, fill: textColor },
      { text: "Lab", fonts: bold, size, tracking: -0.02, fill: ORANGE },
    ],
    textX,
    baseline,
  );
  const w = Math.ceil(textX + text.width + pad);
  const h = Math.ceil(44 * markScale + 2 * pad);
  return svg(w, h, mark(ORANGE, DEEP, `translate(${markLeft} ${pad - 10 * markScale}) scale(${markScale})`) + text.svg);
}

// --- Open Graph image (1200x630) ---------------------------------------------

function ogImage() {
  const title = layout(
    [
      { text: "Yol", fonts: manrope(800), size: 92, tracking: -0.02, fill: PAPER },
      { text: "Lab", fonts: manrope(800), size: 92, tracking: -0.02, fill: ORANGE },
    ],
    80,
    318,
  );
  const lines = [
    { text: "AI yordamidagi ishga olish platformasi", fonts: inter(500), fill: PAPER, y: 398 },
    { text: "Платформа найма с ИИ", fonts: inter(400), fill: MUTED, y: 456 },
    { text: "AI-assisted hiring for companies and candidates", fonts: inter(400), fill: MUTED, y: 514 },
  ].map(({ y, ...run }) => layout([{ ...run, size: 32 }], 80, y).svg);
  return svg(
    1200,
    630,
    `<defs><radialGradient id="glow" cx="1040" cy="-40" r="620" gradientUnits="userSpaceOnUse">` +
      `<stop offset="0" stop-color="${ORANGE}" stop-opacity="0.28"/>` +
      `<stop offset="1" stop-color="${ORANGE}" stop-opacity="0"/></radialGradient></defs>` +
      `<rect width="1200" height="630" fill="#121214"/>` +
      `<rect width="1200" height="630" fill="url(#glow)"/>` +
      `<g transform="translate(80 80)">${roundedTile(112)}</g>` +
      title.svg +
      lines.join("") +
      `<rect y="618" width="1200" height="12" fill="${ORANGE}"/>`,
  );
}

// --- Telegram bot description picture (640x360) ---------------------------------
// Shown above the Description in an empty chat with the bot. One picture for
// every language, so the text is short and in all three.

function telegramDescription() {
  const scale = 4.2; // the page: 151 x 185
  const markX = 640 - 56 - 36 * scale;
  const markY = (360 - 44 * scale) / 2;
  const title = layout(
    [
      { text: "Yol", fonts: manrope(800), size: 64, tracking: -0.02, fill: PAPER },
      { text: "Lab", fonts: manrope(800), size: 64, tracking: -0.02, fill: ORANGE },
    ],
    48,
    148,
  );
  const lines = [
    { text: "AI yordamidagi ishga olish", fonts: inter(500), size: 24, fill: PAPER, y: 198 },
    { text: "Найм с ИИ · AI-assisted hiring", fonts: inter(400), size: 19, fill: MUTED, y: 232 },
    { text: "Arizalar · Suhbatlar · Xabarlar", fonts: inter(600), size: 19, fill: ORANGE, y: 290 },
  ].map(({ y, ...run }) => layout([run], 48, y).svg);
  return svg(
    640,
    360,
    `<defs><radialGradient id="glow" cx="560" cy="-20" r="380" gradientUnits="userSpaceOnUse">` +
      `<stop offset="0" stop-color="${ORANGE}" stop-opacity="0.3"/>` +
      `<stop offset="1" stop-color="${ORANGE}" stop-opacity="0"/></radialGradient></defs>` +
      `<rect width="640" height="360" fill="#121214"/>` +
      `<rect width="640" height="360" fill="url(#glow)"/>` +
      mark(ORANGE, DEEP, `translate(${markX - 14 * scale} ${markY - 10 * scale}) scale(${scale})`) +
      title.svg +
      lines.join("") +
      `<rect y="352" width="640" height="8" fill="${ORANGE}"/>`,
  );
}

// --- Write everything ----------------------------------------------------------

function write(rel, data) {
  const path = join(ROOT, rel);
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, data);
  console.log(`wrote ${rel}`);
}

const png = (svgText, width) =>
  new Resvg(svgText, { fitTo: { mode: "width", value: width }, font: { loadSystemFonts: false } }).render().asPng();

const plainMark = svg(64, 64, mark(ORANGE, DEEP));
const appIcon = svg(64, 64, roundedTile(64));
const lockupLight = lockup(INK);
const lockupDark = lockup(PAPER);
const og = ogImage();

write("docs/brand/logo-mark.svg", plainMark);
write("docs/brand/logo-mark-black.svg", svg(64, 64, monoMark("#000000")));
write("docs/brand/logo-mark-white.svg", svg(64, 64, monoMark("#ffffff")));
write("docs/brand/logo-app-icon.svg", appIcon);
write("docs/brand/logo-lockup.svg", lockupLight);
write("docs/brand/logo-lockup-dark.svg", lockupDark);
write("docs/brand/logo-mark-512.png", png(plainMark, 512));
write("docs/brand/logo-app-icon-512.png", png(appIcon, 512));
write("docs/brand/logo-lockup.png", png(lockupLight, 1200));
write("docs/brand/logo-lockup-dark.png", png(lockupDark, 1200));

// Telegram crops bot avatars to a circle; the page sits inside it.
write("docs/brand/telegram-bot-avatar.png", png(svg(640, 640, squareTile(640)), 640));
// BotFather wants the description picture at exactly 640 x 360.
write("docs/brand/telegram-description.png", png(telegramDescription(), 640));

for (const app of ["crm", "landing"]) {
  write(`${app}/public/favicon.svg`, appIcon);
  write(`${app}/public/apple-touch-icon.png`, png(svg(180, 180, squareTile(180)), 180));
  write(`${app}/public/icon-192.png`, png(svg(192, 192, squareTile(192)), 192));
  write(`${app}/public/icon-512.png`, png(svg(512, 512, squareTile(512)), 512));
}
write("landing/public/og-image.png", png(og, 1200));

// Email header logo, linked from FRONTEND_BASE_URL (mail clients do not show
// SVG). Shown at 40px, rendered at 3x for sharp high-density screens.
write("crm/public/email-logo.png", png(appIcon, 120));

// Header of PDF and Word exports (the backend image only contains backend/).
write("backend/app/assets/brand/logo-lockup.png", png(lockupLight, 1200));
