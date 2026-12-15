# GStreamer plugin API

`gstreamer/plugins/libgstpandorayolov5.so` · elements `pandorayolov5preproc`, `pandorayolov5infer`, `pandorayolov5post` · Split three-stage YOLOv5 object detection on the Qualcomm NPU with unified `Pandora::VisionEgl` (QTI Adreno & Mesa Freedreno) zero-copy DMA-BUF NV12 preprocessing for single and multi-stream video pipelines.

Back to the [GStreamer guide](README.md).

## Load the element

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandorayolov5preproc
gst-inspect-1.0 pandorayolov5infer
gst-inspect-1.0 pandorayolov5post
gst-inspect-1.0 pandoraoverlay
```

`pandorayolov5infer` loads the encrypted YOLOv5 model when transitioning `NULL -> READY`. If the device has no valid license (`sudo lms check`), the model directory is missing, the target precision is not downloaded, or `device-id` is invalid for the board, `pandorayolov5infer` refuses to start and posts an explicit error on the GStreamer bus.

## Pads and caps

| Element | Pad | Direction | Caps |
| --- | --- | --- | --- |
| `pandorayolov5preproc` | `sink_%u` (request, up to `max-batch`) | sink | `video/x-raw(memory:GBM), format=NV12`; `video/x-raw, format={ NV12, RGB, BGR }` |
| `pandorayolov5preproc` | `src` (always) | src | `application/x-pandora-yolov5-tensor, width=(int)W, height=(int)H, format=(string)RGB` |
| `pandorayolov5infer` | `sink` (always) | sink | `application/x-pandora-yolov5-tensor, width=(int)W, height=(int)H, format=(string)RGB` |
| `pandorayolov5infer` | `src` (always) | src | `application/x-pandora-yolov5-output` |
| `pandorayolov5post` | `sink` (always) | sink | `application/x-pandora-yolov5-output` |
| `pandorayolov5post` | `src_%u` (request) | src | `video/x-raw(memory:GBM), format=NV12`; `video/x-raw, format={ NV12, RGB, BGR }` |

Streams enter `pandorayolov5preproc` on request pads `sink_%u` (stream indices may be non-contiguous; requests beyond `max-batch` are refused) and exit `pandorayolov5post` on matching request pads `src_%u` with the original video buffer and attached detection metadata.

`pandorayolov5preproc` negotiates the model input width and height automatically from downstream `pandorayolov5infer` caps (supporting custom input sizes with zero algorithm properties on `preproc`). On hardware-decoded DMA-BUF `NV12` (QCS8550 `video/x-raw(memory:GBM), format=NV12` or IQ-series V4L2 `GstDmabufMemory`), `pandorayolov5preproc` defaults to unified `pandora-vision` (`Pandora::VisionEgl`) **EGL 1.5 + GLES 3.2 Compute Shader** zero-copy DMA-BUF import across both QTI Adreno and mainline Mesa Freedreno (zero `LD_PRELOAD` required), and automatically falls back to fused `pandora-vision` CPU NEON for system-memory `NV12`/`RGB`/`BGR` or platforms without a hardware GPU. **Do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorayolov5preproc`** on decoded video streams.

Straight-line serial single-stream fragment:

```bash
qtic2vdec ! "video/x-raw(memory:GBM),format=NV12" \
  ! queue ! pandorayolov5preproc \
  ! queue ! pandorayolov5infer model=models/yolov5s precision=w8a8 \
  ! queue ! pandorayolov5post class-id=0 score-threshold=0.25 \
  ! pandoraoverlay ! ...
```

### Choose the model and precision

Set `model` on `pandorayolov5infer` to any YOLOv5 model directory containing `model.json` and `<soc>/<precision>/<name>.bin.aidem` (for example `models/yolov5s`, `models/yolov5n`, `models/yolov5m`, `models/yolov5l`, `models/yolov5x`, or a custom model directory). Set `precision` to `w8a8`, `w8a16`, or `fp16` (empty uses `default_precision` from `model.json`). Missing files or unsupported precisions for the current SoC fail immediately at `NULL -> READY` with the exact missing path or available precisions. To switch model or precision, stop the pipeline (`NULL`), update `model` / `precision`, and restart.

