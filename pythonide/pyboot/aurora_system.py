# Copyright 2026 PythonIDE Contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

"""
aurora_system — Python bindings for Aurora native capability bridges.

Provides Pythonic access to:
  * Camera capture (``camera.capture()`` → file path callback)
  * Device sensor streaming (Gyro + Accelerometer at up to 60 Hz)
  * Keyboard height and interface-style change monitoring

All heavy lifting runs in Swift via ``@_cdecl`` exports; Python receives
results through the Aurora shared buffer (zero serialisation overhead).
"""

from __future__ import annotations

import ctypes
import sys
import threading
from typing import Callable

import aurora

__all__ = [
    "camera_setup", "camera_capture", "camera_teardown",
    "photos_pick", "on_photos_picked",
    "sensor_start", "sensor_stop",
    "audio_start", "audio_stop",
    "system_state_setup", "system_state_teardown",
    "on_camera_result", "on_keyboard_height", "on_style_change",
]

_lib = None


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        _lib.aurora_camera_setup.argtypes = [ctypes.c_int32]
        _lib.aurora_camera_setup.restype = ctypes.c_bool

        _lib.aurora_camera_capture.argtypes = [ctypes.c_uint32]
        _lib.aurora_camera_capture.restype = None

        _lib.aurora_camera_teardown.argtypes = []
        _lib.aurora_camera_teardown.restype = None

        _lib.aurora_sensor_start.argtypes = [ctypes.c_double]
        _lib.aurora_sensor_start.restype = None

        _lib.aurora_sensor_stop.argtypes = []
        _lib.aurora_sensor_stop.restype = None

        _lib.aurora_system_state_setup.argtypes = []
        _lib.aurora_system_state_setup.restype = None

        _lib.aurora_system_state_teardown.argtypes = []
        _lib.aurora_system_state_teardown.restype = None

        _lib.aurora_photos_picker_present.argtypes = [
            ctypes.c_uint32, ctypes.c_int32, ctypes.c_char_p,
        ]
        _lib.aurora_photos_picker_present.restype = None

        _lib.aurora_audio_start.argtypes = [ctypes.c_uint32]
        _lib.aurora_audio_start.restype = None

        _lib.aurora_audio_stop.argtypes = []
        _lib.aurora_audio_stop.restype = None

        return _lib
    except Exception as e:
        print(f"[aurora_system] bridge init failed: {e}", file=sys.stderr)
        _lib = None
        return None


# ── Thread safety ───────────────────────────────────────────────────

_callback_lock = threading.Lock()

# ── Camera ──────────────────────────────────────────────────────────

_camera_callback: Callable[[str], None] | None = None
_camera_handle: int = 0


def camera_setup(position: str = "back") -> bool:
    """Initialise the camera capture session.

    :param position: ``"back"`` (default) or ``"front"``.
    :return: True on success.
    """
    lib = _init_lib()
    if not lib:
        return False
    pos = 1 if position == "front" else 0
    return lib.aurora_camera_setup(pos)


def camera_capture(callback: Callable[[str], None] | None = None) -> bool:
    """Trigger a photo capture.

    When the photo is saved, the registered callback receives the local
    file path as a string argument.  If *callback* is None, the result
    is silently discarded.
    """
    global _camera_callback, _camera_handle
    lib = _init_lib()
    if not lib:
        return False

    with _callback_lock:
        _camera_callback = callback
        _camera_handle = aurora.register_node("aurora.camera.result")
    lib.aurora_camera_capture(_camera_handle)
    return True


def camera_teardown():
    """Stop the camera and release resources."""
    lib = _init_lib()
    if lib:
        lib.aurora_camera_teardown()


def on_camera_result(callback: Callable[[str], None]):
    """Decorator / setter for the camera-result callback."""
    global _camera_callback
    with _callback_lock:
        _camera_callback = callback
    return callback


# ── Sensors ─────────────────────────────────────────────────────────

_sensor_callback: Callable[[dict], None] | None = None


def sensor_start(hz: float = 60.0):
    """Start streaming gyro + accelerometer data at *hz* Hz.

    Data is pushed directly into the Aurora shared buffer by Swift.
    To consume it from Python, register sensor handles and poll them
    or use the ``on_sensor_data`` callback.
    """
    lib = _init_lib()
    if not lib:
        return
    lib.aurora_sensor_start(hz)


def sensor_stop():
    """Stop sensor streaming."""
    lib = _init_lib()
    if lib:
        lib.aurora_sensor_stop()


# ── System State (keyboard + appearance) ────────────────────────────

_keyboard_callback: Callable[[float], None] | None = None
_style_callback: Callable[[str], None] | None = None


def system_state_setup():
    """Begin monitoring keyboard height and interface style."""
    lib = _init_lib()
    if lib:
        lib.aurora_system_state_setup()


def system_state_teardown():
    """Stop monitoring system state."""
    lib = _init_lib()
    if lib:
        lib.aurora_system_state_teardown()


def on_keyboard_height(callback: Callable[[float], None]):
    """Register a callback for keyboard height changes."""
    global _keyboard_callback
    with _callback_lock:
        _keyboard_callback = callback
    return callback


def on_style_change(callback: Callable[[str], None]):
    """Register a callback for interface-style (dark/light) changes."""
    global _style_callback
    with _callback_lock:
        _style_callback = callback
    return callback


# ── Audio (Beast Mode Mic → Aurora) ─────────────────────────────────

def audio_start(handle_base: int = 0x80000) -> bool:
    """Start mic capture and push 512-band RMS to Aurora at 60 Hz.

    Swift's ``AuroraAudioBridge`` registers handles starting at
    *handle_base*.  Bind an ``AuroraAudioGroup`` with the same base to
    read the samples on the Python side.

    :param handle_base: First Aurora handle ID for the 512 bands.
    """
    lib = _init_lib()
    if not lib:
        return False
    lib.aurora_audio_start(handle_base)
    return True


def audio_stop() -> bool:
    """Stop mic capture and release audio resources."""
    lib = _init_lib()
    if not lib:
        return False
    lib.aurora_audio_stop()
    return True


# ── Photos Picker ───────────────────────────────────────────────────

_photos_callback: Callable[[list[str]], None] | None = None


def photos_pick(
    callback: Callable[[list[str]], None] | None = None,
    limit: int = 1,
    filter: str = "images",
) -> bool:
    """Present the system Photos picker.

    When the user completes selection, *callback* receives a list of
    local file-path strings for the picked media.  The PHPickerResult
    processing (copy to temp dir) runs asynchronously in Swift; Python
    gets the callback once all files are ready.

    :param callback: Function receiving ``list[str]`` of file paths.
    :param limit: Maximum selection count (0 = unlimited).
    :param filter: ``"images"``, ``"videos"``, or ``"all"``.
    :return: True if the picker was presented.

    Usage::

        def handle(paths):
            for p in paths:
                print(f"Picked: {p}")

        aurora_system.photos_pick(callback=handle, limit=5)

    Or with the decorator::

        @aurora_system.on_photos_picked
        def handle(paths):
            for p in paths:
                print(p)

        aurora_system.photos_pick(limit=3)
    """
    global _photos_callback
    lib = _init_lib()
    if not lib:
        return False

    with _callback_lock:
        if callback is not None:
            _photos_callback = callback

    handle = aurora.register_node("aurora.photos.result")
    lib.aurora_photos_picker_present(
        handle, limit, filter.encode("utf-8")
    )
    return True


def on_photos_picked(callback: Callable[[list[str]], None]):
    """Decorator / setter for the photos-picked callback."""
    global _photos_callback
    with _callback_lock:
        _photos_callback = callback
    return callback
