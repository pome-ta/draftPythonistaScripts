"""
audio_recorder — record microphone audio to a file (AVAudioRecorder).

Records to an ``.m4a`` (AAC), ``.caf``, or ``.wav`` file inside the app's
Documents directory. Requires microphone permission; request it first with the
``permission`` module.

Usage::

    import audio_recorder
    import permission

    if permission.request('microphone'):
        path = audio_recorder.start()      # begins recording, returns file path
        # ... later ...
        info = audio_recorder.stop()        # {'path', 'duration', 'size', 'format'}
        print(info['path'], info['duration'])

Live metering while recording::

    st = audio_recorder.status()
    # {'recording': True, 'paused': False, 'duration': 3.2,
    #  'average_power': -22.0, 'peak_power': -8.0, 'path': '...'}
"""

import ctypes
import json
import threading
import time

from miniapp_security import require_file_path
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'start', 'stop', 'pause', 'resume', 'cancel',
    'status', 'is_recording', 'duration', 'metering',
    'permission_status', 'start_async', 'stop_async', 'record',
    'AudioRecorderError',
]

_lib = None


class AudioRecorderError(RuntimeError):
    """Raised when the native audio recorder bridge reports a failure."""

    def __init__(self, message, code=None, domain=None):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.audio_recorder_invoke_json.restype = ctypes.c_void_p
        _lib.audio_recorder_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.audio_recorder_free_string.restype = None
        _lib.audio_recorder_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise AudioRecorderError('Native audio recorder bridge is unavailable.')

    if payload is None:
        payload_bytes = None
    else:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    ptr = lib.audio_recorder_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise AudioRecorderError('Native audio recorder bridge returned no response.')

    try:
        text = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.audio_recorder_free_string(ptr)

    if not text:
        raise AudioRecorderError('Native audio recorder bridge returned an empty response.')

    response = json.loads(text)
    if response.get('ok'):
        return response.get('result')
    raise AudioRecorderError(
        response.get('error') or 'Audio recorder operation failed.',
        code=response.get('code'),
        domain=response.get('domain'),
    )


def start(path=None, format='m4a', quality='high', sample_rate=44100, channels=1):
    """Begin recording microphone audio and return the destination file path.

    - ``path``: optional file path; when omitted a timestamped file is created
      in the Documents directory using ``format`` as the extension.
    - ``format``: ``'m4a'`` (AAC, default), ``'caf'``, or ``'wav'``.
    - ``quality``: ``'low'`` / ``'medium'`` / ``'high'`` / ``'max'``.
    - ``sample_rate``: samples per second (e.g. 44100, 48000).
    - ``channels``: 1 (mono) or 2 (stereo).

    Requires microphone permission. Raises :class:`AudioRecorderError` if a
    recording is already active or permission is unavailable.
    """
    format = str(format).lower()
    quality = str(quality).lower()
    if format not in {'m4a', 'caf', 'wav'}:
        raise ValueError("format must be 'm4a', 'caf', or 'wav'")
    if quality not in {'low', 'medium', 'high', 'max'}:
        raise ValueError("quality must be 'low', 'medium', 'high', or 'max'")
    sample_rate = int(sample_rate)
    channels = int(channels)
    if not 8000 <= sample_rate <= 192000:
        raise ValueError('sample_rate must be between 8000 and 192000')
    if channels not in {1, 2}:
        raise ValueError('channels must be 1 or 2')
    if path is not None:
        path = require_file_path(
            path,
            operation='write audio recording',
            write=True,
        )
    result = _invoke('start', {
        'path': path,
        'format': format,
        'quality': quality,
        'sample_rate': sample_rate,
        'channels': channels,
    })
    if isinstance(result, dict):
        return result.get('path')
    return result


def stop():
    """Stop recording and return ``{'path', 'duration', 'size', 'format'}``.

    Returns ``None`` if no recording was active.
    """
    return _invoke('stop')


def pause():
    """Pause the active recording. No-op if not recording."""
    _invoke('pause')


def resume():
    """Resume a paused recording."""
    _invoke('resume')


def cancel():
    """Stop recording and delete the partial file without returning it."""
    _invoke('cancel')


def status():
    """Return current recorder state.

    ``{'recording': bool, 'paused': bool, 'duration': float,
       'average_power': float, 'peak_power': float, 'path': str | None}``
    Power values are in dBFS (0 is loudest, negative is quieter).
    """
    return _invoke('status')


def is_recording():
    """Return ``True`` while a recording is active (and not paused)."""
    try:
        st = status()
    except AudioRecorderError:
        return False
    return bool(st.get('recording')) and not bool(st.get('paused')) if isinstance(st, dict) else False


def duration():
    """Return the elapsed recording time in seconds (0.0 when idle)."""
    try:
        st = status()
    except AudioRecorderError:
        return 0.0
    return float(st.get('duration', 0.0)) if isinstance(st, dict) else 0.0


def metering():
    """Return ``{'average': dBFS, 'peak': dBFS}`` for the current input level."""
    try:
        st = status()
    except AudioRecorderError:
        return {'average': 0.0, 'peak': 0.0}
    if isinstance(st, dict):
        return {
            'average': float(st.get('average_power', 0.0)),
            'peak': float(st.get('peak_power', 0.0)),
        }
    return {'average': 0.0, 'peak': 0.0}


def permission_status():
    """Return the canonical microphone permission record."""
    import permission
    return permission.status('microphone')


def start_async(
    path=None, format='m4a', quality='high', sample_rate=44100, channels=1,
    *, budget=None
):
    return _submit_operation(
        'audio_recorder', 'start',
        lambda report: start(
            path, format=format, quality=quality,
            sample_rate=sample_rate, channels=channels,
        ),
        cancel=cancel,
        budget=constrained_budget(
            budget, max_bytes=256 * 1024,
            timeout_seconds=30, max_concurrent=1,
        ),
    )


def stop_async(*, budget=None):
    return _submit_operation(
        'audio_recorder', 'stop', lambda report: stop(),
        cancel=cancel,
        budget=constrained_budget(
            budget, max_bytes=256 * 1024,
            timeout_seconds=30, max_concurrent=1,
        ),
    )


def record(
    seconds, path=None, format='m4a', quality='high', sample_rate=44100,
    channels=1, *, metering_interval=0.25, budget=None
):
    """Record for a bounded duration and publish metering partial results."""
    seconds = float(seconds)
    interval = float(metering_interval)
    if seconds <= 0 or seconds > 595:
        raise ValueError('seconds must be between 0 and 595')
    if interval < 0.05 or interval > seconds:
        raise ValueError('metering_interval must be between 0.05 and seconds')
    stopped = threading.Event()

    def cancel_recording():
        stopped.set()
        cancel()

    def worker(report):
        destination = start(
            path, format=format, quality=quality,
            sample_rate=sample_rate, channels=channels,
        )
        deadline = time.monotonic() + seconds
        while not stopped.is_set() and time.monotonic() < deadline:
            state = status()
            report({
                'path': destination,
                'duration': state.get('duration', 0.0),
                'average_power': state.get('average_power', 0.0),
                'peak_power': state.get('peak_power', 0.0),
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
        'audio_recorder', 'record', worker, cancel=cancel_recording,
        budget=constrained_budget(
            budget, max_bytes=1024 * 1024,
            timeout_seconds=seconds + 5, max_concurrent=1,
        ),
    )
