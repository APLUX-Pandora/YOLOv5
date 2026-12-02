# Sourced by the example scripts: board element names, the default model, the loadability check,
# and a summary of the pandora-detections messages in a `gst-launch-1.0 -m` log.
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/../basics/profile.sh"
MODEL=${MODEL:-$(cd "$HERE/../.." && pwd)/models/yolov5s}
CLASS_ID=${CLASS_ID:-0}
PRECISION=${PRECISION:-w8a8}
OVERLAY=${OVERLAY:-pandoraoverlay}
if ! gst-inspect-1.0 pandorayolov5 > /dev/null 2>&1; then
  echo "pandorayolov5 cannot be loaded; run first: source gstreamer/setup_env.sh" >&2
  exit 1
fi

# summarize LOG: "<analyzed> frames analyzed, <n> objects in the last one" (persons with CLASS_ID=0)
summarize() {
  local what=objects; [ "$CLASS_ID" = 0 ] && what=persons
  grep -oE "pandora-detections, stream=\(uint\)[0-9]+, pts=\(guint64\)[0-9]+, count=\(uint\)[0-9]+" "$1" \
    | awk -F'count=\\(uint\\)' -v what="$what" '{n++; last=$2} END {printf "%d frames analyzed, %d %s in the last one\n", n, last, what}'
}

# show_errors LOG: the first error lines, if any
show_errors() { grep -m3 -E "ERROR|error:|refused|not licensed" "$1" >&2 || true; }

# loop_source INPUT.mp4: sets SRC to a source that plays the video in a loop, without a pause at the end, in real
# time like a camera. multifilesrc loops a raw H.264 stream, so the video's H.264 stream is written once next to it
# (INPUT.h264). identity sync=true paces the file to the clock: unpaced, many decoders race through the files at
# start-up, and with some videos (the sample videos) one of 16 hardware decoders fails with a Codec2 error.
loop_source() {
  local h264="${1%.*}.h264" rate
  rate=$(gst-discoverer-1.0 "$1" 2> /dev/null | grep -m1 -oE "Frame rate: [0-9]+/[0-9]+" | cut -d" " -f3)
  [ -n "$rate" ] && [ "${rate%/*}" != 0 ] || rate=30/1   # some files declare none
  [ -s "$h264" ] || gst-launch-1.0 -q filesrc location="$1" ! qtdemux ! h264parse \
    ! video/x-h264,stream-format=byte-stream,alignment=au ! filesink location="$h264" > /dev/null 2>&1 \
    || { echo "cannot read the H.264 video in $1" >&2; exit 1; }
  SRC="multifilesrc location=$(realpath "$h264") loop=true caps=video/x-h264,stream-format=byte-stream,framerate=$rate ! h264parse ! identity sync=true"
}

# board_ip: this board's first network address, for the RTSP links printed by the examples
# The address of the interface with the default route (a board can have several), else the first address.
board_ip() {
  local ip; ip=$(ip -4 route get 1.1.1.1 2> /dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
  echo "${ip:-$(hostname -I 2> /dev/null | awk '{print $1}')}"
}
