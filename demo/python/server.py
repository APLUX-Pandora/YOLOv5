"""YOLOv5 Python Web Demo: single-image detection using the public Python SDK.

Offers every model folder under --models (default models/) and the precisions downloaded for this device,
starting with YOLOv5s in its default precision. "Persons only" applies to models with a "person" class."""
import argparse
import json
import signal
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from pandora_yolov5 import ObjectDetectionModel
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parents[1]
ASSETS = DEMO / "examples" / "assets"
MAX_PIXELS = 16_000_000
FORMATS = ("JPEG", "PNG", "WEBP")


def _samples():
    return sorted(p.name for p in ASSETS.glob("*.jpg"))


SOCS = {603: ("qcs8550",), 702: ("qcs8625",), 675: ("qcs8275", "qcs8625"), 676: ("qcs9075",),
        497: ("qcs6490",), 498: ("qcs6490",)}   # Linux soc_id -> model folders the SDK loads, in order
SIZES = ["yolov5n", "yolov5s", "yolov5m", "yolov5l", "yolov5x"]
PRECISIONS = ("w8a8", "w8a16", "fp16")


def installed_models(root):
    """{name: {"path", "default", "precisions"}} of the model folders with files for this device."""
    root = Path(root)
    try:
        socs = SOCS.get(int(Path("/sys/devices/soc0/soc_id").read_text()))
    except (OSError, ValueError):
        socs = None
    if not socs:
        return {}
    folders = [root] if (root / "model.json").is_file() else sorted(p.parent for p in root.glob("*/model.json"))
    found = {}
    for folder in folders:
        try:
            manifest = json.loads((folder / "model.json").read_text())
            targets = manifest["targets"]
            precisions = [p for p in PRECISIONS if any(
                p in targets.get(soc, ()) and (folder / soc / p / f"{manifest['name']}.bin.aidem").is_file() for soc in socs)]
        except (OSError, ValueError, KeyError, TypeError):
            continue                        # not a usable model folder
        if precisions:
            default = manifest.get("default_precision")
            found[folder.resolve().name] = {"path": folder, "precisions": precisions,
                                            "default": default if default in precisions else precisions[0]}
    order = sorted(found, key=lambda n: (SIZES.index(n) if n in SIZES else len(SIZES), n))
    return {name: found[name] for name in order}


class Detector:
    """The loaded model of the single-image page. A switch opens the new model before it closes the old one, so a
    model that cannot be loaded leaves the current one in place."""

    def __init__(self, models, name, precision):
        self.models = models
        self.busy = threading.Lock()
        self.model = None
        self.load(name, precision)

    def load(self, name, precision):
        entry = self.models.get(name)
        if entry is None or precision not in entry["precisions"]:
            raise ValueError("Choose an installed model and precision")
        new = ObjectDetectionModel.from_pretrained(entry["path"], precision=precision)
        old, self.model, self.name = self.model, new, name
        self.person = new.labels.index("person") if "person" in new.labels else None
        if old is not None:
            old.close()

    def describe(self):
        return {"name": self.name, "precision": self.model.precision, "input_size": list(self.model.input_size),
                "classes": len(self.model.labels), "person": self.person is not None}


def _open(storage=None, sample=None):
    if sample is not None:
        if sample not in _samples():
            raise ValueError("Unknown sample image")
        source = ASSETS / sample
    else:
        source = BytesIO(storage.read())
    with Image.open(source, formats=FORMATS) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("Choose an image under 16 megapixels")
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("Choose a single still image")
        return ImageOps.exif_transpose(image).convert("RGB")


def _payload(detections):
    return {
        "width": detections.image_size[0],
        "height": detections.image_size[1],
        "objects": [
            {"label": label, "class_id": int(class_id), "score": round(float(score), 4),
             "box": [round(float(v), 1) for v in box]}
            for box, label, score, class_id in zip(detections.boxes, detections.labels, detections.scores,
                                                    detections.class_ids)
        ],
    }


