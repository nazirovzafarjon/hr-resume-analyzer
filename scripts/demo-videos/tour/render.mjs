// Renders the product-tour composition (index.html) frame by frame with
// headless Chromium. Runs in the yollab-demo-recorder image.
//
//   node render.mjs serve                     # preview server on :8099 (?lang=ru&play)
//   node render.mjs frames <lang> [workers]   # /out/frames/<lang>/f00000.jpg … + /out/<lang>.json
//   node render.mjs stills <lang> 3,12.5,40   # /out/stills/<lang>-<t>.jpg (or every:4, events, captions), for checking moments
//
// Directories (env): TOUR_DIR (this folder), SHOTS_DIR (capture.mjs output),
// BRAND_DIR (docs/brand), OUT_DIR (frames and stills).
import { chromium } from "playwright-core";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";

const TOUR_DIR = process.env.TOUR_DIR || path.dirname(new URL(import.meta.url).pathname);
const SHOTS_DIR = process.env.SHOTS_DIR || "/out/shots";
const BRAND_DIR = process.env.BRAND_DIR || "/brand";
const OUT_DIR = process.env.OUT_DIR || "/out";
// Frames are many small writes: keep them on a Docker volume, not a Windows bind mount.
const FRAMES_DIR = process.env.FRAMES_DIR || `${OUT_DIR}/frames`;
const FPS = Number(process.env.FPS || 30);
const PORT = Number(process.env.PORT || 8099);

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css", ".json": "application/json", ".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml" };

function serve() {
  const server = http.createServer((req, res) => {
    const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
    let file;
    if (url.startsWith("/shots/")) file = path.join(SHOTS_DIR, url.slice(7));
    else if (url.startsWith("/brand/")) file = path.join(BRAND_DIR, url.slice(7));
    else file = path.join(TOUR_DIR, url === "/" ? "index.html" : url.slice(1));
    if (file.includes("..") || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      res.writeHead(404).end("not found");
      return;
    }
    res.writeHead(200, { "Content-Type": TYPES[path.extname(file)] || "application/octet-stream", "Cache-Control": "no-store" });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(PORT, "0.0.0.0", () => resolve(server)));
}

async function openTour(browser, lang) {
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  page.on("console", (m) => {
    if (m.type() === "warning" || m.type() === "error") console.log(`[${lang}] ${m.type()}: ${m.text()}`);
  });
  page.on("pageerror", (e) => console.log(`[${lang}] page error: ${e.message}`));
  await page.goto(`http://127.0.0.1:${PORT}/?lang=${lang}`);
  const info = await page.evaluate(() => window.__tour.ready);
  return { context, page, info };
}

const mode = process.argv[2];
const server = await serve();
console.log(`serving on :${PORT}`);
if (mode === "serve") {
  await new Promise(() => {});
}

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium",
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none", "--force-color-profile=srgb", "--hide-scrollbars"],
});

try {
  const lang = process.argv[3] || "uz";
  if (mode === "stills") {
    const { page, info } = await openTour(browser, lang);
    // "every:4" = one still every 4 seconds, otherwise a list of seconds
    const spec = process.argv[4] || "1,5,10";
    // "events" = the middle of every typing, AI overlay, drag, phone and notification
    // "captions" = the middle of every caption (checks each line of copy in place)
    const captions = spec === "captions"
      ? await page.evaluate(() => window.__tour.timeline.captions.map((c) => +(((c.t0 + c.t1) / 2 + 0.4) / window.__tour.speed).toFixed(2)))
      : null;
    const events = spec === "events"
      ? await page.evaluate(() => {
          const S = window.__tour.timeline;
          return [
            ...S.typings.map((x) => x.t0 + x.dur * 0.6),
            ...S.ais.map((x) => x.t0 + x.dur * 0.55),
            ...S.drags.map((x) => (x.t0 + x.drop) / 2),
            ...S.phones.map((x) => x.t0 + 3.2),
            ...S.notifies.map((x) => x.t0 + 1.5),
          ].map((t) => +(t / window.__tour.speed).toFixed(2));
        })
      : null;
    const times = captions || events
      ? captions || events
      : spec.startsWith("every:")
      ? Array.from({ length: Math.floor(info.duration / Number(spec.slice(6))) + 1 }, (_, i) => +(i * Number(spec.slice(6))).toFixed(2))
      : spec.split(",").map(Number);
    console.log(`duration ${info.duration.toFixed(2)}s`);
    fs.mkdirSync(`${OUT_DIR}/stills`, { recursive: true });
    for (const t of times) {
      await page.evaluate((t) => window.__tour.seek(t), t);
      await page.screenshot({ path: `${OUT_DIR}/stills/${lang}-${t}.jpg`, type: "jpeg", quality: 90 });
    }
  } else if (mode === "frames") {
    const workers = Number(process.argv[4] || 4);
    const probe = await openTour(browser, lang);
    const { duration, chapters } = probe.info;
    await probe.context.close();
    const total = Math.ceil(duration * FPS);
    // RANGE=10-20 renders only those seconds (for checking speed or one part)
    const [from, to] = (process.env.RANGE || `0-${duration}`).split("-").map(Number);
    const first = Math.floor(from * FPS);
    const last = Math.min(total, Math.ceil(to * FPS));
    const dir = `${FRAMES_DIR}/${lang}`;
    fs.rmSync(dir, { recursive: true, force: true });
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(`${OUT_DIR}/${lang}.json`, JSON.stringify({ lang, fps: FPS, duration: +duration.toFixed(3), frames: total, chapters }, null, 1));
    console.log(`${lang}: ${duration.toFixed(2)}s, ${total} frames, ${workers} workers`);
    const t0 = Date.now();
    let done = 0;
    await Promise.all(
      Array.from({ length: workers }, async (_, w) => {
        const { context, page } = await openTour(browser, lang);
        for (let f = first + w; f < last; f += workers) {
          await page.evaluate((t) => window.__tour.seek(t), f / FPS);
          await page.screenshot({ path: `${dir}/f${String(f).padStart(5, "0")}.jpg`, type: "jpeg", quality: 94 });
          done++;
          if (done % 300 === 0) console.log(`  ${done}/${last - first} (${((Date.now() - t0) / 1000).toFixed(0)}s)`);
        }
        await context.close();
      }),
    );
    console.log(`${lang}: rendered in ${((Date.now() - t0) / 1000).toFixed(0)}s`);
  } else {
    console.log("usage: node render.mjs serve | frames <lang> [workers] | stills <lang> <t,t,…>");
  }
} finally {
  await browser.close();
  server.close();
}
