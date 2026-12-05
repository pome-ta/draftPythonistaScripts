"""
avplayer — Audio/video playback via AVPlayer.

Usage::

    import avplayer

    avplayer.load('https://example.com/song.mp3')
    avplayer.play()
    print(avplayer.duration())
    avplayer.seek(30)  # jump to 30s
    avplayer.pause()

    # Video with native player UI
    avplayer.load('https://example.com/video.mp4')
    avplayer.present_video()
"""

import ctypes

from appui_resources import media_source_legacy_value

__all__ = [
    'Player',
    'load', 'play', 'pause', 'stop', 'seek',
    'duration', 'current_time', 'is_playing',
    'set_volume', 'set_rate',
    'present_video',
    'on_progress', 'stop_progress', 'on_end',
    'cleanup',
]

_lib = None


def _validated_media_source(value):
    return media_source_legacy_value(
        value,
        operation='play AVPlayer media',
        relative_is_file=True,
        asset_names_allowed=True,
        require_media=True,
    )

def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.avplayer_load.restype = ctypes.c_bool
        _lib.avplayer_load.argtypes = [ctypes.c_char_p]
        _lib.avplayer_play.restype = None
        _lib.avplayer_play.argtypes = []
        _lib.avplayer_pause.restype = None
        _lib.avplayer_pause.argtypes = []
        _lib.avplayer_stop.restype = None
        _lib.avplayer_stop.argtypes = []
        _lib.avplayer_seek.restype = None
        _lib.avplayer_seek.argtypes = [ctypes.c_double]
        _lib.avplayer_duration.restype = ctypes.c_double
        _lib.avplayer_duration.argtypes = []
        _lib.avplayer_current_time.restype = ctypes.c_double
        _lib.avplayer_current_time.argtypes = []
        _lib.avplayer_is_playing.restype = ctypes.c_bool
        _lib.avplayer_is_playing.argtypes = []
        _lib.avplayer_set_volume.restype = None
        _lib.avplayer_set_volume.argtypes = [ctypes.c_float]
        _lib.avplayer_set_rate.restype = None
        _lib.avplayer_set_rate.argtypes = [ctypes.c_float]
        _lib.avplayer_present_video.restype = None
        _lib.avplayer_present_video.argtypes = []
        _lib.avplayer_set_progress_callback.restype = None
        _lib.avplayer_set_progress_callback.argtypes = [ctypes.c_char_p]
        _lib.avplayer_set_end_callback.restype = None
        _lib.avplayer_set_end_callback.argtypes = [ctypes.c_char_p]
        _lib.avplayer_start_progress.restype = None
        _lib.avplayer_start_progress.argtypes = [ctypes.c_double]
        _lib.avplayer_stop_progress.restype = None
        _lib.avplayer_stop_progress.argtypes = []
        _lib.avplayer_cleanup.restype = None
        _lib.avplayer_cleanup.argtypes = []
        try:
            _lib.avplayer_load_id.restype = ctypes.c_bool
            _lib.avplayer_load_id.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            _lib.avplayer_play_id.restype = None
            _lib.avplayer_play_id.argtypes = [ctypes.c_char_p]
            _lib.avplayer_pause_id.restype = None
            _lib.avplayer_pause_id.argtypes = [ctypes.c_char_p]
            _lib.avplayer_stop_id.restype = None
            _lib.avplayer_stop_id.argtypes = [ctypes.c_char_p]
            _lib.avplayer_seek_id.restype = None
            _lib.avplayer_seek_id.argtypes = [ctypes.c_char_p, ctypes.c_double]
            _lib.avplayer_duration_id.restype = ctypes.c_double
            _lib.avplayer_duration_id.argtypes = [ctypes.c_char_p]
            _lib.avplayer_current_time_id.restype = ctypes.c_double
            _lib.avplayer_current_time_id.argtypes = [ctypes.c_char_p]
            _lib.avplayer_is_playing_id.restype = ctypes.c_bool
            _lib.avplayer_is_playing_id.argtypes = [ctypes.c_char_p]
            _lib.avplayer_set_volume_id.restype = None
            _lib.avplayer_set_volume_id.argtypes = [ctypes.c_char_p, ctypes.c_float]
            _lib.avplayer_set_rate_id.restype = None
            _lib.avplayer_set_rate_id.argtypes = [ctypes.c_char_p, ctypes.c_float]
            _lib.avplayer_set_progress_callback_id.restype = None
            _lib.avplayer_set_progress_callback_id.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            _lib.avplayer_set_end_callback_id.restype = None
            _lib.avplayer_set_end_callback_id.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            _lib.avplayer_set_error_callback_id.restype = None
            _lib.avplayer_set_error_callback_id.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            _lib.avplayer_set_status_callback_id.restype = None
            _lib.avplayer_set_status_callback_id.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            _lib.avplayer_set_pip_callback_id.restype = None
            _lib.avplayer_set_pip_callback_id.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            _lib.avplayer_start_progress_id.restype = None
            _lib.avplayer_start_progress_id.argtypes = [ctypes.c_char_p, ctypes.c_double]
            _lib.avplayer_stop_progress_id.restype = None
            _lib.avplayer_stop_progress_id.argtypes = [ctypes.c_char_p]
            _lib.avplayer_cleanup_id.restype = None
            _lib.avplayer_cleanup_id.argtypes = [ctypes.c_char_p]
        except AttributeError:
            pass
        return _lib
    except Exception as e:
        print(f"[avplayer] bridge init failed: {e}")
        return None


