// One scene per HR-panel menu. Captions are Uzbek (Latin); each scene opens
// with a title card and ends with a call to action.

const BASE_URL = process.env.DEMO_BASE_URL || "https://app.yollab.uz";

const card = (page, title) =>
  page.locator("section.card", { has: page.locator("h2.card-title", { hasText: title }) }).first();
const heading = (page, re) => page.getByText(re).first();
const block = (page, re) => heading(page, re).locator("xpath=..");
const button = (page, name) => page.getByRole("button", { name, exact: false }).first();
const gridOf = (page, text) =>
  page.getByText(text, { exact: true }).first().locator("xpath=ancestor::*[contains(@class,'grid')][1]");
const selectWith = (scope, optionText) =>
  scope.locator("select").filter({ has: scope.locator("option", { hasText: optionText }) }).first();

async function choose(d, page, select, option) {
  await d.moveTo(select);
  await page.evaluate(() => window.__demo.ripple());
  await select.selectOption(option);
}

export const SCENES = {};

// ---------------------------------------------------------------------------
SCENES["01-boshqaruv-paneli"] = {
  start: "/dashboard",
  title: {
    kicker: "Boshqaruv paneli",
    title: "Butun yollash jarayoni — bir sahifada",
    text: "Arizalar, nomzodlar va suhbatlar bo'yicha asosiy raqamlar real vaqtda yangilanadi.",
  },
  async run(d, page) {
    await d.explain(page.locator(".kpi-grid").first(),
      "Har kuni shu sahifadan boshlaysiz: <b>yangi arizalar</b>, nomzodlar va <b>kelgusi suhbatlar</b> — bir qarashda.", 3800);
    await d.spot(null);
    const range = page.locator(".segmented").first();
    await d.say("Davrni tanlang — <b>7, 30 yoki 90 kun</b>. Raqamlar va o'tgan davrga nisbatan o'sish darhol qayta hisoblanadi.", 400);
    await d.click(range.getByText("7D", { exact: true }), { pause: 1200 });
    await d.click(range.getByText("90D", { exact: true }), { pause: 1200 });
    await d.click(range.getByText("30D", { exact: true }), { pause: 900 });
    const alert = page.locator(".alert--warning").first();
    if (await alert.count()) {
      await d.explain(alert, "Tizim o'zi eslatadi: <b>AI tahlil qilinmagan arizalar</b> bo'lsa, bir bosishda ularga o'tasiz.", 3400);
    }
    await d.explain(card(page, "Yollash faolligi"),
      "<b>Yollash faolligi</b>: arizalar va suhbatlar kundan-kunga qanday o'zgarayotganini grafikda kuzating.", 3600, { pad: 4 });
    await d.spot(null, { ms: 200 });
    await d.moveTo(card(page, "Yollash faolligi").locator("svg").first(), { dx: 220, ms: 900 });
    await page.waitForTimeout(1200);
    await d.explain(card(page, "Ariza holati"),
      "Nomzodlar qaysi bosqichda: <b>yangi → ko'rilmoqda → suhbat → ishga olindi</b>. Jarayon qayerda sekinlashganini darhol ko'rasiz.", 4200, { pad: 4 });
    await d.explain(card(page, "Yollash samaradorligi"),
      "Vakansiyalarni solishtiring: <b>qaysi lavozimga ko'proq ariza</b> kelayotgani va qayerda nomzod yetishmayotgani.", 3800, { pad: 4 });
    await d.explain(card(page, "So'nggi faoliyat"),
      "<b>So'nggi faoliyat</b> lentasi: kim, qachon va qaysi vakansiyaga ariza topshirgani — hech narsa e'tibordan chetda qolmaydi.", 3800, { pad: 4 });
    await d.endCard({
      title: "Hamma narsa nazorat ostida",
      points: ["Real vaqt statistikasi", "Bosqichlar voronkasi", "AI eslatmalari", "Faoliyat lentasi"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["02-vakansiya-yaratish"] = {
  start: "/jobs",
  title: {
    kicker: "Ishlar · AI bilan vakansiya",
    title: "Vakansiya 1 daqiqada tayyor",
    text: "Talablar faylini yuklang — AI tavsif, ko'nikmalar va nomzodlar uchun ariza shaklini o'zi tayyorlaydi.",
  },
  async run(d, page) {
    await d.say("Yangi vakansiya ochish uchun <b>«Ish yaratish»</b> tugmasini bosamiz.", 1200);
    await d.click(page.locator("a,button", { hasText: "Ish yaratish" }).first(), { pause: 1400 });
    await d.type(page.getByLabel("Kompaniya nomi").first(), "Navo Digital");
    await d.type(page.getByLabel("Lavozim", { exact: false }).first(), "Data analitik");
    await page.waitForTimeout(400);
    const drop = page.getByText("Talablar faylini shu yerga tashlang").first();
    await d.say("Tavsifni qo'lda yozish shart emas: bor <b>vakansiya matnini fayl</b> qilib yuklang.", 600);
    await d.moveTo(drop, { ms: 900 });
    await page.evaluate(() => window.__demo.ripple());
    await page.locator('input[type="file"]').first().setInputFiles("/rec/app/assets/data-analitik-vakansiya.txt");
    await page.waitForTimeout(1600);
    await d.explain(block(page, /^Ariza shakli tili$/),
      "Ariza shakli qaysi tilda bo'lsin — <b>o'zbek, kirill, rus yoki ingliz</b>. AI savollarni shu tilda yozadi.", 3400, { pad: 10 });
    await d.spot(null, { ms: 200 });
    await d.click(button(page, "Sun'iy intellekt bilan tahlil qilish"), { pause: 300 });
    await d.say("AI vakansiyani o'qiyapti: <b>tavsif, ko'nikmalar, tajriba</b> va nomzodlarga beriladigan savollarni ajratadi…", 400);
    await page.getByText("Ish tafsilotlarini ko'rib chiqing").first().waitFor({ timeout: 30000 });
    await page.waitForTimeout(900);
    await d.scrollTop(500);
    await d.explain(card(page, "Ish tafsilotlarini ko'rib chiqing"),
      "Tayyor! Barcha maydonlar to'ldirildi. Siz faqat <b>tekshirasiz va kerak bo'lsa tahrirlaysiz</b>.", 3600, { pad: 4 });
    await d.spot(null, { ms: 200 });
    await d.say("Ko'nikmalar alohida teglar bo'lib ajratildi — yangisini qo'shish ham oson.", 300);
    await d.type(page.locator(".skills input").first(), "Looker Studio");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1200);
    const builder = card(page, "Ariza shaklini ko'rib chiqish");
    await d.scrollIntoView(builder.locator("h2").first(), { block: "start" });
    await d.explain(builder,
      "AI nomzodlar uchun <b>ariza shaklini</b> ham tayyorladi: savollar, variantlar, majburiy maydonlar. Sudrab tartibini o'zgartirish mumkin.", 4200, { pad: 4 });
    await d.spot(null, { ms: 200 });
    await d.click(button(page, "Shaklni ko'rish"), { pause: 1500 });
    await d.say("Nomzod ko'radigan shaklni <b>oldindan ko'rish</b> mumkin.", 2200);
    await page.locator("[role='dialog']").first().evaluate((el) => {
      const scroller = [el, ...el.querySelectorAll("*")].find((n) => n.scrollHeight > n.clientHeight + 20 && getComputedStyle(n).overflowY !== "visible");
      if (scroller) scroller.scrollBy({ top: 420, behavior: "smooth" });
    }).catch(() => {});
    await page.waitForTimeout(1500);
    await page.keyboard.press("Escape");
    await page.waitForTimeout(700);
    await d.click(button(page, "Ishni yaratish va havolani ulashish"), { pause: 600 });
    const linkCard = page.locator(".apply-link-card").first();
    await linkCard.waitFor({ timeout: 20000 });
    await page.waitForTimeout(600);
    await d.explain(linkCard,
      "Vakansiya e'lon qilindi! <b>Havolani Telegram, sayt yoki ijtimoiy tarmoqlarda ulashing</b> — nomzodlar shu orqali ariza topshiradi.", 4400, { pad: 10 });
    const url = await page.locator(".apply-link-url-input").first().inputValue();
    await d.hideCaption();
    await d.spot(null, { ms: 200 });
    // Client-side navigation (no reload), so no blank loading frame is recorded.
    await page.evaluate((path) => {
      history.pushState({}, "", path);
      dispatchEvent(new PopStateEvent("popstate"));
    }, new URL(url, BASE_URL).pathname);
    await page.waitForURL(/\/apply\//);
    await page.waitForLoadState("networkidle").catch(() => {});
    await page.waitForTimeout(1200);
    await d.say("Nomzod tomoni: oddiy va tushunarli sahifa, <b>telefondan ham</b> bir necha daqiqada ariza topshiriladi.", 3600);
    await d.scrollBy(420, 1500);
    await d.say("Rezyume yuklanadi va javoblar bilan birga <b>darhol AI tahliliga</b> tushadi.", 3200);
    await d.scrollBy(420, 1500);
    await page.waitForTimeout(600);
    await d.endCard({
      title: "Vakansiya va ariza shakli — bir daqiqada",
      points: ["AI vakansiya tahlili", "Tayyor ariza shakli", "Ulashiladigan havola", "4 tilda"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["03-ishlar"] = {
  start: "/jobs",
  title: {
    kicker: "Ishlar",
    title: "Barcha vakansiyalar nazoratda",
    text: "Har bir vakansiya bo'yicha arizalar, ariza shakli va nomzodlar xulosasi bir joyda.",
  },
  async run(d, page) {
    await d.explain(page.locator("table").first(),
      "Barcha vakansiyalar bitta jadvalda: <b>holati, arizalar soni</b> va yaratilgan sanasi.", 3400, { pad: 6 });
    await d.spot(null, { ms: 200 });
    await d.say("Kerakli vakansiyani <b>qidiruv</b> orqali tez toping.", 300);
    await d.type(page.getByPlaceholder("Ishlarni qidirish").first(), "Python");
    await page.waitForTimeout(1400);
    await d.click(page.locator("a.table-primary", { hasText: "Senior Python dasturchi" }).first(), { pause: 1400 });
    await d.explain(card(page, "Nomzodlar bo'yicha xulosa"),
      "AI barcha arizalarni baholagach, vakansiya bo'yicha <b>kuchli va kuchsiz nomzodlar</b> soni shu yerda ko'rinadi.", 4000, { pad: 4 });
    await d.spot(null, { ms: 200 });
    await d.click(page.getByRole("tab", { name: "Ariza shakli" }).first(), { pause: 1200 });
    await d.say("<b>Ariza shakli</b>ni istalgan vaqtda tahrirlang: savol qo'shing, o'chiring yoki tartibini o'zgartiring — avtomatik saqlanadi.", 4200);
    await d.scrollBy(500, 1400);
    await d.scrollTop(600);
    await d.click(page.getByRole("tab", { name: "Arizalar" }).first(), { pause: 1400 });
    await d.say("Shu vakansiyaga kelgan barcha arizalar — <b>AI moslik bali</b> va holati bilan.", 3800);
    await d.scrollBy(300, 1200);
    await d.endCard({
      title: "Vakansiyalar — tartibli va shaffof",
      points: ["Qidiruv va filtrlar", "Ariza shakli muharriri", "Nomzodlar xulosasi"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["04-arizalar"] = {
  start: "/applications",
  title: {
    kicker: "Arizalar",
    title: "Yuzlab rezyume — bir necha daqiqada saralanadi",
    text: "AI har bir arizani vakansiya talablari bilan solishtirib, moslik foizini beradi.",
  },
  async run(d, page) {
    await d.explain(gridOf(page, "Jami arizalar"),
      "Barcha vakansiyalardan kelgan arizalar bir joyda: <b>yangi, ko'rilmoqda, tanlangan</b> — har biri hisobda.", 3600, { pad: 6 });
    await d.spot(null, { ms: 200 });
    await d.explain(page.getByRole("columnheader", { name: /AI MOSLIGI/i }).first(),
      "Har bir ariza yonida <b>AI moslik foizi</b> — kimni birinchi ko'rish kerakligi darhol aniq.", 3600, { pad: 6 });
    await d.spot(null, { ms: 200 });
    await d.say("Yangi arizalarni qo'lda o'qib chiqish shart emas — <b>«Avtomatik tahlil»</b> tugmasini bosing.", 600);
    await d.click(button(page, "Avtomatik tahlil"), { pause: 1200 });
    await d.say("Tartib va filtrni tanlang: <b>bir bosishda 1 tadan 1000 tagacha</b> rezyume tahlil qilinadi.", 3200);
    await d.click(button(page, "Tahlilni boshlash"), { pause: 600 });
    await d.say("AI rezyumelarni birma-bir o'qib, talablar bilan solishtiryapti. Tahlil <b>fonda</b> davom etadi.", 600);
    for (let i = 0; i < 60; i++) {
      const txt = await page.locator("[role='dialog']").first().innerText().catch(() => "");
      const m = txt.match(/(\d+)\s*\/\s*(\d+)/);
      if (/tugallandi/i.test(txt) || (m && m[1] === m[2] && m[2] !== "0")) break;
      await page.waitForTimeout(400);
    }
    await page.waitForTimeout(600);
    await d.say("Tayyor: <b>10 ta rezyume</b> bir necha soniyada tahlil qilindi.", 2600);
    await d.click(button(page, "Yopish"), { pause: 900 });
    await d.say("Natijalar tayyor: har bir arizaning <b>moslik foizi</b> jadvalda paydo bo'ldi.", 3200);
    await d.say("Vakansiya yoki holat bo'yicha <b>filtrlang</b> — kerakli nomzodlar darhol ko'rinadi.", 600);
    await choose(d, page, selectWith(page, "Senior Python dasturchi"), { label: "Navo Digital — Senior Python dasturchi" });
    await page.waitForTimeout(1800);
    await d.scrollBy(260, 1400);
    await d.endCard({
      title: "Saralash soatlab emas — daqiqalarda",
      points: ["Avtomatik AI tahlil", "Moslik foizi", "Filtr va qidiruv"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["05-ai-tahlil"] = {
  start: "/applications",
  title: {
    kicker: "AI rezyume tahlili",
    title: "Har bir nomzod haqida aniq xulosa",
    text: "Mos kelgan va yetishmayotgan ko'nikmalar, kuchli tomonlar, xavflar va nomzodlar orasidagi o'rni.",
  },
  async run(d, page) {
    await d.say("Bugun ertalab kelgan arizani ochamiz — u hali <b>tahlil qilinmagan</b>.", 400);
    await d.click(page.locator("a.table-primary", { hasText: "Jasur Qodirov" }).first(), { pause: 1300 });
    await d.click(button(page, "AI tahlilini ishga tushirish"), { pause: 400 });
    await d.say("AI rezyume va ariza javoblarini <b>vakansiya talablari</b> bilan solishtiryapti…", 400);
    await page.locator(".analysis-score").first().waitFor({ timeout: 30000 });
    await page.waitForTimeout(800);
    await d.explain(page.locator(".analysis-score").first(),
      "Natija: <b>moslik bali</b> va AI tavsiyasi. Endi rezyumeni o'qib o'tirmasdan nomzodni baholaysiz.", 4000, { pad: 10 });
    await d.explain(page.locator(".analysis-skills").nth(1),
      "Qaysi <b>ko'nikmalar mos keldi</b> va qaysilari yetishmayapti — aniq ro'yxat.", 3800, { pad: 8 });
    await d.explain(block(page, /asosiy kuchli tomonlar/i).locator("xpath=.."),
      "<b>Kuchli tomonlar</b> va mumkin bo'lgan <b>kamchiliklar</b> — suhbatda nimani so'rash kerakligi tayyor.", 4000, { pad: 8 });
    await d.explain(card(page, "Nomzodni baholash"),
      "Nisbiy reyting: nomzod shu vakansiyadagi <b>boshqa arizachilar orasida nechanchi o'rinda</b>.", 4000, { pad: 4 });
    await d.explain(page.getByText(/Faqat qaror qabul qilishni qo'llab-quvvatlash uchun/).first(),
      "Yakuniy qaror doim <b>HR'da</b>: AI faqat tavsiya beradi va hisobini ochiq ko'rsatadi.", 3600, { pad: 8 });
    await d.spot(null, { ms: 200 });
    await d.scrollTop(700);
    await d.say("Nomzod yoqdimi? <b>Holatini o'zgartiring</b> va nomzodlar ro'yxatiga o'tkazing.", 500);
    await choose(d, page, selectWith(page, "Tanlangan"), { label: "Tanlangan" });
    await page.waitForTimeout(1500);
    const move = button(page, "Nomzodlar ro'yxatiga o'tkazish");
    if (await move.count()) await d.click(move, { pause: 1800 });
    await d.endCard({
      title: "Rezyumeni o'qish — 2 soniyada",
      points: ["Moslik bali", "Ko'nikmalar tahlili", "Kuchli tomon va xavflar", "Nisbiy reyting"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["06-nomzodlar"] = {
  start: "/candidates",
  title: {
    kicker: "Nomzodlar",
    title: "Eng yaxshi nomzodlar — alohida ro'yxatda",
    text: "Saralovdan o'tganlar, yollash qarori va suhbat jarayoni bir sahifada.",
  },
  async run(d, page) {
    await d.explain(gridOf(page, "Kuchli nomzod"),
      "Saralovdan o'tgan nomzodlar <b>yollash qarori</b> bo'yicha guruhlangan: kuchli, yollash, kuchsiz, yollamaslik.", 3800, { pad: 6 });
    await d.spot(null, { ms: 200 });
    await d.say("Faqat <b>kuchli nomzodlar</b>ni ko'rsatamiz.", 400);
    await choose(d, page, selectWith(page, "Kuchli nomzod"), { label: "Kuchli nomzod" });
    await page.waitForTimeout(1600);
    await d.click(page.locator("a.table-primary", { hasText: "Aziza Rahimova" }).first(), { pause: 1500 });
    await d.explain(card(page, "HR yollash qarori"),
      "Yakuniy <b>yollash qarorini</b> o'zingiz belgilaysiz — AI tavsiyasi faqat yordamchi.", 3600, { pad: 4 });
    await d.explain(card(page, "Suhbat jarayoni"),
      "Nomzodning <b>suhbatlari</b> va ularning holati shu yerda: rejalashtirilgan, jarayonda yoki yakunlangan.", 3800, { pad: 4 });
    await d.spot(null, { ms: 200 });
    await d.scrollBy(620, 1400);
    await d.say("Nomzodning <b>ariza javoblari</b>, rezyumesi va <b>AI tahlili</b> — hammasi bitta profilda.", 3600);
    await d.scrollBy(620, 1400);
    await d.endCard({
      title: "Nomzod haqida hamma narsa — bitta profilda",
      points: ["Yollash qarori", "Suhbatlar tarixi", "Rezyume va AI tahlil"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["07-suhbatlar"] = {
  start: "/interviews",
  title: {
    kicker: "Suhbatlar",
    title: "Suhbatlarni rejalashtirish — chalkashliksiz",
    text: "Vaqt, suhbatdosh va uchrashuv havolasi bir joyda; nomzod Telegram orqali eslatma oladi.",
  },
  async run(d, page) {
    await d.explain(gridOf(page, "Kutilayotgan"),
      "Barcha suhbatlar hisobda: <b>kutilayotgan, yakunlangan</b> va bekor qilinganlar.", 3400, { pad: 6 });
    await d.spot(null, { ms: 200 });
    await d.explain(page.locator("table tbody tr", { hasText: "Qo'shilish" }).first(),
      "Har bir suhbat: <b>vaqti, davomiyligi, suhbatdosh</b> va Google Meet / Zoom havolasi.", 3400, { pad: 6 });
    await d.spot(null, { ms: 200 });
    await d.scrollTop(500);
    await d.click(page.locator("button", { hasText: "Suhbat rejalashtirish" }).first(), { pause: 1000 });
    await d.say("Yangi suhbat: <b>nomzodni tanlang</b>, vaqt va suhbatdoshni kiriting.", 400);
    const dialog = page.locator("[role='dialog']").first();
    const cand = dialog.locator("select").first();
    const options = await cand.locator("option").allInnerTexts();
    const pick = options.find((o) => o.includes("UI/UX")) || options[1];
    await choose(d, page, cand, { label: pick });
    await page.waitForTimeout(700);
    await d.type(dialog.getByLabel("Suhbat o'tkazuvchi").first(), "Malika Saidova (HR direktor)");
    const when = dialog.locator('input[type="datetime-local"]').first();
    await d.click(when, { pause: 200 });
    const date = new Date(Date.now() + 3 * 86400000);
    const iso = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}T11:00`;
    await when.fill(iso);
    await page.waitForTimeout(500);
    await d.type(dialog.locator('input[type="url"]').first(), "https://meet.google.com/nav-odig-ital", { delay: 25 });
    await d.type(dialog.locator("textarea").first(), "Portfolio taqdimoti va jamoa bilan tanishuv", { delay: 35 });
    await d.say("Saqlang — nomzod <b>Telegram orqali xabar</b> va suhbatdan oldin <b>eslatma</b> oladi.", 600);
    await d.click(dialog.locator("button", { hasText: "Rejalashtirish" }).last(), { pause: 1600 });
    const newRow = page.locator("table tbody tr", { hasText: pick.split(" — ")[0] }).filter({ hasText: "Malika Saidova" }).filter({ hasText: "Kutilayotgan" }).first();
    await d.explain(newRow, "Suhbat ro'yxatga qo'shildi. Uni ochib <b>natija va izohlarni</b> yozib borish mumkin.", 3600, { pad: 6 });
    await d.endCard({
      title: "Suhbatlar — o'z vaqtida, eslatmalar bilan",
      points: ["Bir bosishda rejalashtirish", "Meet / Zoom havolasi", "Telegram eslatmalari"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["08-tahlil"] = {
  start: "/analytics",
  title: {
    kicker: "Tahlil",
    title: "Ma'lumotlarga asoslangan yollash",
    text: "Voronka, AI ball taqsimoti va haftalik dinamika — qaror qabul qilish uchun aniq raqamlar.",
  },
  async run(d, page) {
    await d.explain(gridOf(page, "Ochiq ishlar"),
      "Asosiy ko'rsatkichlar: <b>ochiq ishlar, arizalar, o'rtacha AI balli</b> va nomzodlar soni.", 3600, { pad: 6 });
    await d.explain(card(page, "Yollash voronkasi"),
      "<b>Yollash voronkasi</b>: arizachilarning qancha qismi har bir bosqichga yetib boradi.", 3800, { pad: 4 });
    await d.explain(card(page, "AI ball taqsimoti"),
      "<b>AI ball taqsimoti</b>: kelayotgan rezyumelar talablarga qanchalik mos — e'lon matnini yaxshilash uchun signal.", 4200, { pad: 4 });
    await d.explain(card(page, "Haftalik hajm"),
      "<b>Haftalik hajm</b>: arizalar va suhbatlar dinamikasi — kampaniyalar samarasini kuzating.", 3800, { pad: 4 });
    await d.spot(null, { ms: 200 });
    await d.moveTo(card(page, "Haftalik hajm").locator("svg").first(), { dx: 150, ms: 900 });
    await page.waitForTimeout(1500);
    await d.say("Barcha ko'rsatkichlar har bir yangi ariza bilan <b>avtomatik yangilanadi</b> — Excel'da qo'lda hisoblash shart emas.", 3800);
    await d.endCard({
      title: "Raqamlar bilan boshqaring",
      points: ["Yollash voronkasi", "AI ball taqsimoti", "Haftalik dinamika"],
    });
  },
};

// ---------------------------------------------------------------------------
SCENES["09-sozlamalar"] = {
  start: "/settings",
  title: {
    kicker: "Sozlamalar",
    title: "Tizimni o'zingizga moslang",
    text: "Profil, yorug' yoki qorong'u mavzu, 4 ta til, o'z AI kalitingiz va Telegram bot.",
  },
  async run(d, page) {
    const tab = (name) => page.getByRole("tab", { name }).first();
    await d.explain(card(page, "Profil"), "<b>Profil</b>: ism, email va profil rasmingiz.", 2800, { pad: 4 });
    await d.spot(null, { ms: 200 });
    await d.click(tab("Ko'rinish"), { pause: 900 });
    await d.say("<b>Yorug'</b> yoki <b>qorong'u</b> mavzu — ko'zingizga qulayini tanlang.", 500);
    await d.click(page.locator("main").getByText("Yorug'", { exact: true }).first(), { pause: 1500 });
    await d.click(page.locator("main").getByText("Qorong'u", { exact: true }).first(), { pause: 1100 });
    await d.click(tab("Til"), { pause: 900 });
    await d.say("Interfeys <b>4 tilda</b>: o'zbek (lotin va kirill), rus va ingliz.", 500);
    await d.click(page.locator("main").getByText("Русский", { exact: true }).first(), { pause: 1800 });
    await d.click(page.locator("main").getByText("O'zbekcha", { exact: true }).first(), { pause: 1300 });
    await d.click(tab("AI provayder"), { pause: 1000 });
    await d.say("O'z <b>AI kalitingizni</b> ulang (Gemini, OpenAI, OpenRouter va boshqalar) — tahlillar soni cheklanmaydi.", 600);
    const provider = page.locator("main select").first();
    const values = await provider.locator("option").evaluateAll((os) => os.map((o) => o.value));
    await choose(d, page, provider, { value: values.includes("gemini") ? "gemini" : values.find(Boolean) });
    await page.waitForTimeout(3200);
    await d.click(tab("Telegram"), { pause: 1000 });
    await d.explain(card(page, "Telegram"),
      "<b>Telegram bot</b>ni ulang: yangi arizalar va suhbat eslatmalari to'g'ridan-to'g'ri telefoningizga keladi.", 4200, { pad: 8 });
    await d.spot(null, { ms: 200 });
    await d.endCard({
      title: "Siz uchun moslashtirilgan",
      points: ["4 ta til", "Yorug' / qorong'u mavzu", "O'z AI kalitingiz", "Telegram bildirishnomalar"],
    });
  },
};
