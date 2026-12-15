# YOLOv5

<p align="center">
  <a href="https://huggingface.co/APLUX-Pandora/YOLOv5"><img src="https://img.shields.io/badge/Hugging%20Face-YOLOv5-E3B800?style=for-the-badge&amp;logo=huggingface&amp;logoColor=FFD21E&amp;labelColor=555555" alt="Hugging Face: YOLOv5"></a>
  <a href="https://github.com/APLUX-Pandora/YOLOv5"><img src="https://img.shields.io/badge/GitHub-YOLOv5-000000?style=for-the-badge&amp;logo=github&amp;logoColor=white&amp;labelColor=555555" alt="GitHub: YOLOv5"></a>
</p>

Run YOLOv5 object detection on a Qualcomm NPU, from single images and batches in Python to many video streams in GStreamer pipelines. All five sizes (n, s, m, l, x), in w8a8, w8a16 and fp16, use the same SDK and GStreamer element: to switch models, change only the model directory. Your own fine-tuned YOLOv5, with its own classes and input size, plugs in the same way.

Based on [Ultralytics YOLOv5](https://github.com/ultralytics/yolov5).

**Demo recording:** reserved for a post-release recording.

## 1. Install

Clone the Demo and enter its root directory:

```bash
git clone https://github.com/APLUX-Pandora/YOLOv5.git
cd YOLOv5
```

### Prepare the device

Use a compatible Linux device with Aidlux LMS and the required drivers, DSP firmware and BSP/FastRPC support. The SDK includes its QNN runtime libraries; no separate QNN installation or path configuration is required.

Check the activation:

```bash
sudo lms check
```

Continue only when it returns true.

### Install the Demo and SDK

Use Python 3.10–3.12. Create and activate the Demo environment, then install:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

This installs the SDK, the Web Demo and the Hugging Face CLI. To use only the SDK in your own application, see the [SDK installation](sdk/README.md#install).

## 2. Get the model

Each size is a folder with one `model.json`, and in it one model file per device and precision. Download only what you use. The command below gets YOLOv5s in w8a8 for QCS8550, two files: `models/yolov5s/model.json` and `models/yolov5s/qcs8550/w8a8/yolov5s.bin.aidem`.

For a private model, run `hf auth login` first.

```bash
hf download APLUX-Pandora/YOLOv5 --local-dir models --include "yolov5s/model.json" --include "yolov5s/qcs8550/w8a8/*"
```

For another size, device or precision, change those folder names; the [targets](docs/MODEL_SETUP.md#targets) list them.

To use your own fine-tuned YOLOv5, convert it with AIMO and add it as a model folder: see [Use your own model](docs/CUSTOM_MODEL.md).

## 3. Run the Web Demo

```bash
bash demo/python/run.sh --port 51120
bash demo/gstreamer/run.sh --port 51121
```

Open `http://<device-ip>:51120/` for single-image detection (pick a sample image or upload a photo and click **Detect**), or `http://<device-ip>:51121/` to run up to 16 video streams through the GStreamer element and serve the result as RTSP (`rtsp://<device-ip>:8554/overview` and `/zoom`) for VLC. Sample videos are bundled in `samples/videos/`.

Stop either Demo with `Ctrl+C`. See the [Web Demo guide](demo/README.md).

## 4. Python Usage

In the same environment, from the Demo root:

```python
from pandora_yolov5 import ObjectDetectionModel

with ObjectDetectionModel.from_pretrained("models/yolov5s", precision="w8a8") as model:
    detections = model("examples/assets/street.jpg")
    for box, label, score in zip(detections.boxes, detections.labels, detections.scores):
        print(label, round(float(score), 2), box.round().tolist())
```

The model folder sets the size, `precision` sets the precision:

| Where | Size | Precision |
| --- | --- | --- |
| Python | `from_pretrained("models/yolov5s")` | `precision="w8a8"` |
| GStreamer element | `model=models/yolov5s` | `precision=w8a8` |
| GStreamer examples | `MODEL=models/yolov5s` | `PRECISION=w8a8` |
| Web Demo | **Model** list, or `--model yolov5s` | **Precision** list, or `--precision w8a8` |

`model.detect_batch(images)` detects 1–32 images with one NPU execution. `model.labels` lists the model's classes; the index is the class id. More in the [Python API](sdk/PYTHON_API.md) and [examples](examples/README.md).

## 5. GStreamer

`pandorayolov5preproc`, `pandorayolov5infer`, and `pandorayolov5post` add three-stage pipelined detection to video pipelines built from the board's hardware elements. Decode a video, detect the persons, encode the result and watch it as an RTSP stream:

```bash
source gstreamer/setup_env.sh
gstreamer/examples/01_quick_start.sh   # prints rtsp://<device-ip>:8554/detect
```

Open the printed `rtsp://` address in VLC or ffplay on your computer. More in the [GStreamer guide](gstreamer/README.md): the pipeline, the GStreamer basics and advanced examples.

To set the model and precision explicitly (or switch to another downloaded model folder and precision):

```bash
MODEL=models/yolov5s PRECISION=w8a8 gstreamer/examples/01_quick_start.sh
```

In your own pipeline, insert `queue ! pandorayolov5preproc ! queue ! pandorayolov5infer model=models/yolov5s precision=w8a8 ! queue ! pandorayolov5post` after the hardware decoder.

## Documentation

- [Model setup](docs/MODEL_SETUP.md): device requirements, targets, download and folder layout
- [Use your own model](docs/CUSTOM_MODEL.md): convert a YOLOv5 you trained with AIMO, its parameters, and how to switch to it
- [Python API](sdk/PYTHON_API.md): every public class, method and parameter
- [Runtime options](sdk/RUNTIME_API.md): device, performance mode and CPU affinity settings
- [C ABI](docs/C_ABI.md): native integration
- [GStreamer guide](gstreamer/README.md): `pandorayolov5preproc`/`pandorayolov5infer`/`pandorayolov5post` and `pandoraoverlay` in official Qualcomm pipelines and [basics](gstreamer/basics/README.md)
- [GStreamer plugin API](gstreamer/PLUGIN_API.md): element properties, capabilities, metadata and reading results
- [Examples](examples/README.md): runnable Python examples

## License

See [LICENSING.md](LICENSING.md), [NOTICE](NOTICE) and [LICENSES](LICENSES/).
