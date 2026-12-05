"""
bluetooth — CoreBluetooth BLE scanning, connection, I/O and notifications.

Usage::

    import bluetooth

    print(bluetooth.state())  # 'powered_on'
    devices = bluetooth.scan(duration=3.0)
    for d in devices:
        print(f"{d['name']} RSSI:{d['rssi']}")

    bluetooth.connect(devices[0]['uuid'])
    services = bluetooth.discover_services(devices[0]['uuid'])
"""

import ctypes
import base64
import binascii
import json
import threading
import time
from appui_operations import AppUIError
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation
from native_bridge_string import configure_owned_results

__all__ = [
    'state', 'authorization_status', 'scan', 'scan_async', 'stop_scan',
    'connect', 'connect_async', 'disconnect',
    'discover_services', 'discover_services_async',
    'read', 'read_async', 'write', 'write_async', 'maximum_write_length',
    'subscribe', 'unsubscribe', 'NotificationSubscription',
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
            'bluetooth_state',
            'bluetooth_authorization_status',
            'bluetooth_scan',
            'bluetooth_connect',
            'bluetooth_discover_services',
            'bluetooth_read',
            'bluetooth_read_result_json',
            'bluetooth_write_result_json',
        )
        _lib.bluetooth_state.argtypes = []
        _lib.bluetooth_authorization_status.argtypes = []
        _lib.bluetooth_scan.argtypes = [ctypes.c_double]
        _lib.bluetooth_stop_scan.restype = None
        _lib.bluetooth_stop_scan.argtypes = []
        _lib.bluetooth_connect.argtypes = [ctypes.c_char_p]
        _lib.bluetooth_disconnect.restype = None
        _lib.bluetooth_disconnect.argtypes = [ctypes.c_char_p]
        _lib.bluetooth_discover_services.argtypes = [ctypes.c_char_p]
        _lib.bluetooth_read.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        _lib.bluetooth_read_result_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        _lib.bluetooth_write.restype = ctypes.c_bool
        _lib.bluetooth_write.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        _lib.bluetooth_write_result_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        if hasattr(_lib, 'bluetooth_write_invoke_json'):
            configure_owned_results(_lib, 'bluetooth_write_invoke_json')
            _lib.bluetooth_write_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        # Keep existing APIs usable with an older bridge. Subscription support
        # is an additive symbol, resolved explicitly when requested.
        if hasattr(_lib, 'bluetooth_subscription_invoke_json'):
            configure_owned_results(_lib, 'bluetooth_subscription_invoke_json')
            _lib.bluetooth_subscription_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        return _lib
    except Exception as e:
        print(f"[bluetooth] bridge init failed: {e}")
        return None

def _require_bridge():
    """Return the native bridge or fail an R7 operation explicitly.

    Historical synchronous discovery helpers intentionally keep their empty
    fallback for source compatibility.  New asynchronous operations must not
    turn a missing bridge into a successful empty result.
    """
    lib = _init_lib()
    if not lib:
        raise AppUIError(
            'native_module.bluetooth', 'bridge_unavailable',
            'The Bluetooth bridge is unavailable.', recoverable=False,
        )
    return lib

def _s(r):
    return r.decode('utf-8') if r else ''

def _j(r):
    if r:
        try: return json.loads(r.decode('utf-8'))
        except: pass
    return []

def _operation_result(raw, operation):
    try:
        result = json.loads(_s(raw))
    except Exception as exc:
        raise AppUIError(
            'native_module.bluetooth', 'invalid_response',
            f'Bluetooth {operation} returned an invalid native response.',
            recoverable=False,
        ) from exc
    if not isinstance(result, dict):
        raise AppUIError(
            'native_module.bluetooth', 'invalid_response',
            f'Bluetooth {operation} returned a non-object response.',
            recoverable=False,
        )
    if result.get('ok'):
        return result
    code = str(result.get('code') or f'{operation}_failed')
    raise AppUIError(
        'native_module.bluetooth', code,
        str(result.get('error') or f'Bluetooth {operation} failed.'),
        recoverable=code in {
            'timeout', 'not_connected', 'operation_in_progress', 'write_queue_full',
            'bluetooth_unavailable', 'disconnected',
        },
        details={
            key: result[key] for key in (
                'maximum_write_length', 'byte_count', 'submitted', 'acknowledged',
                'response', 'operation_id',
            ) if key in result
        },
    )

