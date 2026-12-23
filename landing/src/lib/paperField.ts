/**
 * The hero scene: a storm of resume sheets that scrolling puts in order.
 *
 * `progress` runs 0 → 2: sheets drift freely (0), line up into a wall that a
 * scan line reads (1), then the best matches step forward and turn over to
 * show their score while the rest fall away (2). Plain WebGL2 with one
 * instanced draw call, so it costs no dependency and no per-sheet JavaScript.
 */

/** Sample scores on the back of the sheets that step forward, best first. */
const SCORES = [92, 87, 81, 74, 68];

// Atlas: 5 × 2 cells. Row 0: four resume fronts and a blank back; row 1: score backs.
const COLS = 5;
const ROWS = 2;
const CELL_W = 400;
const CELL_H = 520;
const BLANK_CELL = 4;

const INK = "#1c1917";
const PAPER = "#fbfaf8";
const LINE = "#cfccc7";
const ORANGE = "#f97316";

// Same geometry as BrandMark.tsx.
const MARK =
  "M18 10H41L50 19V50C50 52.21 48.21 54 46 54H18C15.79 54 14 52.21 14 50V14C14 11.79 15.79 10 18 10ZM19 21H28L32 29L36 21H45L36.5 38V49H27.5V38Z";

const VERTEX = `#version 300 es
precision highp float;
layout(location=0) in vec2 aPos;     // -.5 … .5
layout(location=1) in vec4 aSeed;    // random 0 … 1
layout(location=2) in vec4 aCell;    // wall x, wall y, front cell, rank (-1 = not shortlisted)
uniform float uP, uT, uAspect, uScale;
uniform vec2 uShift, uMouse;
out vec2 vUv;
out float vLight, vFog, vGlow;
flat out float vFront, vBack;

mat3 rot(vec3 a) {
  vec3 s = sin(a), c = cos(a);
  return mat3(c.z, s.z, 0., -s.z, c.z, 0., 0., 0., 1.)
       * mat3(c.y, 0., -s.y, 0., 1., 0., s.y, 0., c.y)
       * mat3(1., 0., 0., 0., c.x, s.x, 0., -s.x, c.x);
}
float ease(float x) { x = clamp(x, 0., 1.); return x * x * (3. - 2. * x); }

void main() {
  float rank = aCell.w;
  bool top = rank >= 0.;
  float b = ease(uP * 1.7 - aSeed.w * .7);
  float c = ease((uP - 1.05) * 1.7 - (top ? rank * .13 : aSeed.w * .5));

  // Storm
  float ang = aSeed.x * 6.283 + uT * (.05 + .07 * aSeed.y);
  float r = 1. + 3.7 * sqrt(aSeed.z);
  vec3 pa = vec3(cos(ang) * r * 1.1, (aSeed.w - .5) * 7.6 + sin(uT * .45 + aSeed.x * 20.) * .22, sin(ang) * r * .95 - 1.2);
  vec3 ra = vec3(sin(uT * .31 + aSeed.x * 21.) * .9, (aSeed.y - .5) * 5. + sin(uT * .23 + aSeed.z * 17.) * .7, (aSeed.z - .5) * 2.4 + sin(uT * .19 + aSeed.w * 9.) * .3);

  // Wall
  vec3 pb = vec3(aCell.xy * vec2(.74, .95), -aCell.x * .12);
  vec3 rb = vec3(0., -.16, 0.);
  float scanX = mix(-5.5, 6., clamp((uP - .55) / .75, 0., 1.));
  float near = exp(-abs(pb.x - scanX) * 2.6) * b * (1. - c) * step(.56, uP) * step(uP, 1.29);
  pb.z += near * .3;

  // Shortlist: turned over, scores towards the reader; everything else drops.
  vec3 pc, rc;
  if (top) {
    pc = vec3(-.95 + rank * .5, -.95 + rank * .76, 1.9 - rank * 1.05);
    pc.y += sin(uT * .8 + rank) * .035;
    rc = vec3(.02, 3.14159 - .3, .035 - rank * .015);
  } else {
    pc = pb + vec3((aSeed.x - .5) * 2., -7. - aSeed.y * 4., -2. - aSeed.z * 3.);
    rc = vec3(aSeed.x * 3., aSeed.y * 3., aSeed.z * 2.);
  }

  vec3 pos = mix(mix(pa, pb, b), pc, c);
  pos.z += sin(b * 3.14159) * (aSeed.y - .3) * 1.6 + (top ? sin(c * 3.14159) * .8 : 0.);
  vec3 a = mix(mix(ra, rb, b), rc, c);

  // The pointer pushes loose sheets aside and lifts sheets on the wall.
  vec2 d = pos.xy + uShift - uMouse;
  float m = exp(-dot(d, d) * .9) * (1. - c);
  pos.xy += normalize(d + .001) * m * (1. - b) * .8;
  pos.z += m * (.5 + b * .6);
  a += vec3(-d.y, d.x, 0.) * m * .7;

  float size = mix(mix(.62 + aSeed.y * .3, .62, b), top ? 1.95 : .6, c);
  vec3 p = vec3(aPos * vec2(1., 1.3), 0.);
  float curl = (.34 + .3 * sin(uT * .9 + aSeed.x * 30.)) * (1. - b) + .1 * c;
  p.z = curl * p.x * p.x * 1.8 + curl * .35 * p.y * p.x;
  vec3 n = normalize(vec3(-curl * (3.6 * p.x + .35 * p.y), -curl * .35 * p.x, 1.));

  mat3 R = rot(a);
  vec3 world = (R * p * size + pos) * uScale + vec3(uShift, 0.);
  n = R * n;

  float viewZ = 10. - world.z;
  const float f = 3.1716; // 1 / tan(35deg / 2)
  gl_Position = vec4(world.x * f / uAspect, world.y * f, (viewZ * 1.0202 - 2.0202), viewZ);

  vUv = vec2(aPos.x + .5, .5 - aPos.y);
  vLight = .8 + .24 * abs(dot(n, normalize(vec3(.35, .6, .75))));
  vFog = max(clamp((-pos.z - .4) / 5.5, 0., .88) * (1. - b), top ? 0. : c);
  vGlow = near;
  vFront = aCell.z;
  vBack = top && uP > .9 ? ${COLS}. + rank : ${BLANK_CELL}.;
}`;

