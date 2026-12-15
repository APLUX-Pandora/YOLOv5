# GStreamer

Run YOLOv5 object detection directly inside hardware-accelerated GStreamer video pipelines on Qualcomm edge devices. `pandorayolov5preproc`, `pandorayolov5infer`, and `pandorayolov5post` form a three-stage pipelined GStreamer chain: put them straight after the board's hardware decoder, and they batch, infer on the NPU, and attach detection metadata with 100% frame-accurate synchronization. `pandoraoverlay` draws the bounding boxes on the video frames.

![YOLOv5 GStreamer detection frame](assets/detect_file.jpg)

## Quick start

Decode a video file, detect persons on the NPU, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder ─► pandorayolov5preproc ─► pandorayolov5infer ─► pandorayolov5post ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
               NV12 (DMA-BUF)      EGL / CPU NEON        QNN NPU batch         decode & ROI meta    draw boxes
```

On the board, from the Demo root, after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model):

```bash
source gstreamer/setup_env.sh          # makes the elements loadable
gstreamer/examples/01_quick_start.sh   # serves the result as an RTSP stream
```

It prints the stream's address:

```text
Serving rtsp://<board-ip>:8554/detect (on the board itself: rtsp://127.0.0.1:8554/detect); Ctrl-C stops
```

On your computer, open that address in VLC (**Media › Open Network Stream**) or with ffplay:

```bash
ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/detect
```

You will see the bundled street video (`samples/videos/pedestrian_area.mp4`) looping smoothly with bounding boxes and confidence labels around each detected person. Open the stream in one player at a time. Pass your own H.264 `.mp4` as the first argument (`gstreamer/examples/01_quick_start.sh my_video.mp4`). Press `Ctrl-C` on the board to stop the server.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects:

```text
multifilesrc loop=true ! h264parse ! identity sync=true   # loop the video in real time
  ! $H264_DEC ! $HW_CAPS                                  # hardware decode straight to GBM NV12 (do not convert to RGB)
  ! queue ! pandorayolov5preproc                          # unified EGL zero-copy letterbox preprocessing (Adreno / Mesa Freedreno)
  ! queue ! pandorayolov5infer model=models/yolov5s precision=w8a8  # batched QNN NPU inference
  ! queue ! pandorayolov5post class-id=0                  # stateless decode, NMS, and ROI metadata attachment
  ! pandoraoverlay                                        # draw bounding boxes on NV12
  ! $H264_ENC ! h264parse ! rtph264pay name=pay0          # hardware encode and serve over RTSP
```

To add YOLOv5 detection to a pipeline of your own, insert `queue ! pandorayolov5preproc ! queue ! pandorayolov5infer model=models/yolov5s precision=w8a8 ! queue ! pandorayolov5post` right after the hardware decoder, and `pandoraoverlay` after it.

### Change the settings

| Property | Element | Default | Meaning |
| --- | --- | --- | --- |
| `model` / `precision` | `pandorayolov5infer` | — / `w8a8` | Model directory (`models/yolov5s`, etc.) and precision (`w8a8`, `w8a16`, `fp16`) |
| `interval` | `pandorayolov5preproc` | `0` | Frames skipped between inferences (`0` = every frame, `1` = every 2nd frame); live-adjustable |
| `backend` | `pandorayolov5preproc` | `auto` | `auto` (EGL for DMA-BUF NV12 on QTI Adreno / Mesa Freedreno + CPU NEON fallback), `egl`, or `cpu` |
| `class-id` | `pandorayolov5post` | `-1` (`0` in examples) | Single class index (`0` = person) or `-1` for all [classes](PLUGIN_API.md#classes) |
| `score-threshold` | `pandorayolov5post` | `0.25` | Minimum detection confidence score (`0.01..1.0`); live-adjustable |

The examples read these through environment variables (`MODEL`, `PRECISION`, `CLASS_ID`, `INTERVAL`, `BACKEND`, `PORT`). `interval`, `score-threshold`, `iou-threshold`, and `class-id` can also be changed live while the pipeline is running. See [PLUGIN_API.md](PLUGIN_API.md) for every property, caps format, and output field.

## GStreamer basics

New to GStreamer or to the board's video elements? Start with the [GStreamer basics](basics/README.md): ten short steps without AI, each runnable in a minute. They cover hardware decoding and encoding, serving, pulling and pushing RTSP streams, combining streams into one view, snapshots, and running a pipeline from a C program. They are the same in every Pandora GStreamer Demo, and the examples below build on them.

## Examples

Advanced uses. Run them on the board from the Demo root, after `source gstreamer/setup_env.sh`.

| Example | What it does |
| --- | --- |
| [02 Many streams](#02-many-streams) | Decode `N` videos, batch all analyzed streams through one 3-element chain, compose a grid, and serve RTSP; [demo/gstreamer/](../demo/README.md) runs the same pipeline with a web control panel |
| [03 Detect RTSP](#03-detect-rtsp) | Pull 1–4 live RTSP cameras with leaky low-latency queues, detect, and push a 2×2 RTSP stream |
| [04 Read the results](#04-read-the-results) | Read `GstVideoRegionOfInterestMeta` boxes in your own Python or C code |
| [05 Input formats](#05-input-formats) | Compare DMA-BUF NV12 EGL (`Pandora::VisionEgl`), NV12 CPU NEON, and software RGB paths on the same video |

### 02 Many streams

```bash
gstreamer/examples/02_many_streams.sh                                        # 16 streams, all analyzed
gstreamer/examples/02_many_streams.sh samples/videos/pedestrian_area.mp4 8   # 8 streams
DETECT="0 1 2 3" INTERVAL=1 gstreamer/examples/02_many_streams.sh            # subset + interval=1
```

Open `rtsp://<board-ip>:8554/overview` in VLC or `ffplay`. Hardware decoder session limits and achievable multi-stream throughput depend on the target SoC, model size, precision, and `interval` setting.

