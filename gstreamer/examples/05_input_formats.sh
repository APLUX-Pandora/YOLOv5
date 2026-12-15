#!/bin/bash
# 05 Input formats: compare the three preprocessing/input paths on the same video:
#   egl (default & recommended for hardware-decoded video):
#     video file -> hardware decoder (GBM NV12) -> pandorayolov5preproc (backend=egl) -> infer -> post -> fakesink
#     Zero-copy EGL 1.5 + GLES 3.2 Compute Shader directly on DMA-BUF NV12 (QCS8550 GBM / IQ-series V4L2).
#   cpu (automatic fallback on non-GBM / system memory or platforms without Adreno GPU):
#     video file -> hardware decoder (GBM NV12) -> pandorayolov5preproc (backend=cpu) -> infer -> post -> fakesink
#     Fused pandora-vision CPU NEON NV12 letterbox preprocessing.
#   rgb (for upstream sources that are already software RGB, such as OpenCV or appsrc):
#     video file -> hardware decoder (NV12) -> videoconvert -> RGB -> pandorayolov5preproc -> infer -> post -> fakesink
#     Never insert videoconvert to convert NV12 to RGB on decoded video streams: CPU color conversion adds heavy overhead.
#   usage:  gstreamer/examples/05_input_formats.sh [INPUT.mp4=samples/videos/pedestrian_area.mp4]
#           FORMAT=egl gstreamer/examples/05_input_formats.sh
#           FORMAT=cpu gstreamer/examples/05_input_formats.sh
#           FORMAT=rgb gstreamer/examples/05_input_formats.sh
#   env:    FORMAT (egl, cpu, rgb, or all; default: all), MODEL, PRECISION, CLASS_ID (as in 01), INTERVAL (default: 0)
#   you should see: for each path, frames analyzed, detections in the last frame, elapsed time and FPS
set -eu
. "$(dirname "$0")/_common.sh"

IN=${1:-samples/videos/pedestrian_area.mp4}
FORMAT=${FORMAT:-all}
INTERVAL=${INTERVAL:-0}

case "$FORMAT" in
  egl|cpu|rgb|all) ;;
  *) echo "FORMAT must be egl, cpu, rgb, or all (got: $FORMAT)" >&2; exit 1 ;;
esac

[ -f "$IN" ] || { echo "input video not found: $IN" >&2; exit 1; }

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
  if [ "$mode" = "egl" ]; then
    echo "[egl] Hardware-decoded DMA-BUF NV12 -> EGL 1.5 + GLES 3.2 Compute Shader (recommended, zero-copy)"
    gst-launch-1.0 -m filesrc location="$IN" ! qtdemux ! h264parse \
      ! $H264_DEC ! "$HW_CAPS" \
      ! queue ! pandorayolov5preproc backend=egl interval="$INTERVAL" \
      ! queue ! pandorayolov5infer model="$MODEL" precision="$PRECISION" \
      ! queue ! pandorayolov5post class-id="$CLASS_ID" post-messages=true \
      ! fakesink sync=false > "$log" 2>&1 || rc=$?
  elif [ "$mode" = "cpu" ]; then
    echo "[cpu] Hardware-decoded NV12 -> pandora-vision CPU NEON fallback (no videoconvert)"
    gst-launch-1.0 -m filesrc location="$IN" ! qtdemux ! h264parse \
      ! $H264_DEC ! "$HW_CAPS" \
      ! queue ! pandorayolov5preproc backend=cpu interval="$INTERVAL" \
      ! queue ! pandorayolov5infer model="$MODEL" precision="$PRECISION" \
      ! queue ! pandorayolov5post class-id="$CLASS_ID" post-messages=true \
      ! fakesink sync=false > "$log" 2>&1 || rc=$?
  else
    echo "[rgb] Software RGB input path (for OpenCV / appsrc RGB sources; do not insert videoconvert on NV12 streams)"
    gst-launch-1.0 -m filesrc location="$IN" ! qtdemux ! h264parse \
      ! $H264_DEC ! video/x-raw,format=NV12 ! videoconvert ! video/x-raw,format=RGB \
      ! queue ! pandorayolov5preproc backend=auto interval="$INTERVAL" \
      ! queue ! pandorayolov5infer model="$MODEL" precision="$PRECISION" \
      ! queue ! pandorayolov5post class-id="$CLASS_ID" post-messages=true \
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
  egl) run_format egl ;;
  cpu) run_format cpu ;;
  rgb) run_format rgb ;;
  all)
    run_format egl
    run_format cpu
    run_format rgb
    ;;
esac
