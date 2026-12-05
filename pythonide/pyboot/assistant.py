"""On-device generation with pre-collected context sources (iOS 26+)."""

import ctypes
import json

from native_module_runtime import constrained_budget, submit

__all__ = [
    'is_available', 'status', 'list_tools', 'run', 'cancel', 'run_async',
    'AssistantError',
]

_lib = None


class AssistantError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.assistant_invoke_json.restype = ctypes.c_void_p
        _lib.assistant_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.assistant_free_string.restype = None
        _lib.assistant_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise AssistantError('Native assistant bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.assistant_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise AssistantError('Native assistant bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.assistant_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise AssistantError(response.get('error') or 'Assistant operation failed.', code=response.get('code'))


def is_available():
    try:
        result = _invoke('is_available')
    except AssistantError:
        return False
    return bool(result.get('available')) if isinstance(result, dict) else bool(result)


def list_tools():
    """Return context-source descriptors; these do not execute actions."""
    result = _invoke('list_tools')
    if isinstance(result, dict):
        return list(result.get('tools', []))
    return list(result or [])


def status():
    """Return availability and owner-scoped controller state."""
    return dict(_invoke('status') or {})


def cancel():
    """Cancel this run's in-progress generation, if any."""
    return dict(_invoke('cancel') or {})


def run(prompt, tools=None):
    """Run an on-device generation with optional context-source names.

    ``tool_calls`` is always empty: the current built-ins only collect local
    context before generation and do not execute external actions.
    """
    prompt = str(prompt)
    if (
        not prompt.strip() or '\x00' in prompt
        or len(prompt.encode('utf-8')) > 16 * 1024
    ):
        raise ValueError('assistant prompt must be a bounded non-empty string')
    payload = {'prompt': prompt}
    supported_sources = {'current_time', 'device_name', 'battery_level'}
    if tools is not None:
        selected = [str(value).strip() for value in tools]
        if (
            len(selected) > 3 or len(set(selected)) != len(selected)
            or any(value not in supported_sources for value in selected)
        ):
            raise ValueError('tools contains an unsupported context source')
        payload['tools'] = selected
        allowed_sources = set(selected)
    else:
        allowed_sources = supported_sources
    result = _invoke('run', payload)
    if isinstance(result, dict):
        context_sources = [
            str(value) for value in result.get('context_sources', [])
            if str(value) in allowed_sources
        ]
        return {
            'text': str(result.get('text', '')),
            # Do not trust the bridge to describe executable actions.  R7's
            # Assistant surface only injects bounded, pre-collected context.
            'tool_calls': [],
            'context_sources': context_sources,
            'execution_mode': 'context_injection',
        }
    return {
        'text': str(result or ''),
        'tool_calls': [],
        'context_sources': [],
        'execution_mode': 'context_injection',
    }


def run_async(prompt, tools=None, *, budget=None):
    """Generate through a cancellable, timeout- and byte-bounded operation."""
    selected = None if tools is None else list(tools)
    return submit(
        'assistant', 'run', lambda: run(prompt, tools=selected),
        cancel=cancel,
        budget=constrained_budget(
            budget, timeout_seconds=120, max_bytes=1 * 1024 * 1024,
            max_concurrent=1,
        ),
    )
