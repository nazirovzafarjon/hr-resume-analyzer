# YolLab feature videos

Scripted screen recordings of the HR panel, one per menu, for the landing
page. Each video opens with a title card, walks through the real CRM with a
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
  with resume PDFs and AI analyses, interviews and two months of history. It
  wipes and re-seeds that user's data on every run.
- **AI without a paid key** – `fake_ai.py` is an OpenAI-compatible stand-in.
  The demo API points `AI_BASE_URL` at it, so "analyse with AI" flows run for
  real (vacancy extraction, single and batch resume analysis) with canned Uzbek
  answers; resume scores come from which required skills the PDF mentions.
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
  `AI_MODEL=gemini-3.5-flash`, `PLATFORM_AI_DAILY_CV_LIMIT=0`,
  `FRONTEND_BASE_URL=https://app.yollab.uz`, `UPLOAD_DIR=/app/uploads`

With the main compose stack running (it provides Postgres, Redis and the
`hr-resume-analyzer_default` network):

```sh
cd scripts/demo-videos
export MSYS_NO_PATHCONV=1   # Git Bash on Windows only
docker exec resume-analyzer-postgres psql -U postgres -c "create database yollab_demo"

# images: CRM bundle, recorder (Chromium + Inter), ffmpeg
docker build -t yollab-demo-crm --build-arg VITE_API_BASE_URL=/api ../../crm
docker build -t yollab-demo-recorder record
printf 'FROM python:3.15-slim\nRUN pip install --no-cache-dir imageio-ffmpeg && ln -s "$(python -c "import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())")" /usr/local/bin/ffmpeg\n' | docker build -t yollab-demo-ffmpeg -

# throwaway TLS cert so share links read https://app.yollab.uz
mkdir -p .work/tls && openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
  -subj "/CN=app.yollab.uz" -addext "subjectAltName=DNS:app.yollab.uz" \
  -keyout .work/tls/key.pem -out .work/tls/cert.pem

net=hr-resume-analyzer_default
docker run -d --name yollab-demo-ai --network $net -v "$PWD:/demo:ro" hr-resume-analyzer-api python /demo/fake_ai.py
docker run -d --name yollab-demo-api --network $net --env-file .demo-api.env -v yollab-demo-uploads:/app/uploads \
  hr-resume-analyzer-api uvicorn app.main:app --host 0.0.0.0 --port 8000
docker run -d --name yollab-demo-worker --network $net --env-file .demo-api.env -v yollab-demo-uploads:/app/uploads \
  hr-resume-analyzer-api celery -A app.core.celery_app worker -Q ai_analysis,batch_analysis,default,exports -c 3 -n demo@%h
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

## On the landing page

The landing's "Video qo'llanma" section (`landing/src/components/sections/VideoGuide.tsx`)
plays these files from `landing/public/videos/`. After re-recording, copy the
new `videos/<scene>.mp4` and `.jpg` there under the same names, and update the
durations in `VideoGuide.tsx` if a video got longer or shorter.

## Clean up

```sh
docker rm -f yollab-demo-edge yollab-demo-crm yollab-demo-worker yollab-demo-api yollab-demo-ai
docker volume rm yollab-demo-uploads
docker exec resume-analyzer-postgres psql -U postgres -c "drop database yollab_demo"
```
