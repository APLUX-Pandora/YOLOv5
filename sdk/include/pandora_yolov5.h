#ifndef PANDORA_YOLOV5_H
#define PANDORA_YOLOV5_H

#include <stddef.h>
#include <stdint.h>

#include "pandora_runtime.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PYV5_API __attribute__((visibility("default")))
#define PYV5_VERSION "1.0.0"

/* Largest number of images in one batch call. */
#define PYV5_MAX_BATCH 32u

typedef struct pyv5_model pyv5_model_t;

enum {
    PYV5_OK = 0,
    PYV5_INVALID_ARGUMENT = -1,
    PYV5_MODEL_ERROR = -2,
    PYV5_BACKEND_ERROR = -3,
    PYV5_STATE_ERROR = -4,
    PYV5_INTERNAL_ERROR = -5
};

/* Pixel layouts accepted by pyv5_detect. */
typedef enum {
    PYV5_FORMAT_RGB = 0,  /* packed uint8 R,G,B; plane 0 only */
    PYV5_FORMAT_BGR = 1,  /* packed uint8 B,G,R; plane 0 only */
    PYV5_FORMAT_NV12 = 2  /* plane 0 Y, plane 1 interleaved U,V at half resolution; even width and height */
} pyv5_format_t;

/* YUV to RGB matrix for NV12 input (limited range). Ignored for RGB and BGR. */
typedef enum {
    PYV5_COLOR_BT601 = 0,
    PYV5_COLOR_BT709 = 1
} pyv5_color_t;

/* A borrowed image. Strides are in bytes and at least the packed row size. */
typedef struct {
    pyv5_format_t format;
    pyv5_color_t color;
    uint32_t width, height;
    const uint8_t *planes[2];
    uint32_t strides[2];
} pyv5_image_t;

/* One detection in source-image pixels; class_id indexes the model's labels (pyv5_label). */
typedef struct {
    float x1, y1, x2, y2;
    float score;
    int32_t class_id;
} pyv5_detection_t;

/* score = objectness x class score. class_id = -1 keeps every class; 0 keeps persons only. */
typedef struct {
    float score_threshold;   /* (0, 1], default 0.25 */
    float iou_threshold;     /* [0, 1], default 0.45; per-class greedy NMS */
    uint32_t max_detections; /* 1..300, default 300 */
    int32_t class_id;        /* -1 or 0..num_classes-1, default -1 */
} pyv5_params_t;

#define PYV5_PARAMS_INIT {0.25f, 0.45f, 300u, -1}

/* How a pre-processed tensor maps back to its source image (filled by pyv5_preprocess). */
typedef struct {
    float scale;            /* source pixels per model pixel */
    uint32_t width, height; /* source image size, used to clip boxes */
} pyv5_letterbox_t;

/* Per-image output of a batch call: the caller owns `detections` (room for `capacity`). */
typedef struct {
    pyv5_detection_t *detections;
    size_t capacity;
    size_t count; /* written by the SDK, descending score */
} pyv5_result_t;

PYV5_API const char *pyv5_version(void);
/* Thread-local message of the caller's last failed call; empty after a successful call. */
PYV5_API const char *pyv5_last_error(void);
/* Thread-local: milliseconds of the NPU execution (QNN graphExecute) in the caller's last successful detect,
 * detect_batch or infer_batch call, without pre- or post-processing; 0 before the first call and after a failed
 * one. A batch reports its one execution, which ran all of its images. */
PYV5_API double pyv5_last_inference_ms(void);
/* What the opened model expects and returns. Strings are owned by the model and valid until pyv5_close. */
typedef struct {
    uint32_t input_width, input_height; /* model input in pixels; pre-processed tensors are input_width x input_height x 3 bytes */
    uint32_t num_classes;               /* labels; class ids are 0..num_classes-1 */
    const char *name;                   /* model name from model.json, e.g. "yolov5s" */
    const char *precision;              /* "w8a8", "w8a16" or "fp16" */
    const char *target;                 /* model.json target in use, e.g. "qcs8550/w8a8" */
} pyv5_model_info_t;

/*
 * Opens a YOLOv5 model directory (model.json plus <soc>/<precision>/ files). precision NULL or "" uses the
 * model's default_precision; otherwise "w8a8", "w8a16" or "fp16". The SoC is detected. *out must be NULL.
 * Model load is synchronous. NULL runtime uses model-owned defaults.
 */