def state():
    """Return BLE state: 'powered_on', 'powered_off', 'unauthorized', etc."""
    lib = _init_lib()
    return _s(lib.bluetooth_state()) if lib else 'unknown'

def authorization_status():
    """Return CoreBluetooth authorization/power state for this owner."""
    lib = _init_lib()
    return _s(lib.bluetooth_authorization_status()) if lib else 'unavailable'

def scan(duration=5.0):
    """Scan for BLE peripherals. Returns list of dicts with uuid/name/rssi."""
    lib = _init_lib()
    return _j(lib.bluetooth_scan(float(duration))) if lib else []

def scan_async(duration=5.0, *, report_interval=0.5, budget=None):
    duration = float(duration)
    interval = float(report_interval)
    if duration <= 0 or duration > 60:
        raise ValueError('duration must be between 0 and 60 seconds')
    if interval < 0.1 or interval > duration:
        raise ValueError('report_interval must be between 0.1 and duration')

    def worker(report):
        _require_bridge()
        deadline = time.monotonic() + duration
        devices = {}
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            batch = scan(min(interval, remaining))
            changed = False
            for item in batch:
                if not isinstance(item, dict):
                    continue
                identity = str(item.get('uuid') or '')
                if identity and devices.get(identity) != item:
                    devices[identity] = item
                    changed = True
            if changed:
                report({'devices': list(devices.values()), 'complete': False})
        return {'devices': list(devices.values()), 'complete': True}

    return _submit_operation(
        'bluetooth', 'scan', worker, cancel=stop_scan,
        budget=constrained_budget(
            budget,
            timeout_seconds=min(duration + 5, 65),
            max_concurrent=1,
        ),
    )

def stop_scan():
    lib = _init_lib()
    if lib: lib.bluetooth_stop_scan()

def connect(uuid):
    """Connect to a peripheral. Returns 'ok' or error string."""
    lib = _init_lib()
    return _s(lib.bluetooth_connect(uuid.encode('utf-8'))) if lib else 'error'

def connect_async(uuid, *, budget=None):
    def worker(report):
        _require_bridge()
        result = connect(uuid)
        if result != 'ok':
            raise AppUIError(
                'native_module.bluetooth', result or 'connect_failed',
                f'Bluetooth connection failed: {result or "unknown"}.',
                recoverable=result in {'timeout', 'not_found'},
            )
        return {'uuid': str(uuid), 'connected': True}
    return _submit_operation(
        'bluetooth', 'connect', worker,
        cancel=lambda: disconnect(uuid),
        budget=constrained_budget(
            budget, max_bytes=256 * 1024,
            timeout_seconds=35, max_concurrent=2,
        ),
    )

def disconnect(uuid):
    lib = _init_lib()
    if lib: lib.bluetooth_disconnect(uuid.encode('utf-8'))

def discover_services(uuid):
    """Discover services on a connected peripheral. Returns list of service dicts."""
    lib = _init_lib()
    return _j(lib.bluetooth_discover_services(uuid.encode('utf-8'))) if lib else []

def discover_services_async(uuid, *, budget=None):
    def worker(report):
        _require_bridge()
        return discover_services(uuid)

    return _submit_operation(
        'bluetooth', 'discover_services',
        worker,
        cancel=lambda: disconnect(uuid),
        budget=constrained_budget(
            budget, max_bytes=2 * 1024 * 1024,
            timeout_seconds=35, max_concurrent=2,
        ),
    )

