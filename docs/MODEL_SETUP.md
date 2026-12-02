# Model setup

## Device requirements

- A compatible Linux device with Aidlux LMS (`sudo lms check` returns true), drivers, DSP firmware and BSP/FastRPC support.
- Python 3.10–3.12 in the Demo environment (see [Install](../README.md#1-install)).
- The SDK includes its QNN runtime libraries. Do not install QNN separately or set QNN paths.

## Targets

The Hugging Face repository holds one folder per model size (`yolov5n`, `yolov5s`, `yolov5m`, `yolov5l`, `yolov5x`), and in it one folder per device and precision. Larger sizes are more accurate and slower; `w8a8` is the default and the fastest precision, `fp16` keeps more precision. The SDK also loads `w8a16` models you convert yourself; the official models have none yet.

Pick the device folder for your device's SoC and a precision:

| Device | Device folder | Precisions |
| --- | --- | --- |
| QCS8550 | `qcs8550` | `w8a8`, `fp16` |
| QCS8625 | `qcs8625` | `w8a8`, `fp16` |
| QCS8275 (Dragonwing IQ8) | `qcs8275` | `w8a8`, `fp16` |
| QCS9075 (Dragonwing IQ9) | `qcs9075` | `w8a8`, `fp16` |
| QCS6490 | `qcs6490` | `w8a8` (QCS6490 has no fp16) |

## Download

From the Demo root, in the activated environment, download a size's `model.json` and one device and precision folder:

```bash
hf download APLUX-Pandora/YOLOv5 --local-dir models --include "<size>/model.json" --include "<size>/<device>/<precision>/*"
```

For example `--include "yolov5s/model.json" --include "yolov5s/qcs8550/w8a8/*"`. Run `hf auth login` first if the repository is private. Download more precisions into the same size folder to switch between them with the `precision` option; the original `.pt` weights in each size folder are not needed on the device.

## Folder layout

After the download, `models/` looks like this:

```text
models/
  yolov5s/
    model.json
    qcs8550/
      w8a8/
        yolov5s.bin.aidem
```

Pass the size folder to the SDK (`models/yolov5s`). It reads `model.json`, detects the device, picks the precision (`default_precision` unless you ask for another), checks that its file is present, and reports what is missing. `hf download` verifies each large file's checksum.

`model.json` describes the model: its labels (class names by class id), the input size, color order and normalization, which every device and precision shares, and the precisions of each device. The SDK checks the input size and the number of classes against the model file when it loads it.

## Use your own model

A YOLOv5 you trained yourself, with your own classes, input size and normalization, works with the same SDK, Web Demo and GStreamer element: convert it with AIMO and add it as a model folder. The steps, every parameter and what to change are in [Use your own model](CUSTOM_MODEL.md).

## Troubleshooting

| Message or symptom | What to do |
| --- | --- |
| The model has no ... files for ... | Download that device and precision folder, or choose an available precision |
| Model file not downloaded | Download the folder named in the message |
| Cannot read model file, or a model file that does not load | Download the folder again |
| model.json is in an older format | Download the size's `model.json` again |
| QCS6490 does not support fp16 | Use w8a8 |
| Model authorization error | Check device activation |
