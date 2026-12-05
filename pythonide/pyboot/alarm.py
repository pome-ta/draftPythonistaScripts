"""alarm — schedule system alarms (AlarmKit, iOS 26+)."""

import ctypes
import json
import uuid

from native_module_runtime import constrained_budget, submit

__all__ = [
    'is_available', 'authorization_status', 'status',
    'request_authorization', 'schedule', 'schedule_alarm',
    'cancel', 'cancel_alarm', 'list_alarms',
    'request_authorization_async', 'schedule_async', 'cancel_async',
    'list_alarms_async', 'AlarmError',
]

_lib = None


class AlarmError(RuntimeError):
    def __init__(self, message, code=None, domain=None):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.alarm_invoke_json.restype = ctypes.c_void_p
        _lib.alarm_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.alarm_free_string.restype = None
        _lib.alarm_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise AlarmError('Native alarm bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.alarm_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise AlarmError('Native alarm bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.alarm_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise AlarmError(
        response.get('error') or 'Alarm operation failed.',
        code=response.get('code'),
        domain=response.get('domain'),
    )


def is_available():
    try:
        result = _invoke('is_available')
    except AlarmError:
        return False
    return bool(result.get('available')) if isinstance(result, dict) else bool(result)


def authorization_status():
    """Return ``not_determined``, ``denied``, ``authorized`` or ``unavailable``."""
    result = _invoke('authorization_status')
    return str(result.get('status', 'unavailable')) if isinstance(result, dict) else str(result)


def status():
    """Return AlarmKit availability, permission and durable owner budget."""
    return dict(_invoke('status') or {})


def request_authorization():
    result = _invoke('request_authorization')
    return bool(result.get('authorized')) if isinstance(result, dict) else bool(result)


def _schedule_payload(
    title, hour, minute, repeats=False, alarm_id=None, idempotency_key=None,
):
    title = str(title).strip()
    if not title or '\x00' in title or len(title.encode('utf-8')) > 256:
        raise ValueError('alarm title must be a bounded non-empty string')
    hour = int(hour)
    minute = int(minute)
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError('hour must be 0...23 and minute must be 0...59')
    payload = {
        'title': title,
        'hour': hour,
        'minute': minute,
        'repeats': bool(repeats),
    }
    if alarm_id is not None:
        payload['alarm_id'] = str(uuid.UUID(str(alarm_id)))
    if idempotency_key is not None:
        key = str(idempotency_key).strip()
        if not key or '\x00' in key or len(key.encode('utf-8')) > 256:
            raise ValueError('idempotency_key must be a bounded non-empty string')
        payload['idempotency_key'] = key
    return payload


def schedule_alarm(
    title, hour, minute, repeats=False, *, alarm_id=None,
    idempotency_key=None,
):
    """Schedule and verify a real system alarm; return its complete receipt."""
    return dict(_invoke('schedule', _schedule_payload(
        title, hour, minute, repeats=repeats,
        alarm_id=alarm_id, idempotency_key=idempotency_key,
    )) or {})


def schedule(title, hour, minute, repeats=False):
    """Schedule an alarm and return its ``alarm_id``."""
    result = schedule_alarm(title, hour, minute, repeats=repeats)
    return result.get('alarm_id') if isinstance(result, dict) else result


def cancel_alarm(alarm_id):
    """Cancel an owned system alarm and return its verified-absence receipt."""
    alarm_id = str(uuid.UUID(str(alarm_id)))
    return dict(_invoke('cancel', {'alarm_id': alarm_id}) or {})


def cancel(alarm_id):
    cancel_alarm(alarm_id)


def list_alarms():
    result = _invoke('list_alarms')
    if isinstance(result, dict):
        return list(result.get('alarms', []))
    return list(result or [])


def request_authorization_async(*, budget=None):
    return submit(
        'alarm', 'request_authorization', request_authorization,
        budget=constrained_budget(
            budget, timeout_seconds=60, max_bytes=16 * 1024,
            max_concurrent=1,
        ),
    )


def schedule_async(
    title, hour, minute, repeats=False, *, alarm_id=None,
    idempotency_key=None, budget=None,
):
    return submit(
        'alarm', 'schedule',
        lambda: schedule_alarm(
            title, hour, minute, repeats=repeats,
            alarm_id=alarm_id, idempotency_key=idempotency_key,
        ),
        budget=constrained_budget(
            budget, timeout_seconds=60, max_bytes=64 * 1024,
            max_concurrent=1,
        ),
    )


def cancel_async(alarm_id, *, budget=None):
    return submit(
        'alarm', 'cancel', lambda: cancel_alarm(alarm_id),
        budget=constrained_budget(
            budget, timeout_seconds=30, max_bytes=16 * 1024,
            max_concurrent=1,
        ),
    )


def list_alarms_async(*, budget=None):
    return submit(
        'alarm', 'list_alarms', list_alarms,
        budget=constrained_budget(
            budget, timeout_seconds=30, max_bytes=1_048_576,
            max_concurrent=1,
        ),
    )
