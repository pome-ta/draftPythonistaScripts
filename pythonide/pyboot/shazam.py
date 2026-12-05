"""
shazam — identify songs with ShazamKit (listen-and-match).

Requires ShazamKit App Service enabled for the app in Apple Developer
(App Services tab) and microphone permission for live recognition.

Usage::

    import shazam

    if shazam.is_available():
        try:
            song = shazam.recognize(duration=8)
            print(song["title"], "-", song["artist"])
        except shazam.ShazamError as exc:
            print(exc.code, exc)

    # From a local audio clip (about 3–12 seconds works best)
    song = shazam.recognize_file("/path/to/clip.m4a")
"""

import ctypes
import json
import math
import os

from native_module_runtime import constrained_budget, submit

__all__ = [
    'is_available', 'availability', 'status', 'authorization_status',
    'recognize', 'recognize_file', 'cancel',
    'recognize_async', 'recognize_file_async',
    'ShazamError',
]

_lib = None


class ShazamError(RuntimeError):
    """Raised when a ShazamKit recognition request fails."""

    def __init__(self, message, code=None, domain=None):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.shazam_invoke_json.restype = ctypes.c_void_p
        _lib.shazam_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.shazam_free_string.restype = None
        _lib.shazam_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise ShazamError('Native shazam bridge is unavailable.')

    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    ptr = lib.shazam_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise ShazamError('Native shazam bridge returned no response.')

    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.shazam_free_string(ptr)

    if not text_value:
        raise ShazamError('Native shazam bridge returned an empty response.')

    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise ShazamError(
        response.get('error') or 'Shazam operation failed.',
        code=response.get('code'),
        domain=response.get('domain'),
    )


def is_available():
    """Return whether the ShazamKit framework is present on this OS.

    This cannot preflight the App Service/signing backend. Inspect
    :func:`availability` or handle ``shazamkit_auth`` from a real request.
    """
    return bool(availability().get('available'))


def availability():
    """Return framework availability and observed service readiness.

    ``service_readiness`` is ``unknown_until_request`` until ShazamKit returns
    a match/no-match or an App Service/signing error.
    """
    try:
        result = _invoke('is_available')
    except ShazamError:
        return {
            'available': False,
            'scope': 'framework_only',
            'service_readiness': 'unknown_until_request',
        }
    if isinstance(result, dict):
        return dict(result)
    return {
        'available': bool(result),
        'scope': 'framework_only',
        'service_readiness': 'unknown_until_request',
    }


def status():
    """Return ``{'recognizing', 'state'}`` for the current bridge session."""
    return _invoke('status')


def authorization_status():
    """Return the current microphone authorization state without prompting."""
    return str(status().get('microphone_authorization', 'unknown'))


def recognize(duration=8):
    """Listen through the microphone and identify the currently playing song.

    ``duration`` is how long to listen in seconds (clamped to 3–20). Returns a
    dict with keys such as ``title``, ``artist``, ``album``, ``shazam_id``,
    ``apple_music_url``, and ``artwork_url``. Requires microphone permission.
    """
    from miniapp_security import require
    require('microphone', operation='recognize live audio with Shazam')
    duration = float(duration)
    if not math.isfinite(duration) or not 3.0 <= duration <= 20.0:
        raise ValueError('shazam recognition duration must be between 3 and 20 seconds')
    result = _invoke('recognize', {'duration': duration})
    return dict(result or {})


def recognize_file(path):
    """Identify a song from a local audio file (about 3–12 seconds works best).

    Does not require microphone permission. Returns the same dict shape as
    :func:`recognize`.
    """
    from appui_resources import resolve_file_resource
    path = resolve_file_resource(
        path,
        operation='read Shazam audio file',
        access='read',
        must_exist=True,
    )
    size = os.path.getsize(path)
    if size <= 0 or size > 64 * 1024 * 1024:
        raise ShazamError(
            'Audio file is empty or exceeds the 64 MiB recognition budget.',
            code='file_too_large',
        )
    result = _invoke('recognize_file', {'path': path})
    return dict(result or {})


def cancel():
    """Cancel an in-progress :func:`recognize` call."""
    _invoke('cancel')


def recognize_async(duration=8, *, budget=None):
    """Start live recognition and return a cancellable ``OperationHandle``."""
    duration = float(duration)
    return submit(
        'shazam', 'recognize', lambda: recognize(duration),
        cancel=cancel,
        budget=constrained_budget(
            budget,
            timeout_seconds=min(duration + 10.0, 30.0),
            max_bytes=1_048_576,
            max_concurrent=1,
        ),
    )


def recognize_file_async(path, *, budget=None):
    """Recognize a bounded local clip asynchronously."""
    return submit(
        'shazam', 'recognize_file', lambda: recognize_file(path),
        cancel=cancel,
        budget=constrained_budget(
            budget, timeout_seconds=45, max_bytes=1_048_576,
            max_concurrent=1,
        ),
    )
