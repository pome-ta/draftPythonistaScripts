"""native_image — bounded Core Image/ImageIO processing without Python copies."""

from __future__ import annotations

import ctypes
import json
import math

from _native_image_contract import (
    FILTERS as _FILTERS,
    GEOMETRY_SPACE as _GEOMETRY_SPACE,
    MAX_FILTER_COUNT as _MAX_FILTER_COUNT,
    OUTPUT_FORMATS as _OUTPUT_FORMATS,
    PIPELINE as _PIPELINE,
    RESIZE_MODES as _RESIZE_MODES,
)

__all__ = [
    "inspect",
    "process",
    "resize",
    "thumbnail",
    "crop",
    "rotate",
    "NativeImageError",
]

_lib = None


class NativeImageError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        library = ctypes.CDLL(None)
        library.native_image_invoke_json.restype = ctypes.c_void_p
        library.native_image_invoke_json.argtypes = [
            ctypes.c_char_p,
            ctypes.c_char_p,
        ]
        library.bridge_free_cstring.restype = None
        library.bridge_free_cstring.argtypes = [ctypes.c_void_p]
        _lib = library
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload):
    lib = _init_lib()
    if not lib:
        raise NativeImageError(
            "Native image processing is unavailable.",
            code="bridge_unavailable",
        )
    pointer = lib.native_image_invoke_json(
        str(command).encode("utf-8"),
        json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8"),
    )
    if not pointer:
        raise NativeImageError(
            "Native image bridge returned no response.",
            code="empty_response",
        )
    try:
        raw = ctypes.string_at(pointer).decode("utf-8")
    finally:
        lib.bridge_free_cstring(pointer)
    try:
        response = json.loads(raw)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise NativeImageError(
            "Native image bridge returned invalid JSON.",
            code="decode_error",
        ) from exc
    if isinstance(response, dict) and response.get("ok"):
        result = response.get("result")
        return result if isinstance(result, dict) else {}
    code = response.get("code") if isinstance(response, dict) else "native_image_failed"
    message = response.get("error") if isinstance(response, dict) else None
    raise NativeImageError(message or "Native image processing failed.", code=code)


def inspect(source_path, *, frame_index=0):
    """Return dimensions, format, alpha, frame count, and byte size."""
    source = _readable_path(source_path, "native_image.inspect")
    return _invoke(
        "inspect",
        {
            "source_path": source,
            "frame_index": _nonnegative_integer(frame_index, "frame_index"),
        },
    )


def process(
    source_path,
    destination_path,
    *,
    resize=None,
    crop=None,
    rotate_degrees=0,
    flip_horizontal=False,
    flip_vertical=False,
    filters=None,
    format=None,
    quality=0.92,
    frame_index=0,
):
    """Process one frame natively and atomically replace the destination.

    resize is a dictionary with width, height, and fit/fill/stretch mode.
    crop uses the EXIF-normalized visual top-left coordinates returned by
    inspect(). The fixed pipeline is crop, resize, rotate, flips, filters, then
    metadata-free encoding.
    """
    source = _readable_path(source_path, "native_image.process source")
    destination = _writable_path(
        destination_path,
        "native_image.process destination",
    )
    payload = {
        "source_path": source,
        "destination_path": destination,
        "rotate_degrees": _rotation_degrees(rotate_degrees),
        "flip_horizontal": _boolean(flip_horizontal, "flip_horizontal"),
        "flip_vertical": _boolean(flip_vertical, "flip_vertical"),
        "quality": _quality(quality),
        "frame_index": _nonnegative_integer(frame_index, "frame_index"),
    }
    if resize is not None:
        payload["resize"] = _resize_configuration(resize)
    if crop is not None:
        payload["crop"] = _crop_configuration(crop)
    if filters is not None:
        payload["filters"] = _filter_configurations(filters)
    if format is not None:
        value = str(format).strip().lower()
        if value not in _OUTPUT_FORMATS:
            raise ValueError("format must be jpeg, png, heic, or tiff")
        payload["format"] = value
    return _invoke("process", payload)


def resize(
    source_path,
    destination_path,
    width,
    height,
    *,
    mode="fit",
    format=None,
    quality=0.92,
    frame_index=0,
):
    """Resize with high-quality native Lanczos sampling."""
    return process(
        source_path,
        destination_path,
        resize={
            "width": _positive_integer(width, "width"),
            "height": _positive_integer(height, "height"),
            "mode": str(mode).lower(),
        },
        format=format,
        quality=quality,
        frame_index=frame_index,
    )


def thumbnail(
    source_path,
    destination_path,
    max_size,
    *,
    format=None,
    quality=0.88,
    frame_index=0,
):
    """Create an aspect-fitting thumbnail bounded by max_size pixels."""
    size = _positive_integer(max_size, "max_size")
    return resize(
        source_path,
        destination_path,
        size,
        size,
        mode="fit",
        format=format,
        quality=quality,
        frame_index=frame_index,
    )


