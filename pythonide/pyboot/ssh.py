"""ssh — SSH command execution and SFTP file transfer (NSRemoteShell)."""

import ctypes
import json
import math

from appui_resources import FileResource
from appui_resources import resolve_file_resource
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'status', 'connect', 'execute', 'upload', 'download', 'disconnect',
    'connect_async', 'execute_async', 'upload_async', 'download_async',
    'disconnect_async', 'SSHError',
]

_lib = None


class SSHError(RuntimeError):
    def __init__(self, message, code=None, domain='SSHMiniAppBridge'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.ssh_invoke_json.restype = ctypes.c_void_p
        _lib.ssh_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.ssh_free_string.restype = None
        _lib.ssh_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise SSHError('Native ssh bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.ssh_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise SSHError('Native ssh bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.ssh_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise SSHError(
        response.get('error') or 'SSH operation failed.',
        code=response.get('code'),
        domain=response.get('domain') or 'SSHMiniAppBridge',
    )


def _text(value, label, maximum, *, allow_empty=False):
    if not isinstance(value, str):
        raise TypeError(f'{label} must be a string')
    if not value and not allow_empty:
        raise ValueError(f'{label} must not be empty')
    if '\x00' in value or len(value.encode('utf-8')) > maximum:
        raise ValueError(f'{label} is invalid or too large')
    return value


def _timeout(value, maximum=600):
    value = float(value)
    if not math.isfinite(value) or value <= 0 or value > maximum:
        raise ValueError(f'timeout must be between 0 and {maximum} seconds')
    return value


def _maximum_bytes(value, maximum=1024 * 1024 * 1024):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError('max_bytes must be an integer')
    if value <= 0 or value > maximum:
        raise ValueError(f'max_bytes must be between 1 and {maximum}')
    return value


def status():
    return dict(_invoke('status') or {})


def connect(host, username, password=None, port=22, private_key=None, passphrase=None,
            *, private_key_file=None, timeout=300):
    """Connect and return a ``session_id`` string."""
    host = _text(host, 'host', 253)
    username = _text(username, 'username', 512)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('port must be between 1 and 65535')
    timeout = _timeout(timeout, 300)
    if password is not None:
        password = _text(password, 'password', 65_536, allow_empty=True)
    if passphrase is not None:
        passphrase = _text(passphrase, 'passphrase', 65_536, allow_empty=True)
    if private_key_file is not None:
        if private_key is not None:
            raise ValueError('provide private_key or private_key_file, not both')
        key_path = resolve_file_resource(
            private_key_file, operation='read SSH private key', access='read', must_exist=True,
        )
        with open(key_path, 'rb') as key_file:
            key_data = key_file.read(1_048_577)
        if len(key_data) > 1_048_576:
            raise ValueError('private_key_file is limited to 1 MiB')
        private_key = key_data.decode('utf-8')
    if private_key is not None:
        private_key = _text(private_key, 'private_key', 1_048_576)
    if password is None and private_key is None:
        raise ValueError('password, private_key, or private_key_file is required')
    result = _invoke('connect', {
        'host': host, 'port': int(port), 'username': username,
        'password': password, 'private_key': private_key, 'passphrase': passphrase,
        'timeout': timeout,
    })
    return result.get('session_id') if isinstance(result, dict) else result


def execute(session_id, command, timeout=30, *, max_bytes=8 * 1024 * 1024):
    """Run a remote command. Returns ``{'stdout', 'exit_code'}``."""
    session_id = _text(session_id, 'session_id', 128)
    command = _text(command, 'command', 65_536)
    timeout = _timeout(timeout)
    max_bytes = _maximum_bytes(max_bytes, 32 * 1024 * 1024)
    return _invoke('execute', {
        'session_id': session_id, 'command': command, 'timeout': timeout,
        'max_bytes': max_bytes,
    })


def upload(session_id, local_path, remote_path, *, timeout=120,
           max_bytes=256 * 1024 * 1024):
    """Upload a local file to the remote path."""
    session_id = _text(session_id, 'session_id', 128)
    remote_path = _text(remote_path, 'remote_path', 4096)
    timeout = _timeout(timeout)
    max_bytes = _maximum_bytes(max_bytes)
    local_path = resolve_file_resource(
        local_path,
        operation='read SSH upload',
        access='read',
        must_exist=True,
    )
    _invoke('upload', {
        'session_id': session_id, 'local_path': local_path,
        'remote_path': remote_path, 'timeout': timeout, 'max_bytes': max_bytes,
    })


def download(session_id, remote_path, local_path, *, timeout=120,
             max_bytes=256 * 1024 * 1024):
    """Download a remote file to a local path."""
    session_id = _text(session_id, 'session_id', 128)
    remote_path = _text(remote_path, 'remote_path', 4096)
    timeout = _timeout(timeout)
    max_bytes = _maximum_bytes(max_bytes)
    local_path = resolve_file_resource(
        local_path,
        operation='write SSH download',
        access='write',
    )
    _invoke('download', {
        'session_id': session_id, 'remote_path': remote_path,
        'local_path': local_path, 'timeout': timeout, 'max_bytes': max_bytes,
    })


def disconnect(session_id):
    """Close an SSH session."""
    session_id = _text(session_id, 'session_id', 128)
    _invoke('disconnect', {'session_id': session_id})


def connect_async(host, username, password=None, port=22, private_key=None,
                  passphrase=None, *, private_key_file=None, timeout=300, budget=None):
    timeout = _timeout(timeout, 300)
    effective = constrained_budget(
        budget,
        max_bytes=64 * 1024,
        timeout_seconds=timeout,
        max_concurrent=8,
    )
    session_box = {'id': None}

    def cancel():
        if session_box['id']:
            disconnect(session_box['id'])

    def worker(report):
        session_id = connect(
            host, username, password, port, private_key, passphrase,
            private_key_file=private_key_file,
            timeout=min(timeout, effective.timeout_seconds or timeout),
        )
        session_box['id'] = session_id
        if report.is_cancelled():
            disconnect(session_id)
            return None
        return session_id

    return _submit_operation('ssh', 'connect', worker, cancel=cancel, budget=effective)


def execute_async(session_id, command, timeout=30, *, budget=None):
    timeout = _timeout(timeout)
    effective = constrained_budget(
        budget,
        max_bytes=8 * 1024 * 1024,
        timeout_seconds=timeout,
        max_concurrent=8,
    )
    return _submit_operation(
        'ssh', 'execute',
        lambda report: execute(
            session_id, command,
            min(timeout, effective.timeout_seconds or timeout),
            max_bytes=min(effective.max_bytes or 8 * 1024 * 1024, 32 * 1024 * 1024),
        ),
        cancel=lambda: disconnect(session_id), budget=effective,
    )


def upload_async(session_id, local_path, remote_path, *, timeout=120, budget=None):
    timeout = _timeout(timeout)
    effective = constrained_budget(
        budget,
        max_bytes=256 * 1024 * 1024,
        timeout_seconds=timeout,
        max_concurrent=8,
    )
    return _submit_operation(
        'ssh', 'upload',
        lambda report: upload(
            session_id, local_path, remote_path,
            timeout=min(timeout, effective.timeout_seconds or timeout),
            max_bytes=effective.max_bytes or 256 * 1024 * 1024,
        ),
        cancel=lambda: disconnect(session_id), budget=effective,
    )


def download_async(session_id, remote_path, local_path, *, timeout=120, budget=None):
    timeout = _timeout(timeout)
    effective = constrained_budget(
        budget,
        max_bytes=256 * 1024 * 1024,
        timeout_seconds=timeout,
        max_concurrent=8,
    )
    destination = resolve_file_resource(
        local_path, operation='write SSH download', access='write',
    )

    def worker(report):
        download(
            session_id, remote_path, destination,
            timeout=min(timeout, effective.timeout_seconds or timeout),
            max_bytes=effective.max_bytes or 256 * 1024 * 1024,
        )
        return destination

    return _submit_operation(
        'ssh', 'download', worker,
        cancel=lambda: disconnect(session_id), budget=effective,
    )


def disconnect_async(session_id, *, budget=None):
    return _submit_operation(
        'ssh', 'disconnect', lambda report: disconnect(session_id),
        budget=constrained_budget(
            budget, max_bytes=4096, timeout_seconds=10, max_concurrent=8
        ),
    )
