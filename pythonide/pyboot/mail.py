"""
mail — compose and send email via the system Mail composer (MessageUI).

Usage::

    import mail

    if mail.can_send():
        result = mail.compose(
            to=['user@example.com'],
            subject='Hello',
            body='Message body',
        )
        print(result)  # 'sent', 'saved', 'cancelled', or 'failed'
"""

import ctypes
import json

from miniapp_security import require_file_path

__all__ = ['can_send', 'compose', 'MailError']

_lib = None


class MailError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.mail_invoke_json.restype = ctypes.c_void_p
        _lib.mail_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.mail_free_string.restype = None
        _lib.mail_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise MailError('Native mail bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.mail_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise MailError('Native mail bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.mail_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise MailError(response.get('error') or 'Mail operation failed.', code=response.get('code'))


def can_send():
    """Return ``True`` when the device can send email (Mail account configured)."""
    try:
        result = _invoke('can_send')
    except MailError:
        return False
    if isinstance(result, dict):
        return bool(result.get('available'))
    return bool(result)


def compose(to, subject='', body='', cc=None, bcc=None, attachments=None):
    """Present the system mail composer and return the send result.

    - ``to`` / ``cc`` / ``bcc``: recipient email strings or lists.
    - ``attachments``: list of ``{'path', 'mime_type', 'name'}`` dicts.
    - Returns ``'sent'``, ``'saved'``, ``'cancelled'``, or ``'failed'``.
    """
    if isinstance(to, str):
        to = [to]
    if cc is None:
        cc = []
    elif isinstance(cc, str):
        cc = [cc]
    if bcc is None:
        bcc = []
    elif isinstance(bcc, str):
        bcc = [bcc]
    safe_attachments = []
    for attachment in attachments or []:
        if not isinstance(attachment, dict) or not attachment.get('path'):
            raise TypeError("each mail attachment must be a dict containing 'path'")
        safe_attachment = dict(attachment)
        safe_attachment['path'] = require_file_path(
            safe_attachment['path'],
            operation='read mail attachment',
        )
        safe_attachments.append(safe_attachment)
    result = _invoke('compose', {
        'to': list(to),
        'cc': list(cc),
        'bcc': list(bcc),
        'subject': subject,
        'body': body,
        'attachments': safe_attachments,
    })
    if isinstance(result, dict):
        return str(result.get('result', 'failed'))
    return str(result or 'failed')
