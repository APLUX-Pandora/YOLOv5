# Sourced by the example scripts: board element names, the default model, the loadability check,
# and a summary of the pandora-detections messages in a `gst-launch-1.0 -m` log.
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/../basics/profile.sh"
MODEL=${MODEL:-$(cd "$HERE/../.." && pwd)/models/yolov5s}
CLASS_ID=${CLASS_ID:-0}
PRECISION=${PRECISION:-w8a8}
OVERLAY=${OVERLAY:-pandoraoverlay}
for _elem in pandorayolov5preproc pandorayolov5infer pandorayolov5post; do
  if ! gst-inspect-1.0 "$_elem" > /dev/null 2>&1; then
    echo "$_elem cannot be loaded; run first: source gstreamer/setup_env.sh" >&2
    exit 1
  fi
done

# summarize LOG: "<analyzed> frames analyzed, <n> objects in the last one" (persons with CLASS_ID=0)
summarize() {
  local what=objects; [ "$CLASS_ID" = 0 ] && what=persons
  grep -oE "pandora-detections, stream=\(uint\)[0-9]+, pts=\(guint64\)[0-9]+, count=\(uint\)[0-9]+" "$1" \
    | awk -F'count=\\(uint\\)' -v what="$what" '{n++; last=$2} END {printf "%d frames analyzed, %d %s in the last one\n", n+0, last+0, what}'
}

# show_errors LOG: the first error lines, if any
show_errors() { grep -m3 -E "ERROR|error:|refused|not licensed" "$1" >&2 || true; }

# loop_source INPUT.mp4: sets SRC (string, for gst-rtsp-server) and SRC_ARGS (array, for gst-launch-1.0) to a source
# that plays the video in a loop, without a pause at the end, in real time like a camera. multifilesrc loops a raw
# H.264 stream, so the video's H.264 stream is written once next to it (INPUT.h264) using atomic temp-file replacement
# and timestamp freshness check.
loop_source() {
  local in="$1" dir base stem h264 tmp rate real_h264
  [ -f "$in" ] || { echo "input video not found: $in" >&2; exit 1; }
  dir=$(dirname "$in")
  base=$(basename "$in")
  stem="${base%.*}"
  h264="$dir/$stem.h264"
  rate=$(gst-discoverer-1.0 "$in" 2> /dev/null | grep -m1 -oE "Frame rate: [0-9]+/[0-9]+" | cut -d" " -f3)
  [ -n "$rate" ] && [ "${rate%/*}" != 0 ] || rate=30/1   # some files declare none
  if [ ! -s "$h264" ] || [ "$in" -nt "$h264" ]; then
    tmp="$h264.tmp.$$"
    if gst-launch-1.0 -q filesrc location="$in" ! qtdemux ! h264parse \
        ! video/x-h264,stream-format=byte-stream,alignment=au ! filesink location="$tmp" > /dev/null 2>&1 \
        && [ -s "$tmp" ]; then
      mv -f "$tmp" "$h264"
    else
      rm -f "$tmp"
      echo "cannot read the H.264 video in $in" >&2
      exit 1
    fi
  fi
  real_h264=$(realpath "$h264")
  SRC="multifilesrc location=\"$real_h264\" loop=true caps=video/x-h264,stream-format=byte-stream,framerate=$rate ! h264parse ! identity sync=true"
  SRC_ARGS=(multifilesrc "location=$real_h264" loop=true "caps=video/x-h264,stream-format=byte-stream,framerate=$rate" ! h264parse ! identity sync=true)
}

# board_ip: this board's first network address, for the RTSP links printed by the examples
board_ip() {
  local ip; ip=$(ip -4 route get 1.1.1.1 2> /dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
  echo "${ip:-$(hostname -I 2> /dev/null | awk '{print $1}')}"
}
