"""
translation — on-device text translation (Apple Translation framework).

Usage::

    import translation

    text = translation.translate('你好', target='en')
    langs = translation.supported_languages()
"""

import ctypes
import json

__all__ = ['is_available', 'supported_languages', 'translate', 'TranslationError']

_lib = None


class TranslationError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.translation_invoke_json.restype = ctypes.c_void_p
        _lib.translation_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.translation_free_string.restype = None
        _lib.translation_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise TranslationError('Native translation bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.translation_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise TranslationError('Native translation bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.translation_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise TranslationError(response.get('error') or 'Translation failed.', code=response.get('code'))


def is_available():
    """Return ``True`` when on-device Translation is available on this device."""
    try:
        result = _invoke('is_available')
    except TranslationError:
        return False
    if isinstance(result, dict):
        return bool(result.get('available'))
    return bool(result)


def supported_languages():
    """Return supported BCP-47 language codes (e.g. ``'en'``, ``'zh-Hans'``)."""
    result = _invoke('supported_languages')
    if isinstance(result, dict):
        return list(result.get('languages', []))
    return list(result or [])


def translate(text, target='en', source=None):
    """Translate ``text`` to ``target`` language. Auto-detect ``source`` when omitted."""
    result = _invoke('translate', {
        'text': text,
        'target': target,
        'source': source,
    })
    if isinstance(result, dict):
        return str(result.get('text', ''))
    return str(result or '')