const FRAGMENT = `#version 300 es
precision highp float;
in vec2 vUv;
in float vLight, vFog, vGlow;
flat in float vFront, vBack;
uniform sampler2D uAtlas;
uniform vec3 uBg;
uniform vec4 uFade; // axis.xy, from, to (in clip space): keeps sheets out from behind the copy
uniform vec2 uRes;
out vec4 color;
void main() {
  vec2 uv = vUv;
  float cell = vFront;
  if (!gl_FrontFacing) { uv.x = 1. - uv.x; cell = vBack; }
  // Folded corner, on the same physical corner from both sides.
  if (vUv.x - vUv.y * 1.3 > .84) discard;
  vec2 at = (vec2(mod(cell, ${COLS}.), floor(cell / ${COLS}.)) + clamp(uv, .004, .996)) / vec2(${COLS}., ${ROWS}.);
  vec3 paper = textureGrad(uAtlas, at, dFdx(vUv) / vec2(${COLS}., ${ROWS}.), dFdy(vUv) / vec2(${COLS}., ${ROWS}.)).rgb * vLight;
  paper = mix(paper, vec3(.976, .451, .086), vGlow * .62);
  vec2 ndc = gl_FragCoord.xy / uRes * 2. - 1.;
  float clear = 1. - smoothstep(uFade.z, uFade.w, dot(ndc, uFade.xy));
  clear = max(clear, smoothstep(.7, .95, ndc.y)); // navbar
  color = vec4(mix(paper, uBg, max(vFog, clear)), 1.);
}`;

