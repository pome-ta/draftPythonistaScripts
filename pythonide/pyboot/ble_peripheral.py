"""ble_peripheral — BLE peripheral advertising (CoreBluetooth peripheral mode)."""

import ctypes
import json

__all__ = ['start_advertising', 'stop_advertising', 'status', 'update_value', 'BlePeripheralError']

_lib = None


class BlePeripheralError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.ble_peripheral_invoke_json.restype = ctypes.c_void_p
        _lib.ble_peripheral_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.ble_peripheral_free_string.restype = None
        _lib.ble_peripheral_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise BlePeripheralError('Native ble_peripheral bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.ble_peripheral_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise BlePeripheralError('Native ble_peripheral bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.ble_peripheral_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise BlePeripheralError(response.get('error') or 'BLE peripheral operation failed.', code=response.get('code'))


def start_advertising(name, service_uuid, characteristic_uuid=None, initial_value=None):
    """Start advertising a BLE peripheral with the given name and service UUID."""
    return _invoke('start_advertising', {
        'name': name,
        'service_uuid': service_uuid,
        'characteristic_uuid': characteristic_uuid,
        'initial_value': initial_value,
    })


def stop_advertising():
    """Stop BLE peripheral advertising."""
    _invoke('stop_advertising')


def status():
    """Return ``{'advertising', 'name', 'service_uuid'}``."""
    return _invoke('status')


def update_value(value):
    """Update the advertised characteristic value (base64 string or UTF-8 text)."""
    _invoke('update_value', {'value': value})
