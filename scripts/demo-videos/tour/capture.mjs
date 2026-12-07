// Captures the product-tour source shots: the real demo CRM, driven through
// every flow the tour shows, screenshotted at 2x so the composition can zoom
// in without blur. Writes /out/shots/<name>.jpg plus /out/shots/shots.json
// with the viewport size and the boxes (CSS px) of everything the tour points
// at: camera targets, cursor targets, spotlights and text fields.
//
//   node capture.mjs            (inside the yollab-demo-recorder image)
import { chromium } from "playwright-core";
import fs from "node:fs";

const BASE = process.env.DEMO_BASE_URL || "https://app.yollab.uz";
const OUT = process.env.SHOTS_DIR || "/out/shots";
const VIEWPORT = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };
const SCALE = 2;
const LANGS = (process.env.TOUR_LANGS || "uz,kiril,ru,en").split(",");

const CSS = `
  ::-webkit-scrollbar { width: 0 !important; height: 0 !important; }
  * { scrollbar-width: none !important; caret-color: transparent !important; }
  .help-fab, [class*="help-fab"] { display: none !important; }
  /* Live events (a batch finishing, a saved CV) pop up toasts at random moments. */
  .toast-viewport { display: none !important; }
  *, *::before, *::after { animation-duration: 0s !important; animation-delay: 0s !important;
    transition-duration: 0s !important; transition-delay: 0s !important; }
`;

// TOUR_ONLY=jobs,apps re-shoots just those sections into the existing set.
const ONLY = (process.env.TOUR_ONLY || "").split(",").filter(Boolean);
const run = (section) => !ONLY.length || ONLY.includes(section);
let manifest = { viewport: VIEWPORT, scale: SCALE, phone: PHONE, languages: LANGS, shots: {} };
if (ONLY.length && fs.existsSync(`${OUT}/shots.json`)) {
  manifest = JSON.parse(fs.readFileSync(`${OUT}/shots.json`, "utf8"));
} else {
  fs.rmSync(OUT, { recursive: true, force: true });
}
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium",
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none", "--force-color-profile=srgb"],
});

async function newContext(viewport, extra = {}) {
  const context = await browser.newContext({
    viewport,
    deviceScaleFactor: extra.scale || SCALE,
    locale: "uz-UZ",
    timezoneId: "Asia/Tashkent",
    colorScheme: "dark",
    ignoreHTTPSErrors: true,
    isMobile: !!extra.mobile,
    hasTouch: !!extra.mobile,
  });
  await context.addInitScript(() => {
    localStorage.setItem("resume-analyzer-language", "uz");
    localStorage.setItem("resume-analyzer-theme", "dark");
  });
  await context.addInitScript((css) => {
    const add = () => {
      if (document.getElementById("tour-capture-css")) return;
      const s = document.createElement("style");
      s.id = "tour-capture-css";
      s.textContent = css;
      document.head.appendChild(s);
    };
    if (document.head) add();
    else document.addEventListener("DOMContentLoaded", add);
  }, CSS);
  return context;
}

const context = await newContext(VIEWPORT);
const page = await context.newPage();

async function settle(ms = 700) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(ms);
}

async function go(path) {
  await page.goto(new URL(path, BASE).href);
  await settle(900);
}

const r = (n) => Math.round(n * 10) / 10;

async function boxOf(locator, timeout = 8000) {
  try {
    await locator.waitFor({ state: "visible", timeout });
    const b = await locator.boundingBox();
    return b && { x: r(b.x), y: r(b.y), w: r(b.width), h: r(b.height) };
  } catch {
    return null;
  }
}

/** Text-field metrics so the tour can "type" into an empty field. */
async function fieldOf(locator) {
  const box = await boxOf(locator, 2000);
  if (!box) return null;
  const style = await locator.evaluate((el) => {
    const s = getComputedStyle(el);
    return {
      fontSize: parseFloat(s.fontSize),
      fontWeight: s.fontWeight,
      padLeft: parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth),
      color: s.color,
      fontFamily: s.fontFamily,
    };
  });
  return { ...box, ...style };
}

