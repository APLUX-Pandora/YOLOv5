# GStreamer plugin API

`gstreamer/plugins/libgstpandorayolov5.so` · element `pandorayolov5` · Detect objects in many video streams with one YOLOv5 model on the NPU, inside GStreamer pipelines. Any YOLOv5 model folder works: every size and precision, and your own model with its own classes and input size.

Back to the [GStreamer guide](README.md).

## Load the element

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandorayolov5      # lists the pads and every property below
```

`setup_env.sh` adds `gstreamer/plugins` to `GST_PLUGIN_PATH` and the directory of the Pandora Runtime library, from the Runtime wheel installed in the Demo's environment (the active virtual environment, else `.venv`), to `LD_LIBRARY_PATH`; it copies nothing. The element loads the model when the pipeline starts (NULL to READY) and refuses to start, with an authorization error, on a device without a valid license.

## Pads and caps

| Pad | Direction | Caps |
| --- | --- | --- |
| `sink_%u` (request) | in | `video/x-raw(memory:GBM)` NV12 straight from the hardware decoder, or system-memory NV12, RGB or BGR |
| `src_%u` | out | The same caps as its `sink_%u`; buffers pass through unchanged, with the boxes attached |

The element natively accepts hardware-decoded `video/x-raw(memory:GBM),format=NV12` as well as system-memory `NV12`, `RGB`, and `BGR`. When receiving `NV12` (GBM or system memory), it automatically detects the pixel format and colorimetry (`BT.601` / `BT.709`) and engages the fused `pandora-vision` NV12 NEON preprocessing fast path with no extra properties. **Do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorayolov5`** on hardware-decoded video streams: CPU color conversion adds unnecessary overhead and bypasses the fused NV12 fast path. Use `RGB` or `BGR` input only when your upstream source is already software RGB/BGR (such as OpenCV or `appsrc`). See [examples/05_input_formats.sh](examples/05_input_formats.sh).

