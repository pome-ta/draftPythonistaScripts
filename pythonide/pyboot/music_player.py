"""
music_player — queue-based native music playback for MiniApps.

This module is the high-level music player service. It owns the queue,
current item, play mode, system Now Playing metadata, remote commands,
progress state, and restore state. Use ``avplayer`` only when you need a
low-level one-off media URL player.
"""

import ctypes
import json
import math

from appui_resources import media_source_legacy_value
from native_module_runtime import constrained_budget, submit

PLAY_MODE_SEQUENCE = 'sequence'
PLAY_MODE_REPEAT_ALL = 'repeat_all'
PLAY_MODE_REPEAT_ONE = 'repeat_one'
PLAY_MODE_SHUFFLE = 'shuffle'

__all__ = [
    'PLAY_MODE_SEQUENCE', 'PLAY_MODE_REPEAT_ALL',
    'PLAY_MODE_REPEAT_ONE', 'PLAY_MODE_SHUFFLE',
    'MusicPlayerError',
    'status', 'release',
    'configure', 'set_queue', 'queue', 'current',
    'add', 'remove', 'move', 'clear',
    'prepare', 'prefetch_next', 'preload_state',
    'play', 'pause', 'toggle', 'stop', 'next', 'previous', 'seek',
    'set_play_mode', 'set_volume', 'set_rate',
    'state', 'restore',
    'on_event', 'off_event',
    'set_queue_async', 'prepare_async', 'restore_async',
]

_lib = None


