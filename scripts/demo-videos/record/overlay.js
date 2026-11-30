// In-page overlay for the demo recordings: a visible cursor with click
// ripples, a caption bar, a spotlight around the element being explained and
// full-screen title / end cards. Injected with addInitScript, so it survives
// reloads; everything is pointer-events: none and never blocks the app.
(() => {
  if (window.__demo) return;
  const BRAND = "#f97316";
  const MARK =
    '<svg viewBox="0 0 64 64" width="ICON" height="ICON"><rect width="64" height="64" rx="14" fill="#f97316"/>' +
    '<g transform="translate(6.4 6.4) scale(0.8)"><path fill="#fff" fill-rule="evenodd" d="M18 10H41L50 19V50C50 52.21 48.21 54 46 54H18C15.79 54 14 52.21 14 50V14C14 11.79 15.79 10 18 10ZM19 21H28L32 29L36 21H45L36.5 38V49H27.5V38Z"/>' +
    '<path fill="#fed7aa" d="M41 10V19H50Z"/></g></svg>';

  const css = `
  #demo-layer, #demo-layer * { box-sizing: border-box; font-family: "Inter", "Segoe UI", system-ui, sans-serif; }
  #demo-layer { position: fixed; inset: 0; z-index: 2147483000; pointer-events: none; }
  #demo-cursor { position: absolute; left: 0; top: 0; width: 26px; height: 26px; transform: translate(-200px,-200px);
    transition: transform 0ms; filter: drop-shadow(0 2px 4px rgba(0,0,0,.45)); z-index: 5; }
  .demo-ripple { position: absolute; width: 44px; height: 44px; margin: -22px 0 0 -22px; border-radius: 50%;
    border: 3px solid ${BRAND}; background: rgba(249,115,22,.25); animation: demo-ripple .6s ease-out forwards; z-index: 4; }
  @keyframes demo-ripple { from { transform: scale(.3); opacity: 1 } to { transform: scale(1.5); opacity: 0 } }
  #demo-spot { position: absolute; border-radius: 14px; opacity: 0; z-index: 2;
    box-shadow: 0 0 0 3px ${BRAND}, 0 0 0 9999px rgba(3,6,12,.55), 0 0 32px 6px rgba(249,115,22,.55);
    transition: all .55s cubic-bezier(.2,.8,.2,1), opacity .35s ease; }
  #demo-caption { position: absolute; left: 50%; bottom: 34px; transform: translate(-50%, 16px); opacity: 0;
    max-width: 980px; min-width: 420px; display: flex; gap: 16px; align-items: center; z-index: 6;
    padding: 16px 26px 16px 18px; border-radius: 18px; color: #fff;
    background: rgba(12,14,20,.86); backdrop-filter: blur(10px);
    border: 1px solid rgba(255,255,255,.12); box-shadow: 0 18px 50px rgba(0,0,0,.45);
    transition: opacity .35s ease, transform .35s ease; }
  #demo-caption.on { opacity: 1; transform: translate(-50%, 0); }
  #demo-caption .num { flex: none; width: 36px; height: 36px; border-radius: 11px; background: ${BRAND};
    display: grid; place-items: center; font-weight: 800; font-size: 17px; color: #fff; }
  #demo-caption .txt { font-size: 21px; line-height: 1.38; font-weight: 600; letter-spacing: -.005em; }
  #demo-caption .txt b { color: #fdba74; font-weight: 700; }
  #demo-card { position: absolute; inset: 0; display: grid; place-items: center; z-index: 10; opacity: 0;
    background: radial-gradient(1200px 600px at 50% 40%, #1f1308 0%, #0b0d12 62%); transition: opacity .6s ease; }
  #demo-card.on { opacity: 1; }
  #demo-card .inner { text-align: center; color: #fff; transform: translateY(14px); transition: transform .8s cubic-bezier(.2,.8,.2,1); }
  #demo-card.on .inner { transform: translateY(0); }
  #demo-card .brand { display: inline-flex; gap: 14px; align-items: center; font-size: 30px; font-weight: 800; margin-bottom: 34px; }
  #demo-card .brand span b { color: ${BRAND}; }
  #demo-card .kicker { display: inline-block; font-size: 17px; font-weight: 700; color: #fdba74; letter-spacing: .14em;
    text-transform: uppercase; margin-bottom: 14px; }
  #demo-card h1 { font-size: 60px; line-height: 1.08; margin: 0 0 18px; font-weight: 800; letter-spacing: -.02em; }
  #demo-card p { font-size: 25px; line-height: 1.45; margin: 0 auto; max-width: 860px; color: rgba(255,255,255,.78); }
  #demo-card .cta { margin-top: 34px; display: inline-block; padding: 15px 30px; border-radius: 14px;
    background: ${BRAND}; font-size: 22px; font-weight: 700; }
  #demo-card .points { margin: 30px auto 0; display: flex; gap: 14px; justify-content: center; flex-wrap: wrap; max-width: 980px; }
  #demo-card .points span { padding: 10px 18px; border-radius: 999px; font-size: 18px; font-weight: 600;
    background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.14); }
  `;

  function ensure() {
    if (document.getElementById("demo-layer")) return;
    const style = document.createElement("style");
    style.textContent = css;
    document.head.appendChild(style);
    const layer = document.createElement("div");
    layer.id = "demo-layer";
    layer.innerHTML =
      '<div id="demo-spot"></div>' +
      '<div id="demo-caption"><div class="num"></div><div class="txt"></div></div>' +
      '<div id="demo-card"><div class="inner"></div></div>' +
      '<svg id="demo-cursor" viewBox="0 0 24 24"><path d="M4 2.5l15.5 9.2-6.9 1.5 3.9 7.1-2.9 1.6-3.9-7.2-5 4.9z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
    document.body.appendChild(layer);
  }

  const state = { x: -200, y: -200 };
  const $ = (id) => { ensure(); return document.getElementById(id); };

  window.__demo = {
    ensure,
    cursorTo(x, y, ms) {
      const c = $("demo-cursor");
      c.style.transition = `transform ${ms}ms cubic-bezier(.45,.05,.25,1)`;
      c.style.transform = `translate(${x - 4}px, ${y - 3}px)`;
      state.x = x; state.y = y;
    },
    cursorJump(x, y) {
      const c = $("demo-cursor");
      c.style.transition = "transform 0ms";
      c.style.transform = `translate(${x - 4}px, ${y - 3}px)`;
      state.x = x; state.y = y;
    },
    ripple() {
      ensure();
      const r = document.createElement("div");
      r.className = "demo-ripple";
      r.style.left = state.x + "px";
      r.style.top = state.y + "px";
      document.getElementById("demo-layer").appendChild(r);
      setTimeout(() => r.remove(), 700);
    },
    caption(num, html) {
      const box = $("demo-caption");
      const show = () => {
        box.querySelector(".num").textContent = num;
        box.querySelector(".num").style.display = num ? "grid" : "none";
        box.querySelector(".txt").innerHTML = html;
        box.classList.add("on");
      };
      if (box.classList.contains("on")) {
        box.classList.remove("on");
        setTimeout(show, 260);
      } else show();
    },
    hideCaption() { $("demo-caption").classList.remove("on"); },
    spot(rect, pad = 8) {
      const s = $("demo-spot");
      if (!rect) { s.style.opacity = "0"; return; }
      s.style.left = rect.x - pad + "px";
      s.style.top = rect.y - pad + "px";
      s.style.width = rect.width + pad * 2 + "px";
      s.style.height = rect.height + pad * 2 + "px";
      s.style.opacity = "1";
    },
    card(html) {
      const card = $("demo-card");
      if (!html) { card.classList.remove("on"); return; }
      card.querySelector(".inner").innerHTML = html.replaceAll("{MARK}", MARK.replaceAll("ICON", "54"));
      card.classList.add("on");
    },
    cardInstant(html) {
      const card = $("demo-card");
      card.style.transition = "none";
      this.card(html);
      void card.offsetWidth;
      card.style.transition = "";
    },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ensure);
  else ensure();
})();