### 03 Detect RTSP

Pulls 1–4 live RTSP cameras with `queue max-size-buffers=1 leaky=downstream` before `pandorayolov5preproc` so frames never queue up behind a slower network or NPU burst, and pushes a 2×2 mosaic to an RTSP server:

```bash
# Terminal 1 (mock camera) & Terminal 2 (mock recorder):
gstreamer/basics/05_rtsp_serve.sh samples/videos/pedestrian_area.mp4
gstreamer/basics/05_rtsp_serve.sh --record

# Terminal 3:
gstreamer/examples/03_detect_rtsp.sh rtsp://127.0.0.1:8555/live rtsp://127.0.0.1:8554/live
```

### 04 Read the results

Reads `GstVideoRegionOfInterestMeta` (`ObjectDetection`) from every frame in Python (use system `/usr/bin/python3` with `python3-gi`) or C:

```bash
/usr/bin/python3 gstreamer/examples/04_read_results/read_results.py
gstreamer/examples/04_read_results/build.sh
gstreamer/examples/04_read_results/read_results
```

Sample output:

```text
frame 30: 10 persons
  person 85% at 4,264 203x631
  person 76% at 1226,8 594x1051
  person 72% at 1744,164 175x663
```

Put your own application logic in `on_frame` where the boxes are printed.

### 05 Input formats

Compares all three input/preprocessing paths on the same sample video (`FORMAT=egl|cpu|rgb|all`):

```bash
gstreamer/examples/05_input_formats.sh
```

It runs the hardware-decoded DMA-BUF `NV12` EGL path (recommended, zero-copy across QCS8550 QTI Adreno and IQ-series Mesa Freedreno), the hardware-decoded `NV12` CPU NEON fallback path, and the software `RGB` input path (for OpenCV / `appsrc` RGB sources), printing the frame count and elapsed time for each.

Keep hardware-decoded `NV12` connected directly into `pandorayolov5preproc`; avoid inserting `videoconvert` to `RGB`, which adds significant CPU overhead.

## Requirements

Linux aarch64 with GStreamer 1.20+ and the board's hardware video plugins (listed in `basics/profile.sh`), plus `python3-gi` for Python examples and the GStreamer Web Demo. You also need a device license: without a valid one (`sudo lms check`), `pandorayolov5infer` refuses to start and reports the authorization error. On another board image, change only [basics/profile.sh](basics/profile.sh), which names the decoder, encoder and composer.

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): pads, caps, properties for `preproc` / `infer` / `post`, classes, outputs, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: `libgstpandorayolov5.so` and `libgstpandoraoverlay.so`; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment
