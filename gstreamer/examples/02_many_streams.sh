#!/bin/bash
# 02 Many streams with one model: decode N videos (1-32), detect on all of them with one pandorayolov5,
# combine them into one grid and serve it as one RTSP stream. The Web Demo's Video streams tab runs this pipeline.
# This is basics/08_mosaic.sh with the AI elements added after the decoders:
#   N x (video file, looped -> hardware decoder NV12) -> pandorayolov5 (pad pair sink_N / src_N per stream) -> pandoraoverlay
#   Hardware-decoded NV12 ($HW_CAPS) goes straight into pandorayolov5 (fused NV12 NEON fast path; do not insert videoconvert to RGB).
#     -> composer grid -> encoder -> RTP on a local UDP port -> gst-rtsp-server
#   The pipeline runs in gst-launch-1.0 and keeps running; gst-rtsp-server only forwards its stream to players.
#   (Many hardware streams inside gst-rtsp-server itself fail to import their buffers on this image.)
#   grid:  1920x1080; 1-4 streams 2x2, 5-9 3x3, 10-16 4x4, 17-25 5x5, 26-32 6x6
#   usage:  gstreamer/examples/02_many_streams.sh [INPUT.mp4=samples/videos/pedestrian_area.mp4] [N=16]
#           DETECT="1 3 5 7" gstreamer/examples/02_many_streams.sh   # detect on these streams only (0 to N-1)
#           every stream plays INPUT; without INPUT, samples/videos/pedestrian_area.mp4 is made as in 01
#   watch:  rtsp://<board-ip>:8554/overview, as in 01 (one player at a time). Ctrl-C stops both.
#   env:    DETECT (default: all streams), MODEL, PRECISION, CLASS_ID, OVERLAY, PORT (as in 01), ANALYSIS_FPS (frames analyzed per second per stream, default 10),
#           UDP_PORT (local port between the two, default 5600)
#   QCS8550 with this image decodes at most 16 streams in hardware next to the encoder, at any resolution.
#   you should see: `Serving 16 streams at rtsp://<board-ip>:8554/overview ...`, then every 5 s the board's load,
#                   for example `CPU 45% busy, memory 6.3 of 14.8 GB used` with 16 streams
set -u
. "$(dirname "$0")/_common.sh"
IN=${1:-samples/videos/pedestrian_area.mp4}; N=${2:-16}; PORT=${PORT:-8554}; UDP_PORT=${UDP_PORT:-5600}; LOG=many_streams.log
[ -n "${1:-}" ] || "$HERE/_street_sample.sh" "$IN" || exit 1
[ "$N" -ge 1 ] && [ "$N" -le 32 ] || { echo "N must be 1 to 32 (one pandorayolov5 takes up to 32 streams)" >&2; exit 1; }
DETECT=${DETECT:-$(seq -s ' ' 0 $((N - 1)))}
for i in $DETECT; do
  case $i in *[!0-9]*) echo "DETECT lists stream numbers, for example \"1 3 5 7\"" >&2; exit 1 ;; esac
  [ "$i" -lt "$N" ] || { echo "DETECT: there is no stream $i, streams are 0 to $((N - 1))" >&2; exit 1; }
done
loop_source "$IN"
G=2; while [ $((G * G)) -lt "$N" ]; do G=$((G + 1)); done   # smallest square grid that holds N
W=1920; H=1080; TW=$((W / G / 2 * 2)); TH=$((H / G / 2 * 2))
ulimit -n 65536   # each hardware decoder opens many file descriptors
P="pandorayolov5 name=det model=$MODEL precision=$PRECISION analysis-fps=${ANALYSIS_FPS:-10} class-id=$CLASS_ID"
P="$P $COMPOSER name=mix background=0 $COMPOSER_OPTS"
for i in $(seq 0 $((N-1))); do P="$P sink_$i::position=<$(( (i%G)*TW )),$(( (i/G)*TH ))> sink_$i::dimensions=<$TW,$TH>"; done
P="$P ! $HW_CAPS,width=$W,height=$H ! $QUEUE"
P="$P ! $H264_ENC control-rate=constant target-bitrate=8000000 idr-interval=30 ! h264parse"
P="$P ! rtph264pay pt=96 config-interval=1 ! udpsink host=127.0.0.1 port=$UDP_PORT sync=true"
for i in $(seq 0 $((N-1))); do
  # A stream is analyzed when it goes through a pad pair of pandorayolov5; the others go straight to the grid.
  case " $DETECT " in
    *" $i "*) P="$P $SRC ! $QUEUE ! $H264_DEC ! $HW_CAPS ! $QUEUE ! det.sink_$i det.src_$i ! $QUEUE ! $OVERLAY ! mix.sink_$i" ;;
    *)        P="$P $SRC ! $QUEUE ! $H264_DEC ! $HW_CAPS ! $QUEUE ! mix.sink_$i" ;;
  esac
done
RTP="application/x-rtp,media=video,clock-rate=90000,encoding-name=H264,payload=96"

gst-launch-1.0 -e $P > "$LOG" 2>&1 & pipeline=$!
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
    grep -q "Codec2 encountered" "$LOG" && echo "The board ran out of hardware video sessions: QCS8550 with this image runs at most 16 decoders next to the encoder, at any resolution." >&2
    show_errors "$LOG"; exit 1
  fi
  check_server
  c1=$(cpu)
  echo "$c0 $c1" | awk '{printf "CPU %.0f%% busy, ", 100*(($3-$1)-($4-$2))/($3-$1)}'
  awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END {printf "memory %.1f of %.1f GB used\n", (t-a)/1048576, t/1048576}' /proc/meminfo
  c0=$c1
done
