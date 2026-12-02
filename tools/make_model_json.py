#!/usr/bin/env python3
"""Add an AIMO one-click conversion result to a YOLOv5 model directory and write its model.json.

    python3 tools/make_model_json.py RESULT --model-dir models/my_model --labels labels.txt
    python3 tools/make_model_json.py RESULT --model-dir models/my_model --labels best.pt   # needs YOLOv5 training env (repo on PYTHONPATH + its requirements.txt)
    python3 tools/make_model_json.py RESULT --model-dir models/yolov5s --coco

RESULT is the zip downloaded from AIMO, or the folder it was extracted to. The script copies the
encrypted model (*.ctx.bin.aidem) to <model-dir>/<soc>/<precision>/<name>.bin.aidem and adds that
SoC and precision to <model-dir>/model.json, creating the file if needed. Run it once per AIMO result:
one model directory holds every SoC and precision converted from the same original model with the same
input size and normalization.

Pass the same --color/--mean/--std you gave AIMO (default: those already in model.json, else the AIMO
defaults rgb, 0 0 0, 255 255 255).
"""
import argparse
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

PRECISIONS = ("w8a8", "w8a16", "fp16")
# htp_socs_type in qnn_model_info.json -> SoC directory. AIMO writes the chip name; the last three are the names its
# htp_socs option uses for the same chips.
SOCS = {"qcs8550": "qcs8550", "qcs8625": "qcs8625", "qcs8275": "qcs8275", "qcs9075": "qcs9075", "qcs6490": "qcs6490",
        "iq8qcs8625": "qcs8275", "qcs9100": "qcs9075", "sm7325": "qcs6490"}
COCO = ["person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
        "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
        "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
        "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
        "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
        "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
        "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard",
        "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors",
        "teddy bear", "hair drier", "toothbrush"]


def fail(message):
    sys.exit("error: " + message)


def write_manifest(path, manifest):
    """One line per field, and one per device in targets."""
    lines = []
    for key, value in manifest.items():
        if key in ("input", "targets"):
            rows = ",\n".join(f"    {json.dumps(k)}: {json.dumps(v)}" for k, v in value.items())
            lines.append(f"  {json.dumps(key)}: {{\n{rows}\n  }}")
        else:
            lines.append(f"  {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}")
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")


def labels_from(path):
    path = Path(path)
    if path.suffix == ".pt":
        try:
            import torch
        except ImportError:
            fail("reading labels from a .pt file needs PyTorch; pass a labels.txt instead (one class name per line)")
        try:
            checkpoint = torch.load(str(path), map_location="cpu", weights_only=False)
        except ImportError as exc:
            fail(
                f"reading labels from {path} failed ({exc}); "
                "run in the YOLOv5 training environment, or install the YOLOv5 repository's "
                "requirements.txt and add its source directory to PYTHONPATH, "
                "or pass a labels.txt instead (one class name per line)"
            )
        model = checkpoint.get("ema") or checkpoint.get("model") if isinstance(checkpoint, dict) else checkpoint
        names = getattr(model, "names", None)
        if names is None:
            fail(f"{path} has no class names (model.names)")
        return [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)
    names = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not names:
        fail(f"{path} has no class names")
    return names