Each stream uses one pad pair `sink_N` / `src_N`; one element serves 1–32 streams with one model (32 is the model's largest batch; a 33rd pad request is refused). Put the element right after the decoder and keep the queues around it short:

```text
... ! qtic2vdec ! queue max-size-buffers=2 ! det.sink_0   det.src_0 ! queue max-size-buffers=2 ! pandoraoverlay ! ...
... ! qtic2vdec ! queue max-size-buffers=2 ! det.sink_1   det.src_1 ! queue max-size-buffers=2 ! pandoraoverlay ! ...
pandorayolov5 name=det model=models/yolov5s precision=w8a8 class-id=0
```

## Choose the model and precision

`model` is the model folder, which chooses the size (or your own model), and `precision` chooses the model file in it. The device is detected:

```text
pandorayolov5 model=models/yolov5s precision=w8a8      loads models/yolov5s/<device>/w8a8/yolov5s.bin.aidem
pandorayolov5 model=models/my_model precision=w8a8     loads models/my_model/<device>/w8a8/my_model.bin.aidem
```

Only that file is loaded. Without `precision`, the model's `default_precision` in `model.json` is used (w8a8 for the official models). If the file is not downloaded, the pipeline does not start and the error names it. To switch, set the pipeline to NULL, change the properties and start it again:

```c
gst_element_set_state(pipeline, GST_STATE_NULL);
g_object_set(det, "model", "models/yolov5s", "precision", "w8a8", NULL);
gst_element_set_state(pipeline, GST_STATE_PLAYING);
```

A pipeline that `gst_parse_launch` built with `qtdemux` (mp4 files) cannot start a second time, with or without this element, because the parser links the demuxer only once; build a new pipeline there.

## Choose the streams

The element analyzes the streams connected to it, and only those. Connect the pads before the pipeline starts. The pad numbers need not be consecutive, and number N is the `stream` in the [bus messages](#bus-messages). Here streams 1 and 3 of four are analyzed:

```text
pandorayolov5 name=det model=models/yolov5s precision=w8a8
... ! qtic2vdec ! queue max-size-buffers=2 ! mix.sink_0
... ! qtic2vdec ! queue max-size-buffers=2 ! det.sink_1   det.src_1 ! queue max-size-buffers=2 ! pandoraoverlay ! mix.sink_1
... ! qtic2vdec ! queue max-size-buffers=2 ! mix.sink_2
... ! qtic2vdec ! queue max-size-buffers=2 ! det.sink_3   det.src_3 ! queue max-size-buffers=2 ! pandoraoverlay ! mix.sink_3
```

All streams of one element share its model and properties. For another model, class, threshold or analysis rate on some streams, add a second element with its own `name` and connect those streams to it; each element loads its own copy of its model:

```text
pandorayolov5 name=persons  model=models/yolov5s precision=w8a8 class-id=0
pandorayolov5 name=vehicles model=models/yolov5s precision=w8a8 class-id=2
... ! persons.sink_0    persons.src_0  ! ...
... ! vehicles.sink_1   vehicles.src_1 ! ...
```

## Properties

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `model` | string | — | — | at start | YOLOv5 model folder: `model.json` plus `<device>/<precision>/` files (see [Model setup](../docs/MODEL_SETUP.md)) |
| `precision` | string | the model's default | `w8a8`, `w8a16`, `fp16` | at start | Precision to load; its files for this device must be present (the official models have `w8a8`, `w8a16` and `fp16`; `w8a8` and `w8a16` on QCS6490) |
| `performance-mode` | enum | `burst` | Runtime modes | at start | Pandora Runtime NPU mode (see [Runtime](../sdk/RUNTIME_API.md)) |
| `score-threshold` | float | 0.25 | 0.01–1 | live | Minimum objectness × class score |
| `iou-threshold` | float | 0.45 | 0–1 | live | Per-class non-maximum suppression IoU |
| `class-id` | int | -1 | -1 to classes − 1 | live | Keep one class of the model's labels ([classes](#classes)); -1 keeps all. Out of range: an error at start, ignored with a warning while running |
| `analysis-fps` | double | 10 | 0.1–120 | live | Frames analyzed per second on each stream |
| `attach-meta` | boolean | true | — | live | Attach the latest boxes to every buffer |
| `post-messages` | boolean | false | — | live | Post one bus message per analyzed frame |
| `batches` | uint64 | — | read-only | — | Inference batches run so far |
| `skipped` | uint64 | — | read-only | — | Analysis frames skipped because the stream's previous frame was still queued |

*At start* properties are read when the pipeline starts; change them before. *Live* properties can change while the pipeline runs and apply from the next analysis.

## Set properties

In a pipeline description:

```bash
gst-launch-1.0 ... ! pandorayolov5 model=models/yolov5s precision=w8a8 class-id=0 score-threshold=0.4 iou-threshold=0.5 ! ...
```

In C, on the element (named `det` here), before or while the pipeline runs:

```c
GstElement *det = gst_bin_get_by_name(GST_BIN(pipeline), "det");
g_object_set(det, "class-id", 2, "score-threshold", 0.5f, NULL);   /* cars only, stricter */
gst_object_unref(det);
```

In Python (GObject introspection):

```python
det = pipeline.get_by_name("det")
det.set_property("iou-threshold", 0.3)
print(det.get_property("batches"))
```

## Classes

The classes belong to the model: the element reads the `labels` of the model folder's `model.json`, and the index is the `class-id`. To list them:

```bash
python3 -c 'import json; print(*enumerate(json.load(open("models/yolov5s/model.json"))["labels"]), sep="\n")'
```

The official models have the 80 COCO classes (0 is `person`); a model you trained has yours ([Use your own model](../docs/CUSTOM_MODEL.md)).

## Outputs

### Boxes on every buffer

With `attach-meta=true`, every buffer leaving `src_N` carries the latest boxes of its stream as `GstVideoRegionOfInterestMeta`, in source pixels:

| Field | Value |
| --- | --- |
| `roi_type` | The class label as a quark, for example `person` |
| `x`, `y`, `w`, `h` | The box in pixels of this stream's frames |
| `id` | 0…N-1 on each buffer |
| `ObjectDetection` parameter | `label` (string), `confidence` (double, percent), `class-id` (int), `color` (uint, 0xRRGGBBAA) |

This is the layout `qtimetamux` produces, so `qtioverlay`, `pandoraoverlay` and applications read it alike. C iterates the metas with `gst_buffer_iterate_meta_filtered`; Python looks them up by id with `GstVideo.buffer_get_video_region_of_interest_meta_id(buffer, i)` until it returns `None`. Both are in [examples/04_read_results](examples/04_read_results/).

### Bus messages

With `post-messages=true`, the element posts one element message `pandora-detections` per analyzed frame:

| Field | Type | Meaning |
| --- | --- | --- |
| `stream` | uint | The stream index N of `sink_N` |
| `pts` | uint64 | Timestamp of the analyzed frame |
| `count` | uint | Number of boxes |
| `detections` | list of `box` structures | `x1`, `y1`, `x2`, `y2`, `score` (float), `class-id` (int), `label` (string) |

`gst-launch-1.0 -m` prints them; the examples count them. Reading the `detections` list from Python needs the `python3-gst-1.0` bindings; the boxes on the buffers do not.

## How it works

- Each stream is analyzed `analysis-fps` times per second. A chosen frame is letterboxed to the model input (640×640 for the official models) on its own streaming thread and passed on at once; frames are never held back.
- One inference thread runs a batch when every active stream has a frame waiting, or after 1 / `analysis-fps` seconds. The batch runs as one NPU execution.
- New boxes apply from the next frame of each stream. Frames in between carry the latest boxes.

## pandoraoverlay

`gstreamer/plugins/libgstpandoraoverlay.so` · element `pandoraoverlay` draws the boxes on NV12 frames, in place, for images where the official `qtioverlay` is unavailable. Properties: `thickness` (default 4 px) and `color` (0xRRGGBBAA, used for boxes without a color).

## Errors and limits

| Situation | What happens |
| --- | --- |
| No valid device license | The pipeline does not start; the bus reports the authorization error |
| Missing or wrong `model` folder, or a model for another SoC | The pipeline does not start; the bus reports what is missing |
| A 33rd stream | The pad request is refused |
| More than 16 hardware decoders on QCS8550 (Aidlux Ubuntu 22.04) | The 17th decoder fails with `Codec2 encountered an un-recovarable error`, at any resolution |
| An RTSP camera without a frame rate | A fixed frame rate in the caps after `qtivcomposer` fails to negotiate; leave it out, as example 03 does |
| Many video files decoded as fast as they can be read | With some videos, one of 16 hardware decoders fails at start-up with the same Codec2 error; play files in real time (`identity sync=true` after the parser), as the examples do. Cameras and RTSP streams are paced already |

The multi-stream examples and the Web Demo run YOLOv5s w8a8 by default. Larger sizes and higher-precision models take longer per frame; measure your own combination with `MODEL` and `PRECISION` before choosing a stream count.

Measured on QCS8550 with YOLOv5s w8a8 and example 02, 16 streams in a 1920×1080 grid, `analysis-fps=10`: with the 1080p30 street video the player receives 30 fps (901 frames in 30 s) and the board's CPU is 47% busy; with the 1080p 23.976 fps crosswalk sample video, 24 fps (719 frames in 30 s) and 49%.

The hardware encoder handles about 265 frames per second at 1080p, so 16 separate 1080p30 encodes do not fit; encode one overview, as example 02 does. Board notes shared by all Demos are in [basics/README.md](basics/README.md#notes-from-our-boards).
