"""video_recorder — record video to a file (AVCaptureMovieFileOutput)."""

import ctypes
import json
import threading
import time

from miniapp_security import require_file_path
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'start', 'stop', 'cancel', 'status', 'permission_status',
    'start_async', 'stop_async', 'record', 'VideoRecorderError',
]

_lib = None


class VideoRecorderError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.video_recorder_invoke_json.restype = ctypes.c_void_p
        _lib.video_recorder_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.video_recorder_free_string.restype = None
        _lib.video_recorder_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise VideoRecorderError('Native video_recorder bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.video_recorder_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise VideoRecorderError('Native video_recorder bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.video_recorder_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise VideoRecorderError(response.get('error') or 'Video recorder operation failed.', code=response.get('code'))


def start(path=None, camera='back', quality='high'):
    """Start recording video. Returns the output file path."""
    if path is not None:
        path = require_file_path(
            path,
            operation='write video recording',
            write=True,
        )
    result = _invoke('start', {'path': path, 'camera': camera, 'quality': quality})
    return result.get('path') if isinstance(result, dict) else result


def stop():
    """Stop recording and return ``{'path', 'duration', 'size'}``."""
    return _invoke('stop')


def cancel():
    """Stop and delete the partial recording."""
    _invoke('cancel')


def status():
    """Return ``{'recording', 'duration', 'path'}``."""
    return _invoke('status')


def permission_status():
    import permission
    return {
        'camera': permission.status('camera'),
        'microphone': permission.status('microphone'),
    }


def start_async(path=None, camera='back', quality='high', *, budget=None):
    return _submit_operation(
        'video_recorder', 'start',
        lambda report: start(path, camera=camera, quality=quality),
        cancel=cancel,
        budget=constrained_budget(
            budget, max_bytes=256 * 1024,
            timeout_seconds=30, max_concurrent=1,
        ),
    )


def stop_async(*, budget=None):
    return _submit_operation(
        'video_recorder', 'stop', lambda report: stop(),
        cancel=cancel,
        budget=constrained_budget(
            budget, max_bytes=256 * 1024,
            timeout_seconds=30, max_concurrent=1,
        ),
    )


def record(
    seconds, path=None, camera='back', quality='high', *,
    progress_interval=0.25, budget=None
):
    """Record front/back video for a bounded duration with progress snapshots."""
    seconds = float(seconds)
    interval = float(progress_interval)
    if seconds <= 0 or seconds > 595:
        raise ValueError('seconds must be between 0 and 595')
    if interval < 0.1 or interval > seconds:
        raise ValueError('progress_interval must be between 0.1 and seconds')
    stopped = threading.Event()

    def cancel_recording():
        stopped.set()
        cancel()

    def worker(report):
        destination = start(path, camera=camera, quality=quality)
        deadline = time.monotonic() + seconds
        while not stopped.is_set() and time.monotonic() < deadline:
            value = status()
            report({
                'path': destination,
                'duration': value.get('duration', 0.0),
                'complete': False,
            })
            stopped.wait(min(interval, max(0, deadline - time.monotonic())))
        if stopped.is_set():
            return None
        result = stop()
        if isinstance(result, dict):
            result['complete'] = True
        return result

    return _submit_operation(
        'video_recorder', 'record', worker, cancel=cancel_recording,
        budget=constrained_budget(
            budget, max_bytes=1024 * 1024,
            timeout_seconds=seconds + 5, max_concurrent=1,
        ),
    )
