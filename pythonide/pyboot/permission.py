"""
permission — Unified permission management.

Usage::

    import permission

    result = permission.status('location')
    print(result)  # {'success': True, 'module': 'location', 'status': 'authorized', ...}

    result = permission.request('location')
    print(result)  # {'success': True, 'module': 'location', 'action': 'requested'}

    all_perms = permission.status_all()  # dict with all module statuses

Supported modules: camera, microphone, photos, location, location_always,
contacts, calendar, reminders, notifications, speech, motion, bluetooth
"""

import ctypes
import json
from native_bridge_string import configure_owned_results

__all__ = ['status', 'request', 'status_all', 'MODULES']

MODULES = [
    'camera', 'microphone', 'photos', 'location', 'location_always',
    'contacts', 'calendar', 'reminders', 'notifications',
    'speech', 'motion', 'bluetooth',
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
            'permission_status',
            'permission_request',
            'permission_status_all',
        )
        _lib.permission_status.argtypes = [ctypes.c_char_p]
        _lib.permission_request.argtypes = [ctypes.c_char_p]
        _lib.permission_status_all.argtypes = []
        return _lib
    except Exception as e:
        print(f"[permission] bridge init failed: {e}")
        return None


def _as_dict(raw_bytes, fallback_error="no_response"):
    """Decode a BridgeResponse into a Python dict."""
    if not raw_bytes:
        return {"error": fallback_error}
    try:
        return json.loads(raw_bytes.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"error": "decode_failed", "raw": raw_bytes.decode('utf-8', errors='replace')}


def status(module):
    """Check permission status for a module.

    Returns a dict, e.g. ``{'success': True, 'module': 'camera', 'status': 'authorized', ...}``.
    """
    if str(module).strip().lower() in {'health', 'healthkit'}:
        return {'success': False, 'module': 'health', 'status': 'unavailable',
                'authorized': False, 'error': 'feature_removed'}
    lib = _init_lib()
    if not lib:
        return {"error": "bridge_unavailable"}
    return _as_dict(lib.permission_status(module.encode('utf-8')))


def request(module):
    """Request permission. Blocks until user responds.

    Returns a dict, e.g. ``{'success': True, 'module': 'location', 'action': 'requested'}``.
    """
    if str(module).strip().lower() in {'health', 'healthkit'}:
        return {'success': False, 'module': 'health', 'status': 'unavailable',
                'authorized': False, 'error': 'feature_removed'}
    lib = _init_lib()
    if not lib:
        return {"error": "bridge_unavailable"}
    return _as_dict(lib.permission_request(module.encode('utf-8')))


def status_all():
    """Get all permission statuses as a dict."""
    lib = _init_lib()
    if not lib:
        return {}
    return _as_dict(lib.permission_status_all(), fallback_error="no_data")
