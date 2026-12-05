"""
biometric — Face ID / Touch ID authentication.

Usage::

    import biometric

    if biometric.is_available():
        result = biometric.authenticate('Please verify your identity')
        if result.get('success'):
            print('Authenticated!')
        else:
            print('Failed:', result.get('error'))
"""

import ctypes
import json
from native_bridge_string import configure_owned_results

__all__ = [
    'biometric_type', 'is_available',
    'authenticate', 'authenticate_with_passcode',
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
            'biometric_type',
            'biometric_authenticate',
            'biometric_authenticate_with_passcode',
        )
        _lib.biometric_type.argtypes = []

        _lib.biometric_is_available.restype = ctypes.c_bool
        _lib.biometric_is_available.argtypes = []

        _lib.biometric_authenticate.argtypes = [ctypes.c_char_p]

        _lib.biometric_authenticate_with_passcode.argtypes = [ctypes.c_char_p]

        return _lib
    except Exception as e:
        print(f"[biometric] bridge init failed: {e}")
        return None


def biometric_type():
    """Return the available biometric type: 'face_id', 'touch_id', or 'none'."""
    lib = _init_lib()
    if not lib:
        return 'none'
    r = lib.biometric_type()
    return r.decode('utf-8') if r else 'none'


def is_available():
    """Return True if biometric authentication is available."""
    lib = _init_lib()
    return bool(lib.biometric_is_available()) if lib else False


def _as_dict(raw_bytes, fallback_error="no_response"):
    """Decode a BridgeResponse into a Python dict."""
    if not raw_bytes:
        return {"error": fallback_error}
    try:
        return json.loads(raw_bytes.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"error": "decode_failed", "raw": raw_bytes.decode('utf-8', errors='replace')}


def authenticate(reason='Authentication required'):
    """Authenticate with Face ID / Touch ID.

    Returns a dict, e.g. ``{'success': True}`` or ``{'error': 'User canceled'}``.
    """
    lib = _init_lib()
    if not lib:
        return {"error": "bridge_unavailable"}
    return _as_dict(lib.biometric_authenticate(reason.encode('utf-8')))


def authenticate_with_passcode(reason='Authentication required'):
    """Authenticate with biometric or device passcode fallback.

    Returns a dict, e.g. ``{'success': True}`` or ``{'error': 'User canceled'}``.
    """
    lib = _init_lib()
    if not lib:
        return {"error": "bridge_unavailable"}
    return _as_dict(lib.biometric_authenticate_with_passcode(reason.encode('utf-8')))
