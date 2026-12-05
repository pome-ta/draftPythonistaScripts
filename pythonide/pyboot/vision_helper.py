"""
Vision框架辅助模块
用于在PythonIDE中正确使用Vision框架进行OCR、人脸检测、条码扫描、图像分类和矩形检测。

Usage::

    import vision_helper

    if vision_helper.is_vision_available():
        engine = vision_helper.setup_vision_framework()
        print("Vision ready:", engine.get("available"))

    # 高级检测 API（需要 base64 图片数据）
    import base64
    with open("photo.jpg", "rb") as f:
        b64 = base64.b64encode(f.read()).decode()

    faces = vision_helper.detect_faces(b64)
    barcodes = vision_helper.detect_barcodes(b64)
    labels = vision_helper.classify_image(b64)
    rects = vision_helper.detect_rectangles(b64)
"""

import ctypes
import base64
import json
import os
import time
import uuid

from appui_resources import FileResource, resolve_file_resource
from native_module_runtime import constrained_budget, submit as _submit_operation
from native_bridge_string import configure_owned_results

__all__ = [
    'setup_vision_framework', 'is_vision_available', 'capability_status',
    'detect_faces', 'detect_face_landmarks',
    'detect_barcodes', 'classify_image', 'detect_rectangles',
    'recognize_text', 'async_request', 'poll_result', 'cancel_request',
    'request_async', 'detect_file', 'detect_file_async', 'VisionError',
]

_lib = None
_OPERATIONS = frozenset({
    'detect_faces', 'detect_face_landmarks', 'detect_barcodes',
    'classify_image', 'detect_rectangles', 'recognize_text',
})
_MAX_IMAGE_BYTES = 64 * 1024 * 1024


class VisionError(RuntimeError):
    def __init__(self, message, code='operation_failed', domain='Vision'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        lib = ctypes.CDLL(None)

        configure_owned_results(
            lib,
            'vision_detect_faces',
            'vision_detect_face_landmarks',
            'vision_detect_barcodes',
            'vision_classify_image',
            'vision_detect_rectangles',
            'vision_recognize_text',
            'vision_poll_result',
        )
        lib.vision_detect_faces.argtypes = [ctypes.c_char_p]
        lib.vision_detect_face_landmarks.argtypes = [ctypes.c_char_p]
        lib.vision_detect_barcodes.argtypes = [ctypes.c_char_p]
        lib.vision_classify_image.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        lib.vision_detect_rectangles.argtypes = [ctypes.c_char_p]
        lib.vision_recognize_text.argtypes = [ctypes.c_char_p]

        request_args = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int32
        ]
        lib.vision_async_request.restype = None
        lib.vision_async_request.argtypes = request_args
        lib.vision_begin_request.restype = ctypes.c_bool
        lib.vision_begin_request.argtypes = request_args
        lib.vision_cancel_request.restype = ctypes.c_bool
        lib.vision_cancel_request.argtypes = [ctypes.c_char_p]
        lib.vision_poll_result.argtypes = [ctypes.c_char_p]
        for name, arguments in (
            ('vision_capability_status', []),
            ('vision_begin_request_status', request_args),
        ):
            function = getattr(lib, name, None)
            if function is not None:
                configure_owned_results(lib, name)
                function.argtypes = arguments
        _lib = lib
        return _lib
    except (AttributeError, OSError):
        return None


def _parse_result(raw):
    if not raw:
        return {"success": False, "error": "no_response"}
    try:
        response = json.loads(raw.decode('utf-8') if isinstance(raw, bytes) else raw)
        if isinstance(response, dict):
            return response
    except (json.JSONDecodeError, UnicodeDecodeError):
        pass
    return {"success": False, "error": "parse_error"}


