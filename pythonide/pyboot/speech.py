"""
speech — Text-to-speech synthesis.

Usage::

    import speech

    speech.say('Hello world!')
    speech.say('你好', language='zh-CN', rate=0.5)

    voices = speech.available_voices()
"""

import ctypes
import json
import math

from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation
from native_bridge_string import configure_owned_results

__all__ = [
    'say', 'stop', 'pause', 'resume', 'is_speaking', 'available_voices',
    'status', 'release', 'say_async', 'SpeechError',
]

_lib = None


class SpeechError(RuntimeError):
    def __init__(self, message, code=None, domain='SpeechBridge'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        _lib.speech_say.restype = None
        _lib.speech_say.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_bool,
        ]

        _lib.speech_stop.restype = None
        _lib.speech_stop.argtypes = []

        _lib.speech_pause.restype = None
        _lib.speech_pause.argtypes = []

        _lib.speech_resume.restype = None
        _lib.speech_resume.argtypes = []

        _lib.speech_is_speaking.restype = ctypes.c_bool
        _lib.speech_is_speaking.argtypes = []

        configure_owned_results(_lib, 'speech_available_voices')
        _lib.speech_available_voices.argtypes = []

        _lib.speech_invoke_json.restype = ctypes.c_void_p
        _lib.speech_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.speech_free_string.restype = None
        _lib.speech_free_string.argtypes = [ctypes.c_void_p]

        return _lib
    except Exception as e:
        print(f"[speech] bridge init failed: {e}")
        return None


def say(text, language=None, rate=0.5, pitch=1.0, volume=1.0, wait=False):
    """Speak the given text.

    Args:
        text: Text to speak.
        language: BCP-47 language tag (e.g. 'en-US', 'zh-CN'). None for default.
        rate: Speech rate 0.0–1.0 (default 0.5).
        pitch: Voice pitch 0.5–2.0 (default 1.0).
        volume: Volume 0.0–1.0 (default 1.0).
        wait: If True, block until speaking finishes.
    """
    lib = _init_lib()
    if not lib:
        return
    lang_ptr = language.encode('utf-8') if language else None
    lib.speech_say(
        text.encode('utf-8'), lang_ptr,
        float(rate), float(pitch), float(volume), bool(wait))


def stop():
    """Stop speaking immediately."""
    lib = _init_lib()
    if lib:
        lib.speech_stop()


def pause():
    """Pause speech."""
    lib = _init_lib()
    if lib:
        lib.speech_pause()


def resume():
    """Resume paused speech."""
    lib = _init_lib()
    if lib:
        lib.speech_resume()


def is_speaking():
    """Return True if currently speaking."""
    lib = _init_lib()
    return bool(lib.speech_is_speaking()) if lib else False


def available_voices():
    """Return list of available voice identifiers."""
    lib = _init_lib()
    if not lib:
        return []
    r = lib.speech_available_voices()
    if r:
        raw = r.decode('utf-8')
        try:
            return json.loads(raw)
        except Exception:
            return [raw] if raw else []
    return []


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise SpeechError('Native speech bridge is unavailable.', 'bridge_unavailable')
    encoded = None
    if payload is not None:
        encoded = json.dumps(
            payload, ensure_ascii=False, separators=(',', ':')
        ).encode('utf-8')
    pointer = lib.speech_invoke_json(command.encode('utf-8'), encoded)
    if not pointer:
        raise SpeechError('Native speech bridge returned no response.', 'bridge_unavailable')
    try:
        response = json.loads(ctypes.string_at(pointer).decode('utf-8'))
    finally:
        lib.speech_free_string(pointer)
    if response.get('ok'):
        return response.get('result')
    raise SpeechError(
        response.get('error') or 'Speech operation failed.',
        response.get('code'),
        response.get('domain') or 'SpeechBridge',
    )


def status():
    """Return this run's speech-controller ownership and queue state."""
    return dict(_invoke('status') or {})


def release():
    """Stop speech and release the controller owned by this MiniApp run."""
    return dict(_invoke('release') or {})


def _checked_payload(text, language, rate, pitch, volume):
    if not isinstance(text, str) or not text or '\x00' in text:
        raise ValueError('text must be a non-empty string')
    if len(text.encode('utf-8')) > 256 * 1024:
        raise ValueError('text is limited to 256 KiB')
    if language is not None:
        if not isinstance(language, str) or '\x00' in language:
            raise TypeError('language must be a string or None')
        if len(language.encode('utf-8')) > 128:
            raise ValueError('language is limited to 128 bytes')

    def finite(value, label, minimum, maximum):
        value = float(value)
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValueError(
                f'{label} must be between {minimum} and {maximum}'
            )
        return value

    return {
        'text': text,
        'language': language,
        'rate': finite(rate, 'rate', 0, 1),
        'pitch': finite(pitch, 'pitch', 0.5, 2),
        'volume': finite(volume, 'volume', 0, 1),
        'wait': True,
    }


def say_async(
    text, language=None, rate=0.5, pitch=1.0, volume=1.0, *, budget=None
):
    """Speak to completion behind an owner-scoped cancellable handle."""
    payload = _checked_payload(text, language, rate, pitch, volume)
    return _submit_operation(
        'speech',
        'say',
        lambda report: _invoke('say', payload),
        cancel=stop,
        budget=constrained_budget(
            budget,
            max_bytes=512 * 1024,
            timeout_seconds=180,
            max_concurrent=1,
        ),
    )
