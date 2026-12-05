#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
keychain — Pythonista-compatible secure storage module.

Provides get_password(), set_password(), delete_password(), and
get_services() using the iOS Keychain Services via native Swift bridge.

All data is stored encrypted by the iOS system, protected by the device
lock, and persists across app reinstalls (standard Keychain behavior).

Usage:
    import keychain

    keychain.set_password('my_service', 'my_account', 's3cret')
    pw = keychain.get_password('my_service', 'my_account')
    keychain.delete_password('my_service', 'my_account')

    # List all stored service/account pairs
    for service, account in keychain.get_services():
        print(service, account)
"""

import ctypes
import json
from typing import Optional

from miniapp_security import allows, require
from native_bridge_string import configure_owned_results
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'status', 'get_password', 'set_password', 'delete_password', 'get_services',
    'get_password_async', 'set_password_async', 'delete_password_async',
    'get_services_async', 'KeychainError',
]

_lib = None


class KeychainError(RuntimeError):
    def __init__(self, message, code='operation_failed', domain='Keychain'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _require_capability(operation):
    if allows('secure_storage'):
        return require('secure_storage', operation=operation)
    return require('storage', operation=operation)


def _require_bridge(operation):
    _require_capability(operation)
    lib = _init_lib()
    if not lib or lib is False:
        raise KeychainError(
            'The native Keychain bridge is unavailable.',
            'bridge_unavailable',
        )
    return lib


def _field(value, label, *, allow_empty=False, maximum=512):
    if not isinstance(value, str):
        raise TypeError(f'{label} must be a string')
    if not value and not allow_empty:
        raise ValueError(f'{label} must not be empty')
    if '\x00' in value or len(value.encode('utf-8')) > maximum:
        raise ValueError(f'{label} is invalid or too large')
    return value


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        configure_owned_results(
            _lib,
            'keychain_status_json',
            'keychain_get_password',
            'keychain_get_services',
        )
        _lib.keychain_get_password.argtypes = [ctypes.c_char_p, ctypes.c_char_p]

        _lib.keychain_set_password.restype = ctypes.c_bool
        _lib.keychain_set_password.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
        ]

        _lib.keychain_delete_password.restype = ctypes.c_bool
        _lib.keychain_delete_password.argtypes = [ctypes.c_char_p, ctypes.c_char_p]

        _lib.keychain_get_services.argtypes = []

    except Exception:
        _lib = False
    return _lib


def status():
    """Return scope and device-protection facts; Keychain has no prompt."""
    _require_capability('inspect Keychain availability')
    lib = _init_lib()
    if not lib or lib is False:
        return {'available': False, 'authorized': False}
    raw = lib.keychain_status_json()
    try:
        return json.loads(raw.decode('utf-8')) if raw else {
            'available': False, 'authorized': False,
        }
    except (UnicodeDecodeError, ValueError, TypeError):
        return {'available': False, 'authorized': False}


def get_password(service: str, account: str = '') -> Optional[str]:
    """Retrieve a password from the iOS Keychain.

    Args:
        service: Service name (e.g. 'my_app')
        account: Account/username (default empty string)

    Returns:
        The stored password string, or None if not found.
    """
    service = _field(service, 'service')
    account = _field(account, 'account', allow_empty=True)
    _require_capability('read a Keychain password')
    lib = _init_lib()
    if not lib or lib is False:
        return None
    try:
        result = lib.keychain_get_password(
            service.encode('utf-8'),
            account.encode('utf-8'),
        )
        if result:
            return result.decode('utf-8')
    except Exception:
        pass
    return None


def set_password(service: str, account: str, password: str) -> bool:
    """Store or update a password in the iOS Keychain.

    Args:
        service: Service name
        account: Account/username
        password: The password to store

    Returns:
        True if the operation succeeded, False otherwise.
    """
    service = _field(service, 'service')
    account = _field(account, 'account', allow_empty=True)
    password = _field(password, 'password', allow_empty=True, maximum=65_536)
    _require_capability('store a Keychain password')
    lib = _init_lib()
    if not lib or lib is False:
        return False
    try:
        return bool(lib.keychain_set_password(
            service.encode('utf-8'),
            account.encode('utf-8'),
            password.encode('utf-8'),
        ))
    except Exception:
        return False


def delete_password(service: str, account: str = '') -> bool:
    """Delete a password from the iOS Keychain.

    Args:
        service: Service name
        account: Account/username (default empty string)

    Returns:
        True if deleted (or didn't exist), False on error.
    """
    service = _field(service, 'service')
    account = _field(account, 'account', allow_empty=True)
    _require_capability('delete a Keychain password')
    lib = _init_lib()
    if not lib or lib is False:
        return False
    try:
        return bool(lib.keychain_delete_password(
            service.encode('utf-8'),
            account.encode('utf-8'),
        ))
    except Exception:
        return False


def get_services() -> list:
    """List all service/account pairs stored by this app.

    Returns:
        A list of (service, account) tuples.
    """
    _require_capability('list Keychain services')
    lib = _init_lib()
    if not lib or lib is False:
        return []
    try:
        result = lib.keychain_get_services()
        if not result:
            return []
        text = result.decode('utf-8')
        if not text.strip():
            return []
        pairs = []
        for line in text.split('\n'):
            if '\t' in line:
                parts = line.split('\t', 1)
                pairs.append((parts[0], parts[1]))
        return pairs
    except Exception:
        return []


def _keychain_async(operation, worker, budget=None, *, max_bytes=128 * 1024):
    def guarded(report):
        _require_bridge(f'run Keychain operation {operation}')
        return worker(report)
    return _submit_operation(
        'keychain', operation, guarded,
        budget=constrained_budget(
            budget, max_bytes=max_bytes, timeout_seconds=10, max_concurrent=8
        ),
    )


def get_password_async(service, account='', *, budget=None):
    return _keychain_async(
        'get_password', lambda report: get_password(service, account), budget
    )


def set_password_async(service, account, password, *, budget=None):
    def worker(report):
        if not set_password(service, account, password):
            raise KeychainError('The password could not be stored.', 'write_failed')
        return True
    return _keychain_async('set_password', worker, budget, max_bytes=4096)


def delete_password_async(service, account='', *, budget=None):
    def worker(report):
        if not delete_password(service, account):
            raise KeychainError('The password could not be deleted.', 'delete_failed')
        return True
    return _keychain_async('delete_password', worker, budget, max_bytes=4096)


def get_services_async(*, budget=None):
    return _keychain_async(
        'get_services', lambda report: get_services(), budget
    )
