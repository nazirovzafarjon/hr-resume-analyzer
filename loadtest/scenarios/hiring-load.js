// YolLab load test (k6). Runs against the hermetic stack of
// loadtest/docker-compose.yml: real API, Postgres, Redis and Celery workers;
// mock AI (with a realistic delay) and a mail catcher. See loadtest/README.md.
//
// Scenarios, on one HR account and one vacancy:
//   apply_wave    candidates submit the public form with a CV, ramping to
//                 APPLY_RATE submissions per second, each from its own address
//   hr_cv_batch   meanwhile the HR uploads 20 CVs at once (AI reads each one)
//                 and saves them, emailing every candidate
//   ai_batch      afterwards the HR runs Auto Analyze on AI_BATCH_SIZE
//                 applications and waits until the batch finishes
//   abuse_probe   one address floods the apply form and one email is
//                 brute-forced: both must be refused with 429, never a 5xx
//
// No external modules are imported: the summary is formatted here.

import http from "k6/http";
import exec from "k6/execution";
import { check, fail, sleep } from "k6";
import { Counter, Trend } from "k6/metrics";

const BASE = (__ENV.BASE_URL || "http://edge").replace(/\/$/, "");
const API = `${BASE}/api`;
const MOCK = `${BASE}/__e2e/mock`;
const APPLY_RATE = Number(__ENV.APPLY_RATE || 10);
const AI_BATCH_SIZE = Number(__ENV.AI_BATCH_SIZE || 50);
const CV_BATCH = 20; // what the CRM's bulk upload allows at once
const PUBLIC_SUBMIT_LIMIT = 10; // app/routers/public.py PUBLIC_SUBMITS_PER_CLIENT
const LOGIN_ACCOUNT_LIMIT = 5; // LOGIN_MAX_FAILURES_PER_ACCOUNT default
const PASSWORD = "Load-Test-Passw0rd!";

const RESUME = open("/fixtures/resume.pdf", "b");

const serverErrors = new Counter("server_errors");
const transportErrors = new Counter("transport_errors");
const cvParseMs = new Trend("cv_parse_ms", true);
const aiBatchSeconds = new Trend("ai_batch_seconds");
const aiBatchFailed = new Counter("ai_batch_failed");
const aiBatchItemsPerMinute = new Trend("ai_batch_items_per_minute");

const WAVE_STAGES = [
  { target: APPLY_RATE, duration: "30s" },
  { target: APPLY_RATE, duration: "45s" },
  { target: 0, duration: "15s" },
];

export const options = {
  setupTimeout: "120s",
  teardownTimeout: "30s",
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max"],
  scenarios: {
    apply_wave: {
      executor: "ramping-arrival-rate",
      exec: "applyWave",
      startRate: 1,
      timeUnit: "1s",
      preAllocatedVUs: 40,
      maxVUs: 150,
      stages: WAVE_STAGES,
    },
    hr_cv_batch: {
      executor: "per-vu-iterations",
      exec: "hrCvBatch",
      vus: CV_BATCH,
      iterations: 1,
      startTime: "20s",
      maxDuration: "3m",
    },
    abuse_probe: {
      executor: "per-vu-iterations",
      exec: "abuseProbe",
      vus: 1,
      iterations: 1,
      startTime: "5s",
      maxDuration: "1m",
    },
    ai_batch: {
      executor: "per-vu-iterations",
      exec: "aiBatch",
      vus: 1,
      iterations: 1,
      startTime: "95s", // after the apply wave (90 s)
      maxDuration: "6m",
    },
  },
  thresholds: {
    // Nothing may crash, whatever the load or the abuse.
    server_errors: ["count==0"],
    transport_errors: ["count==0"],
    // Candidates applying: correct and quick.
    "checks{scenario:apply_wave}": ["rate>0.99"],
    "http_req_duration{name:public_submit}": ["p(95)<2000", "p(99)<4000"],
    // HR bulk upload: every CV read and saved; reading includes the AI's delay.
    "checks{scenario:hr_cv_batch}": ["rate==1"],
    cv_parse_ms: ["p(95)<15000"], // a fresh stack (CI) reads its first PDFs cold
    "http_req_duration{name:cv_save}": ["p(95)<2000"],
    // AI batch: every application analysed, in reasonable time.
    "checks{scenario:ai_batch}": ["rate==1"],
    ai_batch_failed: ["count==0"],
    ai_batch_seconds: ["max<240"],
    // Abuse is refused, every time.
    "checks{scenario:abuse_probe}": ["rate==1"],
  },
};

