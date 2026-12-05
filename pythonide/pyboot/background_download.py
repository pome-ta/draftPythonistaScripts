"""Durable background file transfers backed by iOS background URLSession.

Transfers belong to the host task center and can outlive a MiniApp run or an
app process restart. This module does not suspend or restore Python call stacks;
store a task ID and query it from a later run instead.
"""

import ctypes
import json
import unicodedata

__all__ = [
    'download', 'upload', 'status', 'list', 'cancel', 'pause', 'resume',
    'retry', 'BackgroundDownloadError',
]

_lib = None
_DOWNLOAD_METHODS = frozenset(('DELETE', 'GET', 'HEAD', 'PATCH', 'POST', 'PUT'))
_UPLOAD_METHODS = frozenset(('PATCH', 'POST', 'PUT'))
_STATES = frozenset((
    'running', 'pausing', 'paused', 'finalizing', 'completed', 'failed', 'cancelled',
))
_KINDS = frozenset(('download', 'upload'))
_LIST_TYPE = type([])


class BackgroundDownloadError(RuntimeError):
    """A native task-center validation or transfer error."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.background_download_invoke_json.restype = ctypes.c_void_p
        _lib.background_download_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.background_download_free_string.restype = None
        _lib.background_download_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise BackgroundDownloadError(
            'Native background_download bridge is unavailable.',
            code='bridge_unavailable',
        )
    try:
        payload_bytes = None if payload is None else json.dumps(
            payload,
            ensure_ascii=False,
            separators=(',', ':'),
        ).encode('utf-8')
    except (TypeError, ValueError) as exc:
        raise BackgroundDownloadError(
            'Background transfer payload is not JSON serializable.',
            code='invalid_input',
        ) from exc
    ptr = lib.background_download_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise BackgroundDownloadError(
            'Native background_download bridge returned no response.',
            code='empty_bridge_response',
        )
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.background_download_free_string(ptr)
    try:
        response = json.loads(text_value)
    except (TypeError, ValueError) as exc:
        raise BackgroundDownloadError(
            'Native background_download bridge returned invalid JSON.',
            code='invalid_bridge_response',
        ) from exc
    if response.get('ok'):
        return response.get('result')
    raise BackgroundDownloadError(
        response.get('error') or 'Background transfer failed.',
        code=response.get('code'),
    )


def _task_id(value, *, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise TypeError('task_id must be a string')
    value = value.strip()
    if (
        not value
        or len(value.encode('utf-8')) > 128
        or any(unicodedata.category(ch).startswith('C') for ch in value)
    ):
        raise ValueError('task_id must contain 1...128 non-control UTF-8 bytes')
    return value


def _method(value, *, upload):
    if not isinstance(value, str):
        raise TypeError('method must be a string')
    value = value.strip().upper()
    allowed = _UPLOAD_METHODS if upload else _DOWNLOAD_METHODS
    if value not in allowed:
        raise ValueError('unsupported background transfer method: %s' % value)
    return value


def _headers(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError('headers must be a dict of string names and values')
    if len(value) > 64:
        raise ValueError('headers may contain at most 64 fields')
    result = {}
    seen = set()
    total = 0
    for name, field_value in value.items():
        if not isinstance(name, str) or not isinstance(field_value, str):
            raise TypeError('header names and values must be strings')
        name = name.strip()
        lower = name.lower()
        if (
            not name
            or len(name.encode('utf-8')) > 128
            or not all(
                ch.isascii()
                and (ch.isalnum() or ch in "!#$%&'*+-.^_`|~")
                for ch in name
            )
            or lower in seen
            or lower in ('connection', 'content-length', 'host', 'transfer-encoding')
            or len(field_value.encode('utf-8')) > 8192
            or any(
                (ord(ch) < 32 and ch != '\t') or ord(ch) == 127
                for ch in field_value
            )
        ):
            raise ValueError('invalid or URLSession-managed request header: %r' % name)
        seen.add(lower)
        total += len(name.encode('utf-8')) + len(field_value.encode('utf-8'))
        if total > 32 * 1024:
            raise ValueError('request headers exceed the 32 KiB metadata budget')
        result[name] = field_value
    return result


def _sha256(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError('sha256 must be a string')
    value = value.strip().lower()
    if len(value) != 64 or any(ch not in '0123456789abcdef' for ch in value):
        raise ValueError('sha256 must be a 64-character hexadecimal string')
    return value


def download(
    url,
    destination_path,
    task_id=None,
    *,
    method='GET',
    headers=None,
    sha256=None
):
    """Start a durable background download and return its task ID.

    The original three positional arguments remain source compatible. Optional
    request controls and checksum validation are keyword-only.
    """
    from miniapp_security import (
        require_file_path,
        require_network_url,
        workspace_relative_write_path,
    )

    require_network_url(url, operation='background_download.download')
    destination_path = require_file_path(
        destination_path,
        operation='background_download destination',
        write=True,
    )
    normalized_task_id = _task_id(task_id)
    normalized_headers = _headers(headers)
    normalized_sha256 = _sha256(sha256)
    payload = {
        'url': url,
        'destination_path': destination_path,
        'method': _method(method, upload=False),
    }
    if normalized_task_id is not None:
        payload['task_id'] = normalized_task_id
    if normalized_headers is not None:
        payload['headers'] = normalized_headers
    if normalized_sha256 is not None:
        payload['sha256'] = normalized_sha256
    relative_path = workspace_relative_write_path(destination_path)
    if relative_path is not None:
        payload['destination_relative_path'] = relative_path
    result = _invoke('download', payload)
    return result.get('task_id') if isinstance(result, dict) else result


def upload(
    url,
    source_path,
    task_id=None,
    *,
    method='POST',
    headers=None,
    sha256=None
):
    """Spool a file into host storage and start a durable background upload."""
    from miniapp_security import require_file_path, require_network_url

    require_network_url(url, operation='background_download.upload')
    source_path = require_file_path(
        source_path,
        operation='background_download upload source',
        write=False,
    )
    normalized_task_id = _task_id(task_id)
    normalized_headers = _headers(headers)
    normalized_sha256 = _sha256(sha256)
    payload = {
        'url': url,
        'source_path': source_path,
        'method': _method(method, upload=True),
    }
    if normalized_task_id is not None:
        payload['task_id'] = normalized_task_id
    if normalized_headers is not None:
        payload['headers'] = normalized_headers
    if normalized_sha256 is not None:
        payload['sha256'] = normalized_sha256
    result = _invoke('upload', payload)
    return result.get('task_id') if isinstance(result, dict) else result


def status(task_id):
    """Return detailed state and bounded event history for one owned task."""
    return _invoke('status', {'task_id': _task_id(task_id, required=True)})


def list(*, state=None, kind=None, limit=100):
    """List compact summaries for tasks owned by the current MiniApp."""
    if state is not None and state not in _STATES:
        raise ValueError('unknown transfer state filter: %r' % state)
    if kind is not None and kind not in _KINDS:
        raise ValueError('unknown transfer kind filter: %r' % kind)
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError('limit must be an integer')
    if not 1 <= limit <= 256:
        raise ValueError('limit must be between 1 and 256')
    result = _invoke('list', {'state': state, 'kind': kind, 'limit': limit})
    return result if isinstance(result, _LIST_TYPE) else []


def cancel(task_id):
    """Cancel an owned running task; unknown/terminal IDs remain a no-op."""
    _invoke('cancel', {'task_id': _task_id(task_id, required=True)})


def pause(task_id):
    """Request a resumable pause for a download and return current status."""
    return _invoke('pause', {'task_id': _task_id(task_id, required=True)})


def resume(task_id):
    """Resume a paused/failed download from persisted resume data."""
    return _invoke('resume', {'task_id': _task_id(task_id, required=True)})


def retry(task_id, *, headers=None):
    """Retry a failed task; re-supply any sensitive request headers."""
    payload = {
        'task_id': _task_id(task_id, required=True),
    }
    normalized_headers = _headers(headers)
    if normalized_headers is not None:
        payload['headers'] = normalized_headers
    return _invoke('retry', payload)
