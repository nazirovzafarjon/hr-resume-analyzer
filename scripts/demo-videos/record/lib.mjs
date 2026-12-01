// Recording helpers: a Chrome DevTools screencast writes every painted frame
// with its timestamp, and the in-page overlay (overlay.js) draws the cursor,
// captions, spotlight and title cards that end up in the video.
import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";

export const BASE = process.env.DEMO_BASE_URL || "https://app.yollab.uz";
const VIEWPORT = { width: 1280, height: 720 };
// Rendered at 1.5x for smoother text; the screencast still delivers frames at
// the CSS viewport size, so the videos come out 1280x720.
const SCALE = 1.5;
const OVERLAY = fs.readFileSync(new URL("./overlay.js", import.meta.url), "utf8");

// Small CSS tweaks for the recordings only: no scrollbars, no support bubble.
const RECORDING_CSS = `
  ::-webkit-scrollbar { width: 0 !important; height: 0 !important; }
  * { scrollbar-width: none !important; }
  .help-fab, [class*="help-fab"] { display: none !important; }
`;

export async function launch() {
  return chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium",
    args: ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none", "--force-color-profile=srgb"],
  });
}

/** A signed-in HR context in Uzbek, dark theme, Tashkent time. */
export async function newContext(browser, { theme = "dark" } = {}) {
  const context = await browser.newContext({
    viewport: VIEWPORT,
    deviceScaleFactor: SCALE,
    locale: "uz-UZ",
    timezoneId: "Asia/Tashkent",
    colorScheme: theme,
    acceptDownloads: false,
    ignoreHTTPSErrors: true, // demo edge uses a throwaway self-signed cert
  });
  await context.addInitScript(({ lang, theme }) => {
    localStorage.setItem("resume-analyzer-language", lang);
    if (!localStorage.getItem("__demo_theme_set")) {
      localStorage.setItem("resume-analyzer-theme", theme);
      localStorage.setItem("__demo_theme_set", "1");
    }
  }, { lang: "uz", theme });
  await context.addInitScript(OVERLAY);
  await context.addInitScript((css) => {
    const add = () => {
      if (document.getElementById("demo-recording-css")) return;
      const s = document.createElement("style");
      s.id = "demo-recording-css";
      s.textContent = css;
      document.head.appendChild(s);
    };
    if (document.head) add();
    else document.addEventListener("DOMContentLoaded", add);
  }, RECORDING_CSS);

  const page = await context.newPage();
  await page.goto(`${BASE}/login`);
  await page.locator('input[type="email"]').fill(process.env.DEMO_EMAIL);
  await page.locator('input[type="password"]').fill(process.env.DEMO_PASSWORD);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL(/\/dashboard/, { timeout: 20000 });
  await settle(page);
  return { context, page };
}

export async function settle(page, ms = 600) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(ms);
}

export const wait = (page, ms) => page.waitForTimeout(ms);

/** Screencast recorder: frames + timestamps on disk, encoded later by ffmpeg. */
export class Recorder {
  constructor(page, dir) {
    this.page = page;
    this.dir = dir;
    this.frames = [];
    fs.rmSync(dir, { recursive: true, force: true });
    fs.mkdirSync(dir, { recursive: true });
  }

  async start() {
    this.cdp = await this.page.context().newCDPSession(this.page);
    this.cdp.on("Page.screencastFrame", async ({ data, metadata, sessionId }) => {
      const name = `f${String(this.frames.length).padStart(6, "0")}.jpg`;
      fs.writeFileSync(path.join(this.dir, name), Buffer.from(data, "base64"));
      this.frames.push({ name, ts: metadata.timestamp });
      await this.cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
    });
    await this.cdp.send("Page.startScreencast", {
      format: "jpeg",
      quality: 90,
      maxWidth: VIEWPORT.width * SCALE,
      maxHeight: VIEWPORT.height * SCALE,
      everyNthFrame: 1,
    });
    // Chrome only sends frames when something paints; make sure the first one exists.
    await this.page.evaluate(() => window.__demo && window.__demo.ensure());
  }

  /** Stop and write an ffmpeg concat list (holds the last frame `tailMs`). */
  async stop(tailMs = 600) {
    await this.page.waitForTimeout(150);
    await this.cdp.send("Page.stopScreencast").catch(() => {});
    const endTs = Date.now() / 1000;
    const lines = [];
    for (let i = 0; i < this.frames.length; i++) {
      const cur = this.frames[i];
      const next = this.frames[i + 1];
      const dur = next ? next.ts - cur.ts : Math.max(endTs - cur.ts, 0) + tailMs / 1000;
      lines.push(`file '${cur.name}'`, `duration ${Math.max(dur, 0.001).toFixed(4)}`);
    }
    if (this.frames.length) lines.push(`file '${this.frames.at(-1).name}'`);
    fs.writeFileSync(path.join(this.dir, "frames.txt"), lines.join("\n") + "\n");
    return this.frames.length;
  }
}

/** Scripted presenter: cursor moves, clicks, captions and spotlights. */
export class Director {
  constructor(page) {
    this.page = page;
    this.step = 0;
  }

