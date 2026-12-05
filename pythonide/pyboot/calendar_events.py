"""
calendar_events — Calendar events and reminders.

Usage::

    import calendar_events as cal

    cal.request_access()
    events = cal.get_events(start=time.time(), end=time.time() + 86400*7)
    cal.create_event('Meeting', start=time.time()+3600, end=time.time()+7200)
"""

import ctypes
import json
import math

from miniapp_security import require
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation
from native_bridge_string import configure_owned_results

__all__ = [
    'authorization_status', 'request_access',
    'get_calendars', 'get_events', 'create_event', 'delete_event',
    'request_reminder_access', 'get_reminders',
    'create_reminder', 'complete_reminder', 'delete_reminder',
    'reminder_authorization_status', 'request_access_async',
    'get_calendars_async', 'get_events_async', 'create_event_async',
    'delete_event_async', 'request_reminder_access_async',
    'get_reminders_async', 'create_reminder_async',
    'complete_reminder_async', 'delete_reminder_async',
    'CalendarEventError',
]

_lib = None


class CalendarEventError(RuntimeError):
    def __init__(self, message, code='operation_failed', domain='EventKit'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _require_bridge(operation):
    require('calendar', operation=operation)
    lib = _init_lib()
    if not lib:
        raise CalendarEventError('Native EventKit bridge is unavailable.', 'bridge_unavailable')
    return lib


def _text(value, label, *, allow_none=False, allow_empty=False, maximum=4096):
    if value is None and allow_none:
        return None
    if not isinstance(value, str):
        raise TypeError(f'{label} must be a string')
    value = value.strip()
    if not value and not allow_empty:
        raise ValueError(f'{label} must not be empty')
    if '\x00' in value or len(value.encode('utf-8')) > maximum:
        raise ValueError(f'{label} is invalid or too large')
    return value


def _range(start, end):
    start = float(start)
    end = float(end)
    if not math.isfinite(start) or not math.isfinite(end):
        raise ValueError('start and end must be finite timestamps')
    if end < start:
        raise ValueError('end must be greater than or equal to start')
    return start, end

def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        configure_owned_results(
            _lib,
            'calendar_authorization_status', 'calendar_request_access',
            'calendar_reminder_authorization_status',
            'calendar_get_calendars', 'calendar_get_events',
            'calendar_get_reminders', 'calendar_request_reminder_access',
            'calendar_create_event', 'calendar_create_reminder',
        )

        _lib.calendar_get_events.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_char_p]
        _lib.calendar_create_event.argtypes = [
            ctypes.c_char_p, ctypes.c_double, ctypes.c_double,
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_bool]
        _lib.calendar_delete_event.restype = ctypes.c_bool
        _lib.calendar_delete_event.argtypes = [ctypes.c_char_p]

        _lib.calendar_create_reminder.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        _lib.calendar_complete_reminder.restype = ctypes.c_bool
        _lib.calendar_complete_reminder.argtypes = [ctypes.c_char_p]
        _lib.calendar_delete_reminder.restype = ctypes.c_bool
        _lib.calendar_delete_reminder.argtypes = [ctypes.c_char_p]
        return _lib
    except Exception as e:
        print(f"[calendar_events] bridge init failed: {e}")
        return None

def _parse(raw):
    if raw:
        try: return json.loads(raw.decode('utf-8'))
        except: pass
    return None

def authorization_status():
    require('calendar', operation='inspect calendar authorization')
    lib = _init_lib()
    r = lib.calendar_authorization_status() if lib else None
    return r.decode('utf-8') if r else 'unknown'

def request_access():
    require('calendar', operation='request calendar access')
    lib = _init_lib()
    r = lib.calendar_request_access() if lib else None
    return r.decode('utf-8') if r else 'denied'

def get_calendars():
    require('calendar', operation='list calendars')
    lib = _init_lib()
    return _parse(lib.calendar_get_calendars() if lib else None) or []

def get_events(start, end, calendar_id=None):
    start, end = _range(start, end)
    if calendar_id is not None:
        calendar_id = _text(calendar_id, 'calendar_id', maximum=1024)
    require('calendar', operation='read calendar events')
    lib = _init_lib()
    if not lib: return []
    cid = calendar_id.encode('utf-8') if calendar_id else None
    return _parse(lib.calendar_get_events(start, end, cid)) or []

def create_event(title, start, end, *, notes=None, location=None,
                 calendar_id=None, all_day=False):
    title = _text(title, 'title', maximum=1024)
    start, end = _range(start, end)
    if notes is not None:
        notes = _text(notes, 'notes', allow_empty=True, maximum=16384)
    if location is not None:
        location = _text(location, 'location', allow_empty=True, maximum=4096)
    if calendar_id is not None:
        calendar_id = _text(calendar_id, 'calendar_id', maximum=1024)
    require('calendar', operation='create a calendar event')
    lib = _init_lib()
    if not lib: return {'ok': False, 'error': 'bridge unavailable'}
    r = lib.calendar_create_event(
        title.encode('utf-8'), start, end,
        notes.encode('utf-8') if notes else None,
        location.encode('utf-8') if location else None,
        calendar_id.encode('utf-8') if calendar_id else None,
        bool(all_day))
    return _parse(r) or {'ok': False}

def delete_event(event_id):
    event_id = _text(event_id, 'event_id', maximum=1024)
    require('calendar', operation='delete a calendar event')
    lib = _init_lib()
    return bool(lib.calendar_delete_event(event_id.encode('utf-8'))) if lib else False