function drawAtlas(): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = CELL_W * COLS;
  canvas.height = CELL_H * ROWS;
  const g = canvas.getContext("2d")!;
  g.fillStyle = PAPER;
  g.fillRect(0, 0, canvas.width, canvas.height);

  const bar = (x: number, y: number, w: number, h = 9, fill = LINE) => {
    g.fillStyle = fill;
    g.beginPath();
    g.roundRect(x, y, w, h, h / 2);
    g.fill();
  };
  const fold = (x: number, y: number, mirrored: boolean) => {
    g.fillStyle = "#dedad4";
    g.beginPath();
    // Matches the `discard` line of the fragment shader.
    if (mirrored) g.moveTo(x + CELL_W * 0.16, y), g.lineTo(x + CELL_W * 0.16, y + CELL_H * 0.123), g.lineTo(x, y + CELL_H * 0.123);
    else g.moveTo(x + CELL_W * 0.84, y), g.lineTo(x + CELL_W * 0.84, y + CELL_H * 0.123), g.lineTo(x + CELL_W, y + CELL_H * 0.123);
    g.fill();
  };

  for (let v = 0; v < 4; v++) {
    const x = v * CELL_W;
    // Four layouts, so a wall of resumes does not read as one repeated stamp.
    const side = v % 2 === 1;
    g.fillStyle = ["#d8d3cc", "#c9c4bc", "#e2ddd6", "#cfcac3"][v];
    g.beginPath();
    if (v === 2) g.roundRect(x + 36, 38, 74, 74, 10);
    else g.arc(x + 73, 75, 37, 0, Math.PI * 2);
    g.fill();
    bar(x + 130, 52, 150, 17, INK);
    bar(x + 130, 84, 100, 10, v === 0 ? ORANGE : "#8d8881");
    for (let block = 0; block < 3; block++) {
      const y = 150 + block * 120;
      const left = side ? x + 140 : x + 36;
      const width = side ? 224 : 328;
      if (side) for (let i = 0; i < 4; i++) bar(x + 36, y + i * 22, 76 - ((i * 17 + block * 9) % 30), 8);
      bar(left, y, 96, 12, "#57534e");
      for (let i = 0; i < 4; i++) bar(left, y + 28 + i * 20, width - ((i * 47 + block * 31 + v * 23) % 110));
    }
    fold(x, 0, false);
  }

  fold(BLANK_CELL * CELL_W, 0, true);

  const mark = new Path2D(MARK);
  SCORES.forEach((score, i) => {
    const x = i * CELL_W;
    const y = CELL_H;
    fold(x, y, true);
    g.save();
    g.translate(x + 286, y + 410);
    g.scale(1.35, 1.35);
    g.fillStyle = ORANGE;
    g.fill(mark, "evenodd");
    g.restore();
    g.fillStyle = INK;
    g.font = '600 112px "Geologica Variable", system-ui, sans-serif';
    g.textBaseline = "alphabetic";
    g.fillText(String(score), x + 82, y + 118);
    const width = g.measureText(String(score)).width;
    g.fillStyle = ORANGE;
    g.font = '600 52px "Geologica Variable", system-ui, sans-serif';
    g.fillText("%", x + 90 + width, y + 118);
    bar(x + 36, y + 168, 328, 14, "#e7e3dd");
    bar(x + 36, y + 168, 3.28 * score, 14, ORANGE);
    for (let row = 0; row < 4; row++) {
      const hit = row < Math.round(score / 25);
      bar(x + 36, y + 226 + row * 44, 20, 20, hit ? ORANGE : "#dcd8d2");
      bar(x + 72, y + 231 + row * 44, 250 - row * 38, 11, hit ? "#57534e" : LINE);
    }
  });
  return canvas;
}

/** Deterministic PRNG: the same storm on every visit, so it can be art-directed. */
function mulberry32(seed: number) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Starts the scene on `canvas`; `getProgress` is read every frame. Returns a
 * cleanup function, or null where WebGL2 is missing (the copy stands alone).
 * On narrow screens sheets stay below `copy`, whose height varies by language.
 * With `still` it draws the ordered end state and never animates.
 */
