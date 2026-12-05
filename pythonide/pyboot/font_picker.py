"""font_picker — system font picker UI (UIFontPickerViewController)."""

import ctypes
import json

__all__ = ['pick', 'FontPickerError']

_lib = None


class FontPickerError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.font_picker_invoke_json.restype = ctypes.c_void_p
        _lib.font_picker_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.font_picker_free_string.restype = None
        _lib.font_picker_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise FontPickerError('Native font_picker bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.font_picker_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise FontPickerError('Native font_picker bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.font_picker_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise FontPickerError(response.get('error') or 'Font picker operation failed.', code=response.get('code'))


def pick():
    """Present the system font picker. Returns font dict or ``None`` when cancelled."""
    return _invoke('pick')
