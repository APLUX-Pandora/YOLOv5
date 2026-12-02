# GStreamer

Add YOLOv5 object detection to video pipelines on the board. `pandorayolov5` is a GStreamer element: put it after the board's hardware decoder, and it finds the objects in every frame. `pandoraoverlay` draws the boxes. The same element runs every YOLOv5 size and precision, and your own trained YOLOv5: set `model` to its folder.

![Persons detected in a street video by pandorayolov5](assets/detect_file.jpg)

## Quick start

Decode a video file, detect the persons in it, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder ─► pandorayolov5 ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
                                   finds persons      draws boxes
```

On the board, from the Demo root, after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model):

```bash
source gstreamer/setup_env.sh          # makes the two elements loadable
gstreamer/examples/01_quick_start.sh   # serves the result as an RTSP stream
```

It prints the stream's address:

```text
pandorayolov5 and pandoraoverlay are ready
Made street.mp4 from examples/assets/street.jpg
Serving rtsp://<board-ip>:8554/detect (on the board itself: rtsp://127.0.0.1:8554/detect); Ctrl-C stops
```

On your computer, open that address in VLC (**Media › Open Network Stream**) or with ffplay:

```bash
ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/detect
```

You see the street video in a loop, with the persons boxed as in the picture above. Open the stream in one player at a time. To use your own H.264 video, pass it as an argument: `gstreamer/examples/01_quick_start.sh my_video.mp4`. Press Ctrl-C on the board to stop.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects:

```text
multifilesrc location=street.h264 loop=true ... ! h264parse   read the video, in a loop
  ! qtic2vdec ! video/x-raw(memory:GBM),format=NV12          decode in hardware
  ! pandorayolov5 model=models/yolov5s precision=w8a8 class-id=0   detect persons
  ! pandoraoverlay                                           draw the boxes
  ! qtic2venc ... ! h264parse ! rtph264pay name=pay0          encode in hardware, send as RTSP
```

To add detection to a pipeline of your own, insert `pandorayolov5 model=models/yolov5s precision=w8a8` right after the decoder, and `pandoraoverlay` after it if you want the boxes drawn. `pandorayolov5` natively accepts hardware-decoded `NV12` (as well as system-memory `NV12`, `RGB`, and `BGR`), automatically detects format and colorimetry (`BT.601` / `BT.709`), and runs the fused `pandora-vision` NV12 NEON preprocessing fast path with no extra parameters. Do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorayolov5` on decoded video streams; doing so adds CPU color-conversion overhead and bypasses the fused NV12 fast path.

### Change the settings

| Property | Default | Meaning |
| --- | --- | --- |
| `model` | — | Model folder: `models/yolov5s`, another downloaded size, or your own model ([Model setup](../docs/MODEL_SETUP.md)) |
| `precision` | the model's default (`w8a8`) | `w8a8` or `fp16`, from the precisions you downloaded (`w8a16` for your own AIMO conversion) |
| `class-id` | `-1` (all classes) | Keep one class only, for example `0` for persons; the ids are the indexes of `labels` in the model folder's `model.json` ([list them](PLUGIN_API.md#classes)) |
| `score-threshold` | `0.25` | Minimum score of a box |
| `iou-threshold` | `0.45` | Overlap above which two boxes of one class are merged |
| `analysis-fps` | `10` | Frames analyzed per second in each stream; the frames in between pass with the latest boxes |

The examples detect persons; set `CLASS_ID` for another class, for example `CLASS_ID=2 gstreamer/examples/01_quick_start.sh` for cars, or `CLASS_ID=-1` for all classes. All examples run YOLOv5s in w8a8; set `MODEL` and `PRECISION` to choose another downloaded model folder and precision. In your own code you can change the thresholds, `class-id` and `analysis-fps` while the pipeline runs; `model` and `precision` are read when it starts, so stop the pipeline to switch. Every property and the format of the results are in [PLUGIN_API.md](PLUGIN_API.md).

## GStreamer basics

New to GStreamer or to the board's video elements? Start with the [GStreamer basics](basics/README.md): ten short steps without AI, each runnable in a minute. They cover hardware decoding and encoding, serving, pulling and pushing RTSP streams, combining streams into one view, snapshots, and running a pipeline from a C program. They are the same in every Pandora GStreamer Demo, and the examples below build on them.

## Examples

Advanced uses. Run them on the board from the Demo root, after `source gstreamer/setup_env.sh`.