def _options(form, person):
    try:
        score = float(form.get("score_threshold", 0.25))
        iou = float(form.get("iou_threshold", 0.45))
    except ValueError as exc:
        raise ValueError("Thresholds must be numbers") from exc
    class_id = person if form.get("persons_only") == "true" else None
    return {"score_threshold": score, "iou_threshold": iou, "class_id": class_id}


def make_app(detector):
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    busy = detector.busy

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/samples/<path:name>")
    def sample(name):
        if name not in _samples():
            return jsonify(error="Unknown sample image"), 404
        return send_from_directory(ASSETS, name)

    @app.get("/api/info")
    def info():
        models = [{"name": name, "precisions": m["precisions"], "default": m["default"]}
                  for name, m in detector.models.items()]
        return jsonify(samples=_samples(), models=models, current=detector.describe())

    @app.post("/api/model")
    def switch():
        data = request.get_json(force=True, silent=True)
        data = data if isinstance(data, dict) else {}
        if not busy.acquire(blocking=False):
            return jsonify(error="The detector is busy; try again in a moment."), 409
        try:
            start = time.perf_counter()
            detector.load(str(data.get("name", "")), str(data.get("precision", "")))
            elapsed = (time.perf_counter() - start) * 1000
            return jsonify(current=detector.describe(), elapsed_ms=round(elapsed, 1))
        except ValueError as exc:
            return jsonify(error=str(exc), current=detector.describe()), 400
        except (OSError, RuntimeError) as exc:
            app.logger.exception("Loading the model failed")
            return jsonify(error=f"Could not load this model: {exc}", current=detector.describe()), 503
        finally:
            busy.release()

    @app.post("/api/detect")
    def detect():
        try:
            form = request.form
            files = request.files.getlist("image")
            sample = request.form.get("sample")
            if sample:
                image = _open(sample=sample)
            elif len(files) == 1 and files[0].filename:
                image = _open(files[0])
            else:
                return jsonify(error="Choose one image."), 400
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            return jsonify(error=str(exc) if isinstance(exc, ValueError) else "Could not read this image."), 400
        if not busy.acquire(blocking=False):
            return jsonify(error="The detector is busy; try again in a moment."), 409
        try:
            options = _options(form, detector.person)
            start = time.perf_counter()
            result = detector.model(image, **options)
            elapsed = (time.perf_counter() - start) * 1000
            current = detector.describe()
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except RuntimeError:
            app.logger.exception("Detection failed")
            return jsonify(error="Detection failed. Please try again."), 503
        finally:
            busy.release()
        return jsonify(elapsed_ms=round(elapsed, 1), npu_ms=round(result.inference_ms, 1), current=current,
                       results=[_payload(result)])

    return app


def main():
    parser = argparse.ArgumentParser(description="YOLOv5 Python Web Demo (single image)")
    parser.add_argument("--models", type=Path, default=Path("models"),
                        help="folder with the YOLOv5 model folders, or one model folder")
    parser.add_argument("--model", help="model to start with (default: yolov5s, else the first one installed)")
    parser.add_argument("--precision", choices=PRECISIONS,
                        help="precision to start with (default: the model's default_precision)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=51120)
    args = parser.parse_args()
    models = installed_models(args.models)
    if not models:
        parser.error(f"no model for this device in {args.models}; download one first (README, Get the model)")
    name = args.model or ("yolov5s" if "yolov5s" in models else next(iter(models)))
    if name not in models:
        parser.error(f"{name} is not installed; installed models: {', '.join(models)}")
    precision = args.precision or models[name]["default"]
    if precision not in models[name]["precisions"]:
        parser.error(f"{name} has no {precision} files here; available: {', '.join(models[name]['precisions'])}")
    detector = Detector(models, name, precision)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        make_app(detector).run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        detector.model.close()


if __name__ == "__main__":
    main()
