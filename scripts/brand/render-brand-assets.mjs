// Renders every derived SaraLab brand file from the mark geometry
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

// "Folded S": an S whose top stroke ends in a folded page corner.
// 64-unit grid; the letter spans x 14..50, y 10..54 (centred on 32,32).
// Vertical strokes are 10 units wide, horizontal ones 9 high; the four
// turns of the S are rounded, the bottom-left end is square.
// Keep in sync with BrandMark.tsx in crm/ and landing/ and crm/index.html.
const LETTER =
  "M22 10H41L50 19H27C25.34 19 24 20.34 24 22V24.5C24 26.16 25.34 27.5 27 27.5H42" +
  "C46.42 27.5 50 31.08 50 35.5V46C50 50.42 46.42 54 42 54H14V45H37C38.66 45 40 43.66 40 42V39.5" +
  "C40 37.84 38.66 36.5 37 36.5H22C17.58 36.5 14 32.92 14 28.5V18C14 13.58 17.58 10 22 10Z";
const FOLD = "M41 10V19H50Z";
const TILE_SCALE = 0.8; // letter size inside the app-icon tile

// --- SVG helpers -----------------------------------------------------------

const svg = (w, h, body, viewBox = `0 0 ${w} ${h}`) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" width="${w}" height="${h}">\n${body}\n</svg>\n`;

const mark = (letter, fold, transform = "") =>
  `<g${transform ? ` transform="${transform}"` : ""}>` +
  `<path fill="${letter}" fill-rule="evenodd" d="${LETTER}"/>` +
  `<path fill="${fold}" d="${FOLD}"/></g>`;

// One-colour version: the fold is cut out of the letter by a thin gap, so it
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
// letter stays inside the central 80% circle that maskable icons guarantee.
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

// --- Lockup: mark + "SaraLab" in Manrope, "Lab" in the brand orange ----------------------------

function lockup(textColor) {
  const size = 100;
  const bold = manrope(800);
  const cap = capHeight(bold[0]) * size;
  const markScale = (cap * 1.5) / 44; // the S stands 1.5x the cap height
  const pad = 8;
  const markLeft = pad - 14 * markScale;
  const capTop = pad + (44 * markScale - cap) / 2;
  const baseline = capTop + cap;
  const textX = pad + 36 * markScale + 0.5 * size;
  const text = layout(
    [
      { text: "Sara", fonts: bold, size, tracking: -0.02, fill: textColor },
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
      { text: "Sara", fonts: manrope(800), size: 92, tracking: -0.02, fill: PAPER },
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

// Telegram crops bot avatars to a circle; the letter sits inside it.
write("docs/brand/telegram-bot-avatar.png", png(svg(640, 640, squareTile(640)), 640));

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
