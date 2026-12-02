import ctypes as C
import os
import threading
import weakref
from dataclasses import dataclass
from functools import lru_cache
from numbers import Integral, Real
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image

from ._image import NV12Image, _load_rgb
from ._runtime import Runtime

_Handle = C.c_void_p
_MAX_BATCH = 32
_MAX_DETECTIONS = 300

_FORMAT_RGB = 0
_FORMAT_NV12 = 2
_COLOR_BT601 = 0
_COLOR_BT709 = 1
_PRECISIONS = ("w8a8", "w8a16", "fp16")


class _Image(C.Structure):
    _fields_ = [("format", C.c_int), ("color", C.c_int), ("width", C.c_uint32), ("height", C.c_uint32),
                ("planes", C.c_void_p * 2), ("strides", C.c_uint32 * 2)]


class _Detection(C.Structure):
    _fields_ = [("x1", C.c_float), ("y1", C.c_float), ("x2", C.c_float), ("y2", C.c_float),
                ("score", C.c_float), ("class_id", C.c_int32)]


class _Params(C.Structure):
    _fields_ = [("score_threshold", C.c_float), ("iou_threshold", C.c_float),
                ("max_detections", C.c_uint32), ("class_id", C.c_int32)]


class _ModelInfo(C.Structure):
    _fields_ = [("input_width", C.c_uint32), ("input_height", C.c_uint32), ("num_classes", C.c_uint32),
                ("name", C.c_char_p), ("precision", C.c_char_p), ("target", C.c_char_p)]


class _Result(C.Structure):
    _fields_ = [("detections", C.POINTER(_Detection)), ("capacity", C.c_size_t), ("count", C.c_size_t)]


@lru_cache(maxsize=1)
def _library():
    lib = C.CDLL(str(Path(__file__).with_name("lib") / "libpandora_yolov5.so"))
    lib.pyv5_last_error.argtypes = []
    lib.pyv5_last_error.restype = C.c_char_p
    lib.pyv5_last_inference_ms.argtypes = []
    lib.pyv5_last_inference_ms.restype = C.c_double
    lib.pyv5_label.argtypes = [_Handle, C.c_int32]
    lib.pyv5_label.restype = C.c_char_p
    lib.pyv5_model_info.argtypes = [_Handle, C.POINTER(_ModelInfo)]
    lib.pyv5_open.argtypes = [C.c_char_p, C.c_char_p, _Handle, C.POINTER(_Handle)]
    lib.pyv5_detect_batch.argtypes = [_Handle, C.POINTER(_Image), C.c_size_t, C.POINTER(_Params), C.POINTER(_Result)]
    lib.pyv5_close.argtypes = [C.POINTER(_Handle)]
    return lib


def _check(lib, status):
    if status:
        detail = lib.pyv5_last_error().decode("utf-8", errors="replace")
        error = {-1: ValueError, -2: OSError}.get(status, RuntimeError)
        raise error(detail)


def _close(lib, handle, pid):
    if os.getpid() == pid:
        _check(lib, lib.pyv5_close(C.byref(handle)))


@dataclass(frozen=True)
class Detections:
    """Objects found in one image, in descending score order."""

    boxes: np.ndarray       # (N, 4) float32 x1, y1, x2, y2 in source pixels
    scores: np.ndarray      # (N,) float32, objectness x class score
    class_ids: np.ndarray   # (N,) int32 index into model.labels
    labels: Tuple[str, ...]  # class names, one per box
    image_size: Tuple[int, int]  # (width, height) of the source image
    inference_ms: float     # NPU execution (QNN graphExecute) of the call; a batch shares its one execution

    def __len__(self):
        return len(self.labels)


def _threshold(name, value, low, high, low_open):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must be a real number")
    value = float(value)
    if not (low < value <= high if low_open else low <= value <= high):
        bound = "(" if low_open else "["
        raise ValueError(f"{name} must be in {bound}{low}, {high}]")
    return value


