"""
notification — Local notification scheduling.

Usage::

    import notification

    perm = notification.request_permission()
    if perm.get('granted'):
        result = notification.schedule('reminder', 'Hello', 'Time to code!', delay=5)
        print(result)  # {'success': True}
    elif 'error' in perm:
        print('Bridge unavailable:', perm['error'])
"""

import ctypes
import json
from native_bridge_string import configure_owned_results

__all__ = [
    'request_permission', 'authorization_status',
    'schedule', 'schedule_at_date',
    'remove_pending', 'remove_all_pending',
    'pending_count', 'pending_identifiers', 'set_badge',
]

_lib = None


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        configure_owned_results(
            _lib,
            'notification_request_permission',
            'notification_authorization_status',
            'notification_schedule',
            'notification_schedule_at_date',
            'notification_pending_identifiers',
        )
        _lib.notification_request_permission.argtypes = []

        _lib.notification_authorization_status.argtypes = []

        _lib.notification_schedule.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_double, ctypes.c_bool, ctypes.c_int32,
        ]

        _lib.notification_schedule_at_date.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
            ctypes.c_int32, ctypes.c_int32,
            ctypes.c_bool, ctypes.c_int32, ctypes.c_bool,
        ]

        _lib.notification_remove_pending.restype = None
        _lib.notification_remove_pending.argtypes = [ctypes.c_char_p]

        _lib.notification_remove_all_pending.restype = None
        _lib.notification_remove_all_pending.argtypes = []

        _lib.notification_pending_count.restype = ctypes.c_int32
        _lib.notification_pending_count.argtypes = []

        _lib.notification_pending_identifiers.argtypes = []

        _lib.notification_set_badge.restype = None
        _lib.notification_set_badge.argtypes = [ctypes.c_int32]

        return _lib
    except Exception as e:
        print(f"[notification] bridge init failed: {e}")
        return None


def _as_dict(raw_bytes, fallback_error="no_response"):
    """Decode a bridge response into a Python dict."""
    if not raw_bytes:
        return {"error": fallback_error}
    try:
        return json.loads(raw_bytes.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"error": "decode_failed", "raw": raw_bytes.decode('utf-8', errors='replace')}


def request_permission():
    """Request notification permission.

    Returns a dict, e.g. ``{'granted': True}`` or ``{'error': 'bridge_unavailable'}``.
    """
    lib = _init_lib()
    if not lib:
        return {"error": "bridge_unavailable"}
    return _as_dict(lib.notification_request_permission())


def authorization_status():
    """Return current authorization status string."""
    lib = _init_lib()
    if not lib:
        return 'unknown'
    r = lib.notification_authorization_status()
    if not r:
        return 'unknown'
    return r.decode('utf-8')


def schedule(identifier, title, body, delay=5.0, sound=True, badge=0):
    """Schedule a local notification after ``delay`` seconds.

    Returns a dict, e.g. ``{'success': True}`` or ``{'error': '...'}``.
    """
    lib = _init_lib()
    if not lib:
        return {"error": "bridge_unavailable"}
    r = lib.notification_schedule(
        identifier.encode('utf-8'),
        title.encode('utf-8'),
        body.encode('utf-8'),
        float(delay), bool(sound), int(badge))
    return _as_dict(r)


def schedule_at_date(identifier, title, body,
                     year, month, day, *, hour=0, minute=0,
                     sound=True, badge=0, repeats=False):
    """Schedule a notification at a specific date/time.

    Returns a dict, e.g. ``{'success': True}`` or ``{'error': '...'}``.
    """
    lib = _init_lib()
    if not lib:
        return {"error": "bridge_unavailable"}
    r = lib.notification_schedule_at_date(
        identifier.encode('utf-8'),
        title.encode('utf-8'),
        body.encode('utf-8'),
        int(year), int(month), int(day),
        int(hour), int(minute),
        bool(sound), int(badge), bool(repeats))
    return _as_dict(r)


def remove_pending(identifier):
    """Remove a pending notification by identifier."""
    lib = _init_lib()
    if lib:
        lib.notification_remove_pending(identifier.encode('utf-8'))


def remove_all_pending():
    """Remove all pending notifications."""
    lib = _init_lib()
    if lib:
        lib.notification_remove_all_pending()


def pending_count():
    """Return number of pending notifications."""
    lib = _init_lib()
    return int(lib.notification_pending_count()) if lib else 0


def pending_identifiers():
    """Return list of pending notification identifiers."""
    lib = _init_lib()
    if not lib:
        return []
    r = lib.notification_pending_identifiers()
    if r:
        raw = r.decode('utf-8')
        try:
            return json.loads(raw)
        except Exception:
            return [raw] if raw else []
    return []


def set_badge(number):
    """Set the app badge number."""
    lib = _init_lib()
    if lib:
        lib.notification_set_badge(int(number))
