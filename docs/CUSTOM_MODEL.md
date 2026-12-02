# Use your own model

Convert a YOLOv5 you trained, add it as a model folder, and use it in Python, GStreamer and the Web Demo. You change no code and rebuild nothing: classes, input size and normalization come from the model folder.

## What you need

- Your trained `.pt` from [Ultralytics YOLOv5](https://github.com/ultralytics/yolov5): a detection model of size n, s, m, l or x.
- `labels.txt`: one class name per line, in the class id order used in training (the order of `names` in your data yaml).
- An [AIMO](https://aimo.aidlux.com/) account whose results are encrypted (`*.ctx.bin.aidem` in the result zip). The SDK loads only encrypted models.

## 1. Convert with AIMO

Use **one-click conversion** and choose the YOLOv5 model of the same size as yours, so that the conversion fits your network. In the browser, follow [one-click conversion](https://docsv2.aidlux.com/software/model-resource-optimization/aimo/aimo_one_click_conversion) and upload your `.pt`. Or use the AIMO Python SDK, on any computer with Python 3.9 or later:

```bash
pip install aplux_aimo -i https://mirrors.aidlux.com/simple/
export AIMO_API_KEY=...        # AIMO: user icon, user key
```

```python
import os
from aplux_aimo import AimoApi, TaskStatus

api = AimoApi()
api.login(os.environ["AIMO_API_KEY"])

param = api.get_oneclick_param("YOLOv5s")        # the size you trained: YOLOv5n, s, m, l or x
param.htp_socs = "qcs8550"                       # device
param.mix_precision_options = "A8_W8"            # precision
param.target_format = "qnn_2.48"                 # the QNN version this SDK ships
param.input_shape = [640, 640]                   # height, width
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

It prints the path of the result zip, for example `aimo_result/best_save_path.zip`. Run it once for each device and precision you need; rename or move each zip before the next run.

### Parameters

| What | AIMO | In `model.json` | If it is wrong |
| --- | --- | --- | --- |
| Input size | `input_shape` = `[height, width]`, multiples of 32, at most 4096. Use the size you trained with, or a shape that fits your video, such as `[384, 640]` for 16:9 | `input.width`, `input.height` | Refused when loading |
| Color order | `color_mode`: `rgb` or `bgr`; YOLOv5 trains on `rgb` | `input.color` | **No error, wrong boxes** |
| Normalization | `running_mean`, `running_std`, in pixel values. A pixel becomes (pixel − mean) / std. YOLOv5 trains with mean 0 and std 255 | `input.mean`, `input.std` | **No error, wrong boxes** |
| Precision | `mix_precision_options`: `A8_W8` or `Afp16_Wfp16` | In `targets`, and the folder `w8a8` or `fp16` | The error lists what the folder has |
| Device | `htp_socs`, see below | In `targets`, and the device folder | The error names what is missing |
| Calibration images | `quant_dataset_files=[...]` of `new_oneclick_task`; AIMO's own images are used without it. Images from your own data can suit a w8a8 model better | Not recorded | Lower accuracy |
| Classes | Not a parameter; given in step 2 | `labels` | A wrong count is refused. **A wrong order gives no error and wrong names** |

| Device | `htp_socs` | Device folder | Precisions |
| --- | --- | --- | --- |
| QCS8550 | `qcs8550` | `qcs8550` | `w8a8`, `fp16` |
| QCS8625 | `qcs8625` | `qcs8625` | `w8a8`, `fp16` |
| QCS8275 (Dragonwing IQ8) | `iq8qcs8625` | `qcs8275` | `w8a8`, `fp16` |
| QCS9075 (Dragonwing IQ9) | `qcs9100` | `qcs9075` | `w8a8`, `fp16` |
| QCS6490 | `sm7325` | `qcs6490` | `w8a8` |

## 2. Make the model folder

Copy the result zip (here as `result.zip`) and `labels.txt` to the device. From the Demo root:

```bash
python3 tools/make_model_json.py result.zip --model-dir models/my_model --labels labels.txt
```

It copies the encrypted model into the folder and writes `model.json`:

```text
models/my_model/
  model.json
  qcs8550/
    w8a8/
      my_model.bin.aidem
```

- If you changed the color order, mean or std in AIMO, pass the same values: `--color bgr --mean 0 0 0 --std 255 255 255`. They cannot be read from the result.
- Run the command again for each further result with the same `--model-dir`. One folder holds every device and precision of the same `.pt` with the same input size and normalization; for another input size make another folder. The values you gave the first time are kept.
- `default_precision` is the precision of the first result you add; `--default-precision fp16` changes it.
- Instead of `labels.txt` you can pass the `.pt` (`--labels best.pt`), in the YOLOv5 training environment with the YOLOv5 source directory on `PYTHONPATH` (or after installing the YOLOv5 repository's `requirements.txt` and setting `PYTHONPATH`).

## 3. Switch to it

Change the model folder, and the precision if needed. Nothing else depends on the model:

| Where | Official model | Your model |
| --- | --- | --- |
| Python | `from_pretrained("models/yolov5s", precision="w8a8")` | `from_pretrained("models/my_model", precision="w8a8")` |
| Python examples | `--model models/yolov5s` | `--model models/my_model --precision w8a8` |
| GStreamer element | `model=models/yolov5s precision=w8a8` | `model=models/my_model precision=w8a8` |
| GStreamer examples | `MODEL=models/yolov5s` | `MODEL=models/my_model PRECISION=w8a8 CLASS_ID=-1` |
| Web Demo | `yolov5s` in the model lists | `my_model` in the model lists, after a restart |

- **Class ids** are your own. The GStreamer examples keep class 0 unless you set `CLASS_ID`; `-1` keeps all. List the ids with the command in the [Python API](../sdk/PYTHON_API.md#classes).
- **Persons only** in the Web Demo applies when one of your labels is `person`.
- **Batches and streams** work as with the official models: up to 32 images or streams, whatever the input size.

## 4. Check the result

```python
from pandora_yolov5 import ObjectDetectionModel

with ObjectDetectionModel.from_pretrained("models/my_model", precision="w8a8") as model:
    print(model.name, model.precision, model.input_size, model.labels)
    detections = model("test.jpg")
    for box, label, score in zip(detections.boxes, detections.labels, detections.scores):
        print(label, round(float(score), 2), box.round().tolist())
```

Compare a few images with the results of your `.pt`. Boxes in the wrong place or very low scores usually mean a different color order, mean or std; right boxes with wrong names mean a different label order. If fp16 is right and w8a8 is not, try your own calibration images.

## Errors

| Message | What to do |
| --- | --- |
| The AIMO result is not encrypted | Use an AIMO account whose results are `*.ctx.bin.aidem` |
| The output has N classes but there are M labels | Correct `labels.txt`, or check that you converted the right `.pt` |
| Input height and width must be multiples of 32 | Convert again with another `input_shape` |
| These labels differ from the ones already in model.json | Use a new `--model-dir`; one folder is one original model |
| This result has input ... but model.json has ... | The input size or normalization differs from the first result; use another `--model-dir` |
| The model's output is ... but model.json has N labels | Correct `labels` in `model.json`: the model was trained with another number of classes |
| Input std values must be in (0, 255] | Give the same std as in AIMO |
| The model has no ... files for ... | That device or precision is not in the folder; convert it and add it |
| Model file not downloaded | The target is in `model.json`, but its `.bin.aidem` file is missing; copy the file or run `make_model_json.py` again |
