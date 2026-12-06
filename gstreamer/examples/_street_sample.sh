#!/bin/bash
# Checks that the bundled default sample video exists (samples/videos/pedestrian_area.mp4).
#   usage: gstreamer/examples/_street_sample.sh [TARGET.mp4=samples/videos/pedestrian_area.mp4]
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
DEFAULT_VID="$ROOT/samples/videos/pedestrian_area.mp4"
OUT=${1:-$DEFAULT_VID}
[ -s "$OUT" ] && exit 0
if [ -s "$DEFAULT_VID" ]; then
  mkdir -p "$(dirname "$OUT")"
  cp "$DEFAULT_VID" "$OUT"
  exit 0
fi
echo "Sample video not found: $OUT (expected bundled $DEFAULT_VID)" >&2
exit 1