// --- helpers ----------------------------------------------------------------

function track(res) {
  if (res.status === 0) transportErrors.add(1);
  else if (res.status >= 500) serverErrors.add(1);
  return res;
}

function json(res) {
  try {
    return res.json();
  } catch (_) {
    return null;
  }
}

function authHeaders(token, extra = {}) {
  return { Authorization: `Bearer ${token}`, ...extra };
}

/** A distinct private address per number, so per-client limits apply per visitor. */
function addressFor(n) {
  return `10.${(n >> 16) & 255}.${(n >> 8) & 255}.${n & 255}`;
}

function submitApplication(ctx, n, ip) {
  const [nameField, emailField, resumeField] = ctx.fields;
  const values = {
    [nameField.id]: `Load Candidate ${n}`,
    [emailField.id]: `load-${ctx.runId}-${n}@example.com`,
  };
  return track(
    http.post(
      `${API}/public/applications/${ctx.publicToken}/submit`,
      {
        values: JSON.stringify(values),
        [resumeField.id]: http.file(RESUME, "resume.pdf", "application/pdf"),
      },
      { headers: { "X-Forwarded-For": ip }, tags: { name: "public_submit" } },
    ),
  );
}

// --- setup: one verified HR account and one published vacancy ----------------

export function setup() {
  const runId = `${Date.now()}`;
  const email = `load-hr-${runId}@example.com`;

  const register = track(
    http.post(
      `${API}/auth/register`,
      JSON.stringify({ email, full_name: "Load Test Recruiter", password: PASSWORD }),
      { headers: { "Content-Type": "application/json" }, tags: { name: "setup" } },
    ),
  );
  if (register.status !== 201) fail(`register: ${register.status} ${register.body}`);

  let verifyToken = null;
  for (let i = 0; i < 30 && !verifyToken; i++) {
    const mails = json(http.get(`${MOCK}/emails?to=${encodeURIComponent(email)}`, { tags: { name: "setup" } })) || [];
    for (const mail of mails) {
      const match = /verify-email\?token=([^"&<\s]+)/.exec(mail.html || "");
      if (match) verifyToken = decodeURIComponent(match[1]);
    }
    if (!verifyToken) sleep(1);
  }
  if (!verifyToken) fail("no verification email reached the mail catcher");

  const verified = track(
    http.post(`${API}/auth/verify-email`, JSON.stringify({ token: verifyToken, registration_key: (json(register) || {}).registration_key }), {
      headers: { "Content-Type": "application/json" },
      tags: { name: "setup" },
    }),
  );
  const accessToken = (json(verified) || {}).access_token;
  if (!accessToken) fail(`verify-email: ${verified.status} ${verified.body}`);

  const job = track(
    http.post(
      `${API}/jobs`,
      JSON.stringify({
        company_name: "Load Corp",
        position: "Backend Developer",
        description: "Build and maintain REST APIs.",
        required_skills: "Python, FastAPI, PostgreSQL",
        required_experience: "2+ years",
        application_form: {
          fields: [
            { label: "Full name", type: "text", required: true },
            { label: "Email", type: "email", required: true },
            { label: "Resume", type: "file", required: true },
          ],
        },
      }),
      { headers: authHeaders(accessToken, { "Content-Type": "application/json" }), tags: { name: "setup" } },
    ),
  );
  const body = json(job) || {};
  if (job.status !== 201 || !body.application_form) fail(`create job: ${job.status} ${job.body}`);

  return {
    runId,
    accessToken,
    jobId: body.id,
    publicToken: body.application_form.public_token,
    fields: body.application_form.fields.map((f) => ({ id: f.id, type: f.type })),
  };
}

// --- scenarios ----------------------------------------------------------------

export function applyWave(ctx) {
  const n = exec.scenario.iterationInTest + 1;
  const res = submitApplication(ctx, n, addressFor(n));
  check(res, { "application accepted (201)": (r) => r.status === 201 });
}

export function hrCvBatch(ctx) {
  const n = exec.vu.idInTest;
  const started = Date.now();
  const parsed = track(
    http.post(
      `${API}/applications/parse-cv?job_id=${ctx.jobId}`,
      { file: http.file(RESUME, `cv-${n}.pdf`, "application/pdf") },
      { headers: authHeaders(ctx.accessToken), tags: { name: "cv_parse" }, timeout: "60s" },
    ),
  );
  cvParseMs.add(Date.now() - started);
  const draft = json(parsed) || {};
  const read = check(parsed, {
    "CV read (200)": (r) => r.status === 200,
    "AI read the name": () => draft.ai_status === "completed" && Boolean(draft.name),
  });
  if (!read) {
    console.warn(`parse-cv ${parsed.status}: ${String(parsed.body).slice(0, 200)}`);
    return;
  }

  const saved = track(
    http.post(
      `${API}/applications/from-cv`,
      JSON.stringify({
        job_id: ctx.jobId,
        draft_token: draft.draft_token,
        name: draft.name,
        email: `load-${ctx.runId}-hr-${n}@example.com`,
        phone: draft.phone || "",
        years_of_experience: draft.years_of_experience,
        notify_candidate: true,
      }),
      { headers: authHeaders(ctx.accessToken, { "Content-Type": "application/json" }), tags: { name: "cv_save" } },
    ),
  );
  check(saved, { "CV saved (201)": (r) => r.status === 201 });
  if (saved.status !== 201) console.warn(`from-cv ${saved.status}: ${String(saved.body).slice(0, 200)}`);
}

export function abuseProbe(ctx) {
  // Addresses of their own per run (benchmark range 198.18.0.0/15), so a
  // rerun on the same stack is not still inside the last run's limit window.
  const net = `198.18.${(Number(ctx.runId) % 250) + 1}`;

  // One address: the first PUBLIC_SUBMIT_LIMIT are accepted, then 429.
  const statuses = [];
  let retryAfter = null;
  for (let i = 0; i < PUBLIC_SUBMIT_LIMIT + 3; i++) {
    const res = submitApplication(ctx, 900000 + i, `${net}.77`);
    statuses.push(res.status);
    if (res.status === 429) retryAfter = res.headers["Retry-After"];
  }
  check(statuses, {
    "flooding address: first submissions accepted": (s) =>
      s.slice(0, PUBLIC_SUBMIT_LIMIT).every((code) => code === 201),
    "flooding address: then 429": (s) => s.slice(PUBLIC_SUBMIT_LIMIT).every((code) => code === 429),
    "429 carries Retry-After": () => Number(retryAfter) >= 1,
  });

  // Password guessing on one email: 401 until the account limit, then 429.
  const victim = `nobody-${ctx.runId}@example.com`;
  const logins = [];
  for (let i = 0; i < LOGIN_ACCOUNT_LIMIT + 2; i++) {
    const res = track(
      http.post(`${API}/auth/login`, JSON.stringify({ email: victim, password: `wrong-${i}-Passw0rd` }), {
        headers: { "Content-Type": "application/json", "X-Forwarded-For": `${net}.88` },
        tags: { name: "login_probe" },
      }),
    );
    logins.push(res.status);
  }
  check(logins, {
    "wrong passwords: 401 first": (s) => s.slice(0, LOGIN_ACCOUNT_LIMIT).every((code) => code === 401),
    "wrong passwords: then 429": (s) => s.slice(LOGIN_ACCOUNT_LIMIT).every((code) => code === 429),
  });
}

export function aiBatch(ctx) {
  const headers = authHeaders(ctx.accessToken, { "Content-Type": "application/json" });
  const started = Date.now();
  const start = track(
    http.post(
      `${API}/applications/auto-analyze`,
      JSON.stringify({ count: AI_BATCH_SIZE, order: "oldest", job_id: ctx.jobId }),
      { headers, tags: { name: "ai_batch_start" } },
    ),
  );
  const batch = json(start) || {};
  if (!check(start, { "batch started (201)": (r) => r.status === 201 })) {
    console.warn(`auto-analyze ${start.status}: ${String(start.body).slice(0, 200)}`);
    return;
  }

  let progress = {};
  const deadline = Date.now() + 300 * 1000;
  while (Date.now() < deadline) {
    sleep(2);
    progress =
      json(
        track(
          http.get(`${API}/applications/auto-analyze/${batch.batch_id}`, {
            headers,
            tags: { name: "ai_batch_poll" },
          }),
        ),
      ) || {};
    if (["completed", "failed", "cancelled"].includes(progress.status)) break;
  }
  const seconds = (Date.now() - started) / 1000;
  aiBatchSeconds.add(seconds);
  aiBatchFailed.add(progress.failed || 0);
  if (progress.processed) aiBatchItemsPerMinute.add((progress.processed / seconds) * 60);
  console.log(
    `ai_batch: ${progress.status} ${progress.successful}/${progress.total} ok, ` +
      `${progress.failed} failed, ${progress.skipped} skipped in ${seconds.toFixed(1)} s`,
  );
  check(progress, {
    "batch completed": (p) => p.status === "completed",
    "every selected application analysed": (p) =>
      p.total === batch.selected_count && p.successful === p.total && p.failed === 0,
  });
}

export function teardown() {
  const stats = json(http.get(`${MOCK}/stats`, { tags: { name: "teardown" } }));
  console.log(`mock provider saw: ${JSON.stringify(stats)}`);
}

// --- summary ------------------------------------------------------------------

function fmt(value, unit) {
  if (value === undefined || value === null) return "-";
  if (unit === "ms") return value >= 1000 ? `${(value / 1000).toFixed(2)}s` : `${value.toFixed(0)}ms`;
  return Number.isInteger(value) ? `${value}` : value.toFixed(2);
}

export function handleSummary(data) {
  const rows = [
    ["public_submit", "http_req_duration{name:public_submit}", "ms"],
    ["cv_parse (incl. AI)", "cv_parse_ms", "ms"],
    ["cv_save", "http_req_duration{name:cv_save}", "ms"],
    ["ai_batch seconds", "ai_batch_seconds", ""],
    ["ai_batch items/min", "ai_batch_items_per_minute", ""],
  ];
  const lines = ["", "YolLab load test", "================"];
  for (const [label, key, unit] of rows) {
    const m = data.metrics[key];
    if (!m) continue;
    const v = m.values;
    lines.push(
      `${label.padEnd(22)} med ${fmt(v.med, unit).padStart(7)}  p95 ${fmt(v["p(95)"], unit).padStart(7)}` +
        `  p99 ${fmt(v["p(99)"], unit).padStart(7)}  max ${fmt(v.max, unit).padStart(7)}`,
    );
  }
  const reqs = data.metrics.http_reqs ? data.metrics.http_reqs.values : {};
  lines.push(`requests ${fmt(reqs.count)} (${fmt(reqs.rate)}/s)`);
  lines.push("", "Thresholds:");
  let failed = 0;
  for (const [key, metric] of Object.entries(data.metrics)) {
    for (const [rule, result] of Object.entries(metric.thresholds || {})) {
      if (!result.ok) failed++;
      lines.push(`  ${result.ok ? "PASS" : "FAIL"}  ${key}: ${rule}`);
    }
  }
  lines.push("", failed ? `${failed} threshold(s) FAILED` : "All thresholds passed", "");
  return {
    stdout: lines.join("\n"),
    "/results/summary.json": JSON.stringify(data, null, 2),
    "/results/summary.txt": lines.join("\n"),
  };
}
