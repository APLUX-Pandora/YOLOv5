# Use Your Own Model

Turn a YOLOv5 `.pt` you trained into a model folder that works directly with the Python SDK, GStreamer plugin, and Web Demos — **no code changes or rebuilds needed**.

1. Convert your `.pt` to an encrypted AIMO zip (`*.ctx.bin.aidem`).
2. Run **`tools/make_model_json.py`** to package it into `models/<your_model>/` with `model.json`.
3. Pass `models/<your_model>` to Python, GStreamer, or either Web Demo.

## 1. Convert with AIMO

Use [AIMO One-Click Conversion](https://docsv2.aidlux.com/software/model-resource-optimization/aimo/aimo_one_click_conversion) (web UI or Python SDK) with an account that outputs encrypted `*.ctx.bin.aidem` models (`target_format = "qnn_2.48"`). Also prepare `labels.txt` (one class name per line, in your training YAML order).

```bash
pip install aplux_aimo -i https://mirrors.aidlux.com/simple/
export AIMO_API_KEY=...
```

```python
import os
from aplux_aimo import AimoApi, TaskStatus

api = AimoApi()
api.login(os.environ["AIMO_API_KEY"])

param = api.get_oneclick_param("YOLOv5s")   # YOLOv5n / s / m / l / x
param.htp_socs = "qcs8550"                  # target chip
param.mix_precision_options = "A16_W8"      # A8_W8 (w8a8) / A16_W8 (w8a16) / Afp16_Wfp16 (fp16)
param.target_format = "qnn_2.48"
param.input_shape = [640, 640]              # [height, width], multiples of 32
param.color_mode = "rgb"
param.running_mean = [0.0, 0.0, 0.0]
param.running_std = [255.0, 255.0, 255.0]

task = api.new_oneclick_task(param, source_model_file="best.pt")
task.submit_oneclick()
if task.poll_status() == TaskStatus.SUCCESS:
    print(task.download(output_file_path="aimo_result"))
else:
    print(task.get_info_log())
```

## 2. Package with `tools/make_model_json.py` (required)

Do **not** place `.bin.aidem` files under `models/` by hand — the SDK reads `model.json` for input size, normalization, labels, and target lookup. Always run `tools/make_model_json.py` from the Demo root:

```bash
python3 tools/make_model_json.py result.zip \
  --model-dir models/my_model \
  --labels labels.txt
```

It reads `qnn_model_info.json` from the zip, validates the input shape and class count, copies the encrypted model to `<model-dir>/<soc>/<precision>/<name>.bin.aidem`, and writes/updates `model.json`. Keep **one model per folder** (never mix a custom model into `models/yolov5s/`):

```text
models/
├── yolov5s/                              # Official model (untouched)
│   ├── model.json
│   └── qcs8550/w8a8/yolov5s.bin.aidem
└── my_model/                             # Your model
    ├── model.json
    └── qcs8550/w8a16/my_model.bin.aidem
```

- **Add more precisions or chips**: re-run the same command with the same `--model-dir models/my_model` and the new zip to merge it into `targets`.
- **Default precision**: the first precision added becomes `default_precision` (override with `--default-precision w8a16`).
- **Custom color / normalization**: pass `--color bgr --mean ... --std ...` if you changed them in AIMO.
- **Different input size**: use a separate `--model-dir` (e.g. `models/my_model_384x640`).

## 3. Variable parameters in `model.json`

All per-model parameters live in `models/<your_model>/model.json`:

```json
{
  "family": "yolov5",
  "name": "my_model",
  "input": {
    "width": 640,
    "height": 640,
    "color": "rgb",
    "mean": [0, 0, 0],
    "std": [255, 255, 255]
  },
  "default_precision": "w8a16",
  "targets": {
    "qcs8550": ["w8a8", "w8a16"]
  },
  "labels": ["helmet", "head"]
}
```

| Field | Source | Editable in `model.json`? | If wrong |
| --- | --- | --- | --- |
| `input.width`, `input.height` | Auto-parsed from AIMO `qnn_model_info.json` | No (must match compiled model) | Refused on load |
| `input.color` | Default `rgb`, or `--color` | Yes (must match AIMO) | **No error, wrong boxes** |
| `input.mean`, `input.std` | Default `[0,0,0]` / `[255,255,255]`, or `--mean`/`--std` | Yes (must match AIMO) | **No error, wrong boxes** |
| `labels` | `--labels labels.txt` (or `best.pt`) | Yes (keep count & training order) | Wrong count refused; **wrong order gives wrong class names** |
| `default_precision` | First added precision, or `--default-precision` | Yes (must exist in `targets`) | Used when `precision` is omitted |
| `targets` | Auto-maintained by `make_model_json.py` | Prefer re-running the script | `precision` selects `<soc>/<precision>/<name>.bin.aidem` |

> **`precision` is a lookup key**, not runtime quantization: it chooses which `<soc>/<precision>/<name>.bin.aidem` to load inside the folder. If the folder only has `w8a16`, omitting `precision` loads `w8a16` automatically.

## 4. Run your model

### Python (same as [Python Usage](../README.md#4-python-usage))

```python
from pandora_yolov5 import ObjectDetectionModel

with ObjectDetectionModel.from_pretrained("models/my_model") as model:  # or precision="w8a16"
    print(model.name, model.precision, model.input_size, model.labels)
    detections = model("examples/assets/bus_stop.jpg")
    for box, label, score in zip(detections.boxes, detections.labels, detections.scores):
        print(label, round(float(score), 2), box.round().tolist())
```

### GStreamer & Web Demos

| Where | How to use your model |
| --- | --- |
| **GStreamer examples** | `MODEL=models/my_model PRECISION=w8a16 CLASS_ID=-1 gstreamer/examples/01_quick_start.sh` |
| **Web Demo (Python)** | `bash demo/python/run.sh --port 51120` — `my_model` appears in the model dropdown |
| **Web Demo (GStreamer)** | `bash demo/gstreamer/run.sh --port 51121` — `my_model` appears in per-stream model selectors |

## 5. Common errors

| Error | Fix |
| --- | --- |
| `The AIMO result is not encrypted` | Use an AIMO account whose results contain `*.ctx.bin.aidem` |
| `The output has N classes but there are M labels` | Fix `labels.txt` count to match your `.pt` |
| `these labels differ from the ones already in model.json` | Use a new `--model-dir` (one model per folder) |
| `The model has no <precision> files for <soc>` | Add that SoC/precision with `make_model_json.py`, or omit `precision` to use `default_precision` |
| Wrong or empty boxes (no error) | Verify `input.color`, `input.mean`, `input.std` in `model.json` match AIMO |
