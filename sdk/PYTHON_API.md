# Python API

`pandora_yolov5` · Run YOLOv5 (any size, precision, input size and classes) on a Qualcomm NPU to detect objects in images, one at a time or in batches.

## Quick start

```python
from pandora_yolov5 import ObjectDetectionModel

with ObjectDetectionModel.from_pretrained("models/yolov5s", precision="w8a8") as model:
    detections = model("examples/assets/street.jpg")
    for box, label, score in zip(detections.boxes, detections.labels, detections.scores):
        print(label, round(float(score), 2), box.round().tolist())
```

## API overview

| Name | Signature | Returns | Purpose |
| --- | --- | --- | --- |
| `ObjectDetectionModel.from_pretrained` | `(model_dir, *, precision=None, runtime=None)` | `ObjectDetectionModel` | Load a model folder |
| `__call__` | `(image, *, score_threshold=0.25, iou_threshold=0.45, class_id=None, max_detections=300)` | `Detections` | Detect objects in one image |
| `detect_batch` | `(images, *, score_threshold=0.25, iou_threshold=0.45, class_id=None, max_detections=300)` | `list[Detections]` | Detect objects in 1–32 images with one NPU execution |
| `labels` | property | `tuple[str, ...]` | The model's class names from `model.json`, indexed by class id |
| `input_size` | property | `tuple[int, int]` | Model input `(width, height)` |
| `precision` | property | `str` | Precision in use: `"w8a8"`, `"w8a16"` or `"fp16"` |
| `name` | property | `str` | Model name from `model.json`, for example `"yolov5s"` |
| `close` | `()` | `None` | Release the model; safe to call twice |

## Parameters

### `from_pretrained`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `model_dir` | path | required | A YOLOv5 model folder: `model.json` plus `<device>/<precision>/` files, as downloaded (see [Model setup](../docs/MODEL_SETUP.md)) or made from your own AIMO conversion |
| `precision` | `str` or `None` | `None` | `"w8a8"`, `"w8a16"` or `"fp16"`; `None` uses the model's `default_precision`. That precision's files for this device must be present; the official models have `w8a8` and `fp16` |
| `runtime` | `Runtime` or `None` | `None` | Hardware settings, see [Runtime](RUNTIME_API.md) |

### Choose the model and precision

`model_dir` is the model folder, which chooses the size (or your own model), and `precision` chooses the model file in it. The device is detected:

```python
ObjectDetectionModel.from_pretrained("models/yolov5s", precision="w8a8")   # models/yolov5s/<device>/w8a8/yolov5s.bin.aidem
ObjectDetectionModel.from_pretrained("models/my_model")                    # the folder's default_precision
```

Only that file is loaded. Without `precision`, the model's `default_precision` in `model.json` is used (w8a8 for the official models). If the file is not downloaded, `OSError` names it. `model.name` and `model.precision` tell what is loaded; to switch, close the model and load the other one.

### `__call__` and `detect_batch`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `image` / `images` | path, `PIL.Image.Image` or `numpy.ndarray` | required | `ndarray`: H×W×3 `uint8` RGB; sides 1–16384 px | Image to detect in. Paths are opened with Pillow and EXIF orientation is applied. `detect_batch` takes an iterable of 1–32 images, which may differ in size. |
| `score_threshold` | `float` | `0.25` | (0, 1] | Minimum objectness × class score |
| `iou_threshold` | `float` | `0.45` | [0, 1] | Per-class non-maximum suppression IoU |
| `class_id` | `int` or `None` | `None` | 0 to `len(model.labels) - 1` | Keep one class, for example `0` for persons in the official COCO models (see [Classes](#classes)); `None` keeps all classes |
| `max_detections` | `int` | `300` | 1–300 | Largest number of boxes returned per image |

Images are letterboxed to the model input (`model.input_size`, 640×640 for the official models): scaled to fit, placed at the top-left, the rest black. Boxes are mapped back to source pixels. Out-of-range values raise `ValueError`, and values of the wrong type raise `TypeError`; nothing is clamped silently.

### Classes

The classes belong to the model: `model.labels` holds the `labels` of the model folder's `model.json`, and the index is the class id. To list them without loading the model:

```bash
python3 -c 'import json; print(*enumerate(json.load(open("models/yolov5s/model.json"))["labels"]), sep="\n")'
```

The official models have the 80 COCO classes (0 is `person`); a model you trained has yours ([Use your own model](../docs/CUSTOM_MODEL.md)).

## Results and cleanup

### `Detections`

| Field | Type | Meaning |
| --- | --- | --- |
| `boxes` | `numpy.ndarray` (N, 4) `float32` | `x1, y1, x2, y2` in source pixels, clipped to the image |
| `scores` | `numpy.ndarray` (N,) `float32` | Objectness × class score, descending |
| `class_ids` | `numpy.ndarray` (N,) `int32` | Index into `model.labels` |
| `labels` | `tuple[str, ...]` | Class name of each box |
| `image_size` | `tuple[int, int]` | Source `(width, height)` |
| `inference_ms` | `float` | NPU execution time of the call in milliseconds (QNN graph execution only, without image decoding, pre- or post-processing); the results of one `detect_batch` share the time of its single execution |

`len(detections)` is the number of boxes. Results are independent copies and stay valid after the model is closed.

### Errors

| Exception | When |
| --- | --- |
| `TypeError` | Wrong argument type, or calling `ObjectDetectionModel()` directly |
| `ValueError` | Invalid, corrupted or oversized image, empty or oversized batch, or out-of-range parameter |
| `OSError` | Missing image path (`FileNotFoundError`), missing or invalid model folder or `model.json`, precision not downloaded for this device (QCS6490 has no fp16), a model file that does not match `model.json`, or authorization failure |
| `RuntimeError` | Backend failure, a closed model, or use after `fork` |

### Lifecycle

Load once, detect many times, then close (or use `with`). One model handles one call at a time: concurrent calls from several threads wait for each other. The model belongs to the process that loaded it; after `fork`, load it again in the child.

```python
model = ObjectDetectionModel.from_pretrained("models/yolov5s", precision="w8a8")
try:
    batch = model.detect_batch(["a.jpg", "b.jpg"], class_id=0)
finally:
    model.close()
```

## Advanced

Batches run all images in one QNN execution (the batch multiplier on the batch-1 graph); pre-processing runs in parallel on the Runtime CPUs. Hardware settings are on the [Runtime](RUNTIME_API.md) page. See the [examples](../examples/README.md).
