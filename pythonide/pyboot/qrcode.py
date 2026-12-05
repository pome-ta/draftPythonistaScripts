"""
qrcode — generate QR code images (CoreImage CIQRCodeGenerator).

Generation only. To *read* / scan QR and barcodes from an image, use
``vision_helper.detect_barcodes`` instead.

Usage::

    import qrcode

    png_bytes = qrcode.generate("https://pythonide.xin", size=512)
    path = qrcode.save("https://pythonide.xin", "/path/qr.png", size=512)

``correction`` is the error-correction level: ``'L'`` (7%), ``'M'`` (15%,
default), ``'Q'`` (25%), or ``'H'`` (30%). Higher levels survive more damage
but encode less data per pixel.
"""

import base64
import ctypes
import json
from appui_resources import resolve_file_resource

__all__ = ['generate', 'generate_base64', 'save', 'QRCodeError']

_lib = None


class QRCodeError(RuntimeError):
    """Raised when QR generation fails."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.qrcode_invoke_json.restype = ctypes.c_void_p
        _lib.qrcode_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.qrcode_free_string.restype = None
        _lib.qrcode_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise QRCodeError('Native qrcode bridge is unavailable.')

    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    ptr = lib.qrcode_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise QRCodeError('Native qrcode bridge returned no response.')

    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.qrcode_free_string(ptr)

    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise QRCodeError(response.get('error') or 'QR generation failed.', code=response.get('code'))


def generate_base64(text, size=512, correction='M'):
    """Generate a QR code and return it as a base64-encoded PNG string."""
    result = _invoke('generate', {
        'text': text,
        'size': int(size),
        'correction': str(correction).upper(),
    })
    if isinstance(result, dict):
        return str(result.get('image_base64', ''))
    return str(result or '')


def generate(text, size=512, correction='M'):
    """Generate a QR code and return the raw PNG image ``bytes``."""
    encoded = generate_base64(text, size=size, correction=correction)
    if not encoded:
        raise QRCodeError('QR generation returned empty image.')
    return base64.b64decode(encoded)


def save(text, path, size=512, correction='M'):
    """Generate a QR code, write it to ``path`` as PNG, and return the path."""
    path = resolve_file_resource(
        path,
        operation='write QR code image',
        access='write',
    )
    result = _invoke('save', {
        'text': text,
        'path': path,
        'size': int(size),
        'correction': str(correction).upper(),
    })
    if isinstance(result, dict):
        return str(result.get('path', path))
    return path
