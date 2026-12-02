"""Compare path, PIL.Image, contiguous RGB numpy.ndarray and NV12Image inputs on one image."""
import argparse
import time
from pathlib import Path

import numpy as np
from pandora_yolov5 import NV12Image, ObjectDetectionModel
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
IMAGE = ROOT / "examples" / "assets" / "street.jpg"


def _rgb_to_nv12_bt601(rgb: np.ndarray) -> np.ndarray:
    """Convert an even-sized HxWx3 uint8 RGB array to a packed BT.601 limited-range NV12 buffer."""
    h, w = rgb.shape[:2]
    r = rgb[:, :, 0].astype(np.float32)
    g = rgb[:, :, 1].astype(np.float32)
    b = rgb[:, :, 2].astype(np.float32)
    y = np.clip(np.round(16.0 + 0.256788 * r + 0.504129 * g + 0.097906 * b), 16, 235).astype(np.uint8)
    r2 = r.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    g2 = g.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    b2 = b.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    u = np.clip(np.round(128.0 - 0.148223 * r2 - 0.290993 * g2 + 0.439216 * b2), 16, 240).astype(np.uint8)
    v = np.clip(np.round(128.0 + 0.439216 * r2 - 0.367788 * g2 - 0.071427 * b2), 16, 240).astype(np.uint8)
    nv12 = np.empty(h * w * 3 // 2, dtype=np.uint8)
    nv12[: h * w] = y.ravel()
    uv = nv12[h * w :].reshape(h // 2, w)
    uv[:, 0::2] = u
    uv[:, 1::2] = v
    return nv12


def _run_mode(model, inp, runs):
    """Run one input mode and return (last_result, avg_e2e_ms, avg_inference_ms)."""
    e2e_total = 0.0
    infer_total = 0.0
    result = None
    for _ in range(runs):
        t0 = time.perf_counter()
        result = model(inp)
        e2e_total += (time.perf_counter() - t0) * 1000.0
        infer_total += result.inference_ms
    return result, e2e_total / runs, infer_total / runs


def _results_equal(a, b):
    return (
        len(a) == len(b)
        and a.image_size == b.image_size
        and a.labels == b.labels
        and np.array_equal(a.boxes, b.boxes)
        and np.array_equal(a.scores, b.scores)
        and np.array_equal(a.class_ids, b.class_ids)
    )


def _box_iou(box_a, box_b):
    ix1 = max(float(box_a[0]), float(box_b[0]))
    iy1 = max(float(box_a[1]), float(box_b[1]))
    ix2 = min(float(box_a[2]), float(box_b[2]))
    iy2 = min(float(box_a[3]), float(box_b[3]))
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = max(0.0, float(box_a[2] - box_a[0])) * max(0.0, float(box_a[3] - box_a[1]))
    area_b = max(0.0, float(box_b[2] - box_b[0])) * max(0.0, float(box_b[3] - box_b[1]))
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def _nv12_consistent(rgb_res, nv12_res):
    """Check NV12 output is valid and consistent with RGB within 4:2:0 quantization tolerance."""
    if rgb_res.image_size != nv12_res.image_size:
        return False
    if len(rgb_res) == 0:
        return len(nv12_res) == 0
    if len(nv12_res) == 0:
        return False
    strong_rgb = [i for i in range(len(rgb_res)) if float(rgb_res.scores[i]) >= 0.5]
    if not strong_rgb:
        strong_rgb = [0]
    matched = 0
    for i in strong_rgb:
        cls = int(rgb_res.class_ids[i])
        box = rgb_res.boxes[i]
        if any(
            int(nv12_res.class_ids[j]) == cls and _box_iou(box, nv12_res.boxes[j]) >= 0.7
            for j in range(len(nv12_res))
        ):
            matched += 1
    return matched == len(strong_rgb)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model", default=ROOT / "models" / "yolov5s",
        help="model folder: the size, or your own model",
    )
    parser.add_argument(
        "--precision", default="w8a8",
        help="precision folder to load (default: w8a8; see docs/MODEL_SETUP.md)",
    )
    parser.add_argument("--image", default=IMAGE, type=Path, help="image file to run (even width and height for NV12)")
    parser.add_argument("--runs", default=10, type=int, help="timed iterations per input mode (default: 10)")
    args = parser.parse_args()
    if args.runs < 1:
        raise SystemExit("--runs must be >= 1")

    with Image.open(args.image) as opened:
        pil_image = ImageOps.exif_transpose(opened).convert("RGB")
    rgb_array = np.ascontiguousarray(pil_image, dtype=np.uint8)
    height, width = rgb_array.shape[:2]
    if width % 2 != 0 or height % 2 != 0:
        raise SystemExit(f"NV12 input requires even image dimensions, got {width}x{height}")
    nv12_buf = _rgb_to_nv12_bt601(rgb_array)
    nv12_image = NV12Image(nv12_buf, width, height, color_space="bt601")

    with ObjectDetectionModel.from_pretrained(args.model, precision=args.precision) as model:
        print(f"{model.name}, {model.precision}  ({args.image.name}, {width}x{height}, {args.runs} runs each)")
        model(rgb_array)  # warm up NPU before timing

        modes = [
            ("path (str/Path)", args.image),
            ("PIL.Image (RGB)", pil_image),
            ("ndarray (C-contiguous uint8 RGB, zero-copy)", rgb_array),
            ("NV12Image (BT.601 uint8, zero-copy)", nv12_image),
        ]
        results = []
        print(f"{'Input mode':<45} {'Detections':>10} {'End-to-end':>12} {'inference_ms':>14}")
        for name, inp in modes:
            res, e2e_ms, infer_ms = _run_mode(model, inp, args.runs)
            results.append(res)
            print(f"{name:<45} {len(res):>10} {e2e_ms:>9.2f} ms {infer_ms:>11.2f} ms")

    rgb_identical = _results_equal(results[0], results[1]) and _results_equal(results[0], results[2])
    nv12_ok = _nv12_consistent(results[2], results[3])
    print(f"RGB modes (path / PIL / ndarray) identical: {rgb_identical}")
    print(f"NV12Image consistent with RGB: {nv12_ok}")
    if not rgb_identical:
        raise SystemExit("Detection outputs differed across RGB input modes")
    if not nv12_ok:
        raise SystemExit("NV12Image output was inconsistent with RGB detections")


if __name__ == "__main__":
    main()
