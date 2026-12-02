#!/bin/bash
# Makes the examples' default input: examples/assets/street.jpg (public domain) as 10 s of 1080p30 H.264.
# The examples call it when no input is given; it does nothing if the file already exists.
#   usage: gstreamer/examples/_street_sample.sh [OUTPUT.mp4=street.mp4]
set -eu
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/../basics/profile.sh"
OUT=${1:-street.mp4}
[ -s "$OUT" ] && exit 0
gst-launch-1.0 -q filesrc location="$HERE/../../examples/assets/street.jpg" ! jpegdec ! videoconvert ! videoscale \
  ! video/x-raw,format=NV12,width=1920,height=1080,pixel-aspect-ratio=1/1 ! imagefreeze num-buffers=300 \
  ! video/x-raw,framerate=30/1 ! "$H264_ENC" control-rate=constant target-bitrate=4000000 ! h264parse \
  ! mp4mux ! filesink location="$OUT" > /dev/null 2>&1
echo "Made $OUT from examples/assets/street.jpg"
