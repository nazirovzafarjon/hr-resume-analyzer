// The product tour, step by step. Boxes come from shots.json (capture.mjs),
// words from copy.js; timing is identical in every language.
//
// Builder cheat sheet (engine.js): show(shot, "fade"|"scroll"|"cut") changes
// the screen, cam(box|"full") moves the camera, focus(box) = camera +
// spotlight, click(box) moves the cursor and clicks, say(key) changes the
// caption, callout(box, key) pins a label, type(field, typedShot, text) types,
// ai(kind, {then}) shows the AI at work, wait(s) advances time.
window.TOUR_STORY = (b) => {
  const box = (s, k) => b.box(s, k);

  b.intro(5.4);

  // 1 — dashboard ---------------------------------------------------------------
  b.chapter(0, "dashboard");
  b.cursorShow({ x: 1180, y: 620 });
  b.say("dash1");
  b.wait(0.5);
  b.focus(box("dashboard", "kpis"), { max: 1.45 });
  b.callout(box("dashboard", "kpis"), "kpis", "bottom");
  b.move(box("dashboard", "kpis"), 1.1, { dx: 150, dy: 24 });
  b.wait(2.9);
  b.calloutOff();
  b.say("dash2");
  b.focus(box("dashboard", "activity"), { max: 1.3 });
  b.wait(0.3);
  b.move(box("dashboard", "activity"), 1.2, { dx: 260, dy: 20 });
  b.wait(2.6);
  b.spot(null);
  b.say("bell");
  b.click(box("dashboard", "bell"), { dur: 1.0, cam: 1.5 });
  b.show("dashboard-bell", "fade", 0.35);
  b.focus(box("dashboard-bell", "panel"), { max: 1.45, dur: 0.9 });
  b.move(box("dashboard-bell", "today"), 1.0, { dx: 150, dy: -20 });
  b.wait(2.9);
  b.spot(null);
  b.show("dashboard", "fade", 0.35);
  b.cam("full", { dur: 0.8 });
  b.wait(0.4);
  b.show("dashboard-2", "scroll");
  b.wait(0.8);
  b.say("dash3");
  b.focus(box("dashboard-2", "pipeline"), { max: 1.5 });
  b.wait(3.4);

  // 2 — a vacancy with AI ----------------------------------------------------------
  b.chapter(1, "jobs");
  b.cursorShow();
  b.say("draft");
  b.focus(box("jobs", "drafts"), { max: 1.35 });
  b.move(box("jobs", "drafts"), 1.0, { dx: 360, dy: 18 });
  b.wait(2.7);
  b.spot(null);
  b.say("job1");
  b.wait(0.3);
  b.click(box("jobs", "create"), { dur: 1.1, cam: 1.5 });
  b.show("job-new", "fade");
  b.cam("full", { dur: 0.8 });
  b.wait(0.8);
  b.say("job2");
  const company = b.field("job-new-typed", "company");
  const position = b.field("job-new-typed", "position");
  b.click(company, { dur: 0.9, after: 0.1, cam: 1.6 });
  b.type("company", "job-new-typed", "Navo Digital", { cps: 18 });
  b.click(position, { dur: 0.6, after: 0.1 });
  b.type("position", "job-new-typed", "Data analitik", { cps: 16 });
  b.show("job-new-typed", "cut");
  b.wait(0.2);
  b.cam("full", { dur: 0.8 });
  b.wait(0.3);
  b.show("job-new-drop", "scroll");
  b.wait(0.6);
  const drop = box("job-new-drop", "drop");
  b.cam(drop, { max: 1.45, dur: 0.9 });
  b.wait(0.6);
  b.drag(drop, { label: "data-analitik-vakansiya.txt", dur: 1.5 });
  b.show("job-new-file", "fade");
  b.wait(0.8);
  b.say("job3");
  b.click(box("job-new-file", "analyze"), { dur: 1.0, cam: 1.45 });
  b.cam("full", { dur: 0.7 });
  b.ai("job", { dur: 3.2, then: "job-review" });
  b.say("job4");
  b.focus(box("job-review", "summary"), { max: 1.3 });
  b.wait(0.6);
  b.callout(box("job-review", "tags"), "skills", "bottom");
  b.move(box("job-review", "tags"), 1.0, { dx: 120, dy: 4 });
  b.wait(2.4);
  b.calloutOff();
  b.spot(null);
  b.cam("full", { dur: 0.8 });
  b.wait(0.3);
  b.show("job-form", "scroll");
  b.wait(0.8);
  b.say("job5");
  b.focus(box("job-form", "builder"), { max: 1.25 });
  b.wait(3.0);
  b.spot(null);
  b.click(box("job-form", "submit"), { dur: 1.1, cam: 1.5 });
  b.show("job-link", "fade");
  b.cam("full", { dur: 0.8 });
  b.wait(0.7);
  b.say("job6");
  b.focus(box("job-link", "link"), { max: 1.5 });
  b.callout(box("job-link", "link"), "link", "top");
  b.wait(3.1);
  b.calloutOff();
  b.spot(null);
  b.cursorHide();
  b.say("job7");
  b.cam({ x: 1030, y: b.FULL.y + 20, z: 0.72 }, { dur: 1.1 });
  b.phone(6.6);
  b.wait(6.8);

  // 3 — applications and the batch analysis --------------------------------------
  b.chapter(2, "apps");
  b.cursorShow();
  b.say("apps1");
  const aiColumn = b.column("apps", "aiHeader", "table");
  b.focus(aiColumn, { max: 1.3 });
  b.callout(aiColumn, "aicol", "right");
  b.move(aiColumn, 1.0, { dy: -120 });
  b.wait(2.9);
  b.calloutOff();
  b.spot(null);
  b.say("apps2");
  b.click(box("apps", "auto"), { dur: 1.1, cam: 1.5 });
  b.show("apps-batch", "fade");
  b.cam(box("apps-batch", "dialog"), { max: 1.35, dur: 0.9 });
  b.wait(1.1);
  b.click(box("apps-batch", "start"), { dur: 0.9 });
  b.say("apps3");
  b.show("apps-batch-run", "fade");
  b.wait(1.6);
  b.show("apps-batch-done", "fade");
  b.wait(1.5);
  b.click(box("apps-batch-done", "close"), { dur: 0.8 });
  b.show("apps-scored", "fade");
  b.cam("full", { dur: 0.8 });
  b.wait(0.6);
  b.say("apps4");
  b.focus(b.column("apps-scored", "aiHeader", "table"), { max: 1.3 });
  b.wait(3.2);
  b.spot(null);
  b.say("cv1");
  b.click(box("apps-scored", "upload"), { dur: 1.0, cam: 1.5 });
  b.show("apps-cv", "fade");
  b.cam(box("apps-cv", "dialog"), { max: 1.35, dur: 0.9 });
  b.wait(0.4);
  b.click(box("apps-cv", "job"), { dur: 0.8, after: 0.15 });
  b.show("apps-cv-job", "fade", 0.3);
  b.wait(0.5);
  b.drag(box("apps-cv-job", "drop"), { label: "Diyor_Hamidov_CV.pdf", dur: 1.4 });
  b.show("apps-cv-file", "fade");
  b.wait(0.4);
  b.click(box("apps-cv-file", "read"), { dur: 0.8 });
  b.ai("cv", { dur: 2.8, then: "apps-cv-review" });
  b.say("cv2");
  b.focus(box("apps-cv-review", "unsure"), { max: 1.5 });
  b.callout(box("apps-cv-review", "unsure"), "unsure", "right");
  b.wait(3.0);
  b.calloutOff();
  b.say("cvMail");
  b.focus(box("apps-cv-review", "notify"), { max: 1.5 });
  b.callout(box("apps-cv-review", "notify"), "notify", "right");
  b.wait(3.0);
  b.calloutOff();
  b.spot(null);
  b.click(box("apps-cv-review", "save"), { dur: 0.9, cam: 1.4 });
  b.show("app-cv-saved", "fade");
  b.cam("full", { dur: 0.8 });
  b.wait(0.4);
  b.say("cv3");
  b.focus(b.union(box("app-cv-saved", "hrUpload"), box("app-cv-saved", "email")), { max: 1.75 });
  b.wait(3.3);
  b.spot(null);

  // 4 — one resume, analysed ----------------------------------------------------------
  b.chapter(3, "app-detail");
  b.cursorShow();
  b.say("ai1");
  b.wait(0.3);
  b.click(box("app-detail", "run"), { dur: 1.1, cam: 1.5 });
  b.cam("full", { dur: 0.7 });
  b.ai("resume", { dur: 3.2, then: "app-analysis" });
  b.say("ai2");
  b.focus(box("app-analysis", "score"), { max: 1.6 });
  b.callout(box("app-analysis", "score"), "score", "right");
  b.wait(2.9);
  b.calloutOff();
  b.say("ai3");
  b.focus(box("app-analysis", "skills"), { max: 1.5 });
  b.move(box("app-analysis", "skills"), 1.0);
  b.wait(2.8);
  b.spot(null);
  b.cam("full", { dur: 0.8 });
  b.wait(0.3);
  b.show("app-analysis-2", "scroll");
  b.wait(0.8);
  b.say("ai4");
  b.focus(box("app-analysis-2", "strengths"), { max: 1.45 });
  b.wait(3.0);
  b.say("ai5");
  b.focus(box("app-analysis-2", "disclaimer"), { max: 1.5 });
  b.wait(2.9);
  b.spot(null);

  // 5 — candidates -----------------------------------------------------------------------
  b.chapter(4, "candidates");
  b.cursorShow();
  b.say("cand1");
  b.focus(box("candidates", "groups"), { max: 1.4 });
  b.wait(2.9);
  b.spot(null);
  b.say("cand2");
  b.click(box("candidates", "filter"), { dur: 1.0, cam: 1.5 });
  b.show("candidates-strong", "fade");
  b.cam("full", { dur: 0.8 });
  b.wait(0.4);
  b.click(box("candidates-strong", "aziza"), { dur: 1.0 });
  b.show("candidate", "fade");
  b.wait(0.7);
  b.say("links");
  b.focus(box("candidate", "links"), { max: 1.75 });
  b.move(box("candidate", "links"), 0.9, { dx: -60, dy: -12 });
  b.wait(2.7);
  b.say("cand3");
  b.focus(box("candidate", "decision"), { max: 1.4 });
  b.wait(3.1);
  b.spot(null);

  // 6 — interviews --------------------------------------------------------------------------
  b.chapter(5, "interviews");
  b.cursorShow();
  b.say("int1");
  b.focus(box("interviews", "row"), { max: 1.25 });
  b.wait(2.9);
  b.spot(null);
  b.click(box("interviews", "schedule"), { dur: 1.1, cam: 1.5 });
  b.show("interview-dialog", "fade");
  b.say("int2");
  b.cam(box("interview-dialog", "dialog"), { max: 1.5, dur: 0.9 });
  b.wait(0.5);
  b.click(b.field("interview-filled", "interviewer"), { dur: 0.8, after: 0.1 });
  b.type("interviewer", "interview-filled", "Malika Saidova (HR direktor)", { cps: 24 });
  b.click(b.field("interview-filled", "link"), { dur: 0.7, after: 0.1 });
  b.type("link", "interview-filled", "https://meet.google.com/nav-odig-ital", { cps: 32 });
  b.show("interview-filled", "fade", 0.5);
  b.wait(0.8);
  b.click(box("interview-filled", "submit"), { dur: 0.9 });
  b.show("interviews-new", "fade");
  b.cam("full", { dur: 0.8 });
  b.wait(0.6);
  b.say("int3");
  b.focus(box("interviews-new", "row"), { max: 1.25 });
  b.callout(box("interviews-new", "row"), "row", "top");
  b.wait(0.4);
  b.notify(3.6);
  b.wait(3.8);
  b.calloutOff();
  b.spot(null);

  // 7 — analytics -------------------------------------------------------------------------------
  b.chapter(6, "analytics");
  b.cursorShow();
  b.say("an1");
  b.focus(box("analytics", "funnel"), { max: 1.4 });
  b.wait(3.2);
  b.spot(null);
  b.cam("full", { dur: 0.8 });
  b.wait(0.3);
  b.show("analytics-2", "scroll");
  b.wait(0.8);
  b.say("an2");
  b.focus(box("analytics-2", "dist"), { max: 1.4 });
  b.wait(2.0);
  b.focus(box("analytics-2", "weekly"), { max: 1.4 });
  b.wait(2.2);
  b.spot(null);

  // 8 — settings ------------------------------------------------------------------------------------
  b.chapter(7, "settings");
  b.cursorShow();
  b.say("set0");
  b.click(box("settings", "theme"), { dur: 1.0, cam: 1.5 });
  b.show("settings-light", "fade", 0.6);
  b.cam("full", { dur: 0.9 });
  b.wait(1.5);
  b.click(box("settings-light", "theme"), { dur: 0.8, cam: 1.5 });
  b.show("settings", "fade", 0.6);
  b.wait(0.2);
  b.say("set1");
  b.click(box("settings", "lang"), { dur: 0.6, after: 0.15 });
  b.show("settings-header-lang", "fade", 0.3);
  b.focus(box("settings-header-lang", "menu"), { max: 1.6, dur: 0.9 });
  b.wait(2.7);
  b.spot(null);
  b.click(box("settings-header-lang", "tabAi"), { dur: 0.9, cam: 1.4 });
  b.show("settings-ai", "fade");
  b.say("set2");
  b.focus(box("settings-ai", "panel"), { max: 1.35 });
  b.wait(2.9);
  b.spot(null);
  b.click(box("settings-ai", "tabTg"), { dur: 0.9, cam: 1.4 });
  b.show("settings-telegram", "fade");
  b.say("set3");
  b.focus(box("settings-telegram", "tg"), { max: 1.5 });
  b.wait(3.1);

  b.outro(6.4);
};

