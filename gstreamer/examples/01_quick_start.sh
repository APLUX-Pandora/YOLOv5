#!/bin/bash
# 01 Quick start: detect persons in a video file on the board and watch the result on your computer.
# One pipeline, served as an RTSP stream by the board:
#   video file (looped) -> hardware decoder (NV12) -> pandorayolov5 -> pandoraoverlay -> encoder -> RTSP
#   NV12 from the hardware decoder ($HW_CAPS) feeds pandorayolov5 directly, engaging the fused pandora-vision
#   NV12 NEON preprocessing fast path (auto BT.601/BT.709, zero extra properties); do not insert videoconvert to RGB.
#   usage:  gstreamer/examples/01_quick_start.sh [INPUT.mp4=samples/videos/pedestrian_area.mp4]
#           without INPUT, samples/videos/pedestrian_area.mp4 is made from examples/assets/street.jpg (10 s, 1080p30); any H.264 mp4 works
#   watch:  open rtsp://<board-ip>:8554/detect in VLC (Media > Open Network Stream) or with
#           ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/detect; the pipeline starts when a player connects,
#           so open it in one player at a time. Ctrl-C stops the server.
#   env:    MODEL (default: the Demo's models/yolov5s; any YOLOv5 model folder), PRECISION (default: w8a8;
#           any downloaded precision, see docs/MODEL_SETUP.md), CLASS_ID (0 = person in COCO models, the default; -1 = all classes),
#           OVERLAY (default pandoraoverlay; qtioverlay where it works), PORT (default 8554)
#   you should see: `Serving rtsp://<board-ip>:8554/detect ...`; the player shows the video with the persons boxed
set -eu
. "$(dirname "$0")/_common.sh"
IN=${1:-samples/videos/pedestrian_area.mp4}; PORT=${PORT:-8554}
[ -n "${1:-}" ] || "$HERE/_street_sample.sh" "$IN"
loop_source "$IN"
PIPELINE="$SRC ! $H264_DEC ! $HW_CAPS \
  ! pandorayolov5 model=$MODEL precision=$PRECISION class-id=$CLASS_ID ! $OVERLAY \
  ! $H264_ENC control-rate=constant target-bitrate=4000000 idr-interval=30 ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1"
PREFLIGHT_LOG=$(mktemp)
if ! gst-launch-1.0 -q videotestsrc num-buffers=1 ! video/x-raw,format=NV12,width=640,height=480 \
    ! pandorayolov5 model="$MODEL" precision="$PRECISION" class-id="$CLASS_ID" ! fakesink > "$PREFLIGHT_LOG" 2>&1; then
  echo "Model preflight failed (MODEL=$MODEL PRECISION=$PRECISION):" >&2
  show_errors "$PREFLIGHT_LOG"
  grep -qE "ERROR|error:|refused|not licensed" "$PREFLIGHT_LOG" || cat "$PREFLIGHT_LOG" >&2
  rm -f "$PREFLIGHT_LOG"
  exit 1
fi
rm -f "$PREFLIGHT_LOG"
echo "Serving rtsp://$(board_ip):$PORT/detect (on the board itself: rtsp://127.0.0.1:$PORT/detect); Ctrl-C stops"
exec gst-rtsp-server -a 0.0.0.0 -p "$PORT" -m /detect "( $PIPELINE )"