def request_reminder_access():
    require('calendar', operation='request reminders access')
    lib = _init_lib()
    r = lib.calendar_request_reminder_access() if lib else None
    return r.decode('utf-8') if r else 'denied'


def reminder_authorization_status():
    require('calendar', operation='inspect reminders authorization')
    lib = _init_lib()
    r = lib.calendar_reminder_authorization_status() if lib else None
    return r.decode('utf-8') if r else 'unknown'

def get_reminders():
    require('calendar', operation='read reminders')
    lib = _init_lib()
    return _parse(lib.calendar_get_reminders() if lib else None) or []

def create_reminder(title, notes=None, due_timestamp=None):
    title = _text(title, 'title', maximum=1024)
    if notes is not None:
        notes = _text(notes, 'notes', allow_empty=True, maximum=16384)
    if due_timestamp is not None:
        due_timestamp = float(due_timestamp)
        if not math.isfinite(due_timestamp) or due_timestamp <= 0:
            raise ValueError('due_timestamp must be a positive finite timestamp')
    require('calendar', operation='create a reminder')
    lib = _init_lib()
    if not lib: return {'ok': False}
    r = lib.calendar_create_reminder(
        title.encode('utf-8'),
        notes.encode('utf-8') if notes else None,
        due_timestamp if due_timestamp is not None else 0.0)
    return _parse(r) or {'ok': False}

def complete_reminder(reminder_id):
    reminder_id = _text(reminder_id, 'reminder_id', maximum=1024)
    require('calendar', operation='complete a reminder')
    lib = _init_lib()
    return bool(lib.calendar_complete_reminder(reminder_id.encode('utf-8'))) if lib else False

def delete_reminder(reminder_id):
    reminder_id = _text(reminder_id, 'reminder_id', maximum=1024)
    require('calendar', operation='delete a reminder')
    lib = _init_lib()
    return bool(lib.calendar_delete_reminder(reminder_id.encode('utf-8'))) if lib else False


def _calendar_async(operation, worker, budget=None, *, max_bytes=1024 * 1024):
    def guarded(report):
        _require_bridge(f'run calendar operation {operation}')
        return worker(report)
    return _submit_operation(
        'calendar_events', operation, guarded,
        budget=constrained_budget(
            budget, max_bytes=max_bytes, timeout_seconds=35, max_concurrent=4
        ),
    )


def _require_true(value, message, code):
    if not value:
        raise CalendarEventError(message, code)
    return value


def _require_created(value):
    if not isinstance(value, dict) or not value.get('ok'):
        error = value.get('error') if isinstance(value, dict) else None
        code = value.get('code') if isinstance(value, dict) else None
        raise CalendarEventError(error or 'EventKit create operation failed.', code or 'create_failed')
    return value


def request_access_async(*, budget=None):
    return _calendar_async(
        'request_access',
        lambda report: _require_true(
            request_access() in {'authorized', 'full_access', 'write_only'},
            'Calendar access was not granted.', 'denied'
        ),
        budget, max_bytes=4096,
    )


def get_calendars_async(*, budget=None):
    return _calendar_async('get_calendars', lambda report: get_calendars(), budget)


def get_events_async(start, end, calendar_id=None, *, budget=None):
    return _calendar_async(
        'get_events', lambda report: get_events(start, end, calendar_id), budget
    )


def create_event_async(title, start, end, *, notes=None, location=None,
                       calendar_id=None, all_day=False, budget=None):
    return _calendar_async(
        'create_event',
        lambda report: _require_created(create_event(
            title, start, end, notes=notes, location=location,
            calendar_id=calendar_id, all_day=all_day,
        )),
        budget, max_bytes=64 * 1024,
    )


def delete_event_async(event_id, *, budget=None):
    return _calendar_async(
        'delete_event',
        lambda report: _require_true(
            delete_event(event_id), 'Calendar event was not found or could not be deleted.',
            'not_found_or_delete_failed'
        ),
        budget, max_bytes=4096,
    )


def request_reminder_access_async(*, budget=None):
    return _calendar_async(
        'request_reminder_access',
        lambda report: _require_true(
            request_reminder_access() in {'authorized', 'full_access'},
            'Reminders access was not granted.', 'denied'
        ),
        budget, max_bytes=4096,
    )


def get_reminders_async(*, budget=None):
    return _calendar_async('get_reminders', lambda report: get_reminders(), budget)


def create_reminder_async(title, notes=None, due_timestamp=None, *, budget=None):
    return _calendar_async(
        'create_reminder',
        lambda report: _require_created(create_reminder(title, notes, due_timestamp)),
        budget, max_bytes=64 * 1024,
    )


def complete_reminder_async(reminder_id, *, budget=None):
    return _calendar_async(
        'complete_reminder',
        lambda report: _require_true(
            complete_reminder(reminder_id),
            'Reminder was not found or could not be completed.',
            'not_found_or_update_failed'
        ),
        budget, max_bytes=4096,
    )


def delete_reminder_async(reminder_id, *, budget=None):
    return _calendar_async(
        'delete_reminder',
        lambda report: _require_true(
            delete_reminder(reminder_id),
            'Reminder was not found or could not be deleted.',
            'not_found_or_delete_failed'
        ),
        budget, max_bytes=4096,
    )
