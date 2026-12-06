#!/bin/bash
# 03 Detect persons on 1-4 RTSP cameras and push one 2x2 view with the boxes to an RTSP server.
# This is basics/06_rtsp_pull.sh for each camera, combined with 08_mosaic.sh and 07_rtsp_push.sh:
#   N x (rtspsrc -> rtph264depay -> h264parse -> hardware decoder NV12) -> pandorayolov5 -> pandoraoverlay
#   Hardware-decoded NV12 ($HW_CAPS) goes straight into pandorayolov5 (fused NV12 NEON fast path; do not insert videoconvert to RGB).
#     -> composer 2x2 -> encoder -> rtspclientsink
#   adds to basics 06-08:  one pandorayolov5 for all cameras (pad pair sink_N / src_N per camera),
#                          then pandoraoverlay on each camera
#   usage:  gstreamer/examples/03_detect_rtsp.sh [OUTPUT_URL=rtsp://127.0.0.1:8555/live] [CAMERA_URL ...=rtsp://127.0.0.1:8554/live]
#           To try it on one board, first start in two other terminals:
#             gstreamer/basics/05_rtsp_serve.sh samples/videos/pedestrian_area.mp4   the camera (samples/videos/pedestrian_area.mp4 from 01; without it, a test pattern)
#             gstreamer/basics/05_rtsp_serve.sh --record     the receiving server; writes received.ts
#           Stop with Ctrl-C, or it stops when the camera stream ends.
#   env:    MODEL, PRECISION, CLASS_ID, OVERLAY (as in 01), ANALYSIS_FPS (frames analyzed per second per camera, default 10)
#   you should see: `Detecting on 1 camera, pushing the 2x2 view to rtsp://127.0.0.1:8555/live; Ctrl-C to stop`,
#                   then at the end: `Stopped: 100 frames analyzed, 8 persons in the last one`
set -u
. "$(dirname "$0")/_common.sh"
OUT_URL=${1:-rtsp://127.0.0.1:8555/live}; shift || true
[ $# -ge 1 ] || set -- rtsp://127.0.0.1:8554/live
[ $# -le 4 ] || { echo "give 1 to 4 camera URLs" >&2; exit 1; }
LOG=detect_rtsp.log
Q="queue max-size-buffers=2 max-size-bytes=0 max-size-time=0"
P="pandorayolov5 name=det model=$MODEL precision=$PRECISION class-id=$CLASS_ID analysis-fps=${ANALYSIS_FPS:-10} post-messages=true"
P="$P $COMPOSER name=mix background=0 $COMPOSER_OPTS"
i=0
for url in "$@"; do P="$P sink_$i::position=<$(( (i%2)*960 )),$(( (i/2)*540 ))> sink_$i::dimensions=<960,540>"; i=$((i+1)); done
P="$P ! $HW_CAPS,width=1920,height=1080 ! $Q"   # no framerate: cameras do not always send one
P="$P ! $H264_ENC control-rate=constant target-bitrate=6000000 ! h264parse ! rtspclientsink location=$OUT_URL protocols=tcp"
i=0
for url in "$@"; do
  P="$P rtspsrc location=$url protocols=tcp latency=200 ! rtph264depay ! h264parse ! $H264_DEC ! $HW_CAPS ! $Q ! det.sink_$i"
  P="$P det.src_$i ! $Q ! $OVERLAY ! mix.sink_$i"
  i=$((i+1))
done
cameras="$# camera"; [ $# -gt 1 ] && cameras="${cameras}s"
echo "Detecting on $cameras, pushing the 2x2 view to $OUT_URL; Ctrl-C to stop"
# Ctrl-C reaches gst-launch-1.0, which ends the stream cleanly (-e); the script then prints the summary.
trap : INT
gst-launch-1.0 -e -m $P > "$LOG" 2>&1 & pid=$!
# After an error (for example a Codec2 failure) gst-launch-1.0 may not exit by itself, so stop it.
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
