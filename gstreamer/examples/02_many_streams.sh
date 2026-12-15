#!/bin/bash
# 02 Many streams with one model: decode N videos (1-32), run straight-line three-element batched detection
# (pandorayolov5preproc -> pandorayolov5infer -> pandorayolov5post), combine into one grid and serve as RTSP.
# This is basics/08_mosaic.sh with the split three-element AI chain added after the decoders:
#   N x (video file, looped -> hardware decoder NV12 GBM) -> pre.sink_N -> queue -> infer -> queue -> post.src_N
#     -> pandoraoverlay -> composer grid -> encoder -> RTP on a local UDP port -> gst-rtsp-server
#   Hardware-decoded NV12 ($HW_CAPS) goes straight into pandorayolov5preproc (Adreno EGL zero-copy fast path;
#   do not insert videoconvert to RGB).
#   grid:  1920x1080; 1-4 streams 2x2, 5-9 3x3, 10-16 4x4, 17-25 5x5, 26-32 6x6
#   usage:  gstreamer/examples/02_many_streams.sh [INPUT.mp4=samples/videos/pedestrian_area.mp4] [N=16]
#           DETECT="1 3 5 7" gstreamer/examples/02_many_streams.sh   # detect on these streams only (0 to N-1)
#           INTERVAL=1 gstreamer/examples/02_many_streams.sh          # infer every 2nd frame, reuse boxes on skipped frames
#   watch:  rtsp://<board-ip>:8554/overview, as in 01 (one player at a time). Ctrl-C stops both.
#   env:    DETECT (default: all streams), INTERVAL (default: 0), BACKEND (auto|egl|cpu, default: auto),
#           MODEL, PRECISION, CLASS_ID, OVERLAY, PORT (as in 01), UDP_PORT (default: 5600)
#   you should see: `Serving 16 streams at rtsp://<board-ip>:8554/overview ...`, then every 5 s the board's load
set -u
. "$(dirname "$0")/_common.sh"
IN=${1:-samples/videos/pedestrian_area.mp4}; N=${2:-16}; PORT=${PORT:-8554}; UDP_PORT=${UDP_PORT:-5600}; LOG=many_streams.log
INTERVAL=${INTERVAL:-0}; BACKEND=${BACKEND:-auto}
[ "$N" -ge 1 ] && [ "$N" -le 32 ] || { echo "N must be 1 to 32 (one preproc/infer/post chain takes up to 32 streams)" >&2; exit 1; }
DETECT=${DETECT:-$(seq -s ' ' 0 $((N - 1)))}
NORM_DETECT=""
for i in $DETECT; do
  case $i in ""|*[!0-9]*) echo "DETECT lists stream numbers, for example \"1 3 5 7\"" >&2; exit 1 ;; esac
  num=$((10#$i))
  [ "$num" -lt "$N" ] || { echo "DETECT: there is no stream $num, streams are 0 to $((N - 1))" >&2; exit 1; }
  NORM_DETECT="$NORM_DETECT $num"
done
loop_source "$IN"
G=2; while [ $((G * G)) -lt "$N" ]; do G=$((G + 1)); done   # smallest square grid that holds N
W=1920; H=1080; TW=$((W / G / 2 * 2)); TH=$((H / G / 2 * 2))
ulimit -n 65536   # each hardware decoder opens many file descriptors
read -r -a QUEUE_ARR <<< "$QUEUE"
read -r -a COMPOSER_ARR <<< "$COMPOSER"
read -r -a COMPOSER_OPTS_ARR <<< "$COMPOSER_OPTS"
read -r -a H264_DEC_ARR <<< "$H264_DEC"
read -r -a H264_ENC_ARR <<< "$H264_ENC"
read -r -a OVERLAY_ARR <<< "$OVERLAY"

P=(
  pandorayolov5preproc name=pre "backend=$BACKEND" "interval=$INTERVAL"
  ! "${QUEUE_ARR[@]}"
  ! pandorayolov5infer name=inf "model=$MODEL" "precision=$PRECISION"
  ! "${QUEUE_ARR[@]}"
  ! pandorayolov5post name=post "class-id=$CLASS_ID"
  "${COMPOSER_ARR[@]}" name=mix background=0 ${COMPOSER_OPTS_ARR[@]+"${COMPOSER_OPTS_ARR[@]}"}
)
for i in $(seq 0 $((N-1))); do
  P+=("sink_$i::position=<$(( (i%G)*TW )),$(( (i/G)*TH ))>" "sink_$i::dimensions=<$TW,$TH>")
done
P+=(
  ! "${HW_CAPS},width=$W,height=$H"
  ! "${QUEUE_ARR[@]}"
  ! "${H264_ENC_ARR[@]}" control-rate=constant target-bitrate=8000000 idr-interval=30
  ! h264parse
  ! rtph264pay pt=96 config-interval=1
  ! udpsink host=127.0.0.1 "port=$UDP_PORT" sync=true
)
for i in $(seq 0 $((N-1))); do
  case " $NORM_DETECT " in
    *" $i "*)
      P+=(
        "${SRC_ARGS[@]}" ! "${QUEUE_ARR[@]}" ! "${H264_DEC_ARR[@]}" ! "$HW_CAPS" ! "${QUEUE_ARR[@]}" ! "pre.sink_$i"
        "post.src_$i" ! "${QUEUE_ARR[@]}" ! "${OVERLAY_ARR[@]}" ! "mix.sink_$i"
      )
      ;;
    *)
      P+=("${SRC_ARGS[@]}" ! "${QUEUE_ARR[@]}" ! "${H264_DEC_ARR[@]}" ! "$HW_CAPS" ! "${QUEUE_ARR[@]}" ! "mix.sink_$i")
      ;;
  esac