class MusicPlayerError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.music_player_invoke_json.restype = ctypes.c_void_p
        _lib.music_player_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.music_player_free_string.restype = None
        _lib.music_player_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise MusicPlayerError('Native music_player bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.music_player_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise MusicPlayerError('Native music_player bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.music_player_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise MusicPlayerError(response.get('error') or 'Music player operation failed.', code=response.get('code'))


def _normalize_song(song):
    if not isinstance(song, dict):
        raise MusicPlayerError('Song must be a dict.', code='invalid_song')
    result = dict(song)
    url = result.get('url') or result.get('audio_url') or result.get('src')
    if not url:
        raise MusicPlayerError('Song is missing url.', code='invalid_song')
    result['url'] = _normalize_media_source(url, 'load music player audio')
    for key in (
        'artwork_url', 'artwork', 'artwork_path', 'cover', 'pic', 'image',
        'cover_path', 'image_path',
    ):
        value = result.get(key)
        if value:
            result[key] = _normalize_media_source(
                value,
                'load music player artwork',
            )
    for key, maximum in (
        ('artwork_cache_key', 512),
        ('artwork_cache_version', 256),
    ):
        if key not in result:
            continue
        value = result[key]
        if not isinstance(value, str):
            raise MusicPlayerError(f'{key} must be a string.', code='invalid_song')
        if (
            not value.strip() or '\x00' in value
            or len(value.encode('utf-8')) > maximum
        ):
            raise MusicPlayerError(
                f'{key} is empty or exceeds {maximum} UTF-8 bytes.',
                code='invalid_song',
            )
    if not result.get('title') and result.get('name'):
        result['title'] = str(result.get('name'))
    if not result.get('name') and result.get('title'):
        result['name'] = str(result.get('title'))
    if result.get('artist') is None and result.get('singer') is not None:
        result['artist'] = str(result.get('singer'))
    try:
        encoded_size = len(json.dumps(
            result, ensure_ascii=False, separators=(',', ':'),
        ).encode('utf-8'))
    except (TypeError, ValueError) as exc:
        raise MusicPlayerError('Song metadata must be JSON serializable.', code='invalid_song') from exc
    if encoded_size > 64 * 1024:
        raise MusicPlayerError('Song metadata exceeds 64 KiB.', code='song_too_large')
    return result


def _normalize_media_source(value, operation):
    try:
        return media_source_legacy_value(
            value,
            operation=operation,
            relative_is_file=True,
            asset_names_allowed=False,
            require_media=True,
        )
    except (TypeError, ValueError, PermissionError) as exc:
        raise MusicPlayerError(str(exc), code='invalid_url') from exc


def _normalize_events(events):
    if events is None:
        return ['*']
    if isinstance(events, str):
        events = [events]
    normalized = [str(item).strip() for item in events]
    if len(normalized) > 32 or any(
        not item or len(item.encode('utf-8')) > 128 for item in normalized
    ):
        raise MusicPlayerError('events must contain at most 32 bounded names.', code='invalid_input')
    return normalized


def _finite_number(value, label, minimum, maximum):
    value = float(value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f'{label} must be between {minimum} and {maximum}')
    return value


def _callback_id(callback):
    if isinstance(callback, str):
        return callback
    if callable(callback):
        try:
            from appui_impl_core import _register_callback
        except Exception as exc:
            raise MusicPlayerError(
                'Callable event handlers require the AppUI runtime.',
                code='callback_unavailable',
            ) from exc
        return _register_callback(callback, suffix='music_player_event')
    return str(callback or '')


def configure(
    now_playing=None,
    remote_commands=None,
    background=None,
    persist=None,
    auto_advance=None,
    progress_interval=None,
    can_next=None,
    can_previous=None,
):
    """Configure system integration and behavior toggles."""
    payload = {}
    if progress_interval is not None:
        progress_interval = _finite_number(
            progress_interval, 'progress_interval', 0.25, 60.0
        )
    values = {
        'now_playing': now_playing,
        'remote_commands': remote_commands,
        'background': background,
        'persist': persist,
        'auto_advance': auto_advance,
        'progress_interval': progress_interval,
        'can_next': can_next,
        'can_previous': can_previous,
    }
    for key, value in values.items():
        if value is not None:
            payload[key] = value
    return _invoke('configure', payload)


def set_queue(songs, start_index=0, play_mode=None, autoplay=False, preload_count=0):
    """Replace the queue and load ``start_index``.

    ``preload_count`` asks the native player to prepare the next N already
    resolved URLs in the queue. It does not resolve third-party song IDs.
    """
    songs = list(songs or [])
    if len(songs) > 500:
        raise MusicPlayerError('Queue cannot contain more than 500 songs.', code='queue_too_large')
    normalized_songs = [_normalize_song(song) for song in songs]
    normalized_index = int(start_index)
    if normalized_index < 0 or (
        normalized_songs and normalized_index >= len(normalized_songs)
    ) or (not normalized_songs and normalized_index != 0):
        raise ValueError('start_index is outside the queue')
    normalized_preload = int(preload_count)
    if not 0 <= normalized_preload <= 8:
        raise ValueError('preload_count must be between 0 and 8')
    payload = {
        'songs': normalized_songs,
        'start_index': normalized_index,
        'autoplay': bool(autoplay),
    }
    if play_mode is not None:
        play_mode = str(play_mode).strip().lower()
        if play_mode not in {
            PLAY_MODE_SEQUENCE, PLAY_MODE_REPEAT_ALL,
            PLAY_MODE_REPEAT_ONE, PLAY_MODE_SHUFFLE,
        }:
            raise ValueError('Unsupported music player play_mode')
        payload['play_mode'] = play_mode
    if normalized_preload:
        payload['preload_count'] = normalized_preload
    return _invoke('set_queue', payload)


def status():
    """Return ownership and state for this run's native controller."""
    return dict(_invoke('status') or {})


def release():
    """Stop playback, clear callbacks and release this run's controller."""
    return dict(_invoke('release') or {})


def queue():
    """Return ``{'queue', 'current_index', 'count'}``."""
    return _invoke('queue')


def current():
    """Return the current song dict, or an empty dict."""
    return _invoke('current')


def add(song, play_next=False, autoplay=False):
    """Append a song, or insert it after the current song with ``play_next``."""
    return _invoke('add', {
        'song': _normalize_song(song),
        'play_next': bool(play_next),
        'autoplay': bool(autoplay),
    })


def remove(index):
    """Remove a queue item by index."""
    return _invoke('remove', {'index': int(index)})


def move(from_index, to_index):
    """Move a queue item from one index to another."""
    return _invoke('move', {'from_index': int(from_index), 'to_index': int(to_index)})


def clear():
    """Stop playback and clear the queue."""
    _invoke('clear')


def prepare(song, index=None):
    """Prepare one already resolved song URL for lower-latency playback."""
    payload = {'song': _normalize_song(song)}
    if index is not None:
        payload['index'] = int(index)
    return _invoke('prepare', payload)


def prefetch_next(count=3):
    """Prepare the next songs from the current native queue."""
    count = int(count)
    if not 0 <= count <= 8:
        raise ValueError('count must be between 0 and 8')
    return _invoke('prefetch_next', {'count': count})


def preload_state():
    """Return native preload status for prepared queue items."""
    return _invoke('preload_state')


def play():
    """Start playback. Returns ``True`` when a playable item is loaded or loading."""
    result = _invoke('play')
    return bool(result.get('started')) if isinstance(result, dict) else bool(result)


def pause():
    _invoke('pause')


def toggle():
    """Toggle play/pause. Returns the new playing flag."""
    result = _invoke('toggle')
    return bool(result.get('playing')) if isinstance(result, dict) else bool(result)


def stop():
    _invoke('stop')


def next():
    """Advance to the next song. Returns ``True`` if playback changed."""
    result = _invoke('next')
    return bool(result.get('changed')) if isinstance(result, dict) else bool(result)


def previous():
    """Return to the previous song, or restart the current song."""
    result = _invoke('previous')
    return bool(result.get('changed')) if isinstance(result, dict) else bool(result)


def seek(seconds):
    """Seek the current song to ``seconds``."""
    return _invoke('seek', {
        'seconds': _finite_number(seconds, 'seconds', 0.0, 31_536_000.0)
    })


def set_play_mode(mode):
    """Set play mode: ``sequence``, ``repeat_all``, ``repeat_one``, or ``shuffle``."""
    mode = str(mode).strip().lower()
    if mode not in {
        PLAY_MODE_SEQUENCE, PLAY_MODE_REPEAT_ALL,
        PLAY_MODE_REPEAT_ONE, PLAY_MODE_SHUFFLE,
    }:
        raise ValueError('Unsupported music player play mode')
    return _invoke('set_play_mode', {'mode': mode})


def set_volume(volume):
    """Set volume from 0.0 to 1.0."""
    return _invoke('set_volume', {
        'volume': _finite_number(volume, 'volume', 0.0, 1.0)
    })


def set_rate(rate):
    """Set playback rate from 0.25 to 3.0."""
    return _invoke('set_rate', {
        'rate': _finite_number(rate, 'rate', 0.25, 3.0)
    })


def state():
    """Return the full player state, including queue and current item."""
    return _invoke('state')


def restore(autoplay=False):
    """Restore the last persisted queue/current item. Does not autoplay by default."""
    return _invoke('restore', {'autoplay': bool(autoplay)})


def on_event(callback, events=None):
    """Subscribe an AppUI callback or callback id to player events.

    Callable handlers and callback ids receive a JSON string. Use
    ``events=None`` for all events or pass names such as ``['play', 'pause',
    'ended', 'progress', 'remote_command']``.
    """
    callback_id = _callback_id(callback)
    return _invoke('on_event', {
        'callback_id': callback_id,
        'events': _normalize_events(events),
    })


def off_event(callback_id=None):
    """Remove one callback subscription, or all subscriptions when omitted."""
    payload = {}
    if callback_id is not None:
        payload['callback_id'] = str(callback_id)
    return _invoke('off_event', payload)


def set_queue_async(
    songs, start_index=0, play_mode=None, autoplay=False, preload_count=0,
    *, budget=None,
):
    """Replace the queue behind an ``OperationHandle`` with result budgets."""
    songs = list(songs or [])
    return submit(
        'music_player', 'set_queue',
        lambda: set_queue(
            songs, start_index=start_index, play_mode=play_mode,
            autoplay=autoplay, preload_count=preload_count,
        ),
        cancel=stop,
        budget=constrained_budget(
            budget, timeout_seconds=60, max_bytes=4 * 1024 * 1024,
            max_concurrent=1,
        ),
    )


def prepare_async(song, index=None, *, budget=None):
    """Prepare one media source without blocking the Python caller."""
    return submit(
        'music_player', 'prepare', lambda: prepare(song, index=index),
        budget=constrained_budget(
            budget, timeout_seconds=30, max_bytes=1_048_576,
            max_concurrent=1,
        ),
    )


def restore_async(autoplay=False, *, budget=None):
    """Restore the owner-scoped persisted controller state asynchronously."""
    return submit(
        'music_player', 'restore', lambda: restore(autoplay=autoplay),
        cancel=stop,
        budget=constrained_budget(
            budget, timeout_seconds=30, max_bytes=4 * 1024 * 1024,
            max_concurrent=1,
        ),
    )
