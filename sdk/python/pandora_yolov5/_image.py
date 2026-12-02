import os
import threading
import warnings

import numpy as np
from PIL import Image, ImageOps

_MAX_SIDE = 16384
_PIL_LIMIT_LOCK = threading.Lock()


def _check_size(width, height):
    if not (0 < width <= _MAX_SIDE and 0 < height <= _MAX_SIDE):
        raise ValueError(f"Image sides must be 1..{_MAX_SIDE} pixels")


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
        raise TypeError("image must be a path, a Pillow image or an HxWx3 uint8 RGB array")
    height, width = rgb.shape[:2]
    _check_size(width, height)
    if not rgb.flags.c_contiguous:
        rgb = np.ascontiguousarray(rgb)
    return rgb
