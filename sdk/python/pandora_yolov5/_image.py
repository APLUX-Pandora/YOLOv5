import os
import threading
import warnings
from numbers import Integral

import numpy as np
from PIL import Image, ImageOps

_MAX_SIDE = 16384
_PIL_LIMIT_LOCK = threading.Lock()
_NV12_COLOR_SPACES = ("bt601", "bt709")


def _check_size(width, height):
    if not (0 < width <= _MAX_SIDE and 0 < height <= _MAX_SIDE):
        raise ValueError(f"Image sides must be 1..{_MAX_SIDE} pixels")


def _require_int(name, value):
    if isinstance(value, bool) or not isinstance(value, Integral):
        raise TypeError(f"{name} must be an integer")
    return int(value)


class NV12Image:
    """Zero-copy view over a contiguous NV12 buffer (Y plane followed by interleaved UV plane)."""

    def __init__(self, data, width, height, *, y_stride=None, uv_stride=None, color_space="bt601"):
        if not isinstance(data, (np.ndarray, bytes, memoryview)):
            raise TypeError("NV12Image data must be a contiguous uint8 numpy.ndarray, bytes or memoryview")
        w = _require_int("width", width)
        h = _require_int("height", height)
        _check_size(w, h)
        if w % 2 != 0 or h % 2 != 0:
            raise ValueError("NV12 width and height must be even")

        ys = w if y_stride is None else _require_int("y_stride", y_stride)
        uvs = w if uv_stride is None else _require_int("uv_stride", uv_stride)
        if not (w <= ys < 2**31) or not (w <= uvs < 2**31):
            raise ValueError("NV12 y_stride and uv_stride must be >= width and < 2**31")

        if not isinstance(color_space, str):
            raise TypeError("color_space must be a string ('bt601' or 'bt709')")
        if color_space not in _NV12_COLOR_SPACES:
            raise ValueError("color_space must be 'bt601' or 'bt709'")

        if isinstance(data, np.ndarray):
            if data.dtype != np.uint8:
                raise ValueError("NV12Image numpy.ndarray must have uint8 dtype")
            if not data.flags.c_contiguous:
                raise ValueError("NV12Image numpy.ndarray must be C-contiguous")
            view = data
        elif isinstance(data, bytes):
            view = np.frombuffer(data, dtype=np.uint8)
        else:
            if not data.c_contiguous:
                raise ValueError("NV12Image memoryview must be C-contiguous")
            if data.format != "B":
                raise ValueError("NV12Image memoryview must have uint8 ('B') format")
            flat = data if data.ndim == 1 else data.cast("B")
            view = np.frombuffer(flat, dtype=np.uint8)

        required = ys * h + uvs * (h // 2)
        if view.nbytes < required:
            raise ValueError(f"NV12 buffer too small: got {view.nbytes} bytes, need at least {required}")

        self._data = data
        self._view = view
        self._width = w
        self._height = h
        self._y_stride = ys
        self._uv_stride = uvs
        self._color_space = color_space

    @property
    def data(self):
        return self._data

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def y_stride(self) -> int:
        return self._y_stride

    @property
    def uv_stride(self) -> int:
        return self._uv_stride

    @property
    def color_space(self) -> str:
        return self._color_space

    def __repr__(self) -> str:
        return (
            f"NV12Image(width={self._width}, height={self._height}, "
            f"y_stride={self._y_stride}, uv_stride={self._uv_stride}, color_space={self._color_space!r})"
        )


def _open_path(path):
    with _PIL_LIMIT_LOCK:
        previous_limit = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = _MAX_SIDE * _MAX_SIDE
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                with Image.open(path) as photo:
                    _check_size(*photo.size)
                    if getattr(photo, "n_frames", 1) != 1:
                        raise ValueError("Expected a single still image")
                    return np.asarray(ImageOps.exif_transpose(photo).convert("RGB"))
        except FileNotFoundError:
            raise
        except (Image.UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
            raise ValueError(f"Could not decode image: {exc}") from exc
        finally:
            Image.MAX_IMAGE_PIXELS = previous_limit


def _load_rgb(image):
    """Returns an HxWx3 uint8 RGB array (C-contiguous) for a path, Pillow image or array."""
    if isinstance(image, (str, os.PathLike)):
        rgb = _open_path(image)
    elif isinstance(image, Image.Image):
        _check_size(*image.size)
        try:
            rgb = np.asarray(image.convert("RGB"))
        except (Image.DecompressionBombError, OSError) as exc:
            raise ValueError(f"Could not decode image: {exc}") from exc
    elif isinstance(image, np.ndarray):
        if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("Arrays must be HxWx3 uint8 RGB")
        rgb = image
    else:
        raise TypeError("image must be a path, a Pillow image, an HxWx3 uint8 RGB array or an NV12Image")
    height, width = rgb.shape[:2]
    _check_size(width, height)
    if not rgb.flags.c_contiguous:
        rgb = np.ascontiguousarray(rgb)
    return rgb
