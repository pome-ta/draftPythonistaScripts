"""Shared post-import callbacks for optional PythonIDE runtime integrations."""

import builtins
import sys
import threading

from runtime import ips_pro_libraries


_lock = threading.RLock()
_state = threading.local()
_callbacks = []
_installed_wrapper = None


def _matches(name, prefixes):
    if not isinstance(name, str):
        return False
    return any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes)


def _run_callbacks(imported_name=None):
    if getattr(_state, "running", False):
        return

    with _lock:
        callbacks = list(_callbacks)

    _state.running = True
    try:
        for prefixes, callback in callbacks:
            if imported_name is not None and not _matches(imported_name, prefixes):
                continue
            if imported_name is None and not any(
                _matches(module_name, prefixes) for module_name in sys.modules
            ):
                continue
            try:
                callback()
            except Exception:
                pass
    finally:
        _state.running = False


def install():
    """Install one chain-preserving import wrapper and return it."""
    global _installed_wrapper

    with _lock:
        current_import = builtins.__import__
        if current_import is _installed_wrapper:
            return current_import

        original_import = current_import

        def import_wrapper(name, globals=None, locals=None, fromlist=(), level=0):
            if not level:
                ips_pro_libraries.check_import(name)
            module = original_import(name, globals, locals, fromlist, level)
            _run_callbacks(name)
            return module

        import_wrapper._pythonide_lazy_import_wrapper = True
        import_wrapper._pythonide_original_import = original_import
        _installed_wrapper = import_wrapper
        builtins.__import__ = import_wrapper
        return import_wrapper


def register(prefixes, callback, apply_if_loaded=True):
    """Register an idempotent callback for one or more top-level imports."""
    if isinstance(prefixes, str):
        prefixes = (prefixes,)
    else:
        prefixes = tuple(prefixes)
    if not prefixes or not callable(callback):
        raise ValueError("prefixes and callback are required")

    entry = (prefixes, callback)
    with _lock:
        if entry not in _callbacks:
            _callbacks.append(entry)
    install()
    if apply_if_loaded:
        _run_callbacks()


def registered_prefixes():
    with _lock:
        return tuple(prefix for prefixes, _ in _callbacks for prefix in prefixes)
