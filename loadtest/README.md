# Load test (k6)

How YolLab behaves when many candidates apply at once, an HR user uploads a
batch of CVs, and the AI works through a large Auto Analyze batch, all at the
same time. It also checks that abuse (one address flooding the apply form,
password guessing) is refused with `429` and never turns into a `5xx`.

It runs on the hermetic E2E stack (`e2e/docker-compose.yml`) with
`loadtest/docker-compose.yml` on top:

- the real API, Postgres, Redis and **production-split Celery workers**
  (`worker-ai -c 2`, `worker-batch -c 4`, as in `docker-compose.prod.yml`);
- the mock AI (`e2e/mock-services`) with a **1.5 s delay** per answer, like a
  real model, and the mock mail catcher;
- no outside DNS for the backend: no real AI provider or email service is
  called, and nothing costs money;
- its own Compose project (`yollab-load`) and port (`127.0.0.1:8096`), so it
  runs next to the dev and E2E stacks.

## Run it

```bash
docker compose -f e2e/docker-compose.yml -f loadtest/docker-compose.yml up -d --build --wait
docker compose -f e2e/docker-compose.yml -f loadtest/docker-compose.yml --profile load run --rm k6
docker compose -f e2e/docker-compose.yml -f loadtest/docker-compose.yml --profile load down -v
```

k6 exits non-zero when a threshold fails. The summary is printed and written
to `loadtest/results/summary.txt` and `summary.json` (git-ignored). On Linux the
results folder must be writable by the k6 image's user: `chmod 0777 loadtest/results`.

Knobs (environment variables for `docker compose`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `LOAD_APPLY_RATE` | `10` | Peak public applications per second |
| `LOAD_AI_BATCH_SIZE` | `50` | Applications in the Auto Analyze batch |
| `LOAD_AI_LATENCY_MS` | `1500` | Mock AI delay per answer |
| `LOAD_WEB_CONCURRENCY` | `2` | API worker processes (as in production) |
| `LOAD_PORT` | `8096` | Host port of the stack's edge |

CI: `.github/workflows/load.yml` runs it weekly, by hand (with the two first
knobs as inputs), and on pull requests that change the load test. It is not a
required check, because shared runners are noisy.

## Scenarios

All on one HR account and one vacancy, created in `setup()` through the API
(sign-up, email link from the mail catcher, vacancy with a public form).

| Scenario | When | What |
| --- | --- | --- |
| `apply_wave` | 0–90 s | Public form submissions with a PDF CV, ramping to `LOAD_APPLY_RATE`/s and holding 45 s (about 675 applications). Each comes from its own address. |
| `hr_cv_batch` | from 20 s | 20 parallel CV uploads by the HR (`parse-cv`: PDF read + AI reads name and experience), then 20 saves that email each candidate. |
| `abuse_probe` | from 5 s | One address submits 13 times: 10 × `201`, then `429` with `Retry-After`. Seven wrong passwords for one email: 5 × `401`, then `429`. |
| `ai_batch` | from 95 s | Auto Analyze on `LOAD_AI_BATCH_SIZE` applications, polled until the batch finishes. |

Each simulated visitor sends its own `X-Forwarded-For`, which the test edge
(`loadtest/edge.conf`) passes on and the API trusts. **This is test-only**:
the production and demo edges overwrite the header, so clients cannot choose
their address there.

## Thresholds

| Metric | Threshold |
| --- | --- |
| `server_errors` (any `5xx`) / `transport_errors` | `0` |
| `checks{scenario:apply_wave}` | `> 99 %` |
| public submit duration | p95 `< 2 s`, p99 `< 4 s` |
| `checks{scenario:hr_cv_batch}` | `100 %` |
| `cv_parse_ms` (includes the 1.5 s AI delay) | p95 `< 15 s` (a fresh stack reads its first PDFs cold) |
| CV save duration | p95 `< 2 s` |
| `ai_batch_failed` / `checks{scenario:ai_batch}` | `0` / `100 %` |
| `ai_batch_seconds` | `< 240 s` |
| `checks{scenario:abuse_probe}` | `100 %` |

## Baseline

Measured 2026-12-12 on a developer laptop (Docker Desktop, WSL2, 8 GB for
Docker). First with a single API process, as production ran until then:

| | Default (10/s, batch 50) | 3 × load (30/s, batch 100) |
| --- | --- | --- |
| Public applications accepted | 100 % (~675) | 100 % (~2000) |
| Public submit p95 / p99 | 45 ms / 79 ms | 3.2 s / 3.8 s |
| 20 parallel CV reads p95 (incl. 1.5 s AI) | 5.9 s | 8.2 s |
| CV save p95 | 156 ms | 2.5 s |
| AI batch | 50 / 50 in 28 s (~106 / min) | 100 / 100 in 52 s (~115 / min) |
| `5xx` / connection errors | 0 / 0 | 0 / 0 |

With encrypted file storage (PR #162) the warm numbers are the same (public
submit p95 73 ms, CV reads p95 6.5 s). The first run on a freshly built stack
is slower, because its first PDFs are read cold: CV reads p95 10.7 s, public
submit p95 311 ms. CI always runs on a fresh stack, hence the 15 s threshold.

The 3 × run is past the single API process's capacity: requests queue (higher
latency) but nothing fails. The AI batch throughput is bound by
`worker-batch -c 4` against the 1.5 s mock: about `4 × 60 / 1.5 ≈ 160` items a
minute at most, minus database and queue overhead.

