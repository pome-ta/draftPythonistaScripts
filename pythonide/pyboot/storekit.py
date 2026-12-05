"""storekit — in-app purchase and subscription helpers (StoreKit 2)."""

import ctypes
import json
import uuid

from miniapp_security import require
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'status', 'load_products', 'purchase', 'restore', 'subscription_status',
    'show_manage_subscriptions', 'load_products_async', 'purchase_async',
    'restore_async', 'subscription_status_async',
    'show_manage_subscriptions_async', 'operation_status', 'operation_status_async', 'StoreKitError',
]

_lib = None


class StoreKitError(RuntimeError):
    def __init__(self, message, code=None, domain='StoreKitBridge'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.storekit_invoke_json.restype = ctypes.c_void_p
        _lib.storekit_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.storekit_free_string.restype = None
        _lib.storekit_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise StoreKitError('Native storekit bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.storekit_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise StoreKitError('Native storekit bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.storekit_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise StoreKitError(
        response.get('error') or 'StoreKit operation failed.',
        code=response.get('code'),
        domain=response.get('domain') or 'StoreKitBridge',
    )


def status():
    """Return StoreKit availability, payment eligibility and owner scope."""
    require('purchases', operation='inspect StoreKit availability')
    result = _invoke('status')
    return dict(result or {})


def load_products(identifiers):
    """Load metadata for identifiers in PythonIDE's signed host catalog."""
    require('purchases', operation='load StoreKit products')
    values = list(identifiers)
    if not 1 <= len(values) <= 64 or not all(
        isinstance(value, str) and value.strip() for value in values
    ):
        raise ValueError('identifiers must contain 1...64 non-empty strings')
    result = _invoke('load_products', {'identifiers': values})
    if isinstance(result, dict):
        return list(result.get('products', []))
    return list(result or [])


def purchase(product_id, *, operation_id=None):
    """Purchase once; keep operation_id to query a pending/unknown result."""
    require('purchases', operation='purchase a StoreKit product')
    payload = {'product_id': product_id}
    if operation_id is not None:
        payload['operation_id'] = str(uuid.UUID(str(operation_id)))
    return _invoke('purchase', payload)


def operation_status(operation_id):
    """Read/reconcile the same durable invocation without starting payment."""
    require('purchases', operation='reconcile a StoreKit purchase')
    return _invoke('operation_status', {'operation_id': str(uuid.UUID(str(operation_id)))})


def restore():
    """Restore current Pro purchases, including historical lifetime products. Returns product IDs."""
    require('purchases', operation='restore StoreKit purchases')
    result = _invoke('restore')
    if isinstance(result, dict):
        return list(result.get('restored', []))
    return list(result or [])


def subscription_status():
    """Return active Pro subscriptions as a list of dicts."""
    require('purchases', operation='read StoreKit subscriptions')
    result = _invoke('subscription_status')
    if isinstance(result, dict):
        return list(result.get('subscriptions', []))
    return list(result or [])


def show_manage_subscriptions():
    """Open the system subscription management UI."""
    require('purchases', operation='show subscription management')
    _invoke('show_manage_subscriptions')


def load_products_async(identifiers, *, budget=None):
    return _submit_operation(
        'storekit', 'load_products',
        lambda report: load_products(identifiers),
        budget=constrained_budget(budget, max_bytes=512 * 1024, timeout_seconds=30, max_concurrent=2),
    )


def purchase_async(product_id, *, operation_id=None, budget=None):
    """Start once and return pending promptly; query purchase_operation_id later.

    Cancelling/timing out this Python handle does not cancel an Apple payment.
    The durable ID is available even if the handle loses its response.
    """
    require('purchases', operation='purchase a StoreKit product')
    identifier = str(uuid.UUID(str(operation_id))) if operation_id is not None else str(uuid.uuid4())
    handle = _submit_operation(
        'storekit', 'purchase', lambda report: _invoke('purchase_start', {
            'product_id': product_id, 'operation_id': identifier,
        }),
        budget=constrained_budget(budget, max_bytes=64 * 1024, timeout_seconds=65, max_concurrent=1),
    )
    handle.purchase_operation_id = identifier
    return handle


def operation_status_async(operation_id, *, budget=None):
    return _submit_operation(
        'storekit', 'operation_status', lambda report: operation_status(operation_id),
        budget=constrained_budget(budget, max_bytes=64 * 1024, timeout_seconds=65, max_concurrent=1),
    )


def restore_async(*, budget=None):
    return _submit_operation(
        'storekit', 'restore', lambda report: restore(),
        budget=constrained_budget(budget, max_bytes=512 * 1024, timeout_seconds=65, max_concurrent=1),
    )


def subscription_status_async(*, budget=None):
    return _submit_operation(
        'storekit', 'subscription_status',
        lambda report: subscription_status(),
        budget=constrained_budget(budget, max_bytes=512 * 1024, timeout_seconds=65, max_concurrent=2),
    )


def show_manage_subscriptions_async(*, budget=None):
    return _submit_operation(
        'storekit', 'show_manage_subscriptions',
        lambda report: show_manage_subscriptions(),
        budget=constrained_budget(budget, max_bytes=64 * 1024, timeout_seconds=65, max_concurrent=1),
    )