def _image_base64(value, maximum_bytes=_MAX_IMAGE_BYTES):
    if not isinstance(value, str):
        raise TypeError('image_base64 must be a string')
    if not value or '\x00' in value:
        raise ValueError('image_base64 must not be empty or contain NUL')
    encoded_size = len(value.encode('ascii', errors='strict'))
    if encoded_size > ((maximum_bytes + 2) // 3) * 4 + 4:
        raise ValueError('image exceeds the Vision byte budget')
    try:
        decoded = base64.b64decode(value, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError('image_base64 is not valid Base64') from exc
    if not decoded or len(decoded) > maximum_bytes:
        raise ValueError('image exceeds the Vision byte budget')
    return value


def _operation(value):
    value = str(value).strip().lower()
    if value not in _OPERATIONS:
        raise ValueError('unsupported Vision operation')
    return value


def setup_vision_framework():
    """
    设置Vision框架 - 支持多种导入方式
    返回Vision框架的类，如果不可用则返回None
    """
    if _init_lib():
        return {
            'available': True,
            'method': 'native_bridge',
            'operations': sorted(_OPERATIONS),
        }
    return None


def is_vision_available():
    """Check whether the native bridge is linked."""
    return setup_vision_framework() is not None


def capability_status():
    """Report whether this execution context can call Vision."""
    lib = _init_lib()
    if lib is None:
        return {"success": False, "error": "bridge_unavailable"}
    check = getattr(lib, 'vision_capability_status', None)
    if check is None:
        return {"success": False, "error": "capability_status_unavailable"}
    return _parse_result(check())


def detect_faces(image_base64):
    """Detect faces in a base64-encoded image.

    Returns a dict with 'faces' list, each containing
    'x', 'y', 'width', 'height', 'confidence'.
    """
    image_base64 = _image_base64(image_base64)
    lib = _init_lib()
    if not lib:
        return {"success": False, "error": "bridge_unavailable"}
    r = lib.vision_detect_faces(image_base64.encode('utf-8'))
    return _parse_result(r)


def detect_face_landmarks(image_base64):
    """Detect face landmarks (eyes, nose, lips) in a base64-encoded image.

    Returns a dict with 'faces' list, each containing 'bounding_box' and 'landmarks'.
    """
    image_base64 = _image_base64(image_base64)
    lib = _init_lib()
    if not lib:
        return {"success": False, "error": "bridge_unavailable"}
    r = lib.vision_detect_face_landmarks(image_base64.encode('utf-8'))
    return _parse_result(r)


def detect_barcodes(image_base64):
    """Detect barcodes/QR codes in a base64-encoded image.

    Returns a dict with 'barcodes' list, each containing
    'payload', 'symbology', 'confidence', 'bounding_box'.
    """
    image_base64 = _image_base64(image_base64)
    lib = _init_lib()
    if not lib:
        return {"success": False, "error": "bridge_unavailable"}
    r = lib.vision_detect_barcodes(image_base64.encode('utf-8'))
    return _parse_result(r)


def classify_image(image_base64, max_results=5):
    """Classify an image (iOS 15+).

    Returns a dict with 'classifications' list, each containing
    'identifier' and 'confidence'.
    """
    max_results = int(max_results)
    if max_results < 0 or max_results > 100:
        raise ValueError('vision_helper max_results must be between zero and 100')
    image_base64 = _image_base64(image_base64)
    lib = _init_lib()
    if not lib:
        return {"success": False, "error": "bridge_unavailable"}
    r = lib.vision_classify_image(image_base64.encode('utf-8'), max_results)
    return _parse_result(r)


def detect_rectangles(image_base64):
    """Detect rectangles in a base64-encoded image.

    Returns a dict with 'rectangles' list, each containing
    corner coordinates and 'confidence'.
    """
    image_base64 = _image_base64(image_base64)
    lib = _init_lib()
    if not lib:
        return {"success": False, "error": "bridge_unavailable"}
    r = lib.vision_detect_rectangles(image_base64.encode('utf-8'))
    return _parse_result(r)


def recognize_text(image_base64):
    """Recognize text through the lease-aware native Vision bridge."""
    image_base64 = _image_base64(image_base64)
    lib = _init_lib()
    if not lib:
        return {"success": False, "error": "bridge_unavailable"}
    return _parse_result(lib.vision_recognize_text(image_base64.encode('ascii')))


def _begin_request(lib, operation, image_base64, callback_id, extra):
    arguments = (operation.encode('utf-8'), image_base64.encode('ascii'),
                 callback_id.encode('utf-8'), extra)
    begin_with_status = getattr(lib, 'vision_begin_request_status', None)
    if begin_with_status is not None:
        return _parse_result(begin_with_status(*arguments))
    if lib.vision_begin_request(*arguments):
        return {"success": True}
    return {"success": False, "error": "request_rejected"}


def _request_error(result):
    message = result.get('error') or 'Vision request failed.'
    code = 'operation_failed'
    if isinstance(message, str) and message.isascii() and message.replace('_', '').isalnum():
        code = message
    return VisionError(str(message), code)


def async_request(operation, image_base64, callback_id, extra=0):
    """Start an async vision operation. Poll with poll_result(callback_id).

    operation: 'detect_faces', 'detect_face_landmarks', 'detect_barcodes',
               'classify_image', 'detect_rectangles'
    """
    operation = _operation(operation)
    image_base64 = _image_base64(image_base64)
    callback_id = str(callback_id).strip()
    if not callback_id or len(callback_id.encode('utf-8')) > 128 or '\x00' in callback_id:
        raise ValueError('callback_id is invalid or too large')
    extra = int(extra)
    if extra < 0 or extra > 100:
        raise ValueError('vision_helper extra must be between zero and 100')
    lib = _init_lib()
    if lib and _begin_request(lib, operation, image_base64, callback_id, extra).get('success'):
        return callback_id
    return None


def poll_result(callback_id):
    """Poll for an async vision result. Returns None if not ready, or a result dict."""
    callback_id = str(callback_id).strip()
    if not callback_id or len(callback_id.encode('utf-8')) > 128 or '\x00' in callback_id:
        raise ValueError('callback_id is invalid or too large')
    lib = _init_lib()
    if not lib:
        return None
    r = lib.vision_poll_result(callback_id.encode('utf-8'))
    if r is None:
        return None
    return _parse_result(r)


def cancel_request(callback_id):
    callback_id = str(callback_id).strip()
    if not callback_id or len(callback_id.encode('utf-8')) > 128:
        raise ValueError('callback_id is invalid or too large')
    lib = _init_lib()
    return bool(lib.vision_cancel_request(callback_id.encode('utf-8'))) if lib else False


def _submit_request(operation, image_loader, extra, interval, effective):
    callback_id = uuid.uuid4().hex

    def cancel():
        cancel_request(callback_id)

    def worker(report):
        image_base64 = image_loader(report)
        if report.is_cancelled():
            return None
        lib = _init_lib()
        if not lib:
            raise VisionError('Native Vision bridge is unavailable.', 'bridge_unavailable')
        admission = _begin_request(lib, operation, image_base64, callback_id, extra)
        if not admission.get('success'):
            raise _request_error(admission)
        try:
            while not report.is_cancelled():
                result = poll_result(callback_id)
                if result is not None:
                    if not result.get('success'):
                        raise _request_error(result)
                    return result
                access = capability_status()
                if access.get('error') == 'capability_denied':
                    raise _request_error(access)
                time.sleep(interval)
            return None
        finally:
            cancel_request(callback_id)

    return _submit_operation(
        'vision_helper', operation, worker, cancel=cancel, budget=effective
    )


def request_async(operation, image_base64, extra=0, *, poll_interval=0.05, budget=None):
    operation = _operation(operation)
    extra = int(extra)
    if extra < 0 or extra > 100:
        raise ValueError('extra must be between zero and 100')
    effective = constrained_budget(
        budget,
        max_bytes=_MAX_IMAGE_BYTES,
        timeout_seconds=35,
        max_concurrent=2,
    )
    image_base64 = _image_base64(
        image_base64,
        maximum_bytes=min(effective.max_bytes or _MAX_IMAGE_BYTES, _MAX_IMAGE_BYTES),
    )
    interval = float(poll_interval)
    if interval < 0.02 or interval > 1:
        raise ValueError('poll_interval must be between 0.02 and 1 second')
    return _submit_request(
        operation, lambda report: image_base64, extra, interval, effective
    )


def detect_file(path, operation='detect_faces', *, extra=0, max_bytes=_MAX_IMAGE_BYTES):
    operation = _operation(operation)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= _MAX_IMAGE_BYTES:
        raise ValueError(f'max_bytes must be between 1 and {_MAX_IMAGE_BYTES}')
    resolved = resolve_file_resource(
        path, operation='read Vision image', access='read', must_exist=True,
    )
    size = os.path.getsize(resolved)
    if size <= 0 or size > max_bytes:
        raise VisionError('Vision input exceeded its byte budget.', 'input_too_large')
    with open(resolved, 'rb') as file:
        encoded = base64.b64encode(file.read()).decode('ascii')
    function = globals()[operation] if operation != 'recognize_text' else recognize_text
    return function(encoded, extra) if operation == 'classify_image' else function(encoded)


def detect_file_async(path, operation='detect_faces', *, extra=0, budget=None):
    effective = constrained_budget(
        budget,
        max_bytes=_MAX_IMAGE_BYTES,
        timeout_seconds=35,
        max_concurrent=2,
    )
    operation = _operation(operation)
    extra = int(extra)
    if extra < 0 or extra > 100:
        raise ValueError('extra must be between zero and 100')
    maximum = min(effective.max_bytes or _MAX_IMAGE_BYTES, _MAX_IMAGE_BYTES)

    def load_file(report):
        resolved = resolve_file_resource(
            path, operation='read Vision image', access='read', must_exist=True,
        )
        size = os.path.getsize(resolved)
        if size <= 0 or size > maximum:
            raise VisionError(
                'Vision input exceeded its byte budget.', 'input_too_large'
            )
        data = bytearray()
        with open(resolved, 'rb') as file:
            while True:
                if report.is_cancelled():
                    return ''
                chunk = file.read(min(1024 * 1024, maximum - len(data) + 1))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > maximum:
                    raise VisionError(
                        'Vision input exceeded its byte budget.',
                        'input_too_large',
                    )
        return base64.b64encode(data).decode('ascii')

    return _submit_request(operation, load_file, extra, 0.05, effective)