/**
 * Switch the CRM's interface language in place, the way its language menu
 * does (no reload, the same DOM nodes re-render), by calling the language
 * provider's setter found through React's fiber tree. Works with a modal open.
 */
async function setLang(p, lang) {
  const ok = await p.evaluate((lang) => {
    const start = document.querySelector("main") || document.querySelector("#root *");
    if (!start) return false;
    const key = Object.keys(start).find((k) => k.startsWith("__reactFiber$"));
    for (let f = key && start[key]; f; f = f.return) {
      const value = f.memoizedProps && f.memoizedProps.value;
      if (value && typeof value.setLanguage === "function" && "language" in value) {
        value.setLanguage(lang);
        return true;
      }
    }
    return false;
  }, lang);
  if (!ok) throw new Error("CRM language provider not found");
  await p.waitForTimeout(650);
}

const attr = (key) => `data-tour-${key.toLowerCase()}`;

/**
 * Screenshot the viewport once per language and store, per language, the
 * boxes of the named targets. The locators match the Uzbek UI, so the
 * targets are tagged first and found again by tag after each switch.
 */
async function shot(name, targets = {}, fields = {}) {
  await page.waitForTimeout(250);
  const tagged = new Set();
  const before = {}; // boxes in the Uzbek UI, if a node re-mounts on a language switch
  for (const [key, locator] of Object.entries({ ...targets, ...fields })) {
    try {
      await locator.waitFor({ state: "visible", timeout: 6000 });
      await locator.evaluate((el, a) => el.setAttribute(a, ""), attr(key));
      before[key] = await boxOf(locator, 1000);
      tagged.add(key);
    } catch {
      console.warn(`  ! ${name}.${key} not found`);
    }
  }
  const entry = {};
  for (const lang of LANGS) {
    await setLang(page, lang);
    const boxes = {};
    const fieldBoxes = {};
    for (const key of Object.keys(targets)) {
      if (!tagged.has(key)) continue;
      const box = await boxOf(page.locator(`[${attr(key)}]`).first(), 2000);
      if (box) boxes[key] = box;
      else if (before[key]) boxes[key] = before[key];
    }
    for (const key of Object.keys(fields)) {
      if (!tagged.has(key)) continue;
      const f = await fieldOf(page.locator(`[${attr(key)}]`).first());
      if (f) fieldBoxes[key] = f;
    }
    await page.screenshot({ path: `${OUT}/${name}.${lang}.jpg`, type: "jpeg", quality: 92 });
    entry[lang] = { boxes, fields: fieldBoxes };
  }
  await setLang(page, "uz");
  await page.evaluate((attrs) => {
    for (const a of attrs) document.querySelectorAll(`[${a}]`).forEach((el) => el.removeAttribute(a));
  }, [...tagged].map(attr));
  manifest.shots[name] = entry;
  // Saved after every shot, so a failure late in the run keeps the earlier
  // boxes and TOUR_ONLY=<section> can re-shoot just the rest.
  fs.writeFileSync(`${OUT}/shots.json`, JSON.stringify(manifest, null, 1) + "\n");
  console.log(`shot ${name} (${tagged.size} targets x ${LANGS.length} languages)`);
}

/** Scroll the app's own scroller so `locator` sits near the top. */
async function scrollTo(locator, offset = 96) {
  await locator.waitFor({ state: "visible", timeout: 10000 }).catch(() => {});
  await locator.evaluate((el, offset) => {
    let node = el.parentElement;
    while (node && !(node.scrollHeight > node.clientHeight + 4 && getComputedStyle(node).overflowY !== "visible")) {
      node = node.parentElement;
    }
    const scroller = node || document.scrollingElement;
    const top = el.getBoundingClientRect().top - (scroller === document.scrollingElement ? 0 : scroller.getBoundingClientRect().top);
    scroller.scrollTop += top - offset;
  }, offset);
  await page.waitForTimeout(400);
}

