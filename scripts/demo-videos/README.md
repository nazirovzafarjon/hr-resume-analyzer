# YolLab feature videos

Scripted screen recordings of the HR panel, one per menu, and the
motion-designed product tour the landing page plays (see "Product tour" below).
Each recording opens with a title card, walks through the real CRM with a
visible cursor, Uzbek captions and a spotlight on the part being explained,
and ends with a call to action. Output: 1280×720 H.264 MP4 + a poster JPG in
`videos/`.

| File | Menu | What it shows |
| --- | --- | --- |
| `01-boshqaruv-paneli` | Boshqaruv paneli | KPIs, period switch, activity chart, pipeline, recent activity |
| `02-vakansiya-yaratish` | Ishlar → Ish yaratish | Requirements file → AI fills the vacancy and the application form → share link → candidate form |
| `03-ishlar` | Ishlar | Job list, search, job details tabs (overview, form, applications) |
| `04-arizalar` | Arizalar | AI match column, batch auto-analysis running live, filters |
| `05-ai-tahlil` | Ariza tafsilotlari | Live AI analysis of one resume: score, skills, strengths/risks, ranking, status |
| `06-nomzodlar` | Nomzodlar | Hiring-decision groups, filter, candidate profile |
| `07-suhbatlar` | Suhbatlar | Interview stats, scheduling an interview with a Meet link |
| `08-tahlil` | Tahlil | Funnel, AI score distribution, weekly volume |
| `09-sozlamalar` | Sozlamalar | Theme, 4 languages, own AI key, Telegram bot |

## How it works

Everything runs in Docker next to the local compose stack, on its own
database, so recordings never touch the preview data.

- **Demo data** – `seed.py` (runs in the API image) creates a fictional HR user
  (`demo@yollab.uz`, company "Navo Digital") with 6 vacancies, ~50 applications
  with resume PDFs, AI analyses and GitHub/LinkedIn answers, interviews, two
  months of history, one CV uploaded by HR, a vacancy draft and a few
  notifications for the header bell. It wipes and re-seeds that user's data on
  every run. `python seed.py --upload-cv <out.pdf>` rewrites the CV the tour
  uploads (`record/assets/Diyor_Hamidov_CV.pdf`).
- **AI without a paid key** – `fake_ai.py` is an OpenAI-compatible stand-in.
  The demo API points `AI_BASE_URL` at it, so "analyse with AI" flows run for
  real (vacancy extraction, single and batch resume analysis, reading an uploaded
  CV) with canned Uzbek answers; resume scores come from which required skills
  the PDF mentions.
- **Recording** – `record/` drives headless Chromium with Playwright and
  captures every painted frame through the DevTools screencast. `overlay.js`
  draws the cursor, click ripples, captions, spotlight and title/end cards
  inside the page. `scenes.mjs` holds one script per video.
- **Encoding** – `encode.sh` turns the frames into MP4 with ffmpeg (libx264).

## Demo stack

Credentials live in two git-ignored files in this folder:

- `.demo.env` – `DEMO_EMAIL`, `DEMO_PASSWORD` (any test password)
- `.demo-api.env` – the demo API settings: `DATABASE_URL=…/yollab_demo`,
  Redis DB 11/12, a random `SECRET_KEY` and `AI_CREDENTIAL_ENCRYPTION_KEY`,
  `REQUIRE_USER_AI_CONFIG=false`, `AI_PROVIDER=openrouter`,
  `AI_BASE_URL=http://yollab-demo-ai:8080`, `AI_API_KEY=demo`,
  `AI_MODEL=gemini-3.5-flash`, `PLATFORM_AI_MONTHLY_CV_LIMIT=0` and
  `PLATFORM_AI_MONTHLY_JOB_LIMIT=0` (no free-tier limit, so captures can be
  repeated), `FRONTEND_BASE_URL=https://app.yollab.uz`, `UPLOAD_DIR=/app/uploads`

With the main compose stack running (it provides Postgres, Redis and the
`hr-resume-analyzer_default` network):