### Choose the streams

Connect only the streams you want analyzed to `pre.sink_%u` and `post.src_%u`; unanalyzed streams bypass the chain directly to the composer or sink. To run a different model, precision, or threshold set on another subset of streams, add a second `preproc -> infer -> post` chain in the same pipeline.

## Properties

### `pandorayolov5preproc`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `backend` | enum | `auto` | `auto`, `egl`, `cpu` | at start | Preprocessing backend: `auto` uses `Pandora::VisionEgl` (QTI Adreno / Mesa Freedreno) for DMA-BUF NV12 with CPU NEON fallback |
| `batch-timeout-ms` | uint | `40` | `1..1000` | at start | Maximum wait (ms) to gather frames across active streams into one batch |
| `max-batch` | uint | `32` | `1..32` | at start | Maximum number of streams/frames batched together; excess `sink_%u` requests are refused |
| `model` | string | `NULL` | path | at start | Optional fallback model directory to read input dimensions when not linked to `pandorayolov5infer` |
| `interval` | uint | `0` | `0..1000` | live | Frames skipped between inferences per stream (`0` = every frame, `1` = every 2nd frame, `2` = every 3rd frame); skipped frames pass straight through reusing the last boxes |
| `batches` | uint64 | `0` | `0..MAX` | read-only | Total batches emitted so far |
| `egl-active` | boolean | `FALSE` | `TRUE` / `FALSE` | read-only | `TRUE` when `Pandora::VisionEgl` (EGL 1.5 + GLES 3.2 Compute Shader) preprocessing is active |

### `pandorayolov5infer`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `model` | string | `NULL` | path | at start | YOLOv5 model directory (`model.json` and `<soc>/<precision>/` files) |
| `precision` | string | `NULL` | `w8a8`, `w8a16`, `fp16`, or empty | at start | Model precision; empty uses `default_precision` from `model.json` |
| `performance-mode` | enum | `burst` | `burst`, `sustained-high-performance`, `high-performance`, `balanced`, `power-saver`, `high-power-saver`, `low-power-saver`, `low-balanced` | at start | Pandora Runtime NPU performance mode |
| `priority` | enum | `normal` | `low`, `normal`, `normal-high`, `high` | at start | Pandora Runtime NPU execution priority |
| `device-id` | uint | `0` | `0..15` | at start | NPU device ID forwarded to `pandora_runtime_config_t.device_id` (`0` on single-NPU SoCs; `0` or `1` on dual-NPU devices); invalid IDs fail at start without fallback |
| `batches` | uint64 | `0` | `0..MAX` | read-only | Total NPU inference batches executed so far |
| `last-inference-ms` | double | `0.0` | `0.0..1e9` | read-only | Duration in milliseconds of the last NPU batch execution |

### `pandorayolov5post`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `score-threshold` | float | `0.25` | `0.01..1.0` | live | Minimum `objectness x class` confidence score |
| `iou-threshold` | float | `0.45` | `0.0..1.0` | live | Per-class greedy NMS IoU threshold |
| `class-id` | int | `-1` | `-1..4095` | live | Keep a single class index (`0` = `person` in COCO models), or `-1` for all classes |
| `attach-meta` | boolean | `TRUE` | `TRUE` / `FALSE` | live | Attach `GstVideoRegionOfInterestMeta` (`ObjectDetection`) to each output frame |
| `post-messages` | boolean | `FALSE` | `TRUE` / `FALSE` | live | Post a `pandora-detections` element message on the bus per frame |
| `frames` | uint64 | `0` | `0..MAX` | read-only | Total output frames emitted across all streams |

"at start" properties take effect on `NULL -> READY` (or `READY -> PAUSED` for `preproc` backend setup). "live" properties (`preproc.interval` and all `post` controls) are thread-safe and take effect immediately on the next batch without restarting the pipeline.

## Set properties

Pipeline description:

```bash
gst-launch-1.0 ... ! queue ! pandorayolov5preproc backend=auto interval=0 \
  ! queue ! pandorayolov5infer model=models/yolov5s precision=w8a8 device-id=0 \
  ! queue ! pandorayolov5post score-threshold=0.35 iou-threshold=0.45 class-id=0 ! ...
```

C (`g_object_set`):

