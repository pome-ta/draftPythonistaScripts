"""
now_playing — publish lock-screen / Control Center now-playing metadata.

Use this when your mini app plays audio with ``sound`` or ``avplayer`` and
wants the system Now Playing card to show title, artist, artwork, and progress.

Usage::

    import now_playing

    now_playing.set_info(
        title='Episode 1',
        artist='Podcast Name',
        duration=3600,
        elapsed=120,
        artwork_path='/path/cover.jpg',
    )
    now_playing.update_elapsed(180)
    now_playing.clear()
"""

import ctypes
import json
import math
import os
from appui_resources import resolve_file_resource
from native_module_runtime import constrained_budget, submit

__all__ = [
    'status', 'set_info', 'update_elapsed', 'clear', 'set_info_async',
    'NowPlayingError',
]

_lib = None


class NowPlayingError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.now_playing_invoke_json.restype = ctypes.c_void_p
        _lib.now_playing_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.now_playing_free_string.restype = None
        _lib.now_playing_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise NowPlayingError('Native now_playing bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.now_playing_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise NowPlayingError('Native now_playing bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.now_playing_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise NowPlayingError(response.get('error') or 'Now Playing operation failed.', code=response.get('code'))


def _bounded_text(value, label):
    value = str(value or '')
    if '\x00' in value or len(value.encode('utf-8')) > 2048:
        raise ValueError(f'{label} exceeds 2048 UTF-8 bytes')
    return value


def _number(value, label, minimum, maximum):
    value = float(value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f'{label} must be between {minimum} and {maximum}')
    return value


def status():
    """Return this run's owner-scoped Now Playing publication state."""
    return dict(_invoke('status') or {})


def set_info(title, artist='', album='', duration=0.0, elapsed=0.0, artwork_path=None, playback_rate=1.0):
    """Publish Now Playing metadata to the system player card."""
    if artwork_path:
        artwork_path = resolve_file_resource(
            artwork_path,
            operation='read Now Playing artwork',
            access='read',
            must_exist=True,
        )
        if os.path.getsize(artwork_path) > 32 * 1024 * 1024:
            raise NowPlayingError('Artwork exceeds the 32 MiB input budget.', code='file_too_large')
    _invoke('set_info', {
        'title': _bounded_text(title, 'title'),
        'artist': _bounded_text(artist, 'artist'),
        'album': _bounded_text(album, 'album'),
        'duration': _number(duration, 'duration', 0.0, 31_536_000.0),
        'elapsed': _number(elapsed, 'elapsed', 0.0, 31_536_000.0),
        'artwork_path': artwork_path,
        'playback_rate': _number(playback_rate, 'playback_rate', 0.0, 8.0),
    })


def update_elapsed(seconds, playback_rate=1.0):
    """Update only the elapsed playback time (and optional rate)."""
    _invoke('update_elapsed', {
        'elapsed': _number(seconds, 'seconds', 0.0, 31_536_000.0),
        'playback_rate': _number(playback_rate, 'playback_rate', 0.0, 8.0),
    })


def clear():
    """Remove published Now Playing metadata."""
    _invoke('clear')


def set_info_async(
    title, artist='', album='', duration=0.0, elapsed=0.0,
    artwork_path=None, playback_rate=1.0, *, budget=None,
):
    """Publish metadata through the shared owner-scoped operation contract."""
    return submit(
        'now_playing', 'set_info',
        lambda: set_info(
            title, artist=artist, album=album, duration=duration,
            elapsed=elapsed, artwork_path=artwork_path,
            playback_rate=playback_rate,
        ),
        cancel=clear,
        budget=constrained_budget(
            budget, timeout_seconds=15, max_bytes=16 * 1024,
            max_concurrent=1,
        ),
    )