```sh
cd scripts/demo-videos
export MSYS_NO_PATHCONV=1   # Git Bash on Windows only
docker exec resume-analyzer-postgres psql -U postgres -c "create database yollab_demo"

# images: API (from this checkout, so it matches the CRM), CRM bundle,
# recorder (Chromium + Inter), ffmpeg
docker build -t yollab-demo-backend ../../backend
docker build -t yollab-demo-crm --build-arg VITE_API_BASE_URL=/api ../../crm
docker build -t yollab-demo-recorder record
printf 'FROM python:3.15-slim\nRUN pip install --no-cache-dir imageio-ffmpeg numpy && ln -s "$(python -c "import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())")" /usr/local/bin/ffmpeg\n' | docker build -t yollab-demo-ffmpeg -

# throwaway TLS cert so share links read https://app.yollab.uz
mkdir -p .work/tls && openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
  -subj "/CN=app.yollab.uz" -addext "subjectAltName=DNS:app.yollab.uz" \
  -keyout .work/tls/key.pem -out .work/tls/cert.pem

net=hr-resume-analyzer_default
docker run --rm --network $net --env-file .demo-api.env yollab-demo-backend alembic upgrade head
# --dns sends outside lookups to a black hole (TEST-NET-1), so the demo never
# reaches the internet: the Telegram token is fake, and the CV upload's
# email-domain check answers "unknown" instead of looking up real domains.
docker run -d --name yollab-demo-ai --network $net -v "$PWD:/demo:ro" yollab-demo-backend python /demo/fake_ai.py
docker run -d --name yollab-demo-api --network $net --dns 192.0.2.1 --env-file .demo-api.env \
  -v yollab-demo-uploads:/app/uploads yollab-demo-backend uvicorn app.main:app --host 0.0.0.0 --port 8000
docker run -d --name yollab-demo-worker --network $net --dns 192.0.2.1 --env-file .demo-api.env \
  -v yollab-demo-uploads:/app/uploads yollab-demo-backend \
  celery -A app.core.celery_app worker -Q ai_analysis,batch_analysis,default,exports -c 3 -n demo@%h
# The worker leaves out the notifications queue on purpose: the demo has no
# Resend key, so a candidate email from the CV upload stays "Email navbatda"
# (queued) on screen instead of turning into "Email yuborilmadi".
docker run -d --name yollab-demo-crm --network $net yollab-demo-crm
docker run -d --name yollab-demo-edge --network $net --network-alias app.yollab.uz -p 127.0.0.1:8095:80 \
  -v "$PWD/edge.conf:/etc/nginx/conf.d/default.conf:ro" -v "$PWD/.work/tls:/etc/nginx/tls:ro" nginx:1.31-alpine
```

The demo CRM is then also reachable at http://127.0.0.1:8095.

## Recording

```sh
sh record.sh 01-boshqaruv-paneli 05-ai-tahlil   # any scene names, or all of them
```

Each scene re-seeds the data first, so scenes that change data (creating a
job, running analyses, scheduling an interview) always start from the same
state. Frames go to `.work/<scene>/frames` (git-ignored, ~100 MB per scene)
and the result to `videos/<scene>.mp4` + `.jpg`.

To change a caption or a step, edit `record/scenes.mjs` and record that scene
again. Captions accept `<b>…</b>` for the orange highlight.

## Product tour on the landing page

The landing's "Video qo'llanma" section plays a motion-designed product tour,
not these raw recordings: `tour/` builds it as code, in the four landing
languages (uz, kiril, ru, en), each with the CRM interface and every caption in
that language.

- `tour/capture.mjs` drives the demo CRM through every flow the tour shows and
  screenshots each state at 2x (1440×900 CSS px), once per language: it
  switches the CRM's language in place before each screenshot and records the
  boxes of the buttons, cards and fields the tour points at (`.work/tour/shots/`).
- `tour/index.html` + `engine.js` is the composition: a 1920×1080 stage with a
  camera that zooms and pans over the screenshots, a cursor with click ripples,
  spotlights, callouts, word-by-word captions, chapter title cards, an AI
  "working" overlay, typing, a file drag, a phone mockup and a Telegram-style
  notification. Every property is a pure function of time.
- `tour/story.js` is the script (what happens when) and `tour/copy.js` holds
  all the words per language. The timing is the same in every language, so the
  chapter times fit all four videos. The story is timed at 1x and played at
  0.7x (`SPEED` in the boot code, `?speed=1` to preview at full speed), so
  viewers have time to follow each step.
- `tour/render.mjs` steps headless Chromium through the timeline frame by frame
  (30 fps) and `tour/encode.sh` encodes H.264 MP4 with a keyframe at every
  chapter start, plus a poster.

```sh
sh tour/tour.sh            # render + encode all languages from the captured shots
sh tour/tour.sh capture    # re-seed and capture the shots first (after UI changes)
LANGS="ru" sh tour/tour.sh # one language
# Render one language at a time: with ~8 GB for Docker, two renders at once
# can already fail with ENOMEM.
```

It writes `landing/public/videos/tour/yollab-tour-<lang>.mp4|.jpg` and the
chapter start times to `landing/src/components/sections/product-tour.json`,
which the landing's chapter buttons and its VideoObject structured data read.

To look at the composition while editing it, serve it and open
`http://127.0.0.1:8099/?lang=uz&play` (or `&t=42` for one moment, in video
seconds):

```sh
docker run --rm -p 127.0.0.1:8099:8099 -e TOUR_DIR=/rec/tour -v "$PWD/tour:/rec/tour:ro"   -v "$PWD/.work/tour:/out" -v "$PWD/../../docs/brand:/brand:ro" yollab-demo-recorder node /rec/tour/render.mjs serve
```

## Clean up

```sh
docker rm -f yollab-demo-edge yollab-demo-crm yollab-demo-worker yollab-demo-api yollab-demo-ai
docker volume rm yollab-demo-uploads
docker exec resume-analyzer-postgres psql -U postgres -c "drop database yollab_demo"
```
