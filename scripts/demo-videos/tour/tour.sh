#!/bin/sh
# Build the landing page's product-tour videos (one per landing language).
#
#   sh scripts/demo-videos/tour/tour.sh            # render + encode all 4 languages from existing shots
#   sh scripts/demo-videos/tour/tour.sh capture    # re-seed the demo data and capture the shots first
#   LANGS="ru en" sh scripts/demo-videos/tour/tour.sh
#
# Needs the demo stack and images from ../README.md (yollab-demo-recorder,
# yollab-demo-ffmpeg, the demo API/CRM/edge). Output goes to
# landing/public/videos/tour/ and the chapter times to
# landing/src/components/sections/product-tour.json.
set -eu
cd "$(dirname "$0")/.."
demo="$(pwd -W 2>/dev/null || pwd)"
repo="$(cd ../.. && (pwd -W 2>/dev/null || pwd))"
export MSYS_NO_PATHCONV=1
net=hr-resume-analyzer_default
api_image="${API_IMAGE:-yollab-demo-backend}"
langs="${LANGS:-uz kiril ru en}"
mkdir -p .work/tour

if [ "${1:-}" = "capture" ] || [ ! -f .work/tour/shots/shots.json ]; then
  docker run --rm --network $net --env-file .demo.env --env-file .demo-api.env \
    -v yollab-demo-uploads:/app/uploads -v "$demo:/demo:ro" "$api_image" \
    sh -c 'rm -f /app/uploads/resumes/*.pdf; python /demo/seed.py'
  docker run --rm --network $net --env-file .demo.env --shm-size=1g \
    -v "$demo/record:/rec/app:ro" -v "$demo/tour:/rec/tour:ro" -v "$demo/.work/tour:/out" \
    yollab-demo-recorder node /rec/tour/capture.mjs
fi

# Frames (~1 GB per language) go to a Docker volume: thousands of small writes
# through a Windows bind mount are slow. encode.sh deletes them when done.
docker volume create yollab-tour-frames >/dev/null
for lang in $langs; do
  docker run --rm --shm-size=2g -e TOUR_DIR=/rec/tour -e FRAMES_DIR=/frames \
    -v yollab-tour-frames:/frames -v "$demo/tour:/rec/tour:ro" -v "$demo/.work/tour:/out" -v "$repo/docs/brand:/brand:ro" \
    yollab-demo-recorder node /rec/tour/render.mjs frames "$lang" "${WORKERS:-4}"
  docker run --rm -v "$demo/.work/tour:/work" -v yollab-tour-frames:/work/frames -v "$demo/.work/tour/videos:/videos" \
    -v "$demo/tour/encode.sh:/encode.sh:ro" -v "$demo/tour/music.py:/music.py:ro" yollab-demo-ffmpeg sh /encode.sh "$lang"
done

# Publish to the landing: videos, posters and the shared chapter times.
mkdir -p "$repo/landing/public/videos/tour"
for lang in $langs; do
  cp ".work/tour/videos/yollab-tour-$lang.mp4" ".work/tour/videos/yollab-tour-$lang.jpg" "$repo/landing/public/videos/tour/"
done
first="$(echo "$langs" | awk '{print $1}')"
docker run --rm -v "$demo/.work/tour:/work:ro" yollab-demo-ffmpeg python3 -c "
import json
d = json.load(open('/work/$first.json'))
print(json.dumps({'duration': round(d['duration'], 2), 'chapters': [c['start'] for c in d['chapters']]}))
" > "$repo/landing/src/components/sections/product-tour.json"
echo "done: $(cat "$repo/landing/src/components/sections/product-tour.json")"
