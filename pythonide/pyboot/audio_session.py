"""audio_session — configure the shared AVAudioSession category and activation."""

import ctypes
import json

__all__ = ['set_category', 'set_active', 'current_route', 'AudioSessionError']

_lib = None


class AudioSessionError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.audio_session_invoke_json.restype = ctypes.c_void_p
        _lib.audio_session_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.audio_session_free_string.restype = None
        _lib.audio_session_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise AudioSessionError('Native audio_session bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.audio_session_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise AudioSessionError('Native audio_session bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.audio_session_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise AudioSessionError(response.get('error') or 'Audio session operation failed.', code=response.get('code'))


def set_category(category, mode=None, options=None):
    """Set AVAudioSession category (e.g. ``'playback'``, ``'playAndRecord'``)."""
    _invoke('set_category', {'category': category, 'mode': mode, 'options': options or []})


def set_active(active=True):
    """Activate or deactivate the shared audio session."""
    _invoke('set_active', {'active': bool(active)})


def current_route():
    """Return current audio route inputs/outputs."""
    return _invoke('current_route')