| Example | What it does |
| --- | --- |
| [02 Many streams](#02-many-streams) | Decodes 16 videos, detects in all of them with one `pandorayolov5`, combines them into a 4×4 grid and serves it as one RTSP stream. The Web Demo's **Video streams** tab runs the same kind of pipeline, with a model per stream. |
| [03 RTSP cameras](#03-rtsp-cameras) | Pulls 1–4 RTSP cameras, detects in them and pushes a 2×2 view to an RTSP server |
| [04 Read the results](#04-read-the-results) | Reads the label, confidence and box of each detection in your own Python or C code |
| [05 Input formats](#05-input-formats) | Compares the recommended hardware-decoded `NV12` fast path against the `RGB` input path on the same video |

### 02 Many streams

```bash
gstreamer/examples/02_many_streams.sh                  # 16 streams of street.mp4
gstreamer/examples/02_many_streams.sh my_video.mp4 9   # your video, 9 streams in a 3×3 grid
DETECT="1 3 5 7" gstreamer/examples/02_many_streams.sh  # 16 streams, detect on 1, 3, 5 and 7 only
```

Open `rtsp://<board-ip>:8554/overview` as in the quick start: the grid plays at the video's frame rate, 30 fps for `street.mp4`. Meanwhile the board prints its load every 5 seconds, for example `CPU 47% busy, memory 5.6 of 14.8 GB used` with 16 streams.

One `pandorayolov5` serves all the streams with one model, up to 32 streams. You choose which streams it analyzes by how you connect them: a stream that does not go through it passes undetected ([Choose the streams](PLUGIN_API.md#choose-the-streams)). Streams are numbered from 0. QCS8550 with this image decodes at most 16 streams in hardware. The examples play video files in real time, as a camera would; the [sample videos](../demo/README.md) also run 16 streams.

### 03 RTSP cameras

To try it on one board, start a camera and a receiving server in two other terminals, then the example:

```bash
gstreamer/basics/05_rtsp_serve.sh street.mp4   # terminal 1, the camera: street.mp4 from the quick start
gstreamer/basics/05_rtsp_serve.sh --record     # terminal 2, the receiving server: writes received.ts
gstreamer/examples/03_detect_rtsp.sh           # terminal 3; Ctrl-C after a few seconds
```

It prints `Stopped: 100 frames analyzed, 8 persons in the last one`, and `received.ts` holds the 2×2 view with the boxes. With real cameras, pass the server first and then the cameras: `gstreamer/examples/03_detect_rtsp.sh rtsp://server/out rtsp://camera1/stream rtsp://camera2/stream`.

### 04 Read the results

```bash
/usr/bin/python3 gstreamer/examples/04_read_results/read_results.py
gstreamer/examples/04_read_results/build.sh && gstreamer/examples/04_read_results/read_results   # the same in C
```

Both print the boxes once a second:

```text
frame 30: 10 persons
  person 73% at 1032,508 38x94
  person 72% at 706,524 88x258
  ...
end of stream after 300 frames
```

Put your own logic where the boxes are printed. The Python version runs with the system Python, which has the GStreamer bindings (`python3-gi`); the Demo's virtual environment does not.

### 05 Input formats

Compare hardware-decoded `NV12` passed directly into `pandorayolov5` (recommended fast path, no `videoconvert`) against system-memory `RGB` input (for software RGB sources such as OpenCV or `appsrc`) on the same video:

```bash
gstreamer/examples/05_input_formats.sh                  # runs both NV12 and RGB (FORMAT=all)
FORMAT=nv12 gstreamer/examples/05_input_formats.sh      # NV12 fast path only
FORMAT=rgb  gstreamer/examples/05_input_formats.sh      # RGB input path only
```

Output:

```text
[nv12] Hardware-decoded NV12 direct into pandorayolov5 (recommended fused NV12 NEON fast path, no videoconvert)
  result: 86 frames analyzed, 10 persons in the last one | elapsed: 0.82 s (300 frames, 365.9 fps)
[rgb]  Software RGB input path (for OpenCV / appsrc RGB sources; do not insert videoconvert on NV12 streams)
  result: 100 frames analyzed, 8 persons in the last one | elapsed: 8.83 s (300 frames, 34.0 fps)
```

Use direct `NV12` for hardware-decoded video and camera pipelines; never insert `videoconvert` to convert `NV12` to `RGB` before `pandorayolov5`. Use `RGB` input only when frames are already produced in software RGB.

## Requirements

Ubuntu 22.04 or later on aarch64, with GStreamer 1.20 or later and the Qualcomm IM SDK elements. Built and tested on QCS8550 with the Aidlux Ubuntu 22.04 image. You also need a device license: without a valid one (`sudo lms check`), `pandorayolov5` refuses to start and reports the authorization error. On another board image, change only [basics/profile.sh](basics/profile.sh), which names the decoder, encoder and composer.

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): pads, properties, outputs, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: the two elements; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment
