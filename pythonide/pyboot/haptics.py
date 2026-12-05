"""
haptics — iOS haptic feedback (UIKit generators + CoreHaptics).

Usage::

    import haptics

    haptics.impact('medium')
    haptics.notification('success')
    haptics.selection()

    # CoreHaptics custom pattern
    haptics.play([
        {'type': 'transient', 'time': 0.0, 'intensity': 1.0, 'sharpness': 0.5},
        {'type': 'continuous', 'time': 0.1, 'duration': 0.3, 'intensity': 0.7, 'sharpness': 0.3},
    ])
"""

import ctypes
import json

__all__ = [
    'impact', 'notification', 'selection',
    'success', 'warning', 'error', 'light', 'medium', 'heavy',
    'is_supported', 'play', 'stop',
]

_lib = None

def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.haptics_impact.restype = None
        _lib.haptics_impact.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.haptics_notification.restype = None
        _lib.haptics_notification.argtypes = [ctypes.c_char_p]
        _lib.haptics_selection.restype = None
        _lib.haptics_selection.argtypes = []
        _lib.haptics_is_supported.restype = ctypes.c_bool
        _lib.haptics_is_supported.argtypes = []
        _lib.haptics_play_pattern.restype = ctypes.c_bool
        _lib.haptics_play_pattern.argtypes = [ctypes.c_char_p]
        _lib.haptics_stop.restype = None
        _lib.haptics_stop.argtypes = []
        return _lib
    except Exception as e:
        print(f"[haptics] bridge init failed: {e}")
        return None

def impact(style='medium', intensity=1.0):
    """Trigger impact feedback. style: 'light'/'medium'/'heavy'/'soft'/'rigid'."""
    lib = _init_lib()
    if lib:
        lib.haptics_impact(style.encode('utf-8'), float(intensity))

def notification(type='success'):
    """Trigger notification feedback. type: 'success'/'warning'/'error'."""
    lib = _init_lib()
    if lib:
        lib.haptics_notification(type.encode('utf-8'))

def selection():
    """Trigger selection change feedback (subtle tick)."""
    lib = _init_lib()
    if lib:
        lib.haptics_selection()

def success():
    """Trigger success notification feedback."""
    notification('success')

def warning():
    """Trigger warning notification feedback."""
    notification('warning')

def error():
    """Trigger error notification feedback."""
    notification('error')

def light():
    """Trigger a light impact feedback."""
    impact('light')

def medium():
    """Trigger a medium impact feedback."""
    impact('medium')

def heavy():
    """Trigger a heavy impact feedback."""
    impact('heavy')

def is_supported():
    """Check if CoreHaptics is supported on this device."""
    lib = _init_lib()
    return bool(lib.haptics_is_supported()) if lib else False

def play(events):
    """Play a CoreHaptics pattern. events: list of dicts with keys:
    type ('transient'/'continuous'), time, duration, intensity, sharpness."""
    lib = _init_lib()
    if not lib:
        return False
    data = json.dumps(events).encode('utf-8')
    return bool(lib.haptics_play_pattern(data))

def stop():
    """Stop the CoreHaptics engine."""
    lib = _init_lib()
    if lib:
        lib.haptics_stop()