#### Several API processes (`WEB_CONCURRENCY`)

PDF reading, encryption and JSON work are CPU-bound, and one Python process
runs one of them at a time. Production now runs two uvicorn worker processes
(`WEB_CONCURRENCY=2`, the load stack's default too); same laptop, warm stack:

| | 1 process | 2 processes | 4 processes |
| --- | --- | --- | --- |
| Default (10/s): public submit p95 | 45 ms | 46 ms | |
| Default (10/s): CV reads p95 | 5.9 s | 4.1 s | |
| Default (10/s): CV save p95 | 156 ms | 223 ms | |
| 3 × (30/s): public submit p95 / p99 | 3.2 s / 3.8 s | 410 ms / 861 ms | 67 ms / 204 ms |
| 3 × (30/s): CV reads p95 | 8.2 s | 11.2 s (fresh stack, cold) | 4.7 s |
| 3 × (30/s): CV save p95 | 2.5 s | 2.05 s (threshold 2 s) | 725 ms |
| 3 × (30/s): thresholds | 2 failed | 1 failed (CV save, by 50 ms) | all passed |

Each worker process holds about 220 MB after a run. The production API
container (2 CPUs, 1 GB) fits two; for four, give it 4 CPUs and about 1.5 GB
first. Database connections grow with it: `WEB_CONCURRENCY × (DB_POOL_SIZE +
DB_MAX_OVERFLOW)` for the API alone, against Postgres `max_connections` (100).

### What the first run found (fixed with this test)

- **The API froze under parallel CV uploads.** `parse-cv` and the public
  submit are `async` endpoints that ran their database calls on the event loop
  and kept the request's pooled connection while they awaited the upload, PDF
  reading and the AI. Twenty parallel uploads emptied SQLAlchemy's default pool
  (5 + 10); the next checkout then blocked the event loop for the 30 s pool
  timeout, so every request of every user timed out (public submit p95 60 s,
  `503`s). Both endpoints now do database work in the thread pool and release
  the connection before any slow await (`app.core.database.release_connection`),
  and the pool is configurable (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`,
  `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`) with a 10 s timeout.
- **No limit on public applications.** Apply links are public and the duplicate
  guard is per email, so a script could fill the disk with CVs and flood the HR
  owner with notifications. Now 10 attempts per client per 10 minutes
  (`429` + `Retry-After`), checked before the body is read; the body accepts at
  most `MAX_FIELDS` parts and only the form's own file fields are read.

### Follow-ups (done)

- The other `async` endpoints that touch the database (Google sign-in,
  profile images, AI provider test, job requirement file and AI job analysis,
  translations, the Resend webhook) follow the same pattern (PR #165).
- Several API processes (`WEB_CONCURRENCY`, above). Shared state was already
  in Postgres and Redis (token registry, limits, support stream). Startup is
  serialized by a PostgreSQL advisory lock (the configured superuser was
  created twice otherwise, and one process died), and `/metrics` sums every
  process through `PROMETHEUS_MULTIPROC_DIR`. Its `endpoint` label is now the
  route template: the raw path let anyone add a series per request and put
  public link tokens into the metrics.
