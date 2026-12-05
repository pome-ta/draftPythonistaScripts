"""
Public OCR entry point backed by vision_fix.

vision_fix remains available for older scripts. New code should import
vision so the runtime import name matches the developer documentation.
"""

from vision_fix import *  # noqa: F401,F403

import base64

from vision_helper import (
    VisionError,
    _MAX_IMAGE_BYTES,
    capability_status,
    detect_file as _detect_file,
    detect_file_async as _detect_file_async,
    request_async as _request_async,
)


def recognize_text(image_data):
    """Recognize text from bytes through the native, budgeted Vision bridge."""
    return recognize_text_from_image_data(image_data)


def recognize_text_async(image_data, *, budget=None):
    if not isinstance(image_data, (bytes, bytearray, memoryview)):
        raise TypeError('image_data must be bytes-like')
    size = memoryview(image_data).nbytes
    if not size:
        raise VisionError("No image data was supplied.", "empty_image")
    if size > _MAX_IMAGE_BYTES:
        raise VisionError("The image exceeds the Vision byte budget.", "invalid_or_oversized_image")
    encoded = base64.b64encode(bytes(image_data)).decode('ascii')
    return _request_async('recognize_text', encoded, budget=budget)


def recognize_text_file(path, *, max_bytes=64 * 1024 * 1024):
    result = _detect_file(
        path, operation='recognize_text', max_bytes=max_bytes
    )
    return str(result.get('text') or '') if result.get('success') else None


def recognize_text_file_async(path, *, budget=None):
    return _detect_file_async(path, operation='recognize_text', budget=budget)

__all__ = [
    "setup_vision_framework",
    "is_vision_available",
    "capability_status",
    "recognize_text_from_image_data",
    "recognize_text_result",
    "recognize_text", "recognize_text_async", "recognize_text_file",
    "recognize_text_file_async",
    "VisionError",
]
