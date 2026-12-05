"""
speech_recognition — convert speech to text (SFSpeechRecognizer).

Two modes:
  - Live microphone transcription: ``start()`` then poll ``text()`` / ``status()``,
    finish with ``stop()``.
  - File transcription: ``recognize_file(path)`` returns the full transcript.

Requires speech-recognition permission (and microphone permission for live
mode). Request them with the ``permission`` module first.

Usage::

    import speech_recognition as sr
    import permission

    if permission.request('speech') and permission.request('microphone'):
        sr.start(locale='zh-CN')
        # ... user speaks, poll for partial results ...
        print(sr.text())
        final = sr.stop()
        print('final:', final)

    # File transcription
    transcript = sr.recognize_file('/path/to/audio.m4a', locale='en-US')
"""

import ctypes
import json
import threading
import time

from miniapp_security import require, require_file_path
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'is_available', 'supported_locales',
    'start', 'status', 'text', 'is_listening', 'stop', 'cancel',
    'recognize_file', 'permission_status', 'listen', 'recognize_file_async',
    'SpeechRecognitionError',
]

_lib = None


class SpeechRecognitionError(RuntimeError):
    """Raised when the native speech-recognition bridge reports a failure."""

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
        _lib.speech_recognition_invoke_json.restype = ctypes.c_void_p
        _lib.speech_recognition_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.speech_recognition_free_string.restype = None
        _lib.speech_recognition_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise SpeechRecognitionError('Native speech recognition bridge is unavailable.')

    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    ptr = lib.speech_recognition_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise SpeechRecognitionError('Native speech recognition bridge returned no response.')

    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.speech_recognition_free_string(ptr)

    if not text_value:
        raise SpeechRecognitionError('Native speech recognition bridge returned an empty response.')

    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise SpeechRecognitionError(
        response.get('error') or 'Speech recognition operation failed.',
        code=response.get('code'),
        domain=response.get('domain'),
    )


def is_available():
    """Return ``True`` if speech recognition is available on this device/locale."""
    try:
        result = _invoke('is_available')
    except SpeechRecognitionError:
        return False
    if isinstance(result, dict):
        return bool(result.get('available'))
    return bool(result)


def supported_locales():
    """Return the list of supported BCP-47 locale identifiers (e.g. ``'en-US'``)."""
    result = _invoke('supported_locales')
    if isinstance(result, dict):
        return list(result.get('locales', []))
    return list(result or [])


def start(locale='en-US', on_device=False, partial=True):
    """Begin live microphone transcription.

    - ``locale``: BCP-47 identifier, e.g. ``'en-US'`` / ``'zh-CN'``.
    - ``on_device``: prefer on-device recognition (no network) when supported.
    - ``partial``: emit partial (interim) results while listening.

    Requires speech and microphone permission. Returns ``True`` on success.
    """
    require('microphone', operation='start live speech recognition')
    result = _invoke('start', {
        'locale': locale,
        'on_device': bool(on_device),
        'partial': bool(partial),
    })
    if isinstance(result, dict):
        return bool(result.get('listening', True))
    return True


def status():
    """Return ``{'listening', 'transcript', 'is_final', 'error'}`` for live mode."""
    return _invoke('status')


def text():
    """Return the latest (partial or final) transcript while listening."""
    try:
        st = status()
    except SpeechRecognitionError:
        return ''
    return str(st.get('transcript', '')) if isinstance(st, dict) else ''


def is_listening():
    """Return ``True`` while live transcription is active."""
    try:
        st = status()
    except SpeechRecognitionError:
        return False
    return bool(st.get('listening')) if isinstance(st, dict) else False


def stop():
    """Stop live transcription and return the final transcript string."""
    result = _invoke('stop')
    if isinstance(result, dict):
        return str(result.get('transcript', ''))
    return str(result or '')


def cancel():
    """Stop live transcription immediately and discard the in-progress result."""
    _invoke('cancel')


def recognize_file(path, locale='en-US', on_device=False):
    """Transcribe an audio file and return the full transcript string."""
    require('media', operation='recognize speech from an audio file')
    path = require_file_path(path, operation='read speech-recognition audio')
    result = _invoke('recognize_file', {
        'path': path,
        'locale': locale,
        'on_device': bool(on_device),
    })
    if isinstance(result, dict):
        return str(result.get('transcript', ''))
    return str(result or '')


def permission_status():
    import permission
    return {
        'speech': permission.status('speech'),
        'microphone': permission.status('microphone'),
    }


def listen(
    seconds, locale='en-US', on_device=False, partial=True, *,
    poll_interval=0.2, budget=None
):
    """Run bounded live recognition with observable partial transcripts."""
    seconds = float(seconds)
    interval = float(poll_interval)
    if seconds <= 0 or seconds > 595:
        raise ValueError('seconds must be between 0 and 595')
    if interval < 0.05 or interval > seconds:
        raise ValueError('poll_interval must be between 0.05 and seconds')
    stopped = threading.Event()

    def cancel_listening():
        stopped.set()
        cancel()

    def worker(report):
        start(locale=locale, on_device=on_device, partial=partial)
        deadline = time.monotonic() + seconds
        previous = None
        while not stopped.is_set() and time.monotonic() < deadline:
            value = status()
            transcript = str(value.get('transcript', ''))
            if transcript != previous:
                report({
                    'transcript': transcript,
                    'is_final': bool(value.get('is_final', False)),
                    'complete': False,
                })
                previous = transcript
            if value.get('is_final'):
                return transcript
            stopped.wait(min(interval, max(0, deadline - time.monotonic())))
        if stopped.is_set():
            return None
        return stop()

    return _submit_operation(
        'speech_recognition', 'listen', worker, cancel=cancel_listening,
        budget=constrained_budget(
            budget, timeout_seconds=seconds + 5, max_concurrent=1
        ),
    )


def recognize_file_async(
    path, locale='en-US', on_device=False, *, budget=None
):
    return _submit_operation(
        'speech_recognition', 'recognize_file',
        lambda report: recognize_file(
            path, locale=locale, on_device=on_device
        ),
        cancel=cancel,
        budget=constrained_budget(
            budget, timeout_seconds=120, max_concurrent=1
        ),
    )
