"""
music — control Apple Music playback and query the catalog (MusicKit).

Usage::

    import music

    if music.request_authorization():
        songs = music.search('Beatles', limit=5)
        if songs:
            music.play_song(songs[0]['id'])
        track = music.current_track()
"""

import ctypes
import json
from miniapp_security import require
from native_module_runtime import constrained_budget, submit

__all__ = [
    'authorization_status', 'request_authorization',
    'status', 'release',
    'play', 'play_song', 'play_songs', 'play_search_result',
    'pause', 'skip_to_next', 'skip_to_previous',
    'current_track', 'search',
    'request_authorization_async', 'play_song_async', 'play_songs_async',
    'search_async',
    'MusicError',
]

_lib = None


class MusicError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.music_invoke_json.restype = ctypes.c_void_p
        _lib.music_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.music_free_string.restype = None
        _lib.music_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise MusicError('Native music bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.music_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise MusicError('Native music bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.music_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise MusicError(response.get('error') or 'Music operation failed.', code=response.get('code'))


def authorization_status():
    """Return authorization status: ``'not_determined'``, ``'denied'``, ``'restricted'``, or ``'authorized'``."""
    result = _invoke('authorization_status')
    if isinstance(result, dict):
        return str(result.get('status', 'not_determined'))
    return str(result or 'not_determined')


def status():
    """Return this run's owner-scoped Apple Music controller state."""
    return dict(_invoke('status') or {})


def release():
    """Stop playback and release this run's native Apple Music controller."""
    return dict(_invoke('release') or {})


def request_authorization():
    """Request MusicKit authorization. Returns ``True`` when authorized.

    If the user previously denied access in Settings (``authorization_status()``
    returns ``denied``), iOS will not show the permission sheet again. Use
    ``shortcuts.open_settings()`` and re-enable access manually.
    """
    result = _invoke('request_authorization')
    if isinstance(result, dict):
        return bool(result.get('authorized'))
    return bool(result)


def play():
    """Resume playback on the current queue.

    Raises ``MusicError`` with ``code='empty_queue'`` when no songs were queued.
    Use :func:`play_song` or :func:`play_songs` first.
    """
    _invoke('play')


def play_song(song_id):
    """Load one Apple Music catalog song into the queue and start playback.

    ``song_id`` comes from :func:`search` results (``song['id']``).
    """
    require('network', operation='load an Apple Music catalog song')
    song_id = str(song_id).strip()
    if not song_id or len(song_id.encode('utf-8')) > 512:
        raise MusicError('song_id must be a bounded non-empty catalog id.', code='invalid_input')
    _invoke('play_song', {'song_id': song_id})


def play_songs(song_ids):
    """Load multiple catalog songs into the queue and start playback."""
    require('network', operation='load Apple Music catalog songs')
    ids = [str(item).strip() for item in (song_ids or []) if str(item).strip()]
    if not ids or len(ids) > 100 or any(len(item.encode('utf-8')) > 512 for item in ids):
        raise MusicError('song_ids must contain 1 to 100 bounded catalog ids.', code='invalid_input')
    _invoke('play_songs', {'song_ids': ids})


def play_search_result(song):
    """Play a single search result dict that contains an ``'id'`` field."""
    if not isinstance(song, dict):
        raise MusicError('search result must be a dict.', code='invalid_input')
    song_id = song.get('id')
    if not song_id:
        raise MusicError("search result missing 'id'.", code='invalid_input')
    play_song(song_id)


def pause():
    """Pause Apple Music playback."""
    _invoke('pause')


def skip_to_next():
    """Skip to the next track."""
    _invoke('skip_to_next')


def skip_to_previous():
    """Skip to the previous track."""
    _invoke('skip_to_previous')


def current_track():
    """Return the current track ``{'id', 'title', 'artist', 'album', 'duration'}`` or ``None``."""
    result = _invoke('current_track')
    if result is None:
        return None
    if isinstance(result, dict):
        return result
    return None


def search(term, limit=25):
    """Search the Apple Music catalog and return a list of song dicts."""
    require('network', operation='search the Apple Music catalog')
    term = str(term).strip()
    normalized_limit = int(limit)
    if not term or len(term.encode('utf-8')) > 1024:
        raise ValueError('music.search term must be a bounded non-empty string')
    if not 0 <= normalized_limit <= 50:
        raise ValueError('music.search limit must be between 0 and 50')
    result = _invoke('search', {'term': term, 'limit': normalized_limit})
    if isinstance(result, dict):
        return list(result.get('songs', []))
    return list(result or [])


def request_authorization_async(*, budget=None):
    """Request MusicKit access behind an owner-scoped ``OperationHandle``."""
    return submit(
        'music', 'request_authorization', request_authorization,
        budget=constrained_budget(
            budget, timeout_seconds=60, max_bytes=16 * 1024,
            max_concurrent=1,
        ),
    )


def play_song_async(song_id, *, budget=None):
    """Load and play one catalog song without blocking the Python caller."""
    return submit(
        'music', 'play_song', lambda: play_song(song_id),
        cancel=lambda: _invoke('pause'),
        budget=constrained_budget(
            budget, timeout_seconds=60, max_bytes=16 * 1024,
            max_concurrent=1,
        ),
    )


def play_songs_async(song_ids, *, budget=None):
    """Load and play a bounded catalog queue asynchronously."""
    ids = list(song_ids or [])
    return submit(
        'music', 'play_songs', lambda: play_songs(ids),
        cancel=lambda: _invoke('pause'),
        budget=constrained_budget(
            budget, timeout_seconds=60, max_bytes=16 * 1024,
            max_concurrent=1,
        ),
    )


def search_async(term, limit=25, *, budget=None):
    """Search Apple Music with timeout and serialized-result byte budgets."""
    return submit(
        'music', 'search', lambda: search(term, limit=limit),
        budget=constrained_budget(
            budget, timeout_seconds=30, max_bytes=1_048_576,
            max_concurrent=2,
        ),
    )