def _id_bytes(player_id):
    value = str(player_id or 'default').strip() or 'default'
    return value.encode('utf-8')


def _has_id_api(lib):
    return bool(lib and hasattr(lib, 'avplayer_load_id'))


class Player:
    """Named low-level AVPlayer controller.

    Use this for non-AppUI playback scripts that need independent native
    players. AppUI pages should use ``appui.PlayerController`` with
    ``appui.VideoPlayer(player=...)``.
    """

    def __init__(self, player_id='default', url=None):
        self.id = str(player_id or 'default').strip() or 'default'
        self.url = str(url or '')
        if url:
            self.load(url)

    def _call(self, id_func, default_func=None, *args, default=0):
        lib = _init_lib()
        if not lib:
            return default
        if _has_id_api(lib):
            fn = getattr(lib, id_func)
            return fn(_id_bytes(self.id), *args)
        if self.id == 'default' and default_func and hasattr(lib, default_func):
            return getattr(lib, default_func)(*args)
        return default

    def load(self, url):
        self.url = _validated_media_source(url)
        return bool(self._call('avplayer_load_id', 'avplayer_load', self.url.encode('utf-8'), default=False))

    def play(self):
        self._call('avplayer_play_id', 'avplayer_play')

    def pause(self):
        self._call('avplayer_pause_id', 'avplayer_pause')

    def stop(self):
        self._call('avplayer_stop_id', 'avplayer_stop')

    def seek(self, seconds):
        self._call('avplayer_seek_id', 'avplayer_seek', float(seconds))

    def duration(self):
        return float(self._call('avplayer_duration_id', 'avplayer_duration', default=0.0) or 0.0)

    def current_time(self):
        return float(self._call('avplayer_current_time_id', 'avplayer_current_time', default=0.0) or 0.0)

    def is_playing(self):
        return bool(self._call('avplayer_is_playing_id', 'avplayer_is_playing', default=False))

    def set_volume(self, volume):
        self._call('avplayer_set_volume_id', 'avplayer_set_volume', ctypes.c_float(float(volume)))

    def set_rate(self, rate):
        self._call('avplayer_set_rate_id', 'avplayer_set_rate', ctypes.c_float(float(rate)))

    def on_progress(self, callback_id, interval_ms=500):
        lib = _init_lib()
        if not lib:
            return
        if _has_id_api(lib):
            lib.avplayer_set_progress_callback_id(_id_bytes(self.id), str(callback_id or '').encode('utf-8'))
            lib.avplayer_start_progress_id(_id_bytes(self.id), float(interval_ms))
        elif self.id == 'default':
            lib.avplayer_set_progress_callback(str(callback_id or '').encode('utf-8'))
            lib.avplayer_start_progress(float(interval_ms))

    def stop_progress(self):
        self._call('avplayer_stop_progress_id', 'avplayer_stop_progress')

    def on_end(self, callback_id):
        self._call('avplayer_set_end_callback_id', 'avplayer_set_end_callback', str(callback_id or '').encode('utf-8'))

    def on_error(self, callback_id):
        lib = _init_lib()
        if lib and _has_id_api(lib):
            lib.avplayer_set_error_callback_id(_id_bytes(self.id), str(callback_id or '').encode('utf-8'))

    def on_status(self, callback_id):
        lib = _init_lib()
        if lib and _has_id_api(lib):
            lib.avplayer_set_status_callback_id(_id_bytes(self.id), str(callback_id or '').encode('utf-8'))

    def on_pip(self, callback_id):
        lib = _init_lib()
        if lib and _has_id_api(lib):
            lib.avplayer_set_pip_callback_id(_id_bytes(self.id), str(callback_id or '').encode('utf-8'))

    def cleanup(self):
        self._call('avplayer_cleanup_id', 'avplayer_cleanup')

