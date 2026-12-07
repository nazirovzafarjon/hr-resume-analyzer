#!/bin/sh
# Encode one language's rendered frames into the landing's tour video.
#   sh encode.sh <lang>      (inside the yollab-demo-ffmpeg image)
# Reads /work/frames/<lang>/f%05d.jpg and /work/<lang>.json, writes
# /videos/yollab-tour-<lang>.mp4 (with background music) and a poster .jpg. Every chapter starts on a
# keyframe, so the landing's chapter buttons seek instantly.
set -eu
lang="$1"
meta="/work/$lang.json"
keys="$(python3 -c "import json,sys; d=json.load(open('$meta')); print(','.join(str(c['start']) for c in d['chapters']))")"
fps="$(python3 -c "import json; print(json.load(open('$meta'))['fps'])")"
out="/videos/yollab-tour-$lang.mp4"
mkdir -p /videos
# Background music (tour/music.py, mounted at /music.py), fitted to this
# video's length and chapters, mixed quietly (-20 LUFS) as 96 kbps AAC.
# NO_MUSIC=1 makes a silent video.
music=""
if [ -f /music.py ] && [ -z "${NO_MUSIC:-}" ]; then
  python3 /music.py "$meta" "/tmp/music-$lang.wav"
  music="/tmp/music-$lang.wav"
fi
if [ -n "$music" ]; then
  set -- -i "$music" -map 0:v -map 1:a -af "loudnorm=I=-20:TP=-2:LRA=11" -c:a aac -b:a 96k -ar 48000 -shortest
else
  set -- -an
fi
ffmpeg -hide_banner -loglevel error -y -framerate "$fps" -i "/work/frames/$lang/f%05d.jpg" "$@" \
  -c:v libx264 -preset veryslow -tune animation -crf "${CRF:-32}" -profile:v high -level:v 4.1 \
  -pix_fmt yuv420p -g "$((fps * 4))" -force_key_frames "$keys" \
  -movflags +faststart "$out"
# Poster: the intro's logo, tagline and chip, fully on screen.
ffmpeg -hide_banner -loglevel error -y -ss "${POSTER_AT:-3.6}" -i "$out" -frames:v 1 -q:v 4 "/videos/yollab-tour-$lang.jpg"
ls -l "$out" "/videos/yollab-tour-$lang.jpg" | awk '{printf "%s %.2f MB\n", $NF, $5/1048576}'
# Frames are large; drop them unless KEEP_FRAMES is set.
[ -n "${KEEP_FRAMES:-}" ] || rm -rf "/work/frames/$lang"
