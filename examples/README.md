# Examples

## Overview

| Example | What it shows |
| --- | --- |
| [python/detect.py](python/detect.py) | Detect objects in one image and save a copy with the boxes drawn |
| [python/detect_batch.py](python/detect_batch.py) | Detect persons in several images with one NPU execution and compare with one call per image |

`python/_draw.py` draws the boxes for `detect.py`. The sample images in `assets/` are public-domain photos (see [NOTICE](../NOTICE)).

## Before you run

Complete [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). Run every command from the Demo root in the activated environment. Stop the Web Demo first; examples and the Web Demo share the NPU.

## Python examples

Both examples run YOLOv5s in w8a8. To run another downloaded model, pass `--model` and `--precision` (for example `python examples/python/detect.py --model models/yolov5s --precision w8a8`).

### detect.py

Detect objects in one image and save a copy with the boxes drawn.

```bash
python examples/python/detect.py
```

Output:

```text
yolov5s, w8a8
18 objects in street.jpg (1920x1440)
  person       0.85  [619, 702, 744, 1063]
  person       0.77  [1217, 683, 1268, 815]
  person       0.76  [1592, 668, 1669, 871]
  person       0.75  [1740, 674, 1825, 913]
  person       0.73  [0, 701, 143, 1073]
  person       0.71  [1109, 669, 1168, 805]
  bicycle      0.70  [406, 777, 525, 971]
  person       0.60  [1672, 695, 1731, 898]
  person       0.59  [1049, 675, 1103, 810]
  handbag      0.46  [48, 803, 134, 915]
  ...
Saved examples/street_detections.jpg
```

### detect_batch.py

Detect persons in all sample images with one NPU execution, then compare with one call per image. The last two lines print both timings and confirm that the results are identical.

```bash
python examples/python/detect_batch.py
```

Output:

```text
yolov5s, w8a8
bus_stop.jpg           2 persons
canal_path.jpg         4 persons
city_hall_stop.jpg     2 persons
street.jpg             8 persons
...
Batch and per-image results identical: True
```