def read(peripheral_uuid, service_uuid, characteristic_uuid):
    """Read exactly one characteristic and return its base64 data.

    The native callback is matched to the requested peripheral, service, and
    characteristic. Native errors and timeouts raise :class:`AppUIError`.
    """
    lib = _require_bridge()
    result = _operation_result(lib.bluetooth_read_result_json(
        peripheral_uuid.encode('utf-8'), service_uuid.encode('utf-8'),
        characteristic_uuid.encode('utf-8')
    ), 'read')
    return str(result.get('data') or '')

def read_async(peripheral_uuid, service_uuid, characteristic_uuid, *, budget=None):
    return _submit_operation(
        'bluetooth', 'read',
        lambda report: read(peripheral_uuid, service_uuid, characteristic_uuid),
        budget=constrained_budget(
            budget, max_bytes=4 * 1024 * 1024,
            timeout_seconds=35, max_concurrent=4,
        ),
    )

def _write_target(peripheral_uuid, service_uuid, characteristic_uuid, response):
    if not isinstance(response, bool):
        raise TypeError('response must be a boolean')
    target = {
        'peripheral_uuid': peripheral_uuid, 'service_uuid': service_uuid,
        'characteristic_uuid': characteristic_uuid, 'response': response,
    }
    for key in ('peripheral_uuid', 'service_uuid', 'characteristic_uuid'):
        value = target[key]
        if not isinstance(value, str):
            raise TypeError(f'{key} must be a string')
        if not value or len(value) > 128 or '\x00' in value:
            raise ValueError(f'{key} is invalid')
    return target