done
RTP="application/x-rtp,media=video,clock-rate=90000,encoding-name=H264,payload=96"

gst-launch-1.0 -e "${P[@]}" > "$LOG" 2>&1 & pipeline=$!
gst-rtsp-server -a 0.0.0.0 -p "$PORT" -m /overview \
  "( udpsrc port=$UDP_PORT caps=$RTP ! rtph264depay ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1 )" \
  > rtsp_server.log 2>&1 & server=$!
stop() { kill -INT $pipeline 2> /dev/null; kill $server 2> /dev/null; sleep 2; kill -KILL $pipeline $server 2> /dev/null; }
check_server() {
  if ! kill -0 $server 2> /dev/null; then
    stop; echo "The RTSP server stopped; see rtsp_server.log" >&2
    [ -s rtsp_server.log ] && cat rtsp_server.log >&2
    exit 1
  fi
}
trap 'stop; exit 0' INT TERM
sleep 1
check_server
echo "Serving $N streams at rtsp://$(board_ip):$PORT/overview (on the board itself: rtsp://127.0.0.1:$PORT/overview); Ctrl-C stops"
cpu() { awk '/^cpu /{print $2+$3+$4+$5+$6+$7+$8, $5+$6}' /proc/stat; }
c0=$(cpu)
while sleep 5; do
  if ! kill -0 $pipeline 2> /dev/null || grep -q "^ERROR:" "$LOG"; then
    stop; echo "The pipeline stopped; see $LOG" >&2
    grep -q "Codec2 encountered" "$LOG" && echo "The device ran out of hardware video decoder sessions; reduce N." >&2
    show_errors "$LOG"; exit 1
  fi
  check_server
  c1=$(cpu)
  echo "$c0 $c1" | awk '{printf "CPU %.0f%% busy, ", 100*(($3-$1)-($4-$2))/($3-$1)}'
  awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END {printf "memory %.1f of %.1f GB used\n", (t-a)/1048576, t/1048576}' /proc/meminfo
  c0=$c1
done