def open_result(result, scratch):
    result = Path(result)
    if result.is_file() and zipfile.is_zipfile(result):
        with zipfile.ZipFile(result) as z:
            z.extractall(scratch)
        result = Path(scratch)
    if not result.is_dir():
        fail(f"{result} is neither an AIMO zip nor a folder")
    infos = list(result.rglob("qnn_model_info.json"))
    if len(infos) != 1:
        fail(f"expected one qnn_model_info.json in {result}, found {len(infos)}")
    folder = infos[0].parent
    models = list(folder.glob("*.ctx.bin.aidem"))
    if len(models) != 1:
        plain = list(folder.glob("*.ctx.bin"))
        if plain:
            fail("the AIMO result is not encrypted (*.ctx.bin without .aidem); the SDK loads only encrypted models")
        fail(f"expected one *.ctx.bin.aidem in {folder}, found {len(models)}")
    return json.loads(infos[0].read_text()), models[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("result", help="AIMO result zip or extracted folder")
    parser.add_argument("--model-dir", required=True, help="model directory to create or extend")
    parser.add_argument("--name", help="model name (default: the model directory's name)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--labels", help="labels.txt (one class name per line) or the trained .pt file")
    group.add_argument("--coco", action="store_true", help="the 80 COCO classes (official YOLOv5 weights)")
    parser.add_argument("--color", choices=("rgb", "bgr"))
    parser.add_argument("--mean", type=float, nargs=3)
    parser.add_argument("--std", type=float, nargs=3)
    parser.add_argument("--default-precision", choices=PRECISIONS)
    args = parser.parse_args()

    model_dir = Path(args.model_dir)
    manifest_path = model_dir / "model.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if not all(isinstance(v, list) for v in manifest.get("targets", {}).values()):
        fail(f"{manifest_path} has another format; use a new --model-dir")
    name = args.name or manifest.get("name") or model_dir.resolve().name

    labels = COCO if args.coco else labels_from(args.labels) if args.labels else manifest.get("labels")
    if not labels:
        fail("give --labels or --coco for a new model directory")
    if manifest.get("labels") and manifest["labels"] != labels:
        fail("these labels differ from the ones already in model.json; one model directory is one original model")

    with tempfile.TemporaryDirectory() as scratch:
        info, model = open_result(args.result, scratch)
        precision = info.get("data_type")
        soc = SOCS.get(info.get("htp_socs_type"))
        if precision not in PRECISIONS:
            fail(f"unknown precision {precision!r} in qnn_model_info.json")
        if soc is None:
            fail(f"unknown SoC {info.get('htp_socs_type')!r} in qnn_model_info.json")
        if soc == "qcs6490" and precision == "fp16":
            fail("QCS6490 does not support fp16")
        (input_name, input_shape), = info["inputDimensions"].items()
        (output_name, output_shape), = info["outputDimensions"].items()
        if len(input_shape) != 4 or input_shape[0] != 1 or input_shape[3] != 3:
            fail(f"unexpected input shape {input_shape}; expected [1, height, width, 3]")
        if input_shape[1] % 32 or input_shape[2] % 32:
            fail(f"input height and width must be multiples of 32, got {input_shape[1:3]}")
        if len(output_shape) != 3 or output_shape[2] != 5 + len(labels):
            fail(f"the output has {output_shape[-1] - 5} classes but there are {len(labels)} labels")

        known = manifest.get("input", {"color": "rgb", "mean": [0, 0, 0], "std": [255, 255, 255]})
        model_input = {"width": input_shape[2], "height": input_shape[1], "color": args.color or known["color"],
                       "mean": args.mean or known["mean"], "std": args.std or known["std"]}
        if manifest.get("input", model_input) != model_input:
            fail(f"this result has input {model_input} but model.json has {manifest['input']}; "
                 "one model directory has one input size and normalization, use another --model-dir")
        target = f"{soc}/{precision}"
        relative = f"{target}/{name}.bin.aidem"
        destination = model_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(model, destination)

    manifest.update({"family": "yolov5", "name": name, "input": model_input, "labels": labels})
    targets = manifest.setdefault("targets", {})
    targets[soc] = [p for p in PRECISIONS if p == precision or p in targets.get(soc, ())]
    manifest["targets"] = {s: targets[s] for s in SOCS.values() if s in targets}
    if args.default_precision:
        manifest["default_precision"] = args.default_precision
    elif manifest.get("default_precision") is None:
        manifest["default_precision"] = precision
    order = ["family", "name", "input", "default_precision", "targets", "labels"]
    manifest = {k: manifest[k] for k in order if k in manifest}
    write_manifest(manifest_path, manifest)
    print(f"added {target}: {relative} ({len(labels)} classes, input {input_shape[2]}x{input_shape[1]})")


if __name__ == "__main__":
    main()
