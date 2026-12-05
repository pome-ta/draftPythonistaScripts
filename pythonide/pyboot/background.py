"""Finite UIKit background-task protection for short, interruptible work.

Durable MiniApp Python scheduling is explicitly unsupported; compatibility
schedule calls return False and checked variants raise.
"""

import ctypes
import json
import math
from native_bridge_string import configure_owned_results
from miniapp_security import require
from native_module_runtime import constrained_budget, submit

__all__ = [
    'begin_task', 'end_task', 'remaining_time',
    'app_state', 'start_keep_alive', 'stop_keep_alive',
    'schedule_refresh', 'schedule_processing',
    'status', 'supports_durable_scheduling',
    'schedule_refresh_checked', 'schedule_processing_checked',
    'begin_task_async', 'end_task_async', 'BackgroundError',
]

_lib = None


class BackgroundError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _identifier(value):
    value = str(value or '').strip()
    if (
        not value or '\x00' in value or len(value.encode('utf-8')) > 255
        or any(not (part.replace('-', '').replace('_', '').isalnum())
               for part in value.split('.'))
    ):
        raise ValueError('background identifier must be a bounded reverse-DNS name')
    return value


def _date(value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError('earliest_date must be a finite nonnegative Unix timestamp')
    return value

def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.background_begin_task.restype = ctypes.c_bool
        _lib.background_begin_task.argtypes = []
        _lib.background_end_task.restype = None
        _lib.background_end_task.argtypes = []
        _lib.background_remaining_time.restype = ctypes.c_double
        _lib.background_remaining_time.argtypes = []
        configure_owned_results(_lib, 'background_app_state', 'background_status_json')
        _lib.background_app_state.argtypes = []
        _lib.background_status_json.argtypes = []
        _lib.background_start_keep_alive.restype = None
        _lib.background_start_keep_alive.argtypes = []
        _lib.background_stop_keep_alive.restype = None
        _lib.background_stop_keep_alive.argtypes = []
        _lib.background_schedule_refresh.restype = ctypes.c_bool
        _lib.background_schedule_refresh.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.background_schedule_processing.restype = ctypes.c_bool
        _lib.background_schedule_processing.argtypes = [ctypes.c_char_p, ctypes.c_double,
                                                         ctypes.c_bool, ctypes.c_bool]
        return _lib
    except Exception as e:
        print(f"[background] bridge init failed: {e}")
        return None

def begin_task():
    """Request system-limited background time. Duration is not guaranteed."""
    require('background_execution', operation='begin finite background task')
    lib = _init_lib()
    return bool(lib.background_begin_task()) if lib else False

def end_task():
    """End background task early."""
    require('background_execution', operation='end finite background task')
    lib = _init_lib()
    if lib: lib.background_end_task()

def remaining_time():
    """Remaining background time in seconds."""
    require('background_execution', operation='inspect background time')
    lib = _init_lib()
    return lib.background_remaining_time() if lib else 0

def app_state():
    """Returns 'active', 'inactive', or 'background'."""
    lib = _init_lib()
    r = lib.background_app_state() if lib else None
    return r.decode('utf-8') if r else 'unknown'


def status():
    """Return finite-task state and the durable-scheduling capability truth."""
    require('background_execution', operation='inspect background execution')
    lib = _init_lib()
    if not lib:
        raise BackgroundError('Native background bridge is unavailable.', code='unavailable')
    raw = lib.background_status_json()
    if not raw:
        raise BackgroundError('Unable to read background execution state.', code='unavailable')
    return dict(json.loads(raw.decode('utf-8')))


def supports_durable_scheduling():
    """Return ``False``: MiniApps cannot install executable BGTask handlers."""
    return bool(status().get('durable_python_scheduling_supported', False))

def start_keep_alive():
    """Compatibility hook for real audio playback, not general keep-alive."""
    require('background_execution', operation='start background keep-alive')
    lib = _init_lib()
    if lib: lib.background_start_keep_alive()

def stop_keep_alive():
    require('background_execution', operation='stop background keep-alive')
    lib = _init_lib()
    if lib: lib.background_stop_keep_alive()

def schedule_refresh(identifier, earliest_date=0):
    """Compatibility API; returns ``False`` for MiniApps.

    iOS only launches identifiers registered by the host at app startup and
    cannot restore arbitrary MiniApp Python for later execution.
    """
    require('background_execution', operation='schedule background refresh')
    lib = _init_lib()
    if not lib: return False
    identifier = _identifier(identifier)
    return bool(lib.background_schedule_refresh(identifier.encode('utf-8'), _date(earliest_date)))

def schedule_processing(identifier, earliest_date=0,
                        requires_network=False, requires_charging=False):
    """Compatibility API; returns False for MiniApp Python work."""
    require('background_execution', operation='schedule background processing')
    lib = _init_lib()
    if not lib: return False
    identifier = _identifier(identifier)
    return bool(lib.background_schedule_processing(
        identifier.encode('utf-8'), _date(earliest_date),
        bool(requires_network), bool(requires_charging)))


def schedule_refresh_checked(identifier, earliest_date=0):
    """Raise an explicit error instead of representing unsupported work as success."""
    if not schedule_refresh(identifier, earliest_date=earliest_date):
        raise BackgroundError(
            'Durable MiniApp Python refresh scheduling is not supported by iOS.',
            code='durable_python_scheduling_unsupported',
        )
    return True


def schedule_processing_checked(
    identifier, earliest_date=0, requires_network=False,
    requires_charging=False,
):
    """Raise the explicit unsupported-platform result for MiniApps."""
    if not schedule_processing(
        identifier, earliest_date=earliest_date,
        requires_network=requires_network,
        requires_charging=requires_charging,
    ):
        raise BackgroundError(
            'Durable MiniApp Python processing scheduling is not supported by iOS.',
            code='durable_python_scheduling_unsupported',
        )
    return True


def begin_task_async(*, budget=None):
    """Request a finite UIKit background task through ``OperationHandle``."""
    def worker():
        if not begin_task():
            raise BackgroundError(
                'Finite background time could not be started.',
                code='begin_failed',
            )
        return True
    return submit(
        'background', 'begin_task', worker,
        cancel=end_task,
        budget=constrained_budget(
            budget, timeout_seconds=15, max_bytes=4096, max_concurrent=1
        ),
    )


def end_task_async(*, budget=None):
    """End the current run's finite background task asynchronously."""
    return submit(
        'background', 'end_task', end_task,
        budget=constrained_budget(
            budget, timeout_seconds=15, max_bytes=4096, max_concurrent=1
        ),
    )
