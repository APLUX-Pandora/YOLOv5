"""Detect objects in one image and save a copy with the boxes drawn."""
import argparse
from pathlib import Path

from pandora_yolov5 import ObjectDetectionModel

from _draw import draw

ROOT = Path(__file__).resolve().parents[2]
IMAGE = ROOT / "examples" / "assets" / "street.jpg"
OUTPUT = ROOT / "examples" / "street_detections.jpg"

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--model", default=ROOT / "models" / "yolov5s", help="model folder: the size, or your own model")
parser.add_argument("--precision", default="w8a8", help="precision folder to load (default: w8a8; see docs/MODEL_SETUP.md)")
args = parser.parse_args()

with ObjectDetectionModel.from_pretrained(args.model, precision=args.precision) as model:
    print(f"{model.name}, {model.precision}")
    detections = model(IMAGE)

print(f"{len(detections)} objects in {IMAGE.name} ({detections.image_size[0]}x{detections.image_size[1]})")
for box, label, score in zip(detections.boxes, detections.labels, detections.scores):
    x1, y1, x2, y2 = (round(float(v)) for v in box)
    print(f"  {label:<12} {score:.2f}  [{x1}, {y1}, {x2}, {y2}]")
draw(IMAGE, detections, OUTPUT)
print(f"Saved {OUTPUT.relative_to(ROOT)}")