  async center(locator) {
    await locator.waitFor({ state: "visible", timeout: 15000 });
    const box = await locator.boundingBox();
    if (!box) throw new Error("element has no box");
    return { x: box.x + box.width / 2, y: box.y + box.height / 2, box };
  }

  async cursorStart(x = 1100, y = 600) {
    await this.page.evaluate(([x, y]) => window.__demo.cursorJump(x, y), [x, y]);
  }

  async moveTo(locator, { ms = 750, dx = 0, dy = 0 } = {}) {
    await this.scrollIntoView(locator);
    const { x, y } = await this.center(locator);
    await this.page.evaluate(([x, y, ms]) => window.__demo.cursorTo(x, y, ms), [x + dx, y + dy, ms]);
    await this.page.mouse.move(x + dx, y + dy, { steps: 8 });
    await this.page.waitForTimeout(ms + 80);
  }

  async click(locator, { pause = 450, ...opts } = {}) {
    await this.moveTo(locator, opts);
    await this.page.evaluate(() => window.__demo.ripple());
    await this.page.waitForTimeout(140);
    await locator.click();
    await this.page.waitForTimeout(pause);
  }

  async type(locator, text, { delay = 55 } = {}) {
    await this.click(locator, { pause: 150 });
    await this.page.keyboard.type(text, { delay });
  }

  async say(html, ms = 2600, { number = true } = {}) {
    if (number) this.step += 1;
    await this.page.evaluate(([n, h]) => window.__demo.caption(n, h), [number ? String(this.step) : "", html]);
    await this.page.waitForTimeout(ms);
  }

  async hideCaption(ms = 300) {
    await this.page.evaluate(() => window.__demo.hideCaption());
    await this.page.waitForTimeout(ms);
  }

  async spot(locator, { pad = 8, ms = 0 } = {}) {
    if (!locator) {
      await this.page.evaluate(() => window.__demo.spot(null));
      await this.page.waitForTimeout(ms || 350);
      return;
    }
    await this.scrollIntoView(locator);
    const box = await locator.boundingBox();
    await this.page.evaluate(([b, p]) => window.__demo.spot(b, p), [box, pad]);
    await this.page.waitForTimeout(ms || 650);
  }

  /** Spotlight an element and change the caption in the same frame. */
  async explain(locator, html, ms = 3000, { pad = 8 } = {}) {
    await this.scrollIntoView(locator);
    const box = await locator.boundingBox();
    this.step += 1;
    await this.page.evaluate(([b, p, n, h]) => {
      window.__demo.spot(b, p);
      window.__demo.caption(n, h);
    }, [box, pad, String(this.step), html]);
    await this.page.waitForTimeout(ms + 300);
  }

  async scrollIntoView(locator, { block = "center" } = {}) {
    const inView = await locator.evaluate((el) => {
      const r = el.getBoundingClientRect();
      return r.top >= 70 && r.bottom <= window.innerHeight - 120;
    });
    if (inView) return;
    // The spotlight is fixed to the screen: fade it out while the page moves.
    await this.page.evaluate(() => window.__demo.spot(null));
    await locator.evaluate((el, block) => el.scrollIntoView({ behavior: "smooth", block }), block);
    await this.page.waitForTimeout(900);
  }

  async scrollBy(dy, ms = 900) {
    await this.page.evaluate((dy) => {
      const main = document.querySelector("main");
      const scroller = [main, main?.parentElement, document.scrollingElement].find(
        (el) => el && el.scrollHeight > el.clientHeight + 4 && getComputedStyle(el).overflowY !== "visible"
      ) || document.scrollingElement;
      scroller.scrollBy({ top: dy, behavior: "smooth" });
    }, dy);
    await this.page.waitForTimeout(ms);
  }

  async scrollTop(ms = 700) {
    await this.page.evaluate(() => {
      for (const el of [document.querySelector("main"), document.querySelector("main")?.parentElement, document.scrollingElement]) {
        if (el) el.scrollTo({ top: 0, behavior: "smooth" });
      }
    });
    await this.page.waitForTimeout(ms);
  }

  /** Shown before recording starts, so the video opens on the card. */
  async titleCardShow({ kicker, title, text }) {
    await this.page.evaluate((html) => window.__demo.cardInstant(html),
      `<div class="brand">{MARK}<span>Yol<b>Lab</b></span></div><br>` +
      `<div class="kicker">${kicker}</div><h1>${title}</h1><p>${text}</p>`);
    await this.page.waitForTimeout(400);
  }

  async titleCardHide(ms = 3200) {
    await this.page.waitForTimeout(ms);
    await this.page.evaluate(() => window.__demo.card(null));
    await this.page.waitForTimeout(800);
  }

  async endCard({ title, points = [], ms = 3800 }) {
    await this.hideCaption(0);
    await this.spot(null, { ms: 10 });
    await this.page.evaluate((html) => window.__demo.card(html),
      `<div class="brand">{MARK}<span>Yol<b>Lab</b></span></div><br>` +
      `<h1>${title}</h1>` +
      (points.length ? `<div class="points">${points.map((p) => `<span>${p}</span>`).join("")}</div>` : "") +
      `<div class="cta">yollab.uz — bepul sinab ko'ring</div>`);
    await this.page.waitForTimeout(ms);
  }
}
