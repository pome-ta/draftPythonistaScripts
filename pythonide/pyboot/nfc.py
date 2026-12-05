"""
nfc — NFC tag reading and writing (NDEF format).

Usage::

    import nfc

    if nfc.is_available():
        tag = nfc.scan()
        print(tag)
"""

import ctypes
import json
from appui_operations import AppUIError
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation
from native_bridge_string import configure_owned_results

__all__ = [
    'is_available', 'status', 'scan', 'scan_async', 'write', 'write_async',
    'cancel',
]

_lib = None


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.nfc_is_available.restype = ctypes.c_bool
        _lib.nfc_is_available.argtypes = []
        configure_owned_results(_lib, 'nfc_scan', 'nfc_write_result_json')
        _lib.nfc_scan.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.nfc_write.restype = ctypes.c_bool
        _lib.nfc_write.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.nfc_write_result_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.nfc_cancel.restype = ctypes.c_bool
        _lib.nfc_cancel.argtypes = []
    except Exception:
        _lib = None
    return _lib


def _enc(s):
    return s.encode('utf-8') if isinstance(s, str) else s


def is_available():
    """Check if NFC reading is available on this device."""
    lib = _init_lib()
    if lib is None:
        return False
    return bool(lib.nfc_is_available())


def status():
    """Return an explicit NFC availability state; Core NFC has no preflight grant."""
    return 'available' if is_available() else 'unavailable'


def _result(raw, operation):
    if not raw:
        raise AppUIError(
            'native_module.nfc', 'empty_response',
            f'The NFC {operation} bridge returned no response.',
            recoverable=True,
        )
    try:
        value = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppUIError(
            'native_module.nfc', 'invalid_response',
            f'The NFC {operation} bridge returned invalid JSON.',
        ) from exc
    if not isinstance(value, dict):
        raise AppUIError(
            'native_module.nfc', 'invalid_response',
            f'The NFC {operation} response must be an object.',
        )
    if not value.get('success', False):
        code = str(value.get('error_code') or value.get('code') or f'{operation}_failed')
        raise AppUIError(
            'native_module.nfc', code,
            str(value.get('error') or f'The NFC {operation} failed.'),
            recoverable=code in {
                'busy', 'cancelled', 'session_invalidated', 'timed_out',
                'connection_failed', 'status_failed', 'write_failed',
            },
        )
    return value


def _scan_result(message, timeout):
    lib = _init_lib()
    if lib is None:
        raise AppUIError(
            'native_module.nfc', 'bridge_unavailable',
            'The NFC bridge is unavailable.',
        )
    return _result(lib.nfc_scan(_enc(message), float(timeout)), 'scan')


def scan(message="Hold your iPhone near an NFC tag", timeout=30.0):
    """Start an NFC scan session. Returns dict with 'records' list or None on error."""
    try:
        result = _scan_result(message, timeout)
    except AppUIError:
        return None
    return {"records": result.get("records", [])}


def write(records, message="Hold your iPhone near an NFC tag to write"):
    """Write NDEF records to an NFC tag.

    Args:
        records: list of dicts with 'type' and 'payload' keys.
                 type can be 'text' or 'uri'.
        message: alert message shown during write.

    Returns:
        True if write succeeded.
    """
    lib = _init_lib()
    if lib is None:
        raise RuntimeError("NFC bridge not available")
    records_json = json.dumps(records)
    return bool(lib.nfc_write(_enc(records_json), _enc(message)))


def _write_result(records, message):
    lib = _init_lib()
    if lib is None:
        raise AppUIError(
            'native_module.nfc', 'bridge_unavailable',
            'The NFC bridge is unavailable.',
        )
    try:
        records_json = json.dumps(records, ensure_ascii=False, separators=(',', ':'))
    except (TypeError, ValueError) as exc:
        raise AppUIError(
            'native_module.nfc', 'invalid_records',
            'NFC records must be JSON-serializable dictionaries.',
        ) from exc
    return _result(
        lib.nfc_write_result_json(_enc(records_json), _enc(message)),
        'write',
    )


def cancel():
    """Invalidate the current owner's NFC session."""
    lib = _init_lib()
    return bool(lib and lib.nfc_cancel())


def scan_async(
    message="Hold your iPhone near an NFC tag", timeout=30.0, *, budget=None
):
    duration = float(timeout)
    if duration <= 0 or duration > 120:
        raise ValueError('timeout must be between 0 and 120 seconds')
    def worker(report):
        result = _scan_result(message, duration)
        value = {'records': result.get('records', [])}
        report(value)
        return value

    return _submit_operation(
        'nfc', 'scan', worker, cancel=cancel,
        budget=constrained_budget(
            budget, max_bytes=4 * 1024 * 1024,
            timeout_seconds=min(duration + 5, 125), max_concurrent=1,
        ),
    )


def write_async(
    records, message="Hold your iPhone near an NFC tag to write", *, budget=None
):
    return _submit_operation(
        'nfc', 'write',
        lambda report: bool(_write_result(records, message).get('success')),
        cancel=cancel,
        budget=constrained_budget(
            budget, timeout_seconds=120, max_concurrent=1
        ),
    )