def load(url):
    """Load a media URL (http/local path). Returns True on success."""
    url = _validated_media_source(url)
    lib = _init_lib()
    return bool(lib.avplayer_load(url.encode('utf-8'))) if lib else False

def play():
    lib = _init_lib()
    if lib: lib.avplayer_play()

def pause():
    lib = _init_lib()
    if lib: lib.avplayer_pause()

def stop():
    """Stop and reset to beginning."""
    lib = _init_lib()
    if lib: lib.avplayer_stop()

def seek(seconds):
    """Seek to a position in seconds."""
    lib = _init_lib()
    if lib: lib.avplayer_seek(float(seconds))

def duration():
    """Get total duration in seconds."""
    lib = _init_lib()
    return lib.avplayer_duration() if lib else 0

def current_time():
    """Get current playback position in seconds."""
    lib = _init_lib()
    return lib.avplayer_current_time() if lib else 0

def is_playing():
    lib = _init_lib()
    return bool(lib.avplayer_is_playing()) if lib else False

def set_volume(volume):
    """Set volume 0.0-1.0."""
    lib = _init_lib()
    if lib: lib.avplayer_set_volume(float(volume))

def set_rate(rate):
    """Set playback rate (1.0 = normal, 2.0 = 2x, 0.5 = half)."""
    lib = _init_lib()
    if lib: lib.avplayer_set_rate(float(rate))

def present_video():
    """Show the native AVPlayerViewController for video playback."""
    lib = _init_lib()
    if lib: lib.avplayer_present_video()

def on_progress(callback_id, interval_ms=500):
    """Start receiving progress callbacks at given interval.
    callback_id should be registered by AppUI's internal native bridge."""
    lib = _init_lib()
    if lib:
        lib.avplayer_set_progress_callback(callback_id.encode('utf-8'))
        lib.avplayer_start_progress(float(interval_ms))

def stop_progress():
    """Stop progress callbacks."""
    lib = _init_lib()
    if lib: lib.avplayer_stop_progress()

def on_end(callback_id):
    """Set callback for when playback finishes."""
    lib = _init_lib()
    if lib:
        lib.avplayer_set_end_callback(callback_id.encode('utf-8'))

def cleanup():
    """Release all player resources."""
    lib = _init_lib()
    if lib: lib.avplayer_cleanup()