def _write_payload(base64_data):
    if not isinstance(base64_data, str):
        raise TypeError('base64_data must be a base64 string')
    if len(base64_data) > 349528:
        raise AppUIError('native_module.bluetooth', 'payload_too_large',
                         'The Bluetooth write payload exceeds its byte limit.')
    try:
        base64.b64decode(base64_data, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError('base64_data must contain valid base64') from error
    return base64_data


def _invoke_write(lib, command, payload):
    invoke = getattr(lib, 'bluetooth_write_invoke_json', None)
    if invoke is None:
        raise AppUIError(
            'native_module.bluetooth', 'bridge_unavailable',
            'This runtime does not support selectable Bluetooth write modes.',
            recoverable=False,
        )
    return _operation_result(invoke(
        command.encode('utf-8'),
        json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8'),
    ), command)


class _WriteCancellation:
    """Publish a native token before cancellation can inspect it.

    Only the short, nonblocking begin command holds this lock. A wait never
    prevents another Python thread from cancelling this exact native request.
    """
    def __init__(self):
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.native = None
        self.legacy_peripheral = None

    def cancel(self):
        self.cancelled.set()
        with self.lock:
            native = self.native
            legacy_peripheral = self.legacy_peripheral
        if native is not None:
            lib, operation_id = native
            try:
                _invoke_write(lib, 'cancel', {'operation_id': operation_id})
            except AppUIError as error:
                if error.code not in {
                    'cancelled', 'timeout', 'operation_expired', 'owner_ended', 'capability_denied',
                }:
                    raise
        elif legacy_peripheral is not None:
            # Compatibility with an older runtime's single pending write.
            disconnect(legacy_peripheral)


def _perform_write(target, base64_data, cancellation):
    lib = _require_bridge()
    operation_id = None
    with cancellation.lock:
        if cancellation.cancelled.is_set():
            raise AppUIError('native_module.bluetooth', 'cancelled', 'The Bluetooth write was cancelled.')
        if getattr(lib, 'bluetooth_write_invoke_json', None) is None:
            if not target['response']:
                raise AppUIError('native_module.bluetooth', 'bridge_unavailable',
                                 'This runtime does not support response=False.')
            cancellation.legacy_peripheral = target['peripheral_uuid']
        else:
            started = _invoke_write(lib, 'begin', dict(target, data=base64_data))
            operation_id = started.get('operation_id')
            if not isinstance(operation_id, str) or not operation_id or len(operation_id) > 128:
                raise AppUIError('native_module.bluetooth', 'invalid_response',
                                 'The Bluetooth write returned no valid operation ID.')
            cancellation.native = (lib, operation_id)
    if operation_id is None:
        result = _operation_result(lib.bluetooth_write_result_json(
            target['peripheral_uuid'].encode('utf-8'), target['service_uuid'].encode('utf-8'),
            target['characteristic_uuid'].encode('utf-8'), base64_data.encode('utf-8'),
        ), 'write')
        return bool(result.get('acknowledged'))
    completed = False
    try:
        result = _invoke_write(lib, 'wait', {'operation_id': operation_id})
        flag = 'acknowledged' if target['response'] else 'submitted'
        if result.get(flag) is not True or result.get('response') is not target['response']:
            raise AppUIError('native_module.bluetooth', 'invalid_response',
                             'The Bluetooth write completion did not match the requested mode.')
        if not target['response'] and result.get('acknowledged') is not False:
            raise AppUIError('native_module.bluetooth', 'invalid_response',
                             'An unacknowledged write cannot claim a peripheral acknowledgement.')
        completed = True
        return True
    finally:
        if not completed:
            try:
                cancellation.cancel()
            except AppUIError:
                pass  # Owner teardown or a terminal native failure already ended this request.


def maximum_write_length(peripheral_uuid, service_uuid, characteristic_uuid, *, response=True):
    """Return the connected characteristic's current single-write byte limit.

    Limits differ by mode and connection. Oversized writes are rejected, never
    silently split: packet boundaries belong to the peripheral's protocol.
    """
    target = _write_target(peripheral_uuid, service_uuid, characteristic_uuid, response)
    result = _invoke_write(_require_bridge(), 'maximum_write_length', target)
    length = result.get('maximum_write_length')
    if isinstance(length, bool) or not isinstance(length, int) or not 1 <= length <= 262144:
        raise AppUIError('native_module.bluetooth', 'invalid_response',
                         'The Bluetooth write length is invalid.')
    return length


def write(peripheral_uuid, service_uuid, characteristic_uuid, base64_data, *, response=True):
    """Write one base64-encoded command, preserving packet boundaries.

    With response=True (default), True means a successful peripheral write
    acknowledgement. With response=False, True means submission to CoreBluetooth
    after native flow control, NOT confirmation that the device received or
    executed it. Errors raise AppUIError. No automatic retry or reconnection.
    Use write_async in UI callbacks or when cancellation is needed.
    """
    target = _write_target(peripheral_uuid, service_uuid, characteristic_uuid, response)
    return _perform_write(target, _write_payload(base64_data), _WriteCancellation())


def write_async(
    peripheral_uuid, service_uuid, characteristic_uuid, base64_data, *, response=True, budget=None
):
    """Cancellable ordered write. The result value has write()'s bool semantics."""
    cancellation = _WriteCancellation()

    def worker(report):
        target = _write_target(peripheral_uuid, service_uuid, characteristic_uuid, response)
        payload = _write_payload(base64_data)
        limit = report.budget.max_bytes
        if limit is not None and max(4, len(base64.b64decode(payload))) > limit:
            raise AppUIError('appui.resource_budget', 'request_too_large',
                             'The Bluetooth write exceeds its byte budget.')
        if report.is_cancelled():
            cancellation.cancelled.set()
        return _perform_write(target, payload, cancellation)

    return _submit_operation(
        'bluetooth', 'write', worker, cancel=cancellation.cancel,
        budget=constrained_budget(
            budget, max_bytes=256 * 1024, timeout_seconds=12, max_concurrent=4,
        ),
    )


def _bounded_subscription_integer(value, name, maximum, *, minimum=1):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f'{name} must be an integer')
    if not minimum <= value <= maximum:
        raise ValueError(f'{name} must be between {minimum} and {maximum}')
    return value


