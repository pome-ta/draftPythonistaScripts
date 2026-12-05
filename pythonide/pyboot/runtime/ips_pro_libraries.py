"""Import admission for the host's bundled Pro libraries. Importing never presents UI."""

import ctypes
from contextlib import contextmanager
from contextvars import ContextVar
import importlib
import importlib.machinery
import importlib.util
import json
import os
import sys


_libraries = {}
_bundle = None
_native = None
_checked_host = False
_denial_token = object()
_notebook_session = ContextVar("pythonide_library_session", default=None)


def install():
    global _bundle, _libraries, _native, _checked_host
    if _checked_host:
        return
    resources = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    bundle = resources.removesuffix("/Contents/Resources")
    if not bundle.endswith(".app"):
        _checked_host = True
        return  # Standalone Python tools have no host membership.
    with open(os.path.join(resources, "Docs", "bundled-packages.json"), encoding="utf-8") as stream:
        libraries = json.load(stream)["pro_libraries"]
    native = ctypes.CDLL(None)
    native.pythonide_pro_library_access.argtypes = []
    native.pythonide_pro_library_access.restype = ctypes.c_int
    native.pythonide_pro_library_text.argtypes = [ctypes.c_char_p, ctypes.c_int]
    native.pythonide_pro_library_text.restype = ctypes.c_void_p
    native.storekit_free_string.argtypes = [ctypes.c_void_p]
    native.storekit_free_string.restype = None
    native.pythonide_pro_library_present.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    native.pythonide_pro_library_present.restype = None
    _native, _libraries, _bundle = native, libraries, bundle + os.sep
    from runtime import ips_lazy_imports
    ips_lazy_imports.install()
    _install_import_module()
    _checked_host = True


def _install_import_module():
    original = importlib.import_module
    if getattr(original, "_pythonide_pro_guard", False):
        return

    def import_module(name, package=None):
        if isinstance(name, str):
            absolute = importlib.util.resolve_name(name, package) if name.startswith(".") else name
            check_import(absolute)
        return original(name, package)

    import_module._pythonide_pro_guard = True
    importlib.import_module = import_module
    original_find_spec = importlib.util.find_spec

    def find_spec(name, package=None):
        absolute = importlib.util.resolve_name(name, package) if name.startswith(".") else name
        root, dot, remainder = absolute.partition(".")
        if dot and root in _libraries and absolute not in sys.modules:
            spec = _bundled_spec(root)
            if spec is not None:
                # CPython normally imports the parent. Inspect bundled package paths without
                # executing them or marking a Notebook as having used the parent library.
                parent = root
                for part in remainder.split("."):
                    loaded = sys.modules.get(parent)
                    paths = getattr(loaded, "__path__", None) if parent in sys.modules else (
                        spec.submodule_search_locations if spec else None)
                    if paths is None:
                        if spec is None and loaded is None:
                            raise ModuleNotFoundError(f"No module named {parent!r}", name=parent)
                        raise ModuleNotFoundError(f"{parent!r} is not a package", name=absolute)
                    parent += "." + part
                    spec = importlib.util._find_spec_from_path(parent, paths)
                return spec
        return original_find_spec(name, package)

    importlib.util.find_spec = find_spec


def _host_text(root, kind):
    pointer = _native.pythonide_pro_library_text(root.encode("ascii"), kind)
    if not pointer:
        raise RuntimeError("Host library metadata unavailable")
    try:
        return ctypes.string_at(pointer).decode("utf-8")
    finally:
        _native.storekit_free_string(pointer)


def _bundled_spec(root):
    module = sys.modules.get(root)
    if module is None and root in sys.modules:
        return None
    spec = (getattr(module, "__spec__", None) if module is not None
            else importlib.machinery.PathFinder.find_spec(root))
    if spec is None:
        return None
    origins = (spec.origin,) if spec.origin else (spec.submodule_search_locations or ())
    if any(isinstance(path, str) and os.path.realpath(path).startswith(_bundle) for path in origins):
        return spec
    return None  # A project's own numpy.py follows ordinary Python import rules.


def check_import(name):
    if not _libraries or not isinstance(name, str):
        return
    root = name.partition(".")[0]
    if root not in _libraries:
        return
    state = _native.pythonide_pro_library_access()
    observer = _notebook_session.get()
    if state == 1 and observer is None:
        return
    if _bundled_spec(root) is None:
        return
    if state == 1:
        observer.used_pro_library = root
        return
    error = ModuleNotFoundError(_host_text(root, 0 if state == 0 else 1), name=root)
    if state == 0:
        error._pythonide_library_denial = (_denial_token, root)
    else:
        error._pythonide_library_pending = True
    raise error


def optional_loaded_module(name):
    """A library's optional integration with an already-loaded module is not a user import."""
    module = sys.modules.get(name)
    if module is not None and name in _libraries:
        with notebook_imports(None):
            try:
                check_import(name)
            except ModuleNotFoundError:
                return None
    return module


def namespace_access(session):
    if session.used_pro_library and _native is not None:
        return _native.pythonide_pro_library_access()
    return 1


def verification_message(root):
    return _host_text(root, 1)


@contextmanager
def notebook_imports(session):
    token = _notebook_session.set(session)
    try:
        yield
    finally:
        _notebook_session.reset(token)


def blocked_library(error):
    """Recognize only a real, unhandled host denial or its visible cause."""
    pending, seen = [error], set()
    while pending and len(seen) < 256:
        cause = pending.pop()
        if not isinstance(cause, BaseException) or id(cause) in seen:
            continue
        seen.add(id(cause))
        marker = getattr(cause, "_pythonide_library_denial", None)
        if isinstance(marker, tuple) and len(marker) == 2 and marker[0] is _denial_token:
            return marker[1]
        if isinstance(cause, BaseExceptionGroup):
            pending.extend(reversed(cause.exceptions))
        if cause.__cause__ is not None:
            pending.append(cause.__cause__)
        elif isinstance(cause, ImportError) and not cause.__suppress_context__:
            # An unrelated error in an optional fallback also has __context__.
            # Only an import wrapper or an explicitly chained cause establishes dependency.
            context = cause.__context__
            if cause.name is not None and cause.name == getattr(context, "name", None):
                pending.append(context)
    return None


def failure_status(error):
    root = blocked_library(error)
    return "pro-library:" + root if root else "error"


def prepare_traceback(error):
    """Keep project and dependency frames, including the user's import statement."""
    from runtime.ips_traceback import _visible_errors
    for cause, _, _, _ in _visible_errors(error):
        if not (getattr(cause, "_pythonide_library_denial", None)
                or getattr(cause, "_pythonide_library_pending", False)):
            continue
        previous, frame = None, cause.__traceback__
        while frame:
            following = frame.tb_next
            if frame.tb_frame.f_globals.get("__name__") in (__name__, "runtime.ips_lazy_imports"):
                if previous is None:
                    cause.__traceback__ = following
                else:
                    previous.tb_next = following
            else:
                previous = frame
            frame = following


def recovery_title(root):
    return recovery_state(root)[0]


def recovery_state(root):
    if root not in _libraries:
        return None, False
    state = _native.pythonide_pro_library_access()
    return (_host_text(root, 2) if state == 0 else None), state < 0


def present_from_view(root, view_id, automatic):
    if root in _libraries and view_id:
        _native.pythonide_pro_library_present(root.encode("ascii"), view_id.encode("utf-8"), int(automatic))