PYV5_API int pyv5_open(const char *model_dir, const char *precision, const pandora_runtime_t *runtime,
                       pyv5_model_t **out);

PYV5_API int pyv5_model_info(const pyv5_model_t *model, pyv5_model_info_t *info);
/* Label of class_id from model.json, or NULL when out of range. Owned by the model. */
PYV5_API const char *pyv5_label(const pyv5_model_t *model, int32_t class_id);

/*
 * Detects objects in one image (pyv5_detect_batch with n = 1). params may be NULL for the defaults.
 * Up to `capacity` detections are written in descending score order; *count receives the number
 * written. Inputs are borrowed until return. Detect and batch calls on one handle are serialized
 * internally, so several threads may share a handle (each call waits for the previous one).
 */
PYV5_API int pyv5_detect(pyv5_model_t *model, const pyv5_image_t *image, const pyv5_params_t *params,
                           pyv5_detection_t *detections, size_t capacity, size_t *count);

/*
 * Pre-processing only: letterboxes one image into `tensor` (input_width x input_height x 3 bytes of RGB uint8:
 * the image scaled to fit, at the top-left, the rest black, bilinear resize) and fills `letterbox`. It uses no
 * mutable model state, so any number of threads may call it at the same time, also while inference runs.
 */
PYV5_API int pyv5_preprocess(const pyv5_model_t *model, const pyv5_image_t *image,
                               uint8_t *tensor, size_t tensor_bytes, pyv5_letterbox_t *letterbox);

/*
 * Inference only: `tensors` holds n (1..PYV5_MAX_BATCH) pre-processed RGB inputs back to back
 * (n x input_width x input_height x 3 bytes). They are converted to the model's input type and normalization
 * (model.json), run in one QNN execution (batch multiplier on the batch-1 graph), then each output is decoded
 * with letterboxes[i]. results[i] receives the detections for tensor i.
 */
PYV5_API int pyv5_infer_batch(pyv5_model_t *model, const uint8_t *tensors, size_t n,
                                const pyv5_letterbox_t *letterboxes, const pyv5_params_t *params,
                                pyv5_result_t *results);

/*
 * Pre-processing and inference for n images (1..PYV5_MAX_BATCH). The images are pre-processed in
 * parallel on the Runtime CPUs, then run as one batch. Images may differ in size and format.
 */
PYV5_API int pyv5_detect_batch(pyv5_model_t *model, const pyv5_image_t *images, size_t n,
                                 const pyv5_params_t *params, pyv5_result_t *results);

/* Raw output tensor element type (for split preproc -> infer -> post pipelines). */
typedef enum {
    PYV5_DTYPE_U8 = 0,
    PYV5_DTYPE_U16 = 1,
    PYV5_DTYPE_F16 = 2,
    PYV5_DTYPE_F32 = 3
} pyv5_dtype_t;

/* Raw QNN output tensor layout and fixed-point quantization parameters. */
typedef struct {
    pyv5_dtype_t dtype;
    float scale;
    int32_t offset;
    uint32_t anchors;
    uint32_t num_classes;
    size_t output_bytes; /* bytes per image in the raw output tensor */
} pyv5_output_info_t;

PYV5_API int pyv5_output_info(const pyv5_model_t *model, pyv5_output_info_t *info);

/*
 * Raw NPU batch execution only (without post-process decoding): `tensors` holds n (1..PYV5_MAX_BATCH)
 * pre-processed RGB inputs back to back (n x input_width x input_height x 3 bytes), and `raw_outputs`
 * receives n x output_bytes of raw QNN output tensors. Updates pyv5_last_inference_ms().
 */
PYV5_API int pyv5_execute_raw(pyv5_model_t *model, const uint8_t *tensors, size_t n,
                              uint8_t *raw_outputs, size_t raw_outputs_bytes);

/*
 * A handle belongs to its opening process. Close consumes a same-process handle even if backend
 * teardown returns an error. NULL and *model == NULL are safe to close. No call may be in progress.
 */
PYV5_API int pyv5_close(pyv5_model_t **model);

#ifdef __cplusplus
}
#endif

#endif
