#!/bin/sh
# Encode recorded frames into H.264 MP4 + a poster image.
#   sh encode.sh <scene>    (runs inside the yollab-demo-ffmpeg image)
set -eu
scene="$1"
src="/work/$scene/frames"
mkdir -p /videos
cd "$src"
ffmpeg -hide_banner -loglevel error -y -f concat -safe 0 -i frames.txt \
  -vf "fps=30,format=yuv420p" -c:v libx264 -preset slow -crf 20 -profile:v high \
  -movflags +faststart -an "/videos/$scene.mp4"
ffmpeg -hide_banner -loglevel error -y -ss 1.2 -i "/videos/$scene.mp4" -frames:v 1 -q:v 3 "/videos/$scene.jpg"
ls -l "/videos/$scene.mp4" | awk '{printf "%s %.1f MB\n", $NF, $5/1048576}'
