#!/bin/bash
# 03 Detect persons on 1-4 live RTSP cameras and push one 2x2 view with boxes to an RTSP server.
# Straight-line three-element serial pipeline with leaky input queues for zero-latency live streams:
#   N x (rtspsrc -> rtph264depay -> h264parse -> hardware decoder NV12 GBM -> queue leaky=downstream)
#     -> pandorayolov5preproc -> queue -> pandorayolov5infer -> queue -> pandorayolov5post
#     -> pandoraoverlay -> composer 2x2 -> encoder -> rtspclientsink
#   Hardware-decoded NV12 ($HW_CAPS) goes straight into pandorayolov5preproc (Adreno EGL zero-copy fast path;
#   do not insert videoconvert to RGB).
#   usage:  gstreamer/examples/03_detect_rtsp.sh [OUTPUT_URL=rtsp://127.0.0.1:8555/live] [CAMERA_URL ...=rtsp://127.0.0.1:8554/live]
#           To try it on one board, first start in two other terminals:
#             gstreamer/basics/05_rtsp_serve.sh samples/videos/pedestrian_area.mp4
#             gstreamer/basics/05_rtsp_serve.sh --record
#           Stop with Ctrl-C, or it stops when the camera stream ends.
#   env:    MODEL, PRECISION, CLASS_ID, OVERLAY (as in 01), INTERVAL (default: 0), BACKEND (auto|egl|cpu, default: auto)
#   you should see: `Detecting on 1 camera, pushing the 2x2 view to rtsp://127.0.0.1:8555/live; Ctrl-C to stop`,
#                   then at the end: `Stopped: ... frames analyzed, ... persons in the last one`
set -u
. "$(dirname "$0")/_common.sh"
OUT_URL=${1:-rtsp://127.0.0.1:8555/live}; shift || true
[ $# -ge 1 ] || set -- rtsp://127.0.0.1:8554/live
[ $# -le 4 ] || { echo "give 1 to 4 camera URLs" >&2; exit 1; }
LOG=detect_rtsp.log
INTERVAL=${INTERVAL:-0}; BACKEND=${BACKEND:-auto}
Q=(queue max-size-buffers=2 max-size-bytes=0 max-size-time=0)
LIVE_Q=(queue max-size-buffers=1 leaky=downstream)
read -r -a COMPOSER_ARR <<< "$COMPOSER"
read -r -a COMPOSER_OPTS_ARR <<< "$COMPOSER_OPTS"
read -r -a H264_DEC_ARR <<< "$H264_DEC"
read -r -a H264_ENC_ARR <<< "$H264_ENC"
read -r -a OVERLAY_ARR <<< "$OVERLAY"

P=(
  pandorayolov5preproc name=pre "backend=$BACKEND" "interval=$INTERVAL"
  ! "${Q[@]}"
  ! pandorayolov5infer name=inf "model=$MODEL" "precision=$PRECISION"
  ! "${Q[@]}"
  ! pandorayolov5post name=post "class-id=$CLASS_ID" post-messages=true
  "${COMPOSER_ARR[@]}" name=mix "background=$COMPOSER_BG" ${COMPOSER_OPTS_ARR[@]+"${COMPOSER_OPTS_ARR[@]}"}
)
i=0
for url in "$@"; do
  read -r -a _PAD_OPTS <<< "$(composer_pad_opts "$i" "$(( (i%2)*960 ))" "$(( (i/2)*540 ))" 960 540)"
  P+=("${_PAD_OPTS[@]}")
  i=$((i+1))
done
P+=(
  ! "${HW_CAPS},width=1920,height=1080"
  ! "${Q[@]}"
  ! "${H264_ENC_ARR[@]}" $(h264_enc_opts 6000000)
  ! h264parse
  ! rtspclientsink "location=$OUT_URL" protocols=tcp
)
i=0
for url in "$@"; do
  P+=(
    rtspsrc "location=$url" protocols=tcp latency=200 ! rtph264depay ! h264parse ! "${H264_DEC_ARR[@]}" ! "$HW_CAPS" ! "${LIVE_Q[@]}" ! "pre.sink_$i"
    "post.src_$i" ! "${Q[@]}" ! "${OVERLAY_ARR[@]}" ! "mix.sink_$i"
  )
  i=$((i+1))
done
cameras="$# camera"; [ $# -gt 1 ] && cameras="${cameras}s"
echo "Detecting on $cameras, pushing the 2x2 view to $OUT_URL; Ctrl-C to stop"
trap : INT
gst-launch-1.0 -e -m "${P[@]}" > "$LOG" 2>&1 & pid=$!
while kill -0 "$pid" 2> /dev/null; do
  if grep -q "^ERROR:" "$LOG" 2> /dev/null; then
    sleep 2; kill -INT "$pid" 2> /dev/null || true
    sleep 3; kill -KILL "$pid" 2> /dev/null || true
    break
  fi
  sleep 1
done
wait "$pid"; rc=$?
trap - INT
grep -q "^ERROR:" "$LOG" 2> /dev/null && rc=1
if [ "$rc" != 0 ]; then
  echo "Failed; see $LOG" >&2
  show_errors "$LOG"
  exit 1
fi
echo "Stopped: $(summarize "$LOG")"
