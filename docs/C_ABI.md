# C ABI

`sdk/include/pandora_yolov5.h` · `sdk/lib/libpandora_yolov5.so` · Run YOLOv5 (any size, precision, input size and classes) on a Qualcomm NPU to detect objects in images, one at a time or in batches.

## Build and link

First install the Runtime wheel as described in [SDK installation](../sdk/README.md#install). It provides the shared Runtime library.

From the Demo root, compile against the shipped header and library; the library carries its QNN runtime:

```bash
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -I sdk/include your_app.c -L sdk/lib -L"$runtime_dir" -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed -Wl,-rpath,"$runtime_dir" -lpandora_yolov5 -Wl,-rpath,'$ORIGIN/sdk/lib' -o your_app
```

## Lifecycle

```text
pyv5_open → pyv5_model_info / pyv5_label → pyv5_detect / pyv5_detect_batch / pyv5_preprocess + pyv5_infer_batch → pyv5_close
```

Open and detection are synchronous. If opening fails, the empty output handle can be used for a new attempt after addressing the error. Close consumes the model handle even if backend cleanup reports an error.

## Functions

| Function | Purpose | Returns |
| --- | --- | --- |
| `pyv5_version` | Query the SDK version | Library-owned string |
| `pyv5_last_error` | Read the last error on this thread | Library-owned string, valid until the next SDK call on this thread |
| `pyv5_last_inference_ms` | NPU execution time (QNN graph execution only) of this thread's last successful detect or infer call; a batch reports its one execution | Milliseconds; 0 before the first call and after a failed one |
| `pyv5_open` | Load a model folder (`model.json` plus `<device>/<precision>/` files) in a precision (`NULL` = the model's default) using an optional Runtime | Status |
| `pyv5_model_info` | Input size, number of classes, model name, precision and target of an open model | Status; the strings belong to the model |
| `pyv5_label` | Class name for a class id of an open model (0 to `num_classes - 1`) | Model-owned string, or `NULL` |
| `pyv5_detect` | Detect objects in one image | Status |
| `pyv5_detect_batch` | Detect objects in 1–`PYV5_MAX_BATCH` (32) images: parallel pre-processing, one NPU execution | Status |
| `pyv5_preprocess` | Letterbox one image into an `input_width × input_height × 3` RGB tensor; thread-safe, usable while inference runs | Status |
| `pyv5_infer_batch` | Run 1–32 pre-processed tensors (back to back) in one NPU execution and decode them; the SDK converts them to the model's input type and normalization | Status |
| `pyv5_close` | Close the model and clear its handle | Status |

Images (`pyv5_image_t`) are packed RGB or BGR, or NV12 with a BT.601 or BT.709 limited-range matrix, with explicit strides. `pyv5_params_t` (start from `PYV5_PARAMS_INIT`) sets the score and IoU thresholds, the box limit and an optional single class (`-1` or a class id of the model). Each image's detections go to a caller-owned `pyv5_detection_t` array (`pyv5_result_t` in batches), in source pixels and descending score order.

## Error codes

| Code | Meaning | What the caller should do |
| --- | --- | --- |
| `PYV5_OK` | Success | Use the outputs |
| `PYV5_INVALID_ARGUMENT` | Invalid image, parameter, batch size or buffer | Check parameters and capacities |
| `PYV5_MODEL_ERROR` | `model.json`, missing precision for this device, model file or authorization error | Read the error: it names what is missing; check device activation |
| `PYV5_BACKEND_ERROR` | QNN rejected an operation | Read the error and check the device configuration |
| `PYV5_STATE_ERROR` | Wrong process or invalid Runtime state | Create the model in the calling process |
| `PYV5_INTERNAL_ERROR` | Internal failure | Read the error before retrying |

## Threads and ownership

Detection calls on one model are serialized internally, so several threads may share a handle; each call waits for the previous one. Do not close a model while a call is in progress. Use model handles only in the process that opened them. The caller owns all images and output arrays and keeps them alive until the call returns. Passing a null Runtime uses the default settings.

## Example

```c
#include "pandora_yolov5.h"
#include <stdio.h>

int detect_rgb(const uint8_t *rgb, uint32_t width, uint32_t height) {
    pyv5_model_t *model = NULL;
    if (pyv5_open("models/yolov5s", "w8a8", NULL, &model) != PYV5_OK) {  /* size, precision, default Runtime */
        fprintf(stderr, "open: %s\n", pyv5_last_error());
        return 1;
    }
    pyv5_image_t image = {PYV5_FORMAT_RGB, PYV5_COLOR_BT601, width, height, {rgb, NULL}, {3 * width, 0}};
    pyv5_params_t params = PYV5_PARAMS_INIT;
    pyv5_detection_t found[300];
    size_t count = 0;
    int status = pyv5_detect(model, &image, &params, found, 300, &count);
    for (size_t i = 0; status == PYV5_OK && i < count; ++i)
        printf("%s %.2f [%.0f %.0f %.0f %.0f]\n", pyv5_label(model, found[i].class_id), found[i].score,
               found[i].x1, found[i].y1, found[i].x2, found[i].y2);
    pyv5_close(&model);
    return status == PYV5_OK ? 0 : 1;
}
```
