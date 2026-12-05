"""
message — compose and send SMS / iMessage via the system Messages composer.

Usage::

    import message

    if message.can_send():
        result = message.compose(['+8613800138000'], 'Hello from PythonIDE')
        print(result)  # 'sent', 'cancelled', or 'failed'
"""

import ctypes
import json

from miniapp_security import require_file_path

__all__ = ['can_send', 'compose', 'MessageError']

_lib = None


class MessageError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.message_invoke_json.restype = ctypes.c_void_p
        _lib.message_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.message_free_string.restype = None
        _lib.message_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise MessageError('Native message bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.message_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise MessageError('Native message bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.message_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise MessageError(response.get('error') or 'Message operation failed.', code=response.get('code'))


def can_send():
    """Return ``True`` when the device can send SMS / iMessage."""
    try:
        result = _invoke('can_send')
    except MessageError:
        return False
    if isinstance(result, dict):
        return bool(result.get('available'))
    return bool(result)


def compose(recipients, body='', attachments=None):
    """Present the system Messages composer.

    - ``recipients``: phone number(s) or Apple ID strings.
    - ``attachments``: list of file paths to attach.
    - Returns ``'sent'``, ``'cancelled'``, or ``'failed'``.
    """
    if isinstance(recipients, str):
        recipients = [recipients]
    safe_attachments = [
        require_file_path(path, operation='read message attachment')
        for path in (attachments or [])
    ]
    result = _invoke('compose', {
        'recipients': list(recipients),
        'body': body,
        'attachments': safe_attachments,
    })
    if isinstance(result, dict):
        return str(result.get('result', 'failed'))
    return str(result or 'failed')
