"""YOLOv5 Web Demo: single-image detection, and up to 16 video streams through the GStreamer element, served as RTSP.

The single-image page offers every model folder under --models (default models/) and the precisions downloaded for
this device; the video page offers the same ones for each stream, and starts with YOLOv5s w8a8 when it is installed.
"Persons only" applies to models with a "person" class."""
import argparse
import atexit
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from io import BytesIO
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from pandora_yolov5 import ObjectDetectionModel
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parent
ASSETS = DEMO / "examples" / "assets"
VIDEOS = DEMO / "samples" / "videos"
MAX_PIXELS = 16_000_000
FORMATS = ("JPEG", "PNG", "WEBP")
MAX_STREAMS = 16
ANALYSIS_FPS_MIN = 0.1
ANALYSIS_FPS_MAX = 120.0
DEFAULT_ANALYSIS_FPS = 120.0
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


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


def _parse_analysis_fps(value, default=DEFAULT_ANALYSIS_FPS):
    if value is None:
        if default is None:
            raise ValueError("Analysis FPS is required")
        return default
    if type(value) is bool:
        raise ValueError("Analysis FPS must be a number")
    try:
        fps = float(value)
    except (TypeError, ValueError):
        raise ValueError("Analysis FPS must be a number") from None
    if not math.isfinite(fps) or not ANALYSIS_FPS_MIN <= fps <= ANALYSIS_FPS_MAX:
        raise ValueError(f"Analysis FPS must be between {ANALYSIS_FPS_MIN:g} and {ANALYSIS_FPS_MAX:g}")
    return fps


