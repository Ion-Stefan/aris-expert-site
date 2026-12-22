#!/usr/bin/env bash
# Makes the smaller copies of a photo that the site uses (WebP for modern browsers, JPEG as fallback).
#   unelte/optimizeaza-foto.sh static/foto/marchiza.jpg 600 1000
# writes static/foto/marchiza-600.webp, marchiza-1000.webp and marchiza-1000.jpg (the largest size as JPEG).
# Needs ffmpeg. The original stays as it is; build.py uses the copies when they exist.
set -euo pipefail
src=$1; shift
[ $# -gt 0 ] || { echo "Dați cel puțin o lățime, de exemplu: $0 $src 800 1400" >&2; exit 1; }
base=${src%.*}
for w in "$@"; do
  ffmpeg -loglevel error -y -i "$src" -vf "scale=${w}:-2:flags=lanczos" -map_metadata -1 -c:v libwebp -quality 78 -compression_level 6 "${base}-${w}.webp"
done
last=${!#}
ffmpeg -loglevel error -y -i "$src" -vf "scale=${last}:-2:flags=lanczos" -map_metadata -1 -q:v 4 "${base}-${last}.jpg"
ls -l "${base}"-*.webp "${base}-${last}.jpg"