def _params(score_threshold, iou_threshold, class_id, max_detections, num_classes):
    params = _Params(_threshold("score_threshold", score_threshold, 0.0, 1.0, True),
                     _threshold("iou_threshold", iou_threshold, 0.0, 1.0, False), 0, -1)
    if isinstance(max_detections, bool) or not isinstance(max_detections, Integral):
        raise TypeError("max_detections must be an integer")
    if not 1 <= max_detections <= _MAX_DETECTIONS:
        raise ValueError(f"max_detections must be 1..{_MAX_DETECTIONS}")
    params.max_detections = int(max_detections)
    if class_id is not None:
        if isinstance(class_id, bool) or not isinstance(class_id, Integral):
            raise TypeError("class_id must be an integer or None")
        if not 0 <= class_id < num_classes:
            raise ValueError(f"class_id must be a class index 0..{num_classes - 1} of this model")
        params.class_id = int(class_id)
    return params


class ObjectDetectionModel:
    """A loaded YOLOv5 detector (any size, input size, class count and precision). Use from_pretrained() to open it."""

    _pid: int
    _lock: threading.Lock
    _handle: C.c_void_p
    _lib: C.CDLL
    _finalizer: weakref.finalize
    _labels: Tuple[str, ...]
    _input_size: Tuple[int, int]
    _precision: str
    _name: str

    def __init__(self):
        raise TypeError("Use ObjectDetectionModel.from_pretrained(model_dir)")

    @classmethod
    def from_pretrained(cls, model_dir, *, precision: Optional[str] = None, runtime=None):
        """Load a local YOLOv5 model directory (model.json plus <soc>/<precision>/ files).

        precision is "w8a8", "w8a16" or "fp16"; None uses the model's default_precision. The SoC is detected.
        """
        if runtime is not None and not isinstance(runtime, Runtime):
            raise TypeError("runtime must be a Runtime or None")
        if precision is not None:
            if not isinstance(precision, str):
                raise TypeError("precision must be a string or None")
            if precision not in _PRECISIONS:
                raise ValueError("precision must be one of " + ", ".join(_PRECISIONS))
        precision_arg = precision.encode() if precision else None
        model_path = os.fsencode(model_dir)
        if not model_path or b"\0" in model_path:
            raise ValueError("model_dir must be a nonempty filesystem path")
        lib = _library()
        model = cls.__new__(cls)
        model._pid = os.getpid()
        model._lock = threading.Lock()
        model._handle = _Handle()
        model._lib = lib
        model._finalizer = weakref.finalize(model, _close, lib, model._handle, model._pid)
        if runtime is None:
            _check(lib, lib.pyv5_open(model_path, precision_arg, None, C.byref(model._handle)))
        else:
            with runtime.borrow_handle() as handle:
                _check(lib, lib.pyv5_open(model_path, precision_arg, handle, C.byref(model._handle)))
        info = _ModelInfo()
        _check(lib, lib.pyv5_model_info(model._handle, C.byref(info)))
        model._labels = tuple(lib.pyv5_label(model._handle, i).decode("utf-8") for i in range(info.num_classes))
        model._input_size = (info.input_width, info.input_height)
        model._precision = info.precision.decode()
        model._name = info.name.decode("utf-8")
        return model

    @property
    def labels(self) -> Tuple[str, ...]:
        """Class names from the model's model.json, indexed by class id (official models: the 80 COCO classes)."""
        return self._labels

    @property
    def input_size(self) -> Tuple[int, int]:
        """(width, height) of the model input; images are letterboxed to it."""
        return self._input_size

    @property
    def precision(self) -> str:
        """The precision in use: "w8a8", "w8a16" or "fp16"."""
        return self._precision

    @property
    def name(self) -> str:
        """The model name from model.json, e.g. "yolov5s"."""
        return self._name

    def __call__(self, image, *, score_threshold=0.25, iou_threshold=0.45, class_id: Optional[int] = None,
                 max_detections=_MAX_DETECTIONS) -> Detections:
        """Detect objects in one image (path, Pillow image, HxWx3 uint8 RGB array or NV12Image)."""
        return self._run([image], score_threshold, iou_threshold, class_id, max_detections)[0]

    def detect_batch(self, images, *, score_threshold=0.25, iou_threshold=0.45, class_id: Optional[int] = None,
                     max_detections=_MAX_DETECTIONS) -> List[Detections]:
        """Detect objects in 1..32 images with one NPU execution; images may differ in size and format."""
        if isinstance(images, (str, bytes, os.PathLike, Image.Image, np.ndarray, NV12Image)):
            raise TypeError("detect_batch expects an iterable of images, not a single image")
        try:
            images = list(images)
        except TypeError as exc:
            raise TypeError("detect_batch expects an iterable of images") from exc
        if not 1 <= len(images) <= _MAX_BATCH:
            raise ValueError(f"detect_batch takes 1..{_MAX_BATCH} images")
        return self._run(images, score_threshold, iou_threshold, class_id, max_detections)

    def _run(self, images, score_threshold, iou_threshold, class_id, max_detections):
        params = _params(score_threshold, iou_threshold, class_id, max_detections, len(self._labels))
        n = len(images)
        native = (_Image * n)()
        keepalive = []
        sizes = []
        for i, image in enumerate(images):
            if isinstance(image, NV12Image):
                keepalive.append(image)
                base = image._view.ctypes.data
                native[i].format = _FORMAT_NV12
                native[i].color = _COLOR_BT709 if image.color_space == "bt709" else _COLOR_BT601
                native[i].width, native[i].height = image.width, image.height
                native[i].planes[0] = base
                native[i].planes[1] = base + image.y_stride * image.height
                native[i].strides[0] = image.y_stride
                native[i].strides[1] = image.uv_stride
                sizes.append((image.width, image.height))
            else:
                rgb = _load_rgb(image)
                keepalive.append(rgb)
                height, width = rgb.shape[:2]
                stride = rgb.strides[0]
                if not (0 < stride < 2**31):
                    raise ValueError("Invalid image row stride")
                native[i].format = _FORMAT_RGB
                native[i].color = _COLOR_BT601
                native[i].width, native[i].height = width, height
                native[i].planes[0] = rgb.ctypes.data
                native[i].planes[1] = 0
                native[i].strides[0] = stride
                native[i].strides[1] = 0
                sizes.append((width, height))
        storage = [(_Detection * max_detections)() for _ in range(n)]
        results = (_Result * n)(*[_Result(C.cast(s, C.POINTER(_Detection)), max_detections, 0) for s in storage])
        self._check_process()
        with self._lock:
            if not self._handle.value:
                raise RuntimeError("Model is closed")
            _check(self._lib, self._lib.pyv5_detect_batch(self._handle, native, n, C.byref(params), results))
            inference_ms = float(self._lib.pyv5_last_inference_ms())   # thread-local, same thread as the call
        out = []
        for i in range(n):
            count = results[i].count
            if count:
                fields = np.frombuffer(storage[i], dtype=np.dtype([("x1", "<f4"), ("y1", "<f4"), ("x2", "<f4"),
                                                                   ("y2", "<f4"), ("score", "<f4"),
                                                                   ("class_id", "<i4")]), count=count)
                boxes = np.stack([fields["x1"], fields["y1"], fields["x2"], fields["y2"]], axis=1).astype(np.float32)
                scores = fields["score"].astype(np.float32)
                class_ids = fields["class_id"].astype(np.int32)
            else:
                boxes = np.zeros((0, 4), dtype=np.float32)
                scores = np.zeros(0, dtype=np.float32)
                class_ids = np.zeros(0, dtype=np.int32)
            labels = tuple(self._labels[c] for c in class_ids)
            out.append(Detections(boxes, scores, class_ids, labels, sizes[i], inference_ms))
        return out

    def _check_process(self):
        if os.getpid() != self._pid:
            raise RuntimeError("Model belongs to another process; reload after fork")

    def close(self):
        """Release the model. Repeated calls are safe."""
        self._check_process()
        with self._lock:
            self._finalizer()

    def __enter__(self):
        self._check_process()
        with self._lock:
            if not self._handle.value:
                raise RuntimeError("Model is closed")
        return self

    def __exit__(self, *exc):
        self.close()