def crop(
    source_path,
    destination_path,
    x,
    y,
    width,
    height,
    *,
    format=None,
    quality=0.92,
    frame_index=0,
):
    """Crop using top-left pixel coordinates."""
    return process(
        source_path,
        destination_path,
        crop={
            "x": _nonnegative_number(x, "x"),
            "y": _nonnegative_number(y, "y"),
            "width": _positive_number(width, "width"),
            "height": _positive_number(height, "height"),
        },
        format=format,
        quality=quality,
        frame_index=frame_index,
    )


def rotate(
    source_path,
    destination_path,
    degrees,
    *,
    format=None,
    quality=0.92,
    frame_index=0,
):
    """Rotate around the image center; arbitrary finite degrees are supported."""
    return process(
        source_path,
        destination_path,
        rotate_degrees=degrees,
        format=format,
        quality=quality,
        frame_index=frame_index,
    )


def _readable_path(value, operation):
    from miniapp_security import require_file_path
    return require_file_path(value, operation=operation, write=False)


def _writable_path(value, operation):
    from miniapp_security import require_file_path
    return require_file_path(value, operation=operation, write=True)


def _resize_configuration(value):
    if not isinstance(value, dict):
        raise TypeError("resize must be a dictionary")
    unknown = set(value) - {"width", "height", "mode"}
    if unknown:
        raise ValueError("Unknown resize fields: " + ", ".join(sorted(unknown)))
    mode = str(value.get("mode", "fit")).lower()
    if mode not in _RESIZE_MODES:
        raise ValueError("resize mode must be fit, fill, or stretch")
    return {
        "width": _positive_integer(value.get("width"), "resize.width"),
        "height": _positive_integer(value.get("height"), "resize.height"),
        "mode": mode,
    }


def _crop_configuration(value):
    if not isinstance(value, dict):
        raise TypeError("crop must be a dictionary")
    unknown = set(value) - {"x", "y", "width", "height"}
    if unknown:
        raise ValueError("Unknown crop fields: " + ", ".join(sorted(unknown)))
    return {
        "x": _nonnegative_number(value.get("x"), "crop.x"),
        "y": _nonnegative_number(value.get("y"), "crop.y"),
        "width": _positive_number(value.get("width"), "crop.width"),
        "height": _positive_number(value.get("height"), "crop.height"),
    }


def _filter_configurations(values):
    if not isinstance(values, (list, tuple)):
        raise TypeError("filters must be a list")
    if len(values) > _MAX_FILTER_COUNT:
        raise ValueError("At most " + str(_MAX_FILTER_COUNT) + " filters are allowed")
    allowed = _FILTERS
    result = []
    for value in values:
        if not isinstance(value, dict):
            raise TypeError("Each filter must be a dictionary")
        name = str(value.get("name", "")).strip().lower()
        if name not in allowed:
            raise ValueError("Unsupported native image filter: " + name)
        unknown = set(value) - {"name", "parameters"} - set(allowed[name])
        if unknown:
            raise ValueError("Invalid parameters for filter: " + name)
        parameters = value.get("parameters", {})
        if not isinstance(parameters, dict) or not set(parameters).issubset(allowed[name]):
            raise ValueError("Invalid parameters for filter: " + name)
        parameters = dict(parameters)
        for key in allowed[name]:
            if key in value:
                if key in parameters:
                    raise ValueError(
                        "Filter parameter cannot be supplied twice: " + name + "." + key
                    )
                parameters[key] = value[key]
        normalized_parameters = {}
        for key, item in parameters.items():
            normalized = _finite_number(item, name + "." + key)
            minimum, maximum = allowed[name][key]
            if not minimum <= normalized <= maximum:
                raise ValueError(
                    name + "." + key + " must be between "
                    + str(minimum) + " and " + str(maximum)
                )
            normalized_parameters[key] = normalized
        result.append({
            "name": name,
            "parameters": normalized_parameters,
        })
    return result


def _boolean(value, name):
    if not isinstance(value, bool):
        raise TypeError(name + " must be bool")
    return value


def _finite_number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(name + " must be a number")
    result = float(value)
    if result != result or result in {float("inf"), float("-inf")}:
        raise ValueError(name + " must be finite")
    return result


def _rotation_degrees(value):
    # Normalize before crossing the JSON/native boundary. Multiplying a huge
    # but finite angle by pi can overflow even though the equivalent rotation
    # is small.
    return math.fmod(_finite_number(value, "rotate_degrees"), 360.0)


def _nonnegative_number(value, name):
    result = _finite_number(value, name)
    if result < 0:
        raise ValueError(name + " must be >= 0")
    return result


def _positive_number(value, name):
    result = _finite_number(value, name)
    if result <= 0:
        raise ValueError(name + " must be > 0")
    return result


def _nonnegative_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(name + " must be a non-negative integer")
    return value


def _positive_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(name + " must be a positive integer")
    if value > 32768:
        raise ValueError(name + " must be <= 32768")
    return value


def _quality(value):
    result = _finite_number(value, "quality")
    if not 0 <= result <= 1:
        raise ValueError("quality must be between 0 and 1")
    return result
