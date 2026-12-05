#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sound — Pythonista-compatible sound module.

Provides play_effect(), stop_effect(), stop_all_effects(), Player, MIDIPlayer,
set_volume(), and set_honors_silent_switch().

Audio playback is powered by AVAudioPlayer via native Swift bridge,
supporting volume, pitch, pan, looping, and independent effect handles.
"""

import ctypes
import json
import math
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from appui_resources import (
    FileResource,
    MediaSource,
    media_source_legacy_value,
    resolve_file_resource,
)
from native_bridge_string import configure_owned_results
from native_module_runtime import constrained_budget, submit

__all__ = [
    'play_effect', 'stop_effect', 'stop_all_effects',
    'Player', 'MIDIPlayer', 'set_volume', 'set_honors_silent_switch',
    'get_volume', 'controller_status', 'play_effect_async', 'SoundError',
]

_lib = None


class SoundError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _finite(value, label, minimum, maximum):
    value = float(value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f'{label} must be between {minimum} and {maximum}')
    return value


def _authorized_sound_source(value):
    if isinstance(value, MediaSource):
        if value.kind not in {'file', 'asset'}:
            raise ValueError(
                'sound accepts only MediaSource.file or MediaSource.asset'
            )
        return media_source_legacy_value(
            value,
            operation='read sound media',
            relative_is_file=True,
            asset_names_allowed=True,
            require_media=True,
        )
    if isinstance(value, FileResource):
        path = resolve_file_resource(
            value,
            operation='read sound file',
            access='read',
            must_exist=True,
        )
        return Path(path).as_uri()
    raw = str(value or '')
    parsed = urlparse(raw)
    is_path = (
        parsed.scheme.lower() == 'file'
        or os.path.isabs(raw)
        or os.path.sep in raw
    )
    if not is_path:
        return raw
    if parsed.scheme.lower() == 'file':
        if parsed.hostname not in (None, '', 'localhost'):
            raise ValueError('Sound file URLs cannot name a remote host')
        raw = unquote(parsed.path)
    elif parsed.scheme:
        raise ValueError('Unsupported sound source URL scheme')
    path = resolve_file_resource(
        raw,
        operation='read sound file',
        access='read',
        must_exist=True,
    )
    return Path(path).as_uri()


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        configure_owned_results(
            _lib,
            'sound_play_effect', 'sound_player_create',
            'sound_controller_status_json', 'sound_midi_create',
        )
        _lib.sound_play_effect.argtypes = [
            ctypes.c_char_p, ctypes.c_float, ctypes.c_float,
            ctypes.c_float, ctypes.c_bool,
        ]
        _lib.sound_stop_effect.restype = None
        _lib.sound_stop_effect.argtypes = [ctypes.c_char_p]
        _lib.sound_stop_all_effects.restype = None
        _lib.sound_stop_all_effects.argtypes = []
        _lib.sound_is_effect_playing.restype = ctypes.c_bool
        _lib.sound_is_effect_playing.argtypes = [ctypes.c_char_p]

        _lib.sound_set_volume.restype = None
        _lib.sound_set_volume.argtypes = [ctypes.c_float]
        _lib.sound_get_volume.restype = ctypes.c_float
        _lib.sound_get_volume.argtypes = []
        _lib.sound_set_honors_silent_switch.restype = None
        _lib.sound_set_honors_silent_switch.argtypes = [ctypes.c_bool]
        _lib.sound_controller_status_json.argtypes = []

        _lib.sound_player_create.argtypes = [ctypes.c_char_p]
        _lib.sound_player_play.restype = None
        _lib.sound_player_play.argtypes = [ctypes.c_char_p]
        _lib.sound_player_pause.restype = None
        _lib.sound_player_pause.argtypes = [ctypes.c_char_p]
        _lib.sound_player_stop.restype = None
        _lib.sound_player_stop.argtypes = [ctypes.c_char_p]
        _lib.sound_player_is_playing.restype = ctypes.c_bool
        _lib.sound_player_is_playing.argtypes = [ctypes.c_char_p]
        _lib.sound_player_get_duration.restype = ctypes.c_double
        _lib.sound_player_get_duration.argtypes = [ctypes.c_char_p]
        _lib.sound_player_get_current_time.restype = ctypes.c_double
        _lib.sound_player_get_current_time.argtypes = [ctypes.c_char_p]
        _lib.sound_player_set_current_time.restype = None
        _lib.sound_player_set_current_time.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.sound_player_get_volume.restype = ctypes.c_float
        _lib.sound_player_get_volume.argtypes = [ctypes.c_char_p]
        _lib.sound_player_set_volume.restype = None
        _lib.sound_player_set_volume.argtypes = [ctypes.c_char_p, ctypes.c_float]
        _lib.sound_player_get_rate.restype = ctypes.c_float
        _lib.sound_player_get_rate.argtypes = [ctypes.c_char_p]
        _lib.sound_player_set_rate.restype = None
        _lib.sound_player_set_rate.argtypes = [ctypes.c_char_p, ctypes.c_float]
        _lib.sound_player_set_loops.restype = None
        _lib.sound_player_set_loops.argtypes = [ctypes.c_char_p, ctypes.c_int]
        _lib.sound_player_destroy.restype = None
        _lib.sound_player_destroy.argtypes = [ctypes.c_char_p]

        _lib.sound_midi_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.sound_midi_play.restype = None
        _lib.sound_midi_play.argtypes = [ctypes.c_char_p]
        _lib.sound_midi_pause.restype = None
        _lib.sound_midi_pause.argtypes = [ctypes.c_char_p]
        _lib.sound_midi_stop.restype = None
        _lib.sound_midi_stop.argtypes = [ctypes.c_char_p]
        _lib.sound_midi_is_playing.restype = ctypes.c_bool
        _lib.sound_midi_is_playing.argtypes = [ctypes.c_char_p]
        _lib.sound_midi_get_duration.restype = ctypes.c_double
        _lib.sound_midi_get_duration.argtypes = [ctypes.c_char_p]
        _lib.sound_midi_get_current_time.restype = ctypes.c_double
        _lib.sound_midi_get_current_time.argtypes = [ctypes.c_char_p]
        _lib.sound_midi_set_current_time.restype = None
        _lib.sound_midi_set_current_time.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.sound_midi_get_rate.restype = ctypes.c_float
        _lib.sound_midi_get_rate.argtypes = [ctypes.c_char_p]
        _lib.sound_midi_set_rate.restype = None
        _lib.sound_midi_set_rate.argtypes = [ctypes.c_char_p, ctypes.c_float]
        _lib.sound_midi_destroy.restype = None
        _lib.sound_midi_destroy.argtypes = [ctypes.c_char_p]

    except Exception:
        _lib = False
    return _lib


class _EffectHandle:
    """Opaque handle returned by play_effect(). Can be passed to stop_effect()."""
    __slots__ = ('_id',)

    def __init__(self, effect_id: str):
        self._id = effect_id

    def __repr__(self):
        return f'<EffectHandle {self._id}>'

    def __bool__(self):
        return self._id is not None


def play_effect(name: str, volume: float = 1.0, pitch: float = 1.0,
                pan: float = 0.0, looping: bool = False):
    """Play a sound effect.

    Args:
        name: A project-local audio file path, FileResource, or supported
              MediaSource.
        volume: 0.0 to 1.0 (default 1.0)
        pitch: Playback rate multiplier; 0.5–2.0 (default 1.0)
        pan: Stereo panning; -1.0 (left) to 1.0 (right), 0.0 center
        looping: If True, loop until explicitly stopped

    Returns:
        An effect handle that can be passed to stop_effect(), or None on failure.
    """
    name = _authorized_sound_source(name)
    volume = _finite(volume, 'volume', 0.0, 1.0)
    pitch = _finite(pitch, 'pitch', 0.5, 2.0)
    pan = _finite(pan, 'pan', -1.0, 1.0)
    lib = _init_lib()
    if not lib or lib is False:
        return None
    try:
        result = lib.sound_play_effect(
            name.encode('utf-8'),
            volume, pitch, pan, bool(looping),
        )
        if result:
            return _EffectHandle(result.decode('utf-8'))
    except Exception:
        pass
    return None


def stop_effect(effect_handle) -> None:
    """Stop a playing sound effect.

    Args:
        effect_handle: The handle returned by play_effect().
    """
    if effect_handle is None:
        return
    lib = _init_lib()
    if not lib or lib is False:
        return
    try:
        eid = effect_handle._id if isinstance(effect_handle, _EffectHandle) else str(effect_handle)
        lib.sound_stop_effect(eid.encode('utf-8'))
    except Exception:
        pass


def stop_all_effects() -> None:
    """Stop all currently playing sound effects."""
    lib = _init_lib()
    if not lib or lib is False:
        return
    try:
        lib.sound_stop_all_effects()
    except Exception:
        pass


def set_volume(volume: float) -> None:
    """Set the global master volume (0.0 to 1.0).
    Affects all effects and players.
    """
    lib = _init_lib()
    if not lib or lib is False:
        return
    try:
        lib.sound_set_volume(float(max(0, min(volume, 1))))
    except Exception:
        pass


def get_volume() -> float:
    """Get the current global master volume."""
    lib = _init_lib()
    if not lib or lib is False:
        return 1.0
    try:
        return float(lib.sound_get_volume())
    except Exception:
        return 1.0


def set_honors_silent_switch(flag: bool) -> None:
    """Set whether audio playback should honor the iOS silent switch.

    When True (default), audio is muted when the silent switch is on.
    When False, audio plays regardless of the silent switch position.
    """
    lib = _init_lib()
    if not lib or lib is False:
        return
    try:
        lib.sound_set_honors_silent_switch(bool(flag))
    except Exception:
        pass


def controller_status():
    """Return counts for resources owned by the current MiniApp run."""
    lib = _init_lib()
    if not lib or lib is False:
        raise SoundError('Native sound bridge is unavailable.', code='unavailable')
    raw = lib.sound_controller_status_json()
    if not raw:
        raise SoundError('Unable to read native sound controller state.', code='unavailable')
    return dict(json.loads(raw.decode('utf-8')))


def play_effect_async(
    name, volume=1.0, pitch=1.0, pan=0.0, looping=False,
    *, budget=None,
):
    """Create an effect behind a cancellable owner-scoped operation."""
    created = {'handle': None}

    def worker(report):
        handle = play_effect(
            name, volume=volume, pitch=pitch, pan=pan, looping=looping
        )
        if handle is None:
            raise SoundError('Unable to create the sound effect.', code='load_failed')
        created['handle'] = handle
        if report.is_cancelled():
            stop_effect(handle)
            raise SoundError('Sound effect creation was cancelled.', code='cancelled')
        return {'effect_id': handle._id}

    return submit(
        'sound', 'play_effect', worker,
        cancel=lambda: stop_effect(created.get('handle')),
        budget=constrained_budget(
            budget, timeout_seconds=15, max_bytes=16 * 1024,
            max_concurrent=8,
        ),
    )


class Player:
    """Audio player for longer audio files (music, podcasts, etc.).

    Pythonista-compatible API with full playback control including
    volume, rate (pitch), current_time, duration, and looping.

    Usage:
        p = sound.Player('music.mp3')
        p.number_of_loops = -1  # loop forever
        p.play()
        ...
        p.pause()
        p.stop()
    """

    def __init__(self, file_path: str = ''):
        self._player_id = None
        self._file_path = file_path
        self._number_of_loops = 0
        if file_path:
            self._create(file_path)

    def _create(self, file_path: str):
        file_path = _authorized_sound_source(file_path)
        self._file_path = file_path
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            result = lib.sound_player_create(file_path.encode('utf-8'))
            if result:
                self._player_id = result.decode('utf-8')
        except Exception:
            pass

    def play(self) -> None:
        """Start or resume playback."""
        if self._player_id is None and self._file_path:
            self._create(self._file_path)
        if self._player_id is None:
            return
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            if self._number_of_loops != 0:
                lib.sound_player_set_loops(
                    self._player_id.encode('utf-8'),
                    int(self._number_of_loops),
                )
            lib.sound_player_play(self._player_id.encode('utf-8'))
        except Exception:
            pass

    def pause(self) -> None:
        """Pause playback (can be resumed with play())."""
        if self._player_id is None:
            return
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            lib.sound_player_pause(self._player_id.encode('utf-8'))
        except Exception:
            pass

    def stop(self) -> None:
        """Stop playback and reset to the beginning."""
        if self._player_id is None:
            return
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            lib.sound_player_stop(self._player_id.encode('utf-8'))
        except Exception:
            pass

    @property
    def playing(self) -> bool:
        """Whether audio is currently playing."""
        if self._player_id is None:
            return False
        lib = _init_lib()
        if not lib or lib is False:
            return False
        try:
            return bool(lib.sound_player_is_playing(self._player_id.encode('utf-8')))
        except Exception:
            return False

    @property
    def duration(self) -> float:
        """Total duration in seconds (read-only)."""
        if self._player_id is None:
            return 0.0
        lib = _init_lib()
        if not lib or lib is False:
            return 0.0
        try:
            return float(lib.sound_player_get_duration(self._player_id.encode('utf-8')))
        except Exception:
            return 0.0

    @property
    def current_time(self) -> float:
        """Current playback position in seconds."""
        if self._player_id is None:
            return 0.0
        lib = _init_lib()
        if not lib or lib is False:
            return 0.0
        try:
            return float(lib.sound_player_get_current_time(self._player_id.encode('utf-8')))
        except Exception:
            return 0.0

    @current_time.setter
    def current_time(self, value: float):
        if self._player_id is None:
            return
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            lib.sound_player_set_current_time(
                self._player_id.encode('utf-8'), float(value))
        except Exception:
            pass

    @property
    def volume(self) -> float:
        """Playback volume (0.0 to 1.0)."""
        if self._player_id is None:
            return 1.0
        lib = _init_lib()
        if not lib or lib is False:
            return 1.0
        try:
            return float(lib.sound_player_get_volume(self._player_id.encode('utf-8')))
        except Exception:
            return 1.0

    @volume.setter
    def volume(self, value: float):
        if self._player_id is None:
            return
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            lib.sound_player_set_volume(
                self._player_id.encode('utf-8'), float(max(0, min(value, 1))))
        except Exception:
            pass

    @property
    def rate(self) -> float:
        """Playback rate (0.5 to 2.0; 1.0 = normal speed)."""
        if self._player_id is None:
            return 1.0
        lib = _init_lib()
        if not lib or lib is False:
            return 1.0
        try:
            return float(lib.sound_player_get_rate(self._player_id.encode('utf-8')))
        except Exception:
            return 1.0

    @rate.setter
    def rate(self, value: float):
        if self._player_id is None:
            return
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            lib.sound_player_set_rate(
                self._player_id.encode('utf-8'), float(max(0.5, min(value, 2.0))))
        except Exception:
            pass

    @property
    def number_of_loops(self) -> int:
        """Number of times to loop. 0 = no loop, -1 = infinite, N = loop N times."""
        return self._number_of_loops

    @number_of_loops.setter
    def number_of_loops(self, value: int):
        self._number_of_loops = int(value)
        if self._player_id is None:
            return
        lib = _init_lib()
        if not lib or lib is False:
            return
        try:
            lib.sound_player_set_loops(
                self._player_id.encode('utf-8'), int(value))
        except Exception:
            pass

    @property
    def file_path(self) -> str:
        return self._file_path

    def __del__(self):
        if self._player_id is not None:
            lib = _init_lib()
            if lib and lib is not False:
                try:
                    lib.sound_player_destroy(self._player_id.encode('utf-8'))
                except Exception:
                    pass


class MIDIPlayer:
    """Owner-scoped native MIDI player backed by ``AVMIDIPlayer``."""

    def __init__(self, file_path: str = '', sound_bank_path: str = ''):
        self.file_path = file_path
        self.sound_bank_path = sound_bank_path
        self._player_id = None
        if file_path:
            self._create(file_path, sound_bank_path)

    def _create(self, file_path, sound_bank_path=''):
        file_path = _authorized_sound_source(file_path)
        bank = _authorized_sound_source(sound_bank_path) if sound_bank_path else None
        lib = _init_lib()
        if not lib or lib is False:
            raise SoundError('Native sound bridge is unavailable.', code='unavailable')
        raw = lib.sound_midi_create(
            file_path.encode('utf-8'),
            bank.encode('utf-8') if bank else None,
        )
        if not raw:
            raise SoundError(
                'Unable to load the MIDI file or sound bank.', code='load_failed'
            )
        self.file_path = file_path
        self.sound_bank_path = bank or ''
        self._player_id = raw.decode('utf-8')

    def _call(self, name, *values):
        if self._player_id is None:
            raise SoundError('MIDIPlayer has no loaded file.', code='not_loaded')
        lib = _init_lib()
        if not lib or lib is False:
            raise SoundError('Native sound bridge is unavailable.', code='unavailable')
        return getattr(lib, name)(self._player_id.encode('utf-8'), *values)

    def play(self) -> None:
        self._call('sound_midi_play')

    def stop(self) -> None:
        self._call('sound_midi_stop')

    def pause(self) -> None:
        self._call('sound_midi_pause')

    @property
    def playing(self) -> bool:
        return bool(self._call('sound_midi_is_playing')) if self._player_id else False

    @property
    def duration(self) -> float:
        return float(self._call('sound_midi_get_duration')) if self._player_id else 0.0

    @property
    def current_time(self) -> float:
        return float(self._call('sound_midi_get_current_time')) if self._player_id else 0.0

    @current_time.setter
    def current_time(self, value):
        value = _finite(value, 'current_time', 0.0, 31_536_000.0)
        self._call('sound_midi_set_current_time', value)

    @property
    def rate(self) -> float:
        return float(self._call('sound_midi_get_rate')) if self._player_id else 1.0

    @rate.setter
    def rate(self, value):
        value = _finite(value, 'rate', 0.25, 4.0)
        self._call('sound_midi_set_rate', value)

    def close(self):
        if self._player_id is not None:
            self._call('sound_midi_destroy')
            self._player_id = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