// Boot: build the timeline for ?lang= and expose window.__tour for render.mjs.
(() => {
  const params = new URLSearchParams(location.search);
  const lang = params.get("lang") || "uz";
  document.documentElement.lang = { uz: "uz", kiril: "uz-Cyrl", ru: "ru", en: "en" }[lang] || lang;
  const api = { lang, ready: null, duration: 0, chapters: [], seek: () => {} };
  window.__tour = api;
  api.ready = (async () => {
    const manifest = await (await fetch("shots/shots.json")).json();
    const b = window.TourEngine.create(manifest, lang, window.TOUR_COPY[lang]);
    window.TOUR_STORY(b);
    const story = b.finish();
    const renderStory = await window.TourEngine.makeRenderer(b.S, manifest, lang);
    // Playback speed: the story is timed for 1x, the video plays it at SPEED
    // (0.7 = slower, so viewers can follow each step). Everything outside
    // (seek, duration, chapter starts) is in video seconds.
    const SPEED = parseFloat(params.get("speed")) || 0.7;
    const render = (t) => renderStory(t * SPEED);
    const duration = story.duration / SPEED;
    const chapters = story.chapters.map((c) => ({ ...c, start: +(c.start / SPEED).toFixed(2), end: +(c.end / SPEED).toFixed(2) }));
    api.speed = SPEED;
    api.duration = duration;
    api.chapters = chapters;
    api.timeline = b.S; // for render.mjs "stills <lang> events" (story seconds: divide by speed)
    api.seek = render;
    // Preview helpers: ?t=12.5 shows one moment, ?play plays in real time.
    if (params.has("t")) render(parseFloat(params.get("t")));
    else if (params.has("play")) {
      const start = performance.now() - (parseFloat(params.get("play")) || 0) * 1000;
      const tick = () => {
        render(((performance.now() - start) / 1000) % duration);
        requestAnimationFrame(tick);
      };
      tick();
    } else render(0);
    return { duration, chapters };
  })();
})();