```c
g_object_set(preproc, "interval", (guint)1, NULL);
g_object_set(infer, "model", "models/yolov5s", "precision", "w8a8", "device-id", (guint)0, NULL);
g_object_set(post, "score-threshold", 0.35f, "class-id", 0, "post-messages", TRUE, NULL);
```

Python (`set_property`):

```python
preproc.set_property("interval", 1)
infer.set_property("model", "models/yolov5s")
infer.set_property("precision", "w8a8")
infer.set_property("device-id", 0)
post.set_property("score-threshold", 0.35)
post.set_property("class-id", 0)
```

## Classes

Classes come from the `labels` array in the loaded model folder's `model.json` (0-based index = `class-id`; in COCO YOLOv5 models, `0` is `person`). List the classes of any model folder with:

```bash
python3 -c 'import json; print("\n".join(f"{i}: {n}" for i, n in enumerate(json.load(open("models/yolov5s/model.json"))["labels"])))'
```

## Outputs

- **Buffer metadata (`attach-meta=true`)**: `pandorayolov5post` attaches one `GstVideoRegionOfInterestMeta` per detection in source-image pixels, numbered `id = 0..N-1` on each buffer. Each ROI meta carries an `ObjectDetection` `GstStructure` with fields: `label` (`string`), `confidence` (`double`, percentage `0..100`), `class-id` (`int`), and `color` (`uint`, ARGB). See `examples/04_read_results/read_results.py` and `read_results.c` for reading boxes in Python and C.
- **Bus messages (`post-messages=true`)**: `pandorayolov5post` posts an element message named `pandora-detections` with fields: `stream` (`uint`, matching `sink_%u` / `src_%u`), `pts` (`guint64`), `count` (`uint`), and `detections` (`GST_TYPE_LIST` of `box` structures containing `x1`, `y1`, `x2`, `y2`, `score` as `float`, `class-id` as `int`, and `label` as `string`).

## How it works

- **Three-stage pipelined serial execution**: `queue` elements between `preproc`, `infer`, and `post` overlap GPU/CPU preprocessing, QNN NPU batch execution, and stateless post-processing across consecutive batches.
- **Zero-copy frame passthrough & 100% synchronization**: Original frame buffers travel inside custom batch metadata without `tee` or `metamux`, guaranteeing every output frame carries its exact detections with zero deadlock.
- **Buffer pool reuse**: Both `pandorayolov5preproc` and `pandorayolov5infer` reuse large batch tensor allocations via `GstBufferPool` to avoid per-batch `mmap`/`munmap` page faults.
- **Live stream overload control**: Place `queue max-size-buffers=1 leaky=downstream` before `preproc` on live RTSP/camera streams so stale frames drop at the entry without building latency, and adjust `preproc.interval` live (`0`, `1`, `2`, …) to sustain full frame rate across high stream counts.

## `pandoraoverlay`

Shipped alongside `libgstpandorayolov5.so` in `gstreamer/plugins/libgstpandoraoverlay.so` (unchanged from the pinned `pandora-gstreamer` release). It draws `GstVideoRegionOfInterestMeta` boxes and labels in-place on `NV12` buffers using the `ObjectDetection` `color` field.

## Errors and limits

| Situation | What happens |
| --- | --- |
| No valid device license | `pandorayolov5infer` refuses `NULL -> READY` and posts an authorization error on the bus |
| Invalid `device-id` | Pandora Runtime rejects the unavailable NPU device ID at `NULL -> READY` without falling back to `0` |
| Missing model directory or precision file | `pandorayolov5infer` refuses `NULL -> READY` with the missing path or available precisions |
| `backend=egl` without hardware EGL/DRM | `pandorayolov5preproc` refuses `READY -> PAUSED` with the EGL error (`backend=auto` falls back to CPU NEON) |
| More than `max-batch` (32) streams | `pandorayolov5preproc` refuses additional `sink_%u` pad requests |

Hardware video decoder session limits depend on the board and system image (typically up to 16 concurrent hardware decoders alongside hardware encoding on flagship SoCs). Raise the file descriptor limit (`ulimit -n 65536`) for high stream counts. See [basics/README.md](basics/README.md) for board-wide GStreamer notes.
