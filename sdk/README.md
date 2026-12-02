# YOLOv5 SDK

Run YOLOv5 (any size, precision, input size and classes) on a Qualcomm NPU to detect objects in images, one at a time or in batches.

## What's included

| Path | Content |
| --- | --- |
| `pandora_yolov5/` | Python package (`from pandora_yolov5 import ObjectDetectionModel`) |
| `include/` | C header |
| `lib/` | Prebuilt native library with its QNN runtime |
| `SHA256SUMS` | Checksums of the shipped files |

## Install

In your application's activated Python 3.10–3.12 environment, from the Demo root:

```bash
python -m pip install sdk/wheels/pandora_runtime-*.whl
python -m pip install ./sdk
```

The device must pass `sudo lms check`. The SDK does not install LMS or drivers and does not download models; see [Get the model](../README.md#2-get-the-model).

## Usage

```python
from pandora_yolov5 import ObjectDetectionModel

with ObjectDetectionModel.from_pretrained("models/yolov5s", precision="w8a8") as model:
    detections = model("examples/assets/street.jpg")
    for box, label, score in zip(detections.boxes, detections.labels, detections.scores):
        print(label, round(float(score), 2), box.round().tolist())
```

The model folder sets the size, `precision` sets the precision; see [Choose the model and precision](PYTHON_API.md#choose-the-model-and-precision).

## Documentation

- [Python API](PYTHON_API.md)
- [C ABI](../docs/C_ABI.md)
- [GStreamer](../gstreamer/README.md)
- [Examples](../examples/README.md)
- [Licensing](../LICENSING.md)