class Video:
    """Runs demo/video_worker.py (system Python, GStreamer) for one multi-stream session at a time."""

    def __init__(self, models, default, python, rtsp_port):
        self.models = models                 # as installed_models() returns them
        self.default = default               # (model, precision) of a stream that does not choose
        self.python = python
        self.rtsp_port = rtsp_port
        self.work = Path(tempfile.mkdtemp(prefix="yolov5-demo-"))
        self.uploads = {}                    # id -> {"name", "path", "framerate", ...}
        self.cache = {}                      # sample name -> converted entry
        self.process, self.port = None, None
        self.lock = threading.Lock()
        self.reason = self._check()
        atexit.register(self.close)

    def _env(self):
        """The worker's environment, as gstreamer/setup_env.sh sets it: the elements in gstreamer/plugins, and the
        Pandora Runtime library of the wheel installed in this (the Demo's) environment, never a copy."""
        import pandora_runtime
        env = dict(os.environ)
        plugins = str(DEMO / "gstreamer" / "plugins")
        runtime = str(Path(pandora_runtime.__file__).resolve().parent)
        env["GST_PLUGIN_PATH"] = plugins + (":" + env["GST_PLUGIN_PATH"] if env.get("GST_PLUGIN_PATH") else "")
        env["LD_LIBRARY_PATH"] = runtime + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        return env

    def _check(self):
        """Why the video page cannot run here, or None."""
        probe = subprocess.run([self.python, "-c", "import gi; gi.require_version('Gst', '1.0'); "
                                "from gi.repository import Gst; Gst.init(None); "
                                "print(all(Gst.ElementFactory.find(e) for e in ('pandorayolov5', 'pandoraoverlay')))"],
                               capture_output=True, text=True, env=self._env())
        if probe.returncode != 0:
            return f"The video page needs the GStreamer Python bindings in {self.python} (package python3-gi)."
        if probe.stdout.strip() != "True":
            return "The GStreamer elements in gstreamer/plugins cannot be loaded; run gstreamer/basics/01_check_env.sh."
        return None

    def samples(self):
        return sorted(p.name for p in VIDEOS.glob("*.mp4")) if VIDEOS.is_dir() else []

    def convert(self, source, name):
        """Checks an mp4 and writes its H.264 stream for looping; returns the entry or raises ValueError."""
        target = self.work / f"{uuid.uuid4().hex}.h264"
        out = subprocess.run([self.python, str(ROOT / "video_worker.py"), "--probe", str(source), str(target)],
                             capture_output=True, text=True, env=self._env(), timeout=180)
        try:
            info = json.loads(out.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            raise ValueError("Could not read this video") from None
        if "error" in info:
            raise ValueError(info["error"])
        return dict(info, name=name, path=str(target))

    def sample(self, name):
        if name not in self.samples():
            raise ValueError(f"Unknown sample video {name}")
        if name not in self.cache:
            self.cache[name] = self.convert(VIDEOS / name, name)
        return self.cache[name]

    def upload(self, storage):
        source = self.work / f"upload-{uuid.uuid4().hex}.mp4"
        storage.save(source)
        try:
            entry = self.convert(source, Path(storage.filename or "upload.mp4").name)
        finally:
            source.unlink(missing_ok=True)
        key = uuid.uuid4().hex[:12]
        self.uploads[key] = entry
        return key, entry

    @staticmethod
    def url_input(url):
        url = url.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 or ch in "\"'\\!" for ch in url):
            raise ValueError("Stream address contains unsupported characters")
        if re.fullmatch(r"rtsp://[^\s\"'\\!]+", url):
            return {"name": url, "kind": "rtsp", "url": url}
        if re.fullmatch(r"rtmp://[^/\s\"'\\!]+/[^/\s\"'\\!]+/[^\s\"'\\!]+", url):
            return {"name": url, "kind": "rtmp", "url": url}
        if url.startswith("rtmp://"):
            raise ValueError("RTMP addresses need an application and a stream name: rtmp://host/app/stream")
        raise ValueError(f"Use an rtsp:// or rtmp:// address: {url}")

    def detector(self, item):
        """The (model, precision) an input asks for, the default, or None for no detection (an empty model)."""
        choice = (item["model"], item.get("precision")) if "model" in item else self.default
        if choice[0] == "":
            return None
        if choice[0] not in self.models or choice[1] not in self.models[choice[0]]["precisions"]:
            raise ValueError("Choose an installed model and precision for every stream")
        return choice

    def start(self, spec):
        inputs, chosen = [], []
        for item in spec.get("inputs", []):
            chosen.append(self.detector(item))
            kind, value = item.get("type"), str(item.get("value", ""))
            if kind == "sample":
                inputs.append(dict(self.sample(value), kind="file"))
            elif kind == "upload":
                if value not in self.uploads:
                    raise ValueError("An uploaded video is no longer available; upload it again")
                inputs.append(dict(self.uploads[value], kind="file"))
            elif kind == "url":
                inputs.append(self.url_input(value))
        if not 1 <= len(inputs) <= MAX_STREAMS:
            raise ValueError(f"Choose 1 to {MAX_STREAMS} inputs")
        try:
            score = float(spec.get("score_threshold", 0.25))
        except (TypeError, ValueError):
            raise ValueError("The score threshold must be a number") from None
        if not 0 < score <= 1:
            raise ValueError("The score threshold must be in (0, 1]")
        analysis_fps = _parse_analysis_fps(spec.get("analysis_fps"))
        # Streams with the same model and precision share one pandorayolov5.
        pairs = sorted({c for c in chosen if c}, key=chosen.index)
        detectors = []
        for name, precision in pairs:
            folder = Path(self.models[name]["path"]).resolve()
            labels = json.loads((folder / "model.json").read_text())["labels"]
            persons = spec.get("persons_only", True) and "person" in labels
            detectors.append({"model": str(folder), "name": name, "precision": precision,
                              "class_id": labels.index("person") if persons else -1})
        for entry, choice in zip(inputs, chosen):
            entry["detector"] = pairs.index(choice) if choice else None
        config = {"inputs": inputs, "detectors": detectors, "score_threshold": score, "analysis_fps": analysis_fps}
        with self.lock:
            self._stop()
            path = self.work / "session.json"
            path.write_text(json.dumps(config))
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self.port = s.getsockname()[1]
            self.process = subprocess.Popen([self.python, str(ROOT / "video_worker.py"), "--port", str(self.port),
                                             "--rtsp-port", str(self.rtsp_port), "--config", str(path)], env=self._env(), cwd=str(DEMO),
                                            stdin=subprocess.PIPE,    # closes with this process, however it ends
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            start_new_session=True)   # Ctrl+C stops it through close()
        for _ in range(50):                  # wait until the worker answers
            if self.stats() is not None:
                return
            time.sleep(0.2)
        raise RuntimeError("The video worker did not start")

    def _call(self, method, path, timeout=3, *, port=None):
        if port is None:
            with self.lock:
                if self.process is None:
                    return None
                port = self.port
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
        try:
            with NO_PROXY.open(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:   # the worker answers refusals with a JSON body
            try:
                return json.load(exc)
            except ValueError:
                return None
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def stats(self):
        with self.lock:
            proc, port = self.process, self.port
        if proc is None:
            return None
        data = self._call("GET", "/stats", port=port)
        if data is None and proc.poll() is not None:
            with self.lock:
                if self.process is proc:
                    self.process = None
        return data

    def select(self, index):
        return self._call("POST", f"/select?i={int(index)}")

    def set_analysis_fps(self, value):
        fps = _parse_analysis_fps(value, default=None)
        return self._call("POST", f"/analysis-fps?fps={fps:g}")

    def _stop(self):
        proc, port = self.process, self.port
        self.process, self.port = None, None
        if proc is not None:
            self._call("POST", "/stop", port=port)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdin.close()

    def stop(self):
        with self.lock:
            self._stop()

    def close(self):
        self.stop()
        shutil.rmtree(self.work, ignore_errors=True)


def make_app(detector, video):
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    busy = detector.busy

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/video")
    def video_page():
        return send_from_directory(ROOT / "static", "video.html")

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

    @app.get("/api/video/info")
    def video_info():
        return jsonify(available=video.reason is None, reason=video.reason, samples=video.samples(),
                       max_streams=MAX_STREAMS, rtsp_port=video.rtsp_port, running=video.stats() is not None,
                       models=[{"name": n, "precisions": m["precisions"]} for n, m in video.models.items()],
                       default={"model": video.default[0], "precision": video.default[1]})

    @app.post("/api/video/upload")
    def video_upload():
        if video.reason:
            return jsonify(error=video.reason), 503
        storage = request.files.get("video")
        if storage is None or not storage.filename:
            return jsonify(error="Choose an mp4 file."), 400
        try:
            key, entry = video.upload(storage)
        except (ValueError, subprocess.TimeoutExpired) as exc:
            return jsonify(error=str(exc) if isinstance(exc, ValueError) else "Reading the video took too long."), 400
        return jsonify(id=key, name=entry["name"], width=entry["width"], height=entry["height"],
                       seconds=entry["seconds"])

    @app.post("/api/video/start")
    def video_start():
        if video.reason:
            return jsonify(error=video.reason), 503
        try:
            video.start(request.get_json(force=True, silent=True) or {})
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 503
        return jsonify(ok=True)

    @app.post("/api/video/stop")
    def video_stop():
        video.stop()
        return jsonify(ok=True)

    @app.post("/api/video/select")
    def video_select():
        data = request.get_json(force=True, silent=True) or {}
        result = video.select(data.get("index", 0))
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.post("/api/video/analysis-fps")
    def video_analysis_fps():
        data = request.get_json(force=True, silent=True)
        data = data if isinstance(data, dict) else {}
        try:
            result = video.set_analysis_fps(data.get("analysis_fps"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.get("/api/video/stats")
    def video_stats():
        data = video.stats()
        return jsonify(data) if data is not None else (jsonify(state="idle"), 200)

    return app


def main():
    parser = argparse.ArgumentParser(description="YOLOv5 Web Demo")
    parser.add_argument("--models", type=Path, default=Path("models"),
                        help="folder with the YOLOv5 model folders, or one model folder")
    parser.add_argument("--model", help="model to start with (default: yolov5s, else the first one installed)")
    parser.add_argument("--precision", choices=PRECISIONS,
                        help="precision to start with (default: the model's default_precision)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=51120)
    parser.add_argument("--system-python", default="/usr/bin/python3",
                        help="Python with the GStreamer bindings, for the video page")
    parser.add_argument("--rtsp-port", type=int, default=8554, help="RTSP port of the video page's output streams")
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
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # stop the video worker and close the model
    try:
        # The video page's default is YOLOv5s w8a8; without it, the start-up model.
        default = ("yolov5s", "w8a8") if "w8a8" in models.get("yolov5s", {}).get("precisions", ()) else (name, precision)
        video = Video(models, default, args.system_python, args.rtsp_port)
        make_app(detector, video).run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        detector.model.close()


if __name__ == "__main__":
    main()
