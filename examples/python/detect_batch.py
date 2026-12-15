"""Detect persons in several images with one NPU execution, and compare with one call per image."""
import argparse
import time
from pathlib import Path

import numpy as np
from PIL import Image
from pandora_yolov5 import ObjectDetectionModel

ROOT = Path(__file__).resolve().parents[2]
PATHS = sorted((ROOT / "examples" / "assets").glob("*.jpg"))

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--model", default=ROOT / "models" / "yolov5s", help="model folder: the size, or your own model")
parser.add_argument("--precision", default="w8a8", help="precision folder to load (default: w8a8; see docs/MODEL_SETUP.md)")
args = parser.parse_args()

# Decode the JPEGs first so that the timings below cover detection only.
images = [np.asarray(Image.open(path).convert("RGB")) for path in PATHS]

with ObjectDetectionModel.from_pretrained(args.model, precision=args.precision) as model:
    print(f"{model.name}, {model.precision}")
    class_id = model.labels.index("person") if "person" in model.labels else None
    model(images[0])  # warm up
    start = time.perf_counter()
    batch = model.detect_batch(images, class_id=class_id)
    batch_ms = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    single = [model(image, class_id=class_id) for image in images]
    single_ms = (time.perf_counter() - start) * 1000

noun = "persons" if class_id is not None else "objects"
for path, detections in zip(PATHS, batch):
    print(f"{path.name:<20} {len(detections):3d} {noun}")
same = all(len(a) == len(b) and (a.boxes == b.boxes).all() and (a.scores == b.scores).all() and (a.class_ids == b.class_ids).all() for a, b in zip(batch, single))
print(f"detect_batch: {batch_ms:.1f} ms for {len(images)} images; one call per image: {single_ms:.1f} ms")
print(f"Batch and per-image results identical: {same}")
