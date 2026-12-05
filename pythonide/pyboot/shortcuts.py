"""
shortcuts — Run Apple Shortcuts and open system URLs.

Run Python Script passes input-file paths through ordinary ``sys.argv`` and
automatically returns files written in the working directory. The file helper
functions below remain optional compatibility helpers; ``output_file()`` also
resolves to the current working directory during a normal in-app run.

Usage::

    import shortcuts

    shortcuts.run_shortcut('My Shortcut')
    shortcuts.open_url('https://apple.com')
    shortcuts.open_settings()
"""

import ctypes
import json
import os
import shutil

__all__ = [
    'run_shortcut',
    'open_url',
    'open_settings',
    'input_files',
    'output_file',
    'return_file',
]

_RUN_MANIFEST_ENV = 'PYTHONIDE_SHORTCUT_RUN_MANIFEST'
_MESSAGES_ENV = 'PYTHONIDE_SHORTCUT_MESSAGES'
_DEFAULT_MAXIMUM_OUTPUT_NAME_BYTES = 180

_lib = None

def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.shortcuts_run.restype = ctypes.c_bool
        _lib.shortcuts_run.argtypes = [ctypes.c_char_p]
        _lib.shortcuts_open_url.restype = ctypes.c_bool
        _lib.shortcuts_open_url.argtypes = [ctypes.c_char_p]
        _lib.shortcuts_open_settings.restype = ctypes.c_bool
        _lib.shortcuts_open_settings.argtypes = []
        return _lib
    except Exception as e:
        print(f"[shortcuts] bridge init failed: {e}")
        return None

def run_shortcut(name):
    """Run an Apple Shortcut by name. Opens Shortcuts app."""
    lib = _init_lib()
    return bool(lib.shortcuts_run(name.encode('utf-8'))) if lib else False

def open_url(url):
    """Open any URL (web, deep link, app scheme)."""
    lib = _init_lib()
    return bool(lib.shortcuts_open_url(url.encode('utf-8'))) if lib else False

def open_settings():
    """Open the app's Settings page."""
    lib = _init_lib()
    return bool(lib.shortcuts_open_settings()) if lib else False


def _message(key, fallback):
    try:
        messages = json.loads(os.environ.get(_MESSAGES_ENV, ''))
        value = messages.get(key)
        if isinstance(value, str) and value:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    return fallback


def _run_context():
    manifest_path = os.environ.get(_RUN_MANIFEST_ENV, '')
    if not manifest_path:
        return None
    try:
        with open(manifest_path, 'r', encoding='utf-8') as manifest_file:
            context = json.load(manifest_file)
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(_message(
            'contextUnavailable',
            'The Shortcut file context is unavailable.',
        )) from exc
    if context.get('schemaVersion') != 1:
        raise RuntimeError(_message(
            'contextVersionUnsupported',
            'This Shortcut file context version is not supported.',
        ))
    return context


def input_files():
    """Return absolute paths for files supplied to the current Shortcut run."""
    context = _run_context()
    if context is None:
        return []
    input_directory = context.get('inputDirectory', '')
    names = context.get('inputFiles', [])
    if not isinstance(input_directory, str) or not isinstance(names, list):
        raise RuntimeError(_message(
            'contextInvalid',
            'The Shortcut file context is invalid.',
        ))
    return [os.path.join(input_directory, name) for name in names]


def _safe_output_name(name, maximum_bytes):
    if not isinstance(name, str):
        raise TypeError(_message(
            'outputNameMustBeString',
            'The output filename must be a string.',
        ))
    if (
        not name
        or name in ('.', '..')
        or os.path.isabs(name)
        or '/' in name
        or '\\' in name
        or any(ord(character) < 32 or 0x7f <= ord(character) <= 0x9f for character in name)
    ):
        raise ValueError(_message(
            'outputNameInvalid',
            'The output filename cannot contain a path or control characters.',
        ))
    if len(name.encode('utf-8')) > maximum_bytes:
        raise ValueError(_message(
            'outputNameTooLong',
            'The output filename is too long.',
        ))
    return name


def _output_path(name, context):
    if context is None:
        return os.path.abspath(_safe_output_name(
            name,
            _DEFAULT_MAXIMUM_OUTPUT_NAME_BYTES,
        ))
    output_directory = context.get('outputDirectory', '')
    if not isinstance(output_directory, str) or not output_directory:
        raise RuntimeError(_message(
            'outputDirectoryUnavailable',
            'The Shortcut output directory is unavailable.',
        ))
    maximum_name_bytes = context.get(
        'maximumOutputFileNameBytes',
        _DEFAULT_MAXIMUM_OUTPUT_NAME_BYTES,
    )
    if not isinstance(maximum_name_bytes, int) or maximum_name_bytes < 1:
        raise RuntimeError(_message(
            'contextInvalid',
            'The Shortcut file context is invalid.',
        ))
    return os.path.join(
        output_directory,
        _safe_output_name(name, maximum_name_bytes),
    )


def output_file(name):
    """Return a writable result path, or a normal cwd path outside Shortcuts."""
    return _output_path(name, _run_context())


def return_file(path, name=None):
    """Return an existing file; outside Shortcuts this is a validated no-op."""
    source = os.path.abspath(os.fspath(path))
    if not os.path.isfile(source) or os.path.islink(source):
        raise ValueError(_message(
            'regularFileOnly',
            'Only regular files can be returned.',
        ))
    context = _run_context()
    if context is None:
        return source
    target_name = os.path.basename(source) if name is None else name
    destination = _output_path(target_name, context)
    if os.path.realpath(source) != os.path.realpath(destination):
        shutil.copy2(source, destination)
    return destination