async function scrollTop() {
  await page.evaluate(() => {
    for (const el of [document.querySelector("main"), document.querySelector("main")?.parentElement, document.scrollingElement]) {
      if (el) el.scrollTop = 0;
    }
  });
  await page.waitForTimeout(300);
}

const card = (title) =>
  page.locator("section.card", { has: page.locator("h2.card-title", { hasText: title }) }).first();
const button = (name) => page.getByRole("button", { name, exact: false }).first();
const gridOf = (text) =>
  page.getByText(text, { exact: true }).first().locator("xpath=ancestor::*[contains(@class,'grid')][1]");
const selectWith = (scope, optionText) =>
  scope.locator("select").filter({ has: scope.locator("option", { hasText: optionText }) }).first();
const nav = (path) => page.locator(`aside a[href="${path}"], nav a[href="${path}"]`).first();
const NAV = ["/dashboard", "/jobs", "/applications", "/candidates", "/interviews", "/analytics", "/settings"];

// --- sign in -----------------------------------------------------------------
await page.goto(`${BASE}/login`);
await page.locator('input[type="email"]').fill(process.env.DEMO_EMAIL);
await page.locator('input[type="password"]').fill(process.env.DEMO_PASSWORD);
await page.locator('button[type="submit"]').click();
await page.waitForURL(/\/dashboard/, { timeout: 20000 });
await settle(1200);

// --- 1. dashboard ----------------------------------------------------------
if (run("dashboard")) {
  const navTargets = Object.fromEntries(NAV.map((p) => [`nav${p.replace("/", "_")}`, nav(p)]));
  await shot("dashboard", {
    ...navTargets,
    kpis: page.locator(".kpi-grid").first(),
    period: page.locator(".segmented").first(),
    alert: page.locator(".alert--warning").first(),
    activity: card("Yollash faolligi"),
    bell: page.locator(".header-bell").first(),
  });
  // The header bell: today's events, unread first.
  await page.locator(".header-bell").first().click();
  await page.waitForTimeout(500);
  await shot("dashboard-bell", {
    bell: page.locator(".header-bell").first(),
    panel: page.locator(".notification-panel").first(),
    today: page.locator(".notification-group").first(),
  });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300);
  await scrollTo(card("Ariza holati"));
  await shot("dashboard-2", {
    pipeline: card("Ariza holati"),
    efficiency: card("Yollash samaradorligi"),
    recent: card("So'nggi faoliyat"),
  });
}

