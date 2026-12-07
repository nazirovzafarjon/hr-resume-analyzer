// Motion engine for the product tour. story.js describes the tour with the
// builder below (camera moves, clicks, captions, overlays); the renderer then
// sets every element's style as a pure function of time t, so any frame can
// be rendered on its own: window.__tour.seek(t).
(() => {
  const W = 1920;
  const H = 1080;
  /** Camera at rest: the whole browser window with room for the caption. */
  const FULL = { x: 720, y: 474.5, z: 0.86 };
  /** The CRM's fixed sidebar and top bar (CSS px of the 1440x900 shots); a
   * "scroll" transition only moves the content area to their right/below. */
  const SIDEBAR = 250;
  const TOPBAR = 60;

  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const lerp = (a, b, p) => a + (b - a) * p;
  const E = {
    linear: (p) => p,
    out: (p) => 1 - Math.pow(1 - p, 3),
    in: (p) => p * p * p,
    inOut: (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2),
    outQuint: (p) => 1 - Math.pow(1 - p, 5),
    inOutQuint: (p) => (p < 0.5 ? 16 * p ** 5 : 1 - Math.pow(-2 * p + 2, 5) / 2),
    outExpo: (p) => (p >= 1 ? 1 : 1 - Math.pow(2, -10 * p)),
    outBack: (p) => {
      const c1 = 1.5;
      const c3 = c1 + 1;
      return 1 + c3 * Math.pow(p - 1, 3) + c1 * Math.pow(p - 1, 2);
    },
  };
  /** Progress of t through [t0, t0 + d], 0..1. */
  const prog = (t, t0, d) => (d <= 0 ? (t >= t0 ? 1 : 0) : clamp((t - t0) / d));

  function mixAny(a, b, p) {
    if (typeof a === "number") return lerp(a, b, p);
    const out = {};
    for (const k of Object.keys(b)) out[k] = lerp(a[k], b[k], p);
    return out;
  }
  /** Camera: zoom interpolates in log space so zooming feels even. */
  function mixCam(a, b, p) {
    return { x: lerp(a.x, b.x, p), y: lerp(a.y, b.y, p), z: Math.exp(lerp(Math.log(a.z), Math.log(b.z), p)) };
  }
  /** Cursor: a slight arc instead of a ruler-straight line. */
  function mixArc(a, b, p, m) {
    const x = lerp(a.x, b.x, p);
    const y = lerp(a.y, b.y, p);
    const arc = (m && m.arc) || 0;
    if (!arc) return { x, y };
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const bend = Math.sin(Math.PI * p) * arc;
    return { x: x - dy * bend, y: y + dx * bend };
  }

  /** Keyframed value: moves are added in time order; each starts from wherever the value is. */
  class Track {
    constructor(init, mix = mixAny) {
      this.init = init;
      this.mix = mix;
      this.moves = [];
    }
    at(t) {
      let v = this.init;
      for (const m of this.moves) {
        if (t < m.t0) break;
        v = this.mix(m.from, m.to, m.ease(prog(t, m.t0, m.dur)), m);
      }
      return v;
    }
    to(t0, dur, to, ease = E.inOut, extra = {}) {
      const last = this.moves[this.moves.length - 1];
      if (last && t0 < last.t0) console.warn("track move out of order", t0, last.t0);
      this.moves.push({ t0, dur, from: this.at(t0), to, ease, ...extra });
      return this;
    }
    set(t0, to) {
      return this.to(t0, 0, to, E.linear);
    }
  }

  function focusCam(box, { max = 1.6, min = FULL.z, bias = -40 } = {}) {
    const z = clamp(Math.min((W - 360) / box.w, (H - 360) / box.h), min, max);
    let x = box.x + box.w / 2;
    let y = box.y + box.h / 2 - bias / z;
    const vw = W / z;
    const vh = H / z;
    // Zoomed in: keep the view on the window instead of the empty stage.
    if (vw < 1440 + 120 / z) x = clamp(x, vw / 2 - 60 / z, 1440 - vw / 2 + 60 / z);
    else x = FULL.x;
    if (vh < 944 + 160 / z) y = clamp(y, -44 + vh / 2 - 60 / z, 900 - vh / 2 + 150 / z);
    else y = FULL.y;
    return { x, y, z };
  }

  const center = (b) => (b.w != null ? { x: b.x + b.w / 2, y: b.y + b.h / 2 } : b);

  // ---------------------------------------------------------------------------
  // Builder
  // ---------------------------------------------------------------------------
  function create(manifest, lang, copy) {
    const S = {
      events: [], // screen changes
      cam: new Track(FULL, mixCam),
      tilt: new Track({ rx: 0, ry: 0, ty: 0, s: 1, o: 0 }),
      spotRect: new Track({ x: 600, y: 400, w: 200, h: 100 }),
      spotO: new Track(0),
      curPos: new Track({ x: 1150, y: 700 }, mixArc),
      curO: new Track(0),
      clicks: [],
      captions: [],
      callouts: [],
      typings: [],
      ais: [],
      drags: [],
      phones: [],
      notifies: [],
      cards: [],
      chapters: [],
      intro: null,
      outro: null,
    };

    const shotOf = (name) => {
      const s = manifest.shots[name];
      if (!s) throw new Error(`no shot ${name}`);
      return s[lang] || s.uz;
    };

    const b = {
      S,
      copy,
      lang,
      t: 0,
      capN: 0,
      spotOn: false,
      FULL,

      box(shot, key) {
        const s = shotOf(shot);
        const box = s.boxes[key] || manifest.shots[shot].uz.boxes[key];
        if (!box) console.warn(`missing box ${shot}.${key}`);
        return box || null;
      },
      field(shot, key) {
        const f = shotOf(shot).fields[key];
        if (!f) console.warn(`missing field ${shot}.${key}`);
        return f || null;
      },
      /** The smallest box around all the given boxes (missing ones are skipped). */
      union(...boxes) {
        const bs = boxes.filter(Boolean);
        if (!bs.length) return null;
        const x = Math.min(...bs.map((q) => q.x));
        const y = Math.min(...bs.map((q) => q.y));
        const r = Math.max(...bs.map((q) => q.x + q.w));
        const btm = Math.max(...bs.map((q) => q.y + q.h));
        return { x, y, w: r - x, h: btm - y };
      },
      /** A table column: header box down to the end of the table (or the screen). */
      column(shot, headerKey, tableKey) {
        const h = this.box(shot, headerKey);
        const t = this.box(shot, tableKey);
        if (!h || !t) return h || t;
        const bottom = Math.min(t.y + t.h, 890);
        return { x: h.x - 6, y: h.y, w: h.w + 12, h: bottom - h.y };
      },

      wait(d) {
        this.t += d;
        return this;
      },
      show(name, via = "fade", dur) {
        shotOf(name);
        const d = dur != null ? dur : via === "scroll" ? 0.7 : via === "cut" ? 0 : 0.45;
        for (const ty of S.typings) if (ty.t1 == null) ty.t1 = this.t + d * 0.6;
        S.events.push({ t0: this.t, name, via, dur: d });
        this.shot = name;
        return this;
      },
      cam(target, { dur = 1.1, ease = E.inOutQuint, ...opts } = {}) {
        if (!target) return this;
        const to = target === "full" ? FULL : target.z ? target : focusCam(target, opts);
        S.cam.to(this.t, dur, to, ease);
        return this;
      },
      spot(box, { dur = 0.5, pad = 10 } = {}) {
        if (!box) {
          if (this.spotOn) S.spotO.to(this.t, 0.35, 0, E.out);
          this.spotOn = false;
          return this;
        }
        const r = { x: box.x - pad, y: box.y - pad, w: box.w + 2 * pad, h: box.h + 2 * pad };
        if (this.spotOn) S.spotRect.to(this.t, dur, r, E.inOutQuint);
        else {
          S.spotRect.set(this.t, r);
          S.spotO.to(this.t, 0.45, 1, E.out);
        }
        this.spotOn = true;
        return this;
      },
      /** Camera onto a box and the spotlight around it, together. */
      focus(box, { pad = 10, dur = 1.1, ...opts } = {}) {
        if (!box) return this;
        this.cam(box, { dur, ...opts });
        this.spot(box, { pad, dur: Math.min(dur, 0.8) });
        return this;
      },
      cursorShow(at) {
        if (at) S.curPos.set(this.t, at);
        S.curO.to(this.t, 0.35, 1, E.out);
        return this;
      },
      cursorHide() {
        S.curO.to(this.t, 0.3, 0, E.out);
        return this;
      },
      move(target, dur = 0.85, { dx = 0, dy = 0, arc = 0.1 } = {}) {
        if (!target) return this;
        const p = center(target);
        S.curPos.to(this.t, dur, { x: p.x + dx, y: p.y + dy }, E.inOut, { arc });
        return this;
      },
      click(target, { dur = 0.85, after = 0.35, dx = 0, dy = 0, cam } = {}) {
        if (!target) return this;
        if (cam) this.cam(target, { max: cam, dur: dur + 0.1 });
        this.move(target, dur, { dx, dy });
        this.t += dur;
        const p = center(target);
        S.clicks.push({ t: this.t, x: p.x + dx, y: p.y + dy });
        this.t += after;
        return this;
      },
      say(key) {
        const html = copy.say[key];
        if (!html) console.warn(`missing caption ${key}`);
        const prev = S.captions[S.captions.length - 1];
        let t0 = this.t;
        if (prev && prev.t1 == null) {
          prev.t1 = this.t;
          t0 = this.t + 0.3;
        }
        this.capN += 1;
        S.captions.push({ t0, t1: null, html: html || key, n: this.capN });
        return this;
      },
      hush() {
        const prev = S.captions[S.captions.length - 1];
        if (prev && prev.t1 == null) prev.t1 = this.t;
        return this;
      },
      callout(box, key, side = "right") {
        if (!box) return this;
        this.calloutOff();
        S.callouts.push({ t0: this.t + 0.2, t1: null, box, text: copy.callout[key] || key, side });
        return this;
      },
      calloutOff() {
        const prev = S.callouts[S.callouts.length - 1];
        if (prev && prev.t1 == null) prev.t1 = this.t;
        return this;
      },
      /** Type into a field of the current shot; `typedShot` holds the typed text. */
      type(key, typedShot, text, { cps = 16 } = {}) {
        const f = this.field(typedShot, key);
        if (!f) return this;
        const dur = text.length / cps;
        S.typings.push({ t0: this.t, dur, t1: null, f, shot: typedShot, text });
        this.t += dur + 0.25;
        return this;
      },
      ai(kind, { dur = 3.0, then } = {}) {
        S.ais.push({ t0: this.t, dur, ...copy.ai[kind] });
        if (then) {
          const t = this.t;
          this.t = t + dur - 0.5;
          this.show(then, "cut");
          this.t = t;
        }
        this.t += dur;
        return this;
      },
      /** Drag a file chip in from the stage corner and drop it on `toBox`. */
      drag(toBox, { label, dur = 1.5 } = {}) {
        const cam = S.cam.at(this.t);
        const start = { x: cam.x + (1800 - 960) / cam.z, y: cam.y + (1020 - 540) / cam.z };
        S.curPos.set(this.t, start);
        S.curO.to(this.t, 0.2, 1, E.out);
        const end = center(toBox);
        S.drags.push({ t0: this.t, drop: this.t + dur, label });
        S.curPos.to(this.t + 0.2, dur - 0.2, end, E.inOut, { arc: 0.08 });
        this.t += dur;
        S.clicks.push({ t: this.t, x: end.x, y: end.y });
        this.t += 0.45;
        return this;
      },
      phone(dur) {
        S.phones.push({ t0: this.t, t1: this.t + dur, height: shotOf("apply-phone").height });
        return this;
      },
      notify(dur) {
        const n = copy.notify;
        let line = n.line;
        const iso = manifest.interviewDate;
        if (iso) {
          const [d, time] = iso.split("T");
          const [, m, day] = d.split("-").map(Number);
          line = line.replace("{date}", copy.date(day, m - 1, time, copy.months));
        } else line = line.replace("{date} · ", "");
        S.notifies.push({ t0: this.t, t1: this.t + dur, title: n.title, now: n.now, heading: n.heading, line });
        return this;
      },
      intro(dur = 5.2) {
        S.intro = { t0: 0, dur, ...copy.intro };
        this.t = dur - 0.55;
        return this;
      },
      chapter(i, firstShot, { dur = 2.5 } = {}) {
        const t0 = this.t;
        const covered = t0 + 0.62;
        const ch = copy.chapters[i];
        S.cards.push({ t0, dur, n: i + 1, total: copy.chapters.length, ...ch, part: copy.part });
        const prev = S.chapters[S.chapters.length - 1];
        if (prev) prev.end = t0;
        S.chapters.push({ n: i + 1, start: t0, end: null, tag: ch.tag, title: ch.title });
        // Reset everything while the card covers the stage.
        this.t = covered;
        this.hush();
        this.calloutOff();
        S.spotO.set(covered, 0);
        this.spotOn = false;
        S.curO.set(covered, 0);
        S.curPos.set(covered, { x: 1150, y: 760 });
        S.cam.set(covered, FULL);
        S.tilt.set(covered, { rx: 16, ry: -14, ty: 170, s: 0.84, o: 0 });
        this.show(firstShot, "cut");
        S.tilt.to(t0 + dur - 0.72, 1.35, { rx: 0, ry: 0, ty: 0, s: 1, o: 1 }, E.outQuint);
        this.t = t0 + dur + 0.25;
        this.capN = 0;
        return this;
      },
      outro(dur = 6.5) {
        this.hush();
        this.calloutOff();
        this.spot(null);
        this.cursorHide();
        S.tilt.to(this.t, 1.1, { rx: 18, ry: 0, ty: 120, s: 0.7, o: 0 }, E.in);
        const prev = S.chapters[S.chapters.length - 1];
        if (prev) prev.end = this.t;
        S.outro = { t0: this.t, dur, ...copy.outro };
        this.t += dur;
        return this;
      },
      finish() {
        const end = this.t;
        for (const c of S.captions) if (c.t1 == null) c.t1 = end;
        for (const c of S.callouts) if (c.t1 == null) c.t1 = end;
        for (const ty of S.typings) if (ty.t1 == null) ty.t1 = end;
        for (const c of S.chapters) if (c.end == null) c.end = end;
        return {
          duration: end,
          chapters: S.chapters.map((c) => ({ n: c.n, start: +c.start.toFixed(2), end: +c.end.toFixed(2), tag: c.tag, title: c.title })),
        };
      },
    };
    return b;
  }

  // ---------------------------------------------------------------------------
  // Renderer
  // ---------------------------------------------------------------------------
  const URLS = [
    ["dashboard", "/dashboard"],
    ["jobs", "/jobs"],
    ["job-link", "/jobs/7"],
    ["job-", "/jobs/new"],
    ["apps", "/applications"],
    ["app-cv", "/applications/54"],
    ["app-", "/applications/41"],
    ["candidates", "/candidates"],
    ["candidate", "/candidates/12"],
    ["interview", "/interviews"],
    ["analytics", "/analytics"],
    ["settings", "/settings"],
  ];
  const urlFor = (name) => "app.yollab.uz" + ((URLS.find(([p]) => name.startsWith(p)) || [, ""])[1]);

  function hash(n) {
    const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
    return x - Math.floor(x);
  }

  function el(tag, cls, parent) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (parent) parent.appendChild(e);
    return e;
  }

  /**
   * "<b>x y</b>: z" → words [{text, hl, space}], where `space` says whether
   * whitespace preceded the word in the source (so "y</b>:" stays "y:").
   */
  function words(html) {
    const out = [];
    let hl = false;
    let pendingSpace = false;
    for (const part of html.split(/(<b>|<\/b>)/)) {
      if (part === "<b>") hl = true;
      else if (part === "</b>") hl = false;
      else {
        for (const piece of part.split(/(\s+)/)) {
          if (!piece) continue;
          if (/^\s+$/.test(piece)) pendingSpace = true;
          else {
            out.push({ text: piece, hl, space: pendingSpace });
            pendingSpace = false;
          }
        }
      }
    }
    return out;
  }

  /** Fill `container` with one span per word; glued pieces share a nowrap group. */
  function fillWords(container, html) {
    container.textContent = "";
    const spans = [];
    let group = null;
    words(html).forEach((w, i) => {
      if (i && w.space) container.appendChild(document.createTextNode(" "));
      if (!i || w.space) group = el("span", "w", container);
      const s = el("span", w.hl ? "hl" : "", group);
      s.textContent = w.text;
      spans.push(s);
    });
    return spans;
  }

  async function makeRenderer(S, manifest, lang, opts = {}) {
    const $ = (s) => document.querySelector(s);
    const base = opts.shotsBase || "shots/";
    const src = (name) => `${base}${name}.${lang}.jpg`;

    // --- screenshots --------------------------------------------------------
    const used = new Set(S.events.map((e) => e.name));
    const imgs = {};
    const shotsEl = $("#shots");
    for (const name of used) {
      const main = el("img", "", shotsEl);
      main.src = src(name);
      const content = el("img", "", shotsEl); // the scrolling part, for "scroll"
      content.src = src(name);
      content.style.clipPath = `inset(${TOPBAR}px 0 0 ${SIDEBAR}px)`;
      imgs[name] = { main, content };
    }
    const scrollMask = el("div", "", shotsEl);
    Object.assign(scrollMask.style, {
      position: "absolute", left: SIDEBAR + "px", top: TOPBAR + "px", right: 0, bottom: 0, display: "none", background: "#0c0c0f",
    });

    // tiles behind the intro/outro
    const tilesEl = $("#tiles");
    const plane = el("div", "", tilesEl);
    Object.assign(plane.style, { position: "absolute", left: "0", top: "0", width: "3080px", height: "1500px", transformOrigin: "50% 50%" });
    const tileShots = ["dashboard", "apps-scored", "app-analysis", "analytics", "interviews-new", "job-review", "candidates", "analytics-2", "job-form", "dashboard-bell", "app-analysis-2", "dashboard-2"].filter((n) => manifest.shots[n]);
    tileShots.forEach((name, i) => {
      const img = el("img", "", plane);
      img.src = src(name);
      img.style.left = (i % 4) * 770 + "px";
      img.style.top = Math.floor(i / 4) * 500 + ((i % 4) % 2) * 120 + "px";
    });

    const phoneImg = $("#phone-img");
    phoneImg.src = src("apply-phone");

    // wordmark paths from the brand lockup
    try {
      const svg = await (await fetch("brand/logo-lockup-dark.svg")).text();
      const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
      const paths = [...doc.querySelectorAll("svg > path")];
      const yol = paths.find((p) => p.getAttribute("fill") === "#fafaf9");
      const lab = paths.find((p) => p.getAttribute("fill") === "#f97316");
      if (yol) $("#intro .word .yol").innerHTML = yol.outerHTML;
      if (lab) $("#intro .word .lab").innerHTML = lab.outerHTML;
    } catch (e) {
      console.warn("lockup not loaded", e);
    }

    // Wait until every image has loaded. They decode synchronously when first
    // painted, so a frame never shows a half-decoded screenshot, and Chromium
    // can drop the decoded pixels of screenshots that are not on screen (all of
    // them decoded at once would be ~1 GB per page).
    const allImgs = [...document.images];
    for (const i of allImgs) i.decoding = "sync";
    await Promise.all(allImgs.map((i) => (i.complete ? null : new Promise((r) => { i.onload = i.onerror = r; }))));
    await document.fonts.ready;

    // typing: sample the field background and measure text with the field's font
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    for (const ty of S.typings) {
      const img = imgs[ty.shot] ? imgs[ty.shot].main : null;
      const im = img || new Image();
      if (!img) {
        im.src = src(ty.shot);
        await im.decode().catch(() => {});
      }
      const scale = im.naturalWidth / 1440;
      canvas.width = 4;
      canvas.height = 4;
      ctx.drawImage(im, (ty.f.x + ty.f.w - 14) * scale, (ty.f.y + ty.f.h / 2) * scale, 2, 2, 0, 0, 2, 2);
      const [r, g, bl] = ctx.getImageData(0, 0, 1, 1).data;
      ty.bg = `rgb(${r},${g},${bl})`;
      ctx.font = `${ty.f.fontWeight} ${ty.f.fontSize}px ${ty.f.fontFamily}`;
      ty.widths = [];
      for (let n = 0; n <= ty.text.length; n++) ty.widths.push(ctx.measureText(ty.text.slice(0, n)).width);
    }
    const typingEl = $("#typing");
    const patch = el("div", "patch", typingEl);
    const reveal = el("div", "reveal", typingEl);
    const caret = el("div", "caret", typingEl);
    const patch2 = el("div", "patch", typingEl); // a finished field stays until the shot changes
    const reveal2 = el("div", "reveal", typingEl);

    // AI overlay
    const aiEl = $("#ai");
    aiEl.innerHTML = `<div class="veil"></div><div class="scan"></div><div class="sparks"></div>
      <div class="panel"><div class="head"><div class="ring"><svg viewBox="0 0 46 46"><circle cx="23" cy="23" r="19" fill="none" stroke="rgba(255,255,255,.12)" stroke-width="4"/><circle class="arc" cx="23" cy="23" r="19" fill="none" stroke="#f97316" stroke-width="4" stroke-linecap="round" stroke-dasharray="40 200"/></svg></div><span class="title"></span></div>
      <div class="steps"></div><div class="meter"><i></i></div></div>`;
    const sparks = [];
    for (let i = 0; i < 14; i++) sparks.push(el("i", "spark", aiEl.querySelector(".sparks")));
    let aiCurrent = null;

    // chapter cards: build once, split the title into lines for the mask reveal
    const cardEl = $("#card");
    const progressEl = $("#progress");
    const segs = S.chapters.map(() => {
      const i = el("i", "", progressEl);
      return el("b", "", i);
    });
    const cardLines = new Map();
    function buildCard(c) {
      cardEl.querySelector(".big-num").textContent = String(c.n).padStart(2, "0");
      cardEl.querySelector(".kicker").textContent = `${c.part} ${c.n} / ${c.total} · ${c.tag}`;
      const title = cardEl.querySelector(".title");
      title.textContent = "";
      cardEl.style.display = "block";
      fillWords(title, c.title);
      const lines = [];
      let top = null;
      for (const g of title.querySelectorAll(".w")) {
        if (top === null || Math.abs(g.offsetTop - top) > 4) {
          lines.push([]);
          top = g.offsetTop;
        }
        lines[lines.length - 1].push(g.textContent);
      }
      title.textContent = "";
      const inner = lines.map((ws) => {
        const line = el("span", "line", title);
        const span = el("span", "", line);
        span.textContent = ws.join(" ");
        return span;
      });
      cardLines.set(c, inner);
    }
    let cardCurrent = null;

    // intro / outro text
    const introEl = $("#intro");
    let introWords = [];
    if (S.intro) {
      introWords = fillWords(introEl.querySelector(".tagline"), S.intro.tagline);
      introEl.querySelector(".chip").textContent = S.intro.chip;
    }
    const outroEl = $("#outro");
    let outroWords = [];
    const outroChips = [];
    if (S.outro) {
      outroWords = fillWords(outroEl.querySelector(".title"), S.outro.title);
      outroEl.querySelector(".cta .label").textContent = S.outro.cta;
      for (const c of S.outro.chips) {
        const s = el("span", "", outroEl.querySelector(".chips"));
        s.textContent = c;
        outroChips.push(s);
      }
    }

    const captionEl = $("#caption");
    const capNum = captionEl.querySelector(".num");
    const capTxt = captionEl.querySelector(".txt");
    let capCurrent = null;
    let capSpans = [];

    const calloutEl = $("#callout");
    const calloutBox = calloutEl.querySelector(".box");
    const calloutDot = calloutEl.querySelector(".dot");
    const calloutLine = calloutEl.querySelector(".line");
    let calloutCurrent = null;

    const notifyEl = $("#notify");
    let notifyCurrent = null;
    const dragEl = $("#dragfile");
    const ripples = [];
    for (let i = 0; i < 3; i++) ripples.push(el("i", "", $("#ripples")));

    const tagEl = $("#chapter-tag");
    let tagCurrent = null;

    const g = [...document.querySelectorAll("#bg .glow")];
    const worldEl = $("#world");
    const tiltEl = $("#tilt");
    const spotEl = $("#spot");
    const cursorEl = $("#cursor");
    const phoneEl = $("#phone");
    const urlEl = $("#url-text");
    let urlCurrent = "";

    function toScreen(p, c) {
      return { x: 960 + (p.x - c.x) * c.z, y: 540 + (p.y - c.y) * c.z };
    }
    function rectToScreen(r, c) {
      const a = toScreen(r, c);
      return { x: a.x, y: a.y, w: r.w * c.z, h: r.h * c.z };
    }

    function render(t) {
      // background drift
      g[0].style.transform = `translate(${-180 + Math.sin(t * 0.21) * 160}px, ${-260 + Math.cos(t * 0.17) * 120}px)`;
      g[1].style.transform = `translate(${1100 + Math.cos(t * 0.15) * 180}px, ${380 + Math.sin(t * 0.19) * 140}px)`;
      g[2].style.transform = `translate(${620 + Math.sin(t * 0.11 + 1) * 260}px, ${560 + Math.cos(t * 0.13) * 80}px)`;

      // camera and window
      const c = S.cam.at(t);
      const tl = S.tilt.at(t);
      tiltEl.style.opacity = tl.o.toFixed(4);
      tiltEl.style.visibility = tl.o < 0.002 ? "hidden" : "visible";
      const tilted = Math.abs(tl.rx) > 0.01 || Math.abs(tl.ry) > 0.01 || Math.abs(tl.ty) > 0.1 || Math.abs(tl.s - 1) > 0.0005;
      tiltEl.style.transform = tilted ? `translateY(${tl.ty}px) scale(${tl.s}) rotateX(${tl.rx}deg) rotateY(${tl.ry}deg)` : "none";
      worldEl.style.transform = `translate(${960 - c.x * c.z}px, ${540 - c.y * c.z}px) scale(${c.z})`;

      renderShots(t);
      renderTyping(t);
      renderAi(t);
      renderSpot(t, c, tl);
      renderCallout(t, c, tl);
      renderCursor(t, c, tl);
      renderDrag(t, c);
      renderPhone(t);
      renderNotify(t);
      renderChapterTag(t);
      renderCaption(t);
      renderCard(t);
      renderIntro(t);
      renderOutro(t);
      renderTiles(t);
    }

    let shown = [];
    function renderShots(t) {
      for (const e of shown) e.style.display = "none";
      shown = [];
      scrollMask.style.display = "none";
      const ev = S.events;
      let i = -1;
      for (let k = 0; k < ev.length; k++) {
        if (ev[k].t0 <= t) i = k;
        else break;
      }
      if (i < 0) return;
      const cur = ev[i];
      const prev = i > 0 ? ev[i - 1] : null;
      const p = cur.dur > 0 ? E.inOut(prog(t, cur.t0, cur.dur)) : 1;
      const showImg = (e, z, opacity, ty) => {
        e.style.display = "block";
        e.style.zIndex = z;
        e.style.opacity = opacity;
        e.style.transform = ty ? `translateY(${ty}px)` : "none";
        shown.push(e);
      };
      if (p < 1 && prev && prev.name !== cur.name) {
        const a = imgs[prev.name];
        const bImg = imgs[cur.name];
        if (cur.via === "scroll") {
          showImg(a.main, 1, 1, 0);
          scrollMask.style.display = "block";
          scrollMask.style.zIndex = 2;
          scrollMask.style.opacity = clamp(p * 3).toFixed(3);
          showImg(a.content, 3, (1 - p).toFixed(3), -p * 180);
          showImg(bImg.content, 4, p.toFixed(3), (1 - p) * 180);
        } else {
          showImg(a.main, 1, 1, 0);
          showImg(bImg.main, 2, p.toFixed(3), 0);
        }
      } else showImg(imgs[cur.name].main, 1, 1, 0);
      const url = urlFor(cur.name);
      if (url !== urlCurrent) {
        urlEl.textContent = url;
        urlCurrent = url;
      }
    }

    function placeTyping(pEl, rEl, ty, n) {
      const f = ty.f;
      const w = ty.widths[n];
      Object.assign(pEl.style, {
        display: "block", left: f.x + f.padLeft - 3 + "px", top: f.y + 3 + "px",
        width: Math.max(0, f.w - f.padLeft - 6) + "px", height: f.h - 6 + "px", background: ty.bg,
      });
      const left = f.x + f.padLeft - 1;
      const top = f.y + 2;
      Object.assign(rEl.style, {
        display: "block", left: left + "px", top: top + "px", width: w + 3 + "px", height: f.h - 4 + "px",
        backgroundImage: `url("${src(ty.shot)}")`, backgroundSize: "1440px 900px",
        backgroundPosition: `${-left}px ${-top}px`,
      });
      return left + w + 1;
    }
    function renderTyping(t) {
      for (const e of [patch, reveal, caret, patch2, reveal2]) e.style.display = "none";
      const active = S.typings.filter((ty) => t >= ty.t0 && t < ty.t1);
      let slot = 0;
      for (const ty of active) {
        const n = Math.floor(clamp((t - ty.t0) / ty.dur) * ty.text.length + 1e-6);
        const typing = t < ty.t0 + ty.dur + 0.25;
        const [pEl, rEl] = typing ? [patch, reveal] : slot++ === 0 ? [patch2, reveal2] : [null, null];
        if (!pEl) continue;
        const x = placeTyping(pEl, rEl, ty, n);
        if (typing) {
          const fs = ty.f.fontSize * 1.3;
          const on = t < ty.t0 + ty.dur || Math.floor((t - ty.t0 - ty.dur) * 2.4) % 2 === 0;
          Object.assign(caret.style, {
            display: on ? "block" : "none", left: x + "px", top: ty.f.y + (ty.f.h - fs) / 2 + "px", height: fs + "px",
          });
        }
      }
    }

    function renderAi(t) {
      const a = S.ais.find((x) => t >= x.t0 && t < x.t0 + x.dur);
      if (!a) {
        aiEl.style.display = "none";
        return;
      }
      if (aiCurrent !== a) {
        aiCurrent = a;
        aiEl.querySelector(".title").textContent = a.title;
        const steps = aiEl.querySelector(".steps");
        steps.textContent = "";
        a.stepEls = a.steps.map((s) => {
          const row = el("div", "step", steps);
          el("span", "tick", row).textContent = "✓";
          el("span", "", row).textContent = s;
          return row;
        });
      }
      const local = t - a.t0;
      const pin = E.out(prog(local, 0, 0.4));
      const pout = E.in(prog(local, a.dur - 0.5, 0.5));
      aiEl.style.display = "block";
      aiEl.style.opacity = (pin * (1 - pout)).toFixed(3);
      const scan = aiEl.querySelector(".scan");
      scan.style.top = -220 + ((local * 0.75) % 1) * 1340 + "px";
      const panel = aiEl.querySelector(".panel");
      panel.style.transform = `translate(-50%, -50%) scale(${0.92 + 0.08 * E.outBack(prog(local, 0, 0.55))})`;
      aiEl.querySelector(".arc").style.transform = `rotate(${local * 420}deg)`;
      aiEl.querySelector(".arc").style.transformOrigin = "23px 23px";
      const span = a.dur - 0.9;
      a.stepEls.forEach((row, k) => row.classList.toggle("done", local > 0.35 + ((k + 1) * span) / (a.steps.length + 0.3)));
      aiEl.querySelector(".meter i").style.width = E.inOut(prog(local, 0.2, a.dur - 0.75)) * 100 + "%";
      sparks.forEach((s, j) => {
        const x = hash(j) * 1440;
        const y = (hash(j + 40) * 900 - local * (60 + 50 * (j % 3)) + 2000) % 900;
        s.style.left = x + "px";
        s.style.top = y + "px";
        s.style.opacity = (0.25 + 0.75 * Math.abs(Math.sin(local * 2.6 + j))).toFixed(3);
      });
    }

    function renderSpot(t, c, tl) {
      const o = S.spotO.at(t) * tl.o;
      if (o < 0.003) {
        spotEl.style.opacity = 0;
        return;
      }
      const r = rectToScreen(S.spotRect.at(t), c);
      const glow = 0.32 + 0.12 * Math.sin(t * 3.4);
      Object.assign(spotEl.style, {
        opacity: o.toFixed(3), left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px",
        boxShadow: `0 0 0 3px rgba(249,115,22,.95), 0 0 46px 6px rgba(249,115,22,${glow.toFixed(3)}), 0 0 0 4000px rgba(5,5,8,.58)`,
      });
    }

    function renderCallout(t, c, tl) {
      const co = S.callouts.find((x) => t >= x.t0 && t < x.t1 + 0.3);
      if (!co) {
        calloutEl.style.opacity = 0;
        return;
      }
      if (calloutCurrent !== co) {
        calloutCurrent = co;
        calloutBox.textContent = co.text;
      }
      const pin = prog(t, co.t0, 0.5);
      const pout = E.in(prog(t, co.t1, 0.3));
      const r = rectToScreen(S.spotRect.at(t), c);
      const bw = calloutBox.offsetWidth;
      const bh = calloutBox.offsetHeight;
      let side = co.side;
      const gap = 56;
      const fits = {
        right: r.x + r.w + gap + bw < W - 30,
        left: r.x - gap - bw > 30,
        top: r.y - gap - bh > 90,
        bottom: r.y + r.h + gap + bh < H - 150,
      };
      if (!fits[side]) side = ["right", "left", "top", "bottom"].find((s) => fits[s]) || side;
      let ax;
      let ay;
      let bx;
      let by;
      if (side === "right") [ax, ay, bx, by] = [r.x + r.w, r.y + r.h / 2, r.x + r.w + gap, r.y + r.h / 2 - bh / 2];
      else if (side === "left") [ax, ay, bx, by] = [r.x, r.y + r.h / 2, r.x - gap - bw, r.y + r.h / 2 - bh / 2];
      else if (side === "top") [ax, ay, bx, by] = [r.x + r.w / 2, r.y, r.x + r.w / 2 - bw / 2, r.y - gap - bh];
      else [ax, ay, bx, by] = [r.x + r.w / 2, r.y + r.h, r.x + r.w / 2 - bw / 2, r.y + r.h + gap];
      bx = clamp(bx, 30, W - 30 - bw);
      const pop = E.outBack(prog(t, co.t0 + 0.12, 0.45));
      calloutEl.style.opacity = (E.out(pin) * (1 - pout) * tl.o).toFixed(3);
      calloutDot.style.left = ax + "px";
      calloutDot.style.top = ay + "px";
      calloutDot.style.transform = `scale(${E.outBack(prog(t, co.t0, 0.3))})`;
      // connector from the anchor towards the label
      const tx = side === "right" ? bx : side === "left" ? bx + bw : ax;
      const ty = side === "top" ? by + bh : side === "bottom" ? by : ay;
      const len = Math.hypot(tx - ax, ty - ay);
      const ang = Math.atan2(ty - ay, tx - ax);
      calloutLine.style.left = ax + "px";
      calloutLine.style.top = ay - 1 + "px";
      calloutLine.style.width = len + "px";
      calloutLine.style.transform = `rotate(${ang}rad) scaleX(${E.out(prog(t, co.t0, 0.35))})`;
      calloutBox.style.left = bx + "px";
      calloutBox.style.top = by + "px";
      const ox = side === "right" ? -24 : side === "left" ? 24 : 0;
      const oy = side === "top" ? 18 : side === "bottom" ? -18 : 0;
      calloutBox.style.transform = `translate(${ox * (1 - pop)}px, ${oy * (1 - pop)}px) scale(${0.8 + 0.2 * pop})`;
      calloutBox.style.opacity = clamp(pop * 1.4).toFixed(3);
    }

    function renderCursor(t, c, tl) {
      const o = S.curO.at(t) * tl.o;
      cursorEl.style.opacity = o.toFixed(3);
      const p = toScreen(S.curPos.at(t), c);
      let s = 1;
      for (const k of S.clicks) {
        const d = t - k.t;
        if (d > -0.12 && d < 0.22) s = Math.min(s, 1 - 0.22 * Math.sin(Math.PI * clamp((d + 0.12) / 0.34)));
      }
      cursorEl.style.transform = `translate(${p.x - 6}px, ${p.y - 4}px) scale(${s.toFixed(3)})`;
      let r = 0;
      for (const k of S.clicks) {
        const d = t - k.t;
        if (d < 0 || d > 0.75 || r >= ripples.length) continue;
        const q = d / 0.75;
        const sp = toScreen(k, c);
        const rad = 10 + 48 * E.out(q);
        Object.assign(ripples[r].style, {
          display: "block", width: rad * 2 + "px", height: rad * 2 + "px",
          transform: `translate(${sp.x - rad}px, ${sp.y - rad}px)`, opacity: ((1 - q) * tl.o).toFixed(3),
        });
        r++;
      }
      for (; r < ripples.length; r++) ripples[r].style.display = "none";
    }

    function renderDrag(t, c) {
      const d = S.drags.find((x) => t >= x.t0 && t < x.drop + 0.45);
      if (!d) {
        dragEl.style.opacity = 0;
        return;
      }
      dragEl.querySelector(".name").textContent = d.label;
      const p = toScreen(S.curPos.at(t), c);
      const pin = E.out(prog(t, d.t0, 0.25));
      const pdrop = E.in(prog(t, d.drop, 0.4));
      const wobble = Math.sin((t - d.t0) * 5) * 3 * (1 - pdrop);
      dragEl.style.opacity = (pin * (1 - pdrop)).toFixed(3);
      // the chip hangs below-left of the pointer, so it never leaves the stage
      dragEl.style.transform = `translate(${p.x - dragEl.offsetWidth * 0.55}px, ${p.y + 16}px) rotate(${-4 + wobble}deg) scale(${(1 - 0.5 * pdrop).toFixed(3)})`;
    }

    function renderPhone(t) {
      const ph = S.phones.find((x) => t >= x.t0 && t < x.t1);
      if (!ph) {
        phoneEl.style.opacity = 0;
        return;
      }
      const pin = E.outQuint(prog(t, ph.t0, 1.1));
      const pout = E.in(prog(t, ph.t1 - 0.6, 0.6));
      const x = 1360 + (1 - pin) * 640 + pout * 640;
      const y = 95 + Math.sin((t - ph.t0) * 1.2) * 6;
      const ry = -24 * (1 - pin) - 7 + pout * -20;
      phoneEl.style.opacity = Math.min(1, pin * 1.5 * (1 - pout)).toFixed(3);
      phoneEl.style.transform = `perspective(1600px) translate(${x}px, ${y}px) rotateY(${ry}deg) rotateZ(${(1 - pin) * 6}deg)`;
      const shown = (ph.height * 398) / 390;
      const max = Math.max(0, shown - 858);
      const s1 = E.inOut(prog(t, ph.t0 + 1.4, 1.6)) * 0.45;
      const s2 = E.inOut(prog(t, ph.t0 + 3.4, 1.6)) * 0.55;
      phoneImg.style.transform = `translateY(${-(s1 + s2) * max}px)`;
    }

    function renderNotify(t) {
      const n = S.notifies.find((x) => t >= x.t0 && t < x.t1);
      if (!n) {
        notifyEl.style.opacity = 0;
        return;
      }
      if (notifyCurrent !== n) {
        notifyCurrent = n;
        notifyEl.querySelector(".n-title").textContent = n.title;
        notifyEl.querySelector(".n-now").textContent = n.now;
        notifyEl.querySelector(".n-heading").textContent = n.heading;
        notifyEl.querySelector(".n-line").textContent = n.line;
      }
      const pin = E.outBack(prog(t, n.t0, 0.6));
      const pout = E.in(prog(t, n.t1 - 0.4, 0.4));
      notifyEl.style.opacity = (clamp(pin * 1.3) * (1 - pout)).toFixed(3);
      notifyEl.style.transform = `translate(${W - 56 - 520 + (1 - pin) * 560 + pout * 80}px, 110px)`;
    }

    function renderChapterTag(t) {
      const ch = S.chapters.find((x) => t >= x.start && t < x.end);
      const card = S.cards.find((x) => t >= x.t0 && t < x.t0 + x.dur);
      let o = 0;
      if (ch && S.intro && t > S.intro.dur) {
        o = prog(t, ch.start + 2.1, 0.5);
        if (S.outro) o *= 1 - prog(t, S.outro.t0, 0.5);
      }
      if (card) o *= 1 - prog(t, card.t0, 0.3);
      tagEl.style.opacity = o.toFixed(3);
      progressEl.style.opacity = o.toFixed(3);
      if (ch && ch !== tagCurrent) {
        tagCurrent = ch;
        tagEl.querySelector(".num").textContent = String(ch.n).padStart(2, "0");
        tagEl.querySelector(".label").textContent = ch.tag;
      }
      S.chapters.forEach((x, k) => {
        segs[k].style.width = clamp((t - x.start) / (x.end - x.start)) * 100 + "%";
      });
    }

    function renderCaption(t) {
      let cap = null;
      for (const x of S.captions) if (t >= x.t0 && t < x.t1 + 0.3) cap = x;
      if (!cap) {
        captionEl.style.opacity = 0;
        return;
      }
      if (cap !== capCurrent) {
        capCurrent = cap;
        capNum.textContent = cap.n;
        capSpans = fillWords(capTxt, cap.html);
      }
      const pin = E.outQuint(prog(t, cap.t0, 0.45));
      const pout = E.in(prog(t, cap.t1, 0.3));
      captionEl.style.opacity = (pin * (1 - pout)).toFixed(3);
      const h = captionEl.offsetHeight;
      captionEl.style.transform = `translate(-50%, ${H - 54 - h + (1 - pin) * 26 + pout * 20}px)`;
      capSpans.forEach((s, k) => {
        const p = E.out(prog(t, cap.t0 + 0.1 + k * 0.032, 0.42));
        s.style.opacity = p.toFixed(3);
        s.style.transform = `translateY(${((1 - p) * 12).toFixed(2)}px)`;
      });
    }

    function renderCard(t) {
      const c = S.cards.find((x) => t >= x.t0 && t < x.t0 + x.dur);
      if (!c) {
        cardEl.style.display = "none";
        return;
      }
      if (cardCurrent !== c) {
        cardCurrent = c;
        if (!cardLines.has(c)) buildCard(c);
        else {
          // rebuild text (one card element is shared by every chapter)
          buildCard(c);
        }
      }
      cardEl.style.display = "block";
      const L = t - c.t0;
      const D = c.dur;
      const sweep = (pIn, pOut) => {
        const xr = lerp(-320, W + 320, E.inOutQuint(pIn));
        const xl = lerp(-320, W + 320, E.inOutQuint(pOut));
        return `polygon(${xl + 260}px 0, ${xr + 260}px 0, ${xr}px ${H}px, ${xl}px ${H}px)`;
      };
      cardEl.querySelector(".p1").style.clipPath = sweep(prog(L, 0, 0.6), prog(L, D - 0.62, 0.6));
      cardEl.querySelector(".p2").style.clipPath = sweep(prog(L, 0.1, 0.6), prog(L, D - 0.75, 0.6));
      const content = cardEl.querySelector(".content");
      const cout = E.in(prog(L, D - 0.95, 0.35));
      content.style.opacity = (1 - cout).toFixed(3);
      content.style.transform = `translateY(${-cout * 40}px)`;
      const kick = E.outQuint(prog(L, 0.45, 0.6));
      const k = cardEl.querySelector(".kicker");
      k.style.opacity = kick.toFixed(3);
      k.style.transform = `translateX(${(1 - kick) * -40}px)`;
      (cardLines.get(c) || []).forEach((s, i) => {
        const p = E.outQuint(prog(L, 0.52 + i * 0.09, 0.75));
        s.style.transform = `translateY(${(1 - p) * 110}%)`;
      });
      const num = cardEl.querySelector(".big-num");
      const pn = E.outQuint(prog(L, 0.4, 0.9));
      num.style.opacity = pn.toFixed(3);
      num.style.transform = `translateX(${(1 - pn) * 120 - L * 14}px)`;
      cardEl.querySelector(".bar").style.transform = `scaleX(${E.outQuint(prog(L, 0.8, 0.7))})`;
    }

    function renderIntro(t) {
      const it = S.intro;
      if (!it || t >= it.dur) {
        introEl.style.display = "none";
        return;
      }
      introEl.style.display = "block";
      const out = E.in(prog(t, it.dur - 0.95, 0.75));
      introEl.style.opacity = (1 - out).toFixed(3);
      introEl.style.transform = `scale(${1 + out * 0.12})`;
      introEl.style.transformOrigin = "960px 470px";
      const page = introEl.querySelector(".mark .page");
      const pp = prog(t, 0.2, 0.9);
      page.style.opacity = clamp(pp * 3).toFixed(3);
      page.style.transform = `scale(${0.3 + 0.7 * E.outBack(pp)}) rotate(${-14 * (1 - E.out(pp))}deg)`;
      const fold = introEl.querySelector(".mark .fold");
      const pf = E.outBack(prog(t, 0.85, 0.45));
      fold.style.transformOrigin = "100% 0%";
      fold.style.transform = `scale(${pf})`;
      const logo = introEl.querySelector(".logo");
      const pl = E.inOutQuint(prog(t, 0.55, 0.8));
      // the mark starts centred alone, then slides left to make room for the word
      logo.style.transform = `translate(calc(-50% + ${(1 - pl) * 291}px), 0)`;
      const yol = introEl.querySelector(".word .yol");
      const lab = introEl.querySelector(".word .lab");
      const py = E.outQuint(prog(t, 0.95, 0.7));
      const pb = E.outQuint(prog(t, 1.1, 0.7));
      yol.style.opacity = py.toFixed(3);
      yol.style.transform = `translateX(${(1 - py) * -30}px)`;
      lab.style.opacity = pb.toFixed(3);
      lab.style.transform = `translateX(${(1 - pb) * -30}px)`;
      introWords.forEach((s, k) => {
        const p = E.outQuint(prog(t, 1.75 + k * 0.07, 0.6));
        s.style.opacity = p.toFixed(3);
        s.style.transform = `translateY(${(1 - p) * 26}px)`;
        s.style.filter = p < 1 ? `blur(${((1 - p) * 6).toFixed(2)}px)` : "none";
      });
      const chip = introEl.querySelector(".chip");
      const pc = E.outBack(prog(t, 2.6, 0.6));
      chip.style.opacity = clamp(pc).toFixed(3);
      chip.style.transform = `translateX(-50%) scale(${0.85 + 0.15 * pc})`;
    }

    function renderOutro(t) {
      const o = S.outro;
      if (!o || t < o.t0) {
        outroEl.style.display = "none";
        return;
      }
      outroEl.style.display = "block";
      const L = t - o.t0;
      const mark = outroEl.querySelector(".mark");
      const pm = prog(L, 0.6, 0.8);
      mark.style.opacity = clamp(pm * 3).toFixed(3);
      mark.style.transform = `scale(${0.4 + 0.6 * E.outBack(pm)})`;
      outroWords.forEach((s, k) => {
        const p = E.outQuint(prog(L, 0.95 + k * 0.08, 0.7));
        s.style.opacity = p.toFixed(3);
        s.style.transform = `translateY(${(1 - p) * 30}px)`;
      });
      const cta = outroEl.querySelector(".cta");
      const pc = E.outBack(prog(L, 1.6, 0.6));
      cta.style.opacity = clamp(pc * 1.5).toFixed(3);
      const pulse = L > 2.4 ? 1 + 0.025 * Math.sin((L - 2.4) * 4) : 1;
      cta.style.transform = `translateX(-50%) scale(${((0.8 + 0.2 * pc) * pulse).toFixed(4)})`;
      outroChips.forEach((s, k) => {
        const p = E.outQuint(prog(L, 2.1 + k * 0.1, 0.6));
        s.style.opacity = p.toFixed(3);
        s.style.transform = `translateY(${(1 - p) * 20}px)`;
      });
    }

    function renderTiles(t) {
      let o = 0;
      if (S.intro) o = Math.max(o, prog(t, 0, 1.2) * (1 - prog(t, S.intro.dur - 0.9, 0.8)));
      if (S.outro) o = Math.max(o, prog(t, S.outro.t0 + 0.3, 1.2));
      tilesEl.style.opacity = (o * 0.22).toFixed(3);
      tilesEl.style.visibility = o < 0.002 ? "hidden" : "visible";
      if (o < 0.002) return;
      const L = S.outro && t >= S.outro.t0 ? t - S.outro.t0 : t;
      plane.style.transform = `translate(${960 - 1540 - 60 - L * 22}px, ${540 - 750 + L * 6}px) rotateX(38deg) rotateZ(-16deg) translateZ(-420px)`;
    }

    return render;
  }

  window.TourEngine = { create, makeRenderer, E, FULL };
})();
