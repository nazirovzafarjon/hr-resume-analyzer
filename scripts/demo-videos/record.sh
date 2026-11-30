#!/bin/sh
# Re-seed the demo database, record the given scenes and encode them.
#   sh scripts/demo-videos/record.sh 01-boshqaruv-paneli 02-...
# Needs the demo stack from README.md (yollab-demo-api/-edge/-worker/-ai).
set -eu
cd "$(dirname "$0")"
here="$(pwd -W 2>/dev/null || pwd)"
export MSYS_NO_PATHCONV=1
for scene in "$@"; do
  docker run --rm --network hr-resume-analyzer_default --env-file .demo.env --env-file .demo-api.env \
    -v yollab-demo-uploads:/app/uploads -v "$here:/demo:ro" hr-resume-analyzer-api \
    sh -c 'rm -f /app/uploads/resumes/*.pdf; python /demo/seed.py'
  docker run --rm --network hr-resume-analyzer_default --env-file .demo.env --shm-size=1g \
    -v "$here/record:/rec/app:ro" -v "$here/.work:/out" yollab-demo-recorder \
    sh -c "cp /rec/app/*.mjs /rec/app/*.js /rec/ && cd /rec && node run.mjs $scene"
  docker run --rm -v "$here/.work:/work" -v "$here/videos:/videos" -v "$here/encode.sh:/encode.sh:ro" \
    yollab-demo-ffmpeg sh /encode.sh "$scene"
done
