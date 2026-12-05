"""foundation_models — on-device text generation (Apple Foundation Models, iOS 26+)."""

import ctypes
import json

__all__ = [
    'is_available', 'respond', 'summarize', 'explain_error',
    'FoundationModelsError',
]

_lib = None


class FoundationModelsError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.foundation_models_invoke_json.restype = ctypes.c_void_p
        _lib.foundation_models_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.foundation_models_free_string.restype = None
        _lib.foundation_models_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise FoundationModelsError('Native foundation_models bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.foundation_models_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise FoundationModelsError('Native foundation_models bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.foundation_models_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise FoundationModelsError(
        response.get('error') or 'Foundation Models operation failed.',
        code=response.get('code'),
    )


def is_available():
    try:
        result = _invoke('is_available')
    except FoundationModelsError:
        return False
    return bool(result.get('available')) if isinstance(result, dict) else bool(result)


def respond(prompt, instructions=None):
    """Send a prompt and return generated text."""
    result = _invoke('respond', {'prompt': prompt, 'instructions': instructions})
    if isinstance(result, dict):
        return str(result.get('text', ''))
    return str(result or '')


def summarize(text, max_sentences=3):
    """Summarize code or text on-device."""
    result = _invoke('summarize', {'text': text, 'max_sentences': int(max_sentences)})
    if isinstance(result, dict):
        return str(result.get('text', ''))
    return str(result or '')


def explain_error(error, code_snippet=''):
    """Explain a Python error with optional code context."""
    result = _invoke('explain_error', {'error': error, 'code_snippet': code_snippet})
    if isinstance(result, dict):
        return str(result.get('text', ''))
    return str(result or '')