// --- 2. jobs and the AI vacancy flow ----------------------------------------
let applyUrl = null;
if (run("jobs")) {
  await go("/jobs");
  const create = page.locator("a,button", { hasText: "Ish yaratish" }).first();
  await shot("jobs", { create, table: page.locator("table").first(), drafts: card("Qoralamalar") });
  await create.click();
  await settle(900);
  const company = page.getByLabel("Kompaniya nomi").first();
  const position = page.getByLabel("Lavozim", { exact: false }).first();
  const drop = page.getByText("Talablar faylini shu yerga tashlang").first();
  const dropZone = page.locator(".dropzone").first();
  const fileBlock = page.locator('input[type="file"]').first().locator("xpath=..");
  const analyze = button("Sun'iy intellekt bilan tahlil qilish");
  await shot("job-new", {}, { company, position });
  await company.fill("Navo Digital");
  await position.fill("Data analitik");
  await page.locator("body").click({ position: { x: 5, y: 5 } }).catch(() => {});
  await shot("job-new-typed", {}, { company, position });
  await scrollTo(drop, 330);
  await shot("job-new-drop", { drop: dropZone, analyze });
  await page.locator('input[type="file"]').first().setInputFiles("/rec/app/assets/data-analitik-vakansiya.txt");
  await page.waitForTimeout(1500);
  const lang = page.getByText(/^Ariza shakli tili$/).first().locator("xpath=..");
  await shot("job-new-file", { drop: fileBlock, lang, analyze });
  await analyze.click();
  await page.getByText("Ish tafsilotlarini ko'rib chiqing").first().waitFor({ timeout: 40000 });
  await settle(900);
  await scrollTop();
  const summary = card("Sun'iy intellekt vakansiya tahlili");
  await shot("job-review", {
    summary,
    tags: summary.getByText(/talab qilinadigan ko'nikmalar/i).first().locator("xpath=.."),
    details: card("Ish tafsilotlarini ko'rib chiqing"),
  });
  const builder = card("Ariza shaklini ko'rib chiqish");
  await scrollTo(builder.locator("h2").first(), 80);
  await shot("job-form", { builder, preview: button("Shaklni ko'rish"), submit: button("Ishni yaratish va havolani ulashish") });
  await button("Ishni yaratish va havolani ulashish").click();
  const linkCard = page.locator(".apply-link-card").first();
  await linkCard.waitFor({ timeout: 25000 });
  await settle(700);
  await scrollTo(linkCard, 260);
  await shot("job-link", { link: linkCard, url: page.locator(".apply-link-url-input").first() });
  applyUrl = await page.locator(".apply-link-url-input").first().inputValue();
}

// --- candidate's side on a phone --------------------------------------------
if (applyUrl && run("jobs")) {
  const phoneCtx = await newContext(PHONE, { mobile: true, scale: 3 });
  const phone = await phoneCtx.newPage();
  await phone.goto(new URL(new URL(applyUrl, BASE).pathname, BASE).href);
  await phone.waitForLoadState("networkidle").catch(() => {});
  await phone.waitForTimeout(1200);
  const entry = {};
  for (const lang of LANGS) {
    await setLang(phone, lang);
    await phone.screenshot({ path: `${OUT}/apply-phone.${lang}.jpg`, type: "jpeg", quality: 90, fullPage: true });
    const height = await phone.evaluate(() => document.documentElement.scrollHeight);
    entry[lang] = { boxes: {}, fields: {}, height };
  }
  manifest.shots["apply-phone"] = entry;
  console.log(`shot apply-phone (${entry.uz?.height}px tall)`);
  await phoneCtx.close();
}

// --- 4. one resume, analysed live (before the batch run analyses it) --------
if (run("analysis")) {
  await go("/applications");
  await page.locator("a.table-primary", { hasText: "Jasur Qodirov" }).first().click();
  await settle(1200);
  const run = button("AI tahlilini ishga tushirish");
  await shot("app-detail", { run });
  await run.click();
  await page.locator(".analysis-score").first().waitFor({ timeout: 40000 });
  await settle(1000);
  await scrollTo(page.locator(".analysis-score").first(), 120);
  await shot("app-analysis", {
    score: page.locator(".analysis-score").first(),
    skills: page.locator(".analysis-skills").nth(1),
  });
  const strengths = page.getByText(/asosiy kuchli tomonlar/i).first().locator("xpath=../..");
  await scrollTo(strengths, 110);
  await shot("app-analysis-2", {
    strengths,
    ranking: card("Nomzodni baholash"),
    disclaimer: page.getByText(/Faqat qaror qabul qilishni qo'llab-quvvatlash uchun/).first(),
  });
}

// --- 3. applications and the batch analysis --------------------------------
if (run("apps")) {
  await go("/applications");
  const aiHeader = page.getByRole("columnheader", { name: /AI MOSLIGI/i }).first();
  const auto = button("Avtomatik tahlil");
  await shot("apps", { stats: gridOf("Jami arizalar"), aiHeader, table: page.locator("table").first(), auto });
  await auto.click();
  await settle(900);
  const dialog = page.locator("[role='dialog']").first();
  const start = button("Tahlilni boshlash");
  await shot("apps-batch", { dialog, start });
  await start.click();
  let mid = false;
  for (let i = 0; i < 100; i++) {
    const txt = await dialog.innerText().catch(() => "");
    const m = txt.match(/(\d+)\s*\/\s*(\d+)/);
    if (!mid && m && +m[1] >= 3 && +m[1] < +m[2]) {
      await shot("apps-batch-run", { dialog });
      mid = true;
    }
    if (/tugallandi/i.test(txt) || (m && m[1] === m[2] && m[2] !== "0")) break;
    await page.waitForTimeout(250);
  }
  await page.waitForTimeout(700);
  await shot("apps-batch-done", { dialog, close: button("Yopish") });
  await button("Yopish").click();
  await settle(1000);
  await shot("apps-scored", {
    aiHeader, table: page.locator("table").first(), stats: gridOf("Jami arizalar"), upload: button("CV yuklash"),
  });
}

// --- 3b. HR uploads a CV: AI drafts the application, HR checks and saves -----
if (run("cv")) {
  if (!run("apps")) await go("/applications");
  await button("CV yuklash").click();
  await settle(600);
  const dialog = page.locator("[role='dialog']").first();
  const job = dialog.locator("select").first();
  const drop = dialog.locator(".cv-dropzone").first();
  await shot("apps-cv", { dialog, job, drop });
  await job.selectOption({ label: "Navo Digital — Senior Python dasturchi" });
  await shot("apps-cv-job", { dialog, job, drop });
  await dialog.locator('input[type="file"]').first().setInputFiles("/rec/app/assets/Diyor_Hamidov_CV.pdf");
  await page.waitForTimeout(500);
  const read = dialog.getByRole("button", { name: "CV ni o'qish" });
  await shot("apps-cv-file", { dialog, drop, read });
  await read.click();
  await dialog.getByText("Qoralamani tekshiring").first().waitFor({ timeout: 40000 });
  await settle(600);
  const save = dialog.getByRole("button", { name: "Arizani saqlash" });
  await shot("apps-cv-review", {
    dialog,
    form: dialog.locator("form.cv-upload").first(),
    unsure: dialog.locator(".field-input--unsure").first().locator("xpath=ancestor::*[contains(concat(' ', @class, ' '), ' field ')][1]"),
    notify: dialog.locator(".cv-upload-notify").first(),
    save,
  });
  await save.click();
  await page.waitForURL(/\/applications\/\d+/, { timeout: 20000 });
  await settle(1000);
  manifest.cvApplicationId = Number(page.url().match(/\/applications\/(\d+)/)[1]);
  const badge = (text) => page.locator(".candidate-hero-badges > *").filter({ hasText: text }).first();
  await shot("app-cv-saved", {
    hrUpload: badge("HR yukladi"),
    // The demo worker does not read the notifications queue, so the email
    // stays "queued" instead of failing on the missing Resend key.
    email: badge("Email navbatda"),
    info: card("Nomzod ma'lumotlari"),
  });
}

// --- 5. candidates ----------------------------------------------------------
if (run("candidates")) {
  await go("/candidates");
  const filter = selectWith(page, "Kuchli nomzod");
  await shot("candidates", { groups: gridOf("Kuchli nomzod"), table: page.locator("table").first(), filter });
  await filter.selectOption({ label: "Kuchli nomzod" });
  await settle(900);
  const aziza = page.locator("a.table-primary", { hasText: "Aziza Rahimova" }).first();
  await shot("candidates-strong", { table: page.locator("table").first(), aziza });
  await aziza.click();
  await settle(1200);
  await shot("candidate", {
    decision: card("HR yollash qarori"),
    interviews: card("Suhbat jarayoni"),
    links: page.locator("section.profile-links").first(),
  });
}

// --- 6. interviews -----------------------------------------------------------
if (run("interviews")) {
  await go("/interviews");
  const schedule = page.locator("button", { hasText: "Suhbat rejalashtirish" }).first();
  await shot("interviews", {
    stats: gridOf("Kutilayotgan"),
    row: page.locator("table tbody tr", { hasText: "Qo'shilish" }).first(),
    schedule,
  });
  await schedule.click();
  await settle(800);
  const dialog = page.locator("[role='dialog']").first();
  const cand = dialog.locator("select").first();
  const interviewer = dialog.getByLabel("Suhbat o'tkazuvchi").first();
  const when = dialog.locator('input[type="datetime-local"]').first();
  const link = dialog.locator('input[type="url"]').first();
  const notes = dialog.locator("textarea").first();
  const submit = dialog.locator("button", { hasText: "Rejalashtirish" }).last();
  await shot("interview-dialog", { dialog, cand, submit }, { interviewer, link });
  const options = await cand.locator("option").allInnerTexts();
  const pick = options.find((o) => o.includes("UI/UX")) || options[1];
  await cand.selectOption({ label: pick });
  await interviewer.fill("Malika Saidova (HR direktor)");
  const date = new Date(Date.now() + 3 * 86400000);
  const iso = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}T11:00`;
  await when.fill(iso);
  await link.fill("https://meet.google.com/nav-odig-ital");
  await notes.fill("Portfolio taqdimoti va jamoa bilan tanishuv");
  await page.waitForTimeout(300);
  await shot("interview-filled", { dialog, cand, when, submit }, { interviewer, link });
  manifest.interviewCandidate = pick.split(" — ")[0];
  manifest.interviewDate = iso;
  await submit.click();
  await settle(1400);
  const newRow = page.locator("table tbody tr", { hasText: pick.split(" — ")[0] }).filter({ hasText: "Malika Saidova" }).first();
  await shot("interviews-new", { row: newRow, stats: gridOf("Kutilayotgan") });
}

// --- 7. analytics ------------------------------------------------------------
if (run("analytics")) {
  await go("/analytics");
  await shot("analytics", { kpis: gridOf("Ochiq ishlar"), funnel: card("Yollash voronkasi") });
  await scrollTo(card("AI ball taqsimoti"), 90);
  await shot("analytics-2", { dist: card("AI ball taqsimoti"), weekly: card("Haftalik hajm") });
}

// --- 8. settings ---------------------------------------------------------------
if (run("settings")) {
  await go("/settings");
  const tab = (name) => page.getByRole("tab", { name }).first();
  const theme = page.locator(".theme-toggle").first();
  const langButton = page.locator(".language-selector-trigger").first();
  const actions = page.locator(".header-actions").first();
  await shot("settings", { profile: card("Profil"), theme, lang: langButton, actions, tabAi: tab("AI provayder") });
  // Light theme, one click away in the header, then back to dark.
  await theme.click();
  await settle(500);
  await shot("settings-light", { theme, lang: langButton, actions, profile: card("Profil") });
  await theme.click();
  await settle(500);
  // The flag language menu in the header.
  await langButton.click();
  await page.waitForTimeout(400);
  await shot("settings-header-lang", { lang: langButton, menu: page.locator(".dropdown-menu[role='menu']").first(), tabAi: tab("AI provayder") });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300);
  await tab("AI provayder").click();
  await settle(700);
  // On the built-in AI the provider form opens behind "Connect my own key".
  const ownKey = button("O'z API kalitimni ulash");
  if (await ownKey.isVisible().catch(() => false)) {
    await ownKey.click();
    await settle(600);
  }
  const provider = page.locator("main select").first();
  const values = await provider.locator("option").evaluateAll((os) => os.map((o) => o.value));
  await provider.selectOption({ value: values.includes("gemini") ? "gemini" : values.find(Boolean) });
  await settle(800);
  await shot("settings-ai", { provider, panel: page.locator("main section.card").first(), tabTg: tab("Telegram") });
  await tab("Telegram").click();
  await settle(700);
  await shot("settings-telegram", { tg: card("Telegram") });
}

fs.writeFileSync(`${OUT}/shots.json`, JSON.stringify(manifest, null, 1) + "\n");
console.log(`done: ${Object.keys(manifest.shots).length} shots`);
await browser.close();