def _invoke_subscription(command, payload):
    lib = _require_bridge()
    invoke = getattr(lib, 'bluetooth_subscription_invoke_json', None)
    if invoke is None:
        raise AppUIError(
            'native_module.bluetooth', 'bridge_unavailable',
            'This runtime does not provide Bluetooth subscriptions.',
            recoverable=False,
        )
    raw = invoke(
        command.encode('utf-8'),
        json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8'),
    )
    return _operation_result(raw, command)


class NotificationSubscription:
    """Owner-scoped Notify/Indicate stream with explicit bounded polling.

    Create with :func:`subscribe`. ``poll()`` never blocks and never invokes a
    Python callback from CoreBluetooth. Both ``close()`` and ``cancel()`` wait
    for native unsubscribe acknowledgement; failure raises ``AppUIError`` and
    retires the connection instead of reporting successful cancellation.
    """

    def __init__(self, subscription_id):
        if not isinstance(subscription_id, str) or not subscription_id or len(subscription_id) > 128 or '\x00' in subscription_id:
            raise ValueError('subscription_id must be a non-empty native token')
        self._id = subscription_id

    @property
    def id(self):
        return self._id

    def poll(self, max_events=64):
        """Drain up to 128 updates; include state and cumulative loss counters.

        Each event has an increasing ``sequence`` and base64 ``data``. Overflow
        drops oldest queued updates (or an oversized incoming value), with
        cumulative ``dropped_events`` / ``dropped_bytes`` reported explicitly.
        """
        limit = _bounded_subscription_integer(max_events, 'max_events', 128)
        return _invoke_subscription('poll', {'subscription_id': self._id, 'max_events': limit})

    def status(self):
        """Read current state/counters without consuming pending updates."""
        return _invoke_subscription('status', {'subscription_id': self._id, 'max_events': 0})

    def close(self):
        """Unsubscribe, returning the confirmed closed or prior terminal state."""
        return _invoke_subscription('unsubscribe', {'subscription_id': self._id})

    def cancel(self):
        return self.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is None:
            self.close()
        else:
            # Preserve the original exception. The native failure path already
            # retires an ambiguous connection; it does not leave it reusable.
            try:
                self.close()
            except AppUIError:
                pass
        return False


def subscribe(peripheral_uuid, service_uuid, characteristic_uuid, *,
              max_events=128, max_bytes=256 * 1024):
    """Enable Notify/Indicate and return a confirmed notification stream.

    Scan, connect and discover first. Queue limits may only be tightened;
    at most 16 subscriptions can be active for one native owner. CoreBluetooth
    chooses Notify when a characteristic supports both Notify and Indicate.
    To switch this characteristic back to active reads, disconnect/reconnect
    after stopping notifications, so late updates cannot be mistaken for reads.
    """
    for value, label in ((peripheral_uuid, 'peripheral_uuid'),
                         (service_uuid, 'service_uuid'),
                         (characteristic_uuid, 'characteristic_uuid')):
        if not isinstance(value, str) or not value or len(value) > 128 or '\x00' in value:
            raise ValueError(f'{label} must be a non-empty UUID string')
    max_events = _bounded_subscription_integer(max_events, 'max_events', 128)
    max_bytes = _bounded_subscription_integer(max_bytes, 'max_bytes', 256 * 1024)
    result = _invoke_subscription('subscribe', {
        'peripheral_uuid': peripheral_uuid, 'service_uuid': service_uuid,
        'characteristic_uuid': characteristic_uuid,
        'max_events': max_events, 'max_bytes': max_bytes,
    })
    identifier = result.get('subscription_id')
    if result.get('state') != 'active' or not isinstance(identifier, str) or not identifier:
        raise AppUIError(
            'native_module.bluetooth', 'invalid_response',
            'The native runtime did not acknowledge the notification subscription.',
            recoverable=False,
        )
    return NotificationSubscription(identifier)


def unsubscribe(subscription):
    """Close a stream; unconfirmed teardown retires its peripheral connection."""
    if not isinstance(subscription, NotificationSubscription):
        raise TypeError('subscription must be a NotificationSubscription')
    return subscription.close()
