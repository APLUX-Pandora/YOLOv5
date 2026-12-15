#!/bin/bash
# 01 Quick start: detect persons in a video file on the board and watch the result on your computer.
# One straight-line three-element serial pipeline, served as an RTSP stream by the board:
#   video file (looped) -> hardware decoder (NV12 GBM) -> queue -> pandorayolov5preproc (Adreno EGL)
#     -> queue -> pandorayolov5infer (QNN NPU) -> queue -> pandorayolov5post -> pandoraoverlay -> encoder -> RTSP
#   Hardware-decoded NV12 ($HW_CAPS) feeds pandorayolov5preproc directly for Adreno EGL zero-copy preprocessing
#   (with automatic CPU NEON fallback on non-GBM/system memory); do not insert videoconvert to RGB.
#   usage:  gstreamer/examples/01_quick_start.sh [INPUT.mp4=samples/videos/pedestrian_area.mp4]
#   watch:  open rtsp://<board-ip>:8554/detect in VLC (Media > Open Network Stream) or with
#           ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/detect; the pipeline starts when a player connects,
#           so open it in one player at a time. Ctrl-C stops the server.
#   env:    MODEL (default: models/yolov5s), PRECISION (default: w8a8), CLASS_ID (default: 0 = person; -1 = all),
#           INTERVAL (default: 0 = every frame), BACKEND (auto|egl|cpu, default: auto),
#           OVERLAY (default: pandoraoverlay), PORT (default: 8554)
#   you should see: `Serving rtsp://<board-ip>:8554/detect ...`; the player shows the video with persons boxed
set -eu
. "$(dirname "$0")/_common.sh"
IN=${1:-samples/videos/pedestrian_area.mp4}; PORT=${PORT:-8554}
INTERVAL=${INTERVAL:-0}; BACKEND=${BACKEND:-auto}
loop_source "$IN"
PIPELINE="$SRC ! $H264_DEC ! $HW_CAPS \
  ! queue ! pandorayolov5preproc backend=$BACKEND interval=$INTERVAL \
  ! queue ! pandorayolov5infer model=\"$MODEL\" precision=$PRECISION \
  ! queue ! pandorayolov5post class-id=$CLASS_ID ! $OVERLAY \
  ! $H264_ENC control-rate=constant target-bitrate=4000000 idr-interval=30 ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1"
PREFLIGHT_LOG=$(mktemp)
if ! gst-launch-1.0 -q videotestsrc num-buffers=1 ! video/x-raw,format=NV12,width=640,height=480 \
    ! queue ! pandorayolov5preproc backend="$BACKEND" \
    ! queue ! pandorayolov5infer model="$MODEL" precision="$PRECISION" \
    ! queue ! pandorayolov5post class-id="$CLASS_ID" ! fakesink > "$PREFLIGHT_LOG" 2>&1; then
  echo "Model preflight failed (MODEL=$MODEL PRECISION=$PRECISION):" >&2
  show_errors "$PREFLIGHT_LOG"
  grep -qE "ERROR|error:|refused|not licensed" "$PREFLIGHT_LOG" || cat "$PREFLIGHT_LOG" >&2
  rm -f "$PREFLIGHT_LOG"
  exit 1
fi
rm -f "$PREFLIGHT_LOG"
echo "Serving rtsp://$(board_ip):$PORT/detect (on the board itself: rtsp://127.0.0.1:$PORT/detect); Ctrl-C stops"
exec gst-rtsp-server -a 0.0.0.0 -p "$PORT" -m /detect "( $PIPELINE )"
