#!/usr/bin/env bash
set -euo pipefail
SRC=/mnt/sdb1/soft/deploy-models/h3/outputs/wuxia
TMP=$SRC/_build
mkdir -p "$TMP"; rm -f "$TMP"/*.mp4 "$TMP"/list.txt
f() {
  tag=$1; dur=$2; n=$3
  src="$SRC/"$tag"_h3.mp4"
  dst="$TMP/"$n"_"$tag".mp4"
  [ -f "$src" ] || { echo "MISSING $src" >&2; exit 1; }
  ffmpeg -v error -y -ss 0 -t "$dur" -i "$src" \
    -vf "scale=2048:878:flags=lanczos,crop=2048:864:0:7,fps=24,setsar=1" \
    -c:v libx264 -preset medium -crf 16 -pix_fmt yuv420p -an "$dst"
  echo "file '$dst'" >> "$TMP/list.txt"
  echo "   $tag  $dur s -> $(basename "$dst")"
}
f s01 2.50 01
f s02 2.50 02
f s03 1.50 03
f s04 2.00 04
f s05 1.50 05
f s06 2.00 06
f s07 1.00 07
f s08 2.00 08
f s09 2.50 09
f s10 2.48 10
ffmpeg -v error -y -f concat -safe 0 -i "$TMP/list.txt" -c copy "$TMP/video_only.mp4"
echo "--- result ---"
ffprobe -v error -show_entries format=duration -of csv=p=0 "$TMP/video_only.mp4"
ffprobe -v error -select_streams v -show_entries stream=width,height,r_frame_rate,nb_frames -of csv=p=0 "$TMP/video_only.mp4"
echo BUILD-OK