"""
location — GPS positioning, geocoding, and compass.

Usage::

    import location

    location.request_access()
    location.start_updates()

    loc = location.get_location()
    if loc:
        print(f"Lat: {loc['latitude']}, Lon: {loc['longitude']}")

    location.stop_updates()

地理编码 ``reverse_geocode`` / ``geocode`` 在原生层**禁止从系统主线程**同步调用（否则会与
``CLGeocoder`` 回调死锁）。若在 UI 回调里调用，请使用 ``asyncio.to_thread(...)`` 或工作线程。
主线程调用时桥接会返回 ``{"success": false, "error": "...", "code": -100}``。
"""

import ctypes
import json
from miniapp_security import require
from native_bridge_string import configure_owned_results

__all__ = [
    'authorization_status', 'is_authorized', 'request_access',
    'start_updates', 'stop_updates', 'get_location',
    'start_heading', 'stop_heading', 'get_heading',
    'reverse_geocode', 'geocode',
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
            'location_authorization_status',
            'location_reverse_geocode',
            'location_geocode',
        )
        _lib.location_authorization_status.argtypes = []

        _lib.location_is_authorized.restype = ctypes.c_bool
        _lib.location_is_authorized.argtypes = []

        _lib.location_request_access.restype = ctypes.c_bool
        _lib.location_request_access.argtypes = []

        _lib.location_start_updates.restype = None
        _lib.location_start_updates.argtypes = []

        _lib.location_stop_updates.restype = None
        _lib.location_stop_updates.argtypes = []

        _lib.location_get_location.restype = ctypes.c_bool
        _lib.location_get_location.argtypes = [
            ctypes.POINTER(ctypes.c_double),  # lat
            ctypes.POINTER(ctypes.c_double),  # lon
            ctypes.POINTER(ctypes.c_double),  # alt
            ctypes.POINTER(ctypes.c_double),  # accuracy
            ctypes.POINTER(ctypes.c_double),  # timestamp
        ]

        _lib.location_get_heading.restype = ctypes.c_bool
        _lib.location_get_heading.argtypes = [
            ctypes.POINTER(ctypes.c_double),  # magnetic
            ctypes.POINTER(ctypes.c_double),  # true heading
            ctypes.POINTER(ctypes.c_double),  # accuracy
        ]

        _lib.location_start_heading.restype = None
        _lib.location_start_heading.argtypes = []

        _lib.location_stop_heading.restype = None
        _lib.location_stop_heading.argtypes = []

        _lib.location_reverse_geocode.argtypes = [ctypes.c_double, ctypes.c_double]

        _lib.location_geocode.argtypes = [ctypes.c_char_p]

        return _lib
    except Exception as e:
        print(f"[location] bridge init failed: {e}")
        return None


def authorization_status():
    """Return authorization status string."""
    lib = _init_lib()
    if not lib:
        return 'unknown'
    result = lib.location_authorization_status()
    return result.decode('utf-8') if result else 'unknown'


def is_authorized():
    """Return True if location access has been granted."""
    lib = _init_lib()
    return bool(lib.location_is_authorized()) if lib else False


def request_access():
    """Request location access from the user. Returns True when authorized."""
    lib = _init_lib()
    if not lib:
        return False
    return bool(lib.location_request_access())


def start_updates():
    """Start receiving location updates."""
    lib = _init_lib()
    if lib:
        lib.location_start_updates()


def stop_updates():
    """Stop receiving location updates."""
    lib = _init_lib()
    if lib:
        lib.location_stop_updates()


def get_location():
    """Return current location as a dict, or None.

    Returns dict with keys: latitude, longitude, altitude, accuracy, timestamp
    """
    lib = _init_lib()
    if not lib:
        return None
    lat = ctypes.c_double()
    lon = ctypes.c_double()
    alt = ctypes.c_double()
    acc = ctypes.c_double()
    ts = ctypes.c_double()
    ok = lib.location_get_location(
        ctypes.byref(lat), ctypes.byref(lon), ctypes.byref(alt),
        ctypes.byref(acc), ctypes.byref(ts))
    if not ok:
        return None
    return {
        'latitude': lat.value,
        'longitude': lon.value,
        'altitude': alt.value,
        'accuracy': acc.value,
        'timestamp': ts.value,
    }


def start_heading():
    """Start receiving heading (compass) updates."""
    lib = _init_lib()
    if lib:
        lib.location_start_heading()


def stop_heading():
    """Stop receiving heading updates."""
    lib = _init_lib()
    if lib:
        lib.location_stop_heading()


def get_heading():
    """Return current heading as a dict, or None.

    Returns dict with keys: magnetic, true_heading, accuracy
    """
    lib = _init_lib()
    if not lib:
        return None
    mag = ctypes.c_double()
    true_h = ctypes.c_double()
    acc = ctypes.c_double()
    ok = lib.location_get_heading(
        ctypes.byref(mag), ctypes.byref(true_h), ctypes.byref(acc))
    if not ok:
        return None
    return {
        'magnetic': mag.value,
        'true_heading': true_h.value,
        'accuracy': acc.value,
    }


def reverse_geocode(latitude, longitude):
    """Convert coordinates to address. Returns a dict.

    Do not call synchronously from the app's main thread; use a worker thread or
    ``asyncio.to_thread`` to avoid CLGeocoder deadlock (native error code -100).
    """
    require('network', operation='reverse geocode coordinates')
    lib = _init_lib()
    if not lib:
        return {}
    result = lib.location_reverse_geocode(float(latitude), float(longitude))
    if result:
        raw = result.decode('utf-8')
        try:
            return json.loads(raw)
        except Exception:
            return {"error": "json_decode_failed", "raw": raw}
    return {}


def geocode(address):
    """Convert address to coordinates. Returns a dict.

    Do not call synchronously from the app's main thread; use a worker thread or
    ``asyncio.to_thread`` (native error code -100).
    """
    require('network', operation='geocode an address')
    lib = _init_lib()
    if not lib:
        return {}
    result = lib.location_geocode(address.encode('utf-8'))
    if result:
        raw = result.decode('utf-8')
        try:
            return json.loads(raw)
        except Exception:
            return {"error": "json_decode_failed", "raw": raw}
    return {}
