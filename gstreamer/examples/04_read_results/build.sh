#!/bin/bash
# Builds read_results from read_results.c (needs gcc and the GStreamer development packages).
#   usage: gstreamer/examples/04_read_results/build.sh
#   you should see: `Built gstreamer/examples/04_read_results/read_results`
set -eu
cd "$(dirname "$0")"
gcc -O2 -Wall -o read_results read_results.c $(pkg-config --cflags --libs gstreamer-1.0 gstreamer-video-1.0) \
  && echo "Built gstreamer/examples/04_read_results/read_results"
