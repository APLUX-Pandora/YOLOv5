#!/bin/bash
# 05 Input formats: compare the recommended hardware-decoded NV12 fast path against the RGB input path on the same video.
#   nv12 (recommended for video/camera streams):
#     video file -> hardware decoder (NV12) -> pandorayolov5 -> fakesink
#     pandorayolov5 natively accepts hardware-decoded NV12 (GBM) and system-memory NV12, auto-detects format and
#     BT.601/BT.709 colorimetry, and runs the fused pandora-vision NV12 NEON preprocessing fast path with no extra properties.
#   rgb (for upstream sources that are already software RGB, such as OpenCV or appsrc):
#     video file -> hardware decoder (NV12) -> videoconvert -> RGB -> pandorayolov5 -> fakesink
#     Never insert videoconvert to convert NV12 to RGB before pandorayolov5 on decoded video streams: CPU color
#     conversion adds heavy overhead and bypasses the fused NV12 fast path.
#   adds to basics/03_decode_file.sh: compares NV12 direct input and RGB input into pandorayolov5 with detections, time and FPS
#   usage:  gstreamer/examples/05_input_formats.sh [INPUT.mp4=samples/videos/pedestrian_area.mp4]
#           FORMAT=nv12 gstreamer/examples/05_input_formats.sh
#           FORMAT=rgb  gstreamer/examples/05_input_formats.sh
#           (without INPUT, samples/videos/pedestrian_area.mp4 is made as in 01)
#   env:    FORMAT (nv12, rgb, or all; default: all), MODEL, PRECISION, CLASS_ID (as in 01),
#           ANALYSIS_FPS (frames analyzed per second, default: 10)
#   you should see: for each selected format, the analyzed frames, detections in the last frame, elapsed time and FPS
set -eu
. "$(dirname "$0")/_common.sh"

IN=${1:-samples/videos/pedestrian_area.mp4}
FORMAT=${FORMAT:-all}
ANALYSIS_FPS=${ANALYSIS_FPS:-10}

case "$FORMAT" in
  nv12|rgb|all) ;;
  *) echo "FORMAT must be nv12, rgb, or all (got: $FORMAT)" >&2; exit 1 ;;
esac

[ -n "${1:-}" ] || "$HERE/_street_sample.sh" "$IN"

# Estimate total frames from container duration and frame rate for pipeline throughput FPS.
estimate_frames() {
  local info dur_hms rate_frac
  info=$(gst-discoverer-1.0 "$1" 2>/dev/null || true)
  dur_hms=$(printf '%s\n' "$info" | grep -m1 -oE 'Duration: [0-9]+:[0-9]+:[0-9]+\.[0-9]+' | awk '{print $2}')
  rate_frac=$(printf '%s\n' "$info" | grep -m1 -oE 'Frame rate: [0-9]+/[0-9]+' | awk '{print $3}')
  if [ -n "$dur_hms" ] && [ -n "$rate_frac" ]; then
    awk -v d="$dur_hms" -v r="$rate_frac" 'BEGIN {
      split(d, t, ":"); sec = t[1]*3600 + t[2]*60 + t[3];
      split(r, f, "/"); fps = (f[2] > 0) ? f[1]/f[2] : 0;
      printf "%.0f\n", sec * fps;
    }'
  else
    echo 0
  fi
}

TOTAL_FRAMES=$(estimate_frames "$IN")

run_format() {
  local mode="$1" log start_ms end_ms elapsed_ms summary rc=0
  log=$(mktemp)
  start_ms=$(date +%s%3N)
  if [ "$mode" = "nv12" ]; then
    echo "[nv12] Hardware-decoded NV12 direct into pandorayolov5 (recommended fused NV12 NEON fast path, no videoconvert)"
    gst-launch-1.0 -m filesrc location="$IN" ! qtdemux ! h264parse \
      ! $H264_DEC ! "$HW_CAPS" \
      ! pandorayolov5 model="$MODEL" precision="$PRECISION" class-id="$CLASS_ID" analysis-fps="$ANALYSIS_FPS" post-messages=true \
      ! fakesink sync=false > "$log" 2>&1 || rc=$?
  else
    echo "[rgb]  Software RGB input path (for OpenCV / appsrc RGB sources; do not insert videoconvert on NV12 streams)"
    gst-launch-1.0 -m filesrc location="$IN" ! qtdemux ! h264parse \
      ! $H264_DEC ! video/x-raw,format=NV12 ! videoconvert ! video/x-raw,format=RGB \
      ! pandorayolov5 model="$MODEL" precision="$PRECISION" class-id="$CLASS_ID" analysis-fps="$ANALYSIS_FPS" post-messages=true \
      ! fakesink sync=false > "$log" 2>&1 || rc=$?
  fi
  end_ms=$(date +%s%3N)
  elapsed_ms=$((end_ms - start_ms))
  [ "$elapsed_ms" -gt 0 ] || elapsed_ms=1

  if [ "$rc" != 0 ] || grep -q "^ERROR:" "$log"; then
    echo "[$mode] Failed:" >&2
    show_errors "$log"
    grep -qE "ERROR|error:|refused|not licensed" "$log" || cat "$log" >&2
    rm -f "$log"
    exit 1
  fi

  summary=$(summarize "$log")
  rm -f "$log"
  if [ "$TOTAL_FRAMES" -gt 0 ]; then
    awk -v s="$summary" -v ms="$elapsed_ms" -v frames="$TOTAL_FRAMES" \
      'BEGIN { printf "  result: %s | elapsed: %.2f s (%d frames, %.1f fps)\n", s, ms/1000.0, frames, frames*1000.0/ms }'
  else
    awk -v s="$summary" -v ms="$elapsed_ms" \
      'BEGIN { printf "  result: %s | elapsed: %.2f s\n", s, ms/1000.0 }'
  fi
}

case "$FORMAT" in
  nv12) run_format nv12 ;;
  rgb)  run_format rgb ;;
  all)
    run_format nv12
    run_format rgb
    ;;
esac