export function startPaperField(
  canvas: HTMLCanvasElement,
  copy: HTMLElement,
  getProgress: () => number,
  still: boolean,
): (() => void) | null {
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, powerPreference: "low-power" });
  if (!gl) return null;

  const compile = (type: number, source: string) => {
    const shader = gl.createShader(type)!;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    return shader;
  };
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, VERTEX));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAGMENT));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.warn("Hero scene disabled:", gl.getProgramInfoLog(program));
    return null;
  }
  gl.useProgram(program);

  // One sheet, subdivided enough to curl.
  const NX = 6;
  const NY = 5;
  const quad: number[] = [];
  for (let j = 0; j < NY; j++)
    for (let i = 0; i < NX; i++) {
      const [x0, x1, y0, y1] = [i / NX - 0.5, (i + 1) / NX - 0.5, j / NY - 0.5, (j + 1) / NY - 0.5];
      quad.push(x0, y0, x1, y0, x1, y1, x0, y0, x1, y1, x0, y1);
    }

  // The wall; the shortlisted sheets start from cells the reader can see.
  const wallCols = 17;
  const wallRows = 13;
  const shortlisted = ["9,6", "7,4", "11,8", "6,8", "12,5"];
  const random = mulberry32(7);
  const sheets: number[] = [];
  for (let row = 0; row < wallRows; row++)
    for (let col = 0; col < wallCols; col++)
      sheets.push(
        random(), random(), random(), random(),
        col - (wallCols - 1) / 2, row - (wallRows - 1) / 2, Math.floor(random() * 4), shortlisted.indexOf(`${col},${row}`),
      );
  const count = sheets.length / 8;

  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(quad), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(sheets), gl.STATIC_DRAW);
  for (const index of [1, 2]) {
    gl.enableVertexAttribArray(index);
    gl.vertexAttribPointer(index, 4, gl.FLOAT, false, 32, (index - 1) * 16);
    gl.vertexAttribDivisor(index, 1);
  }

  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  const anisotropy = gl.getExtension("EXT_texture_filter_anisotropic");
  if (anisotropy) gl.texParameterf(gl.TEXTURE_2D, anisotropy.TEXTURE_MAX_ANISOTROPY_EXT, 8);
  const upload = () => {
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, drawAtlas());
    gl.generateMipmap(gl.TEXTURE_2D);
  };
  upload();
  gl.enable(gl.DEPTH_TEST);

  const names = ["uP", "uT", "uAspect", "uScale", "uShift", "uMouse", "uBg", "uFade", "uRes"] as const;
  const u = Object.fromEntries(names.map((name) => [name, gl.getUniformLocation(program, name)])) as Record<
    (typeof names)[number],
    WebGLUniformLocation | null
  >;

  let frame = 0;
  let last = 0;
  let time = 0;
  let progress = still ? 2 : getProgress();
  let visible = true;
  let halfWidth = 1;
  const mouse = { x: 99, y: 99, tx: 99, ty: 99 };

  /** Narrow screens: where the intro copy ends (0 = middle, 1 = bottom); null when wide. */
  let introEdge: number | null = null;

  const draw = (now = 0) => {
    const dt = Math.min(now - last, 50) / 1000;
    last = now;
    if (!still) {
      time += dt;
      progress += (getProgress() - progress) * (1 - Math.exp(-dt * 9));
      mouse.x += (mouse.tx - mouse.x) * (1 - Math.exp(-dt * 8));
      mouse.y += (mouse.ty - mouse.y) * (1 - Math.exp(-dt * 8));
    }
    if (introEdge !== null) {
      // The later steps are shorter: give the sheets their room back as the intro fades.
      const edge = introEdge + (Math.min(introEdge, 0.5) - introEdge) * Math.min(1, progress / 0.32);
      gl.uniform4f(u.uFade, 0, -1, edge, edge + 0.25);
    }
    gl.uniform1f(u.uP, progress);
    gl.uniform1f(u.uT, time);
    gl.uniform2f(u.uMouse, mouse.x, mouse.y);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.drawArraysInstanced(gl.TRIANGLES, 0, quad.length / 2, count);
    frame = !still && visible ? requestAnimationFrame(draw) : 0;
  };
  const wake = () => {
    if (frame) return;
    last = performance.now();
    frame = requestAnimationFrame(draw);
  };

  const readTheme = () => {
    const [r, g, b] = (getComputedStyle(canvas).backgroundColor.match(/[\d.]+/g) ?? ["0", "0", "0"]).map(Number);
    gl.uniform3f(u.uBg, r / 255, g / 255, b / 255);
    gl.clearColor(r / 255, g / 255, b / 255, 1);
    wake();
  };
  const resize = () => {
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!w || !h) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.75);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.uniform2f(u.uRes, canvas.width, canvas.height);
    const aspect = w / h;
    halfWidth = 3.153 * aspect;
    gl.uniform1f(u.uAspect, aspect);
    // Copy on the left and sheets on the right; on narrow screens copy above, sheets below.
    // Asks the same media query as styles/story.css: `w` leaves out the scrollbar.
    if (window.matchMedia("(min-width: 1024px)").matches) {
      introEdge = null;
      gl.uniform2f(u.uShift, halfWidth * 0.46, 0);
      gl.uniform1f(u.uScale, Math.min(1, aspect / 1.55));
      gl.uniform4f(u.uFade, 1, 0, -0.22, 0.16);
    } else {
      gl.uniform1f(u.uScale, 0.62);
      // With `still` the canvas is a block of its own above the copy.
      introEdge = still ? -1.4 : ((copy.offsetTop + copy.offsetHeight) / h) * 2 - 1;
      gl.uniform2f(u.uShift, 0, still ? -0.4 : -2);
    }
    wake();
  };
  const onPointer = (event: PointerEvent) => {
    if (event.pointerType !== "mouse") return;
    const rect = canvas.getBoundingClientRect();
    mouse.tx = (((event.clientX - rect.left) / rect.width) * 2 - 1) * halfWidth;
    mouse.ty = -(((event.clientY - rect.top) / rect.height) * 2 - 1) * 3.153;
    if (mouse.x > 90) [mouse.x, mouse.y] = [mouse.tx, mouse.ty];
  };

  const sizes = new ResizeObserver(resize);
  sizes.observe(canvas);
  sizes.observe(copy);
  const onScreen = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible) wake();
  });
  onScreen.observe(canvas);
  const theme = new MutationObserver(readTheme);
  theme.observe(document.documentElement, { attributeFilter: ["data-theme"] });
  if (!still) window.addEventListener("pointermove", onPointer, { passive: true });
  const onLost = () => cancelAnimationFrame(frame);
  canvas.addEventListener("webglcontextlost", onLost);

  let disposed = false;
  void document.fonts.load('600 112px "Geologica Variable"', "0123456789%").then(() => {
    if (disposed) return;
    upload();
    wake();
  });
  resize();
  readTheme();

  return () => {
    disposed = true;
    cancelAnimationFrame(frame);
    sizes.disconnect();
    onScreen.disconnect();
    theme.disconnect();
    window.removeEventListener("pointermove", onPointer);
    canvas.removeEventListener("webglcontextlost", onLost);
  };
}
