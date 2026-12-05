"""Fresh, project-scoped imports for the shared MiniApp Python process.

MiniApps execute in one embedded interpreter.  CPython normally caches modules
by their short import name, so two snapshots that both contain ``state.py`` can
otherwise share the first module forever.  This module gives each run a clean
project import domain and gives AppUI hot reload an explicit commit/rollback
boundary without changing user import syntax.
"""

from __future__ import annotations

import _imp
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import os
import sys
import threading
import types


_LOCK = threading.RLock()
_ACTIVE_ROOTS = set()
_ACTIVE_PATHS = set()
_FINDER = None
_IGNORED_DIRECTORIES = frozenset({
    "__pycache__", ".git", ".hg", ".svn", ".venv", "venv", "node_modules",
})
_RESERVED_ROOT_MODULES = frozenset({
    "appui", "miniapp_import_runtime", "miniapp_security",
})


def _canonical(path):
    if not path:
        return ""
    return os.path.realpath(os.path.abspath(os.fspath(path)))


def _normalized_path(path):
    """Normalize a trusted path for comparison without touching the filesystem."""
    if not path:
        return ""
    try:
        return os.path.normcase(
            os.path.normpath(os.path.abspath(os.fspath(path)))
        )
    except (OSError, TypeError, ValueError):
        return ""


def _normalized_contains(path, root):
    if not path or not root:
        return False
    try:
        return os.path.commonpath((path, root)) == root
    except (OSError, ValueError):
        return False


def _module_locations(module):
    values = []
    path = getattr(module, "__file__", None)
    if path:
        values.append(path)
    spec = getattr(module, "__spec__", None)
    origin = getattr(spec, "origin", None)
    if origin and origin not in {"built-in", "frozen"}:
        values.append(origin)
    locations = getattr(spec, "submodule_search_locations", None) or ()
    values.extend(locations)
    values.extend(getattr(module, "__path__", ()) or ())
    normalized = []
    seen = set()
    for value in values:
        candidate = _normalized_path(value)
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        normalized.append(candidate)
    return tuple(normalized)


def _module_is_within(module, roots):
    return any(
        _normalized_contains(location, root)
        for location in _module_locations(module)
        for root in roots
    )


def _valid_module_part(value):
    return bool(value) and value.isidentifier()


def _discover_local_module_names(root):
    names = set()
    if not os.path.isdir(root):
        return names
    for directory, subdirectories, files in os.walk(root, followlinks=False):
        subdirectories[:] = [
            name for name in subdirectories
            if name not in _IGNORED_DIRECTORIES and not name.startswith(".")
        ]
        relative_directory = os.path.relpath(directory, root)
        parts = [] if relative_directory == "." else relative_directory.split(os.sep)
        if not all(_valid_module_part(part) for part in parts):
            subdirectories[:] = []
            continue
        for filename in files:
            if not filename.endswith(".py"):
                continue
            stem = filename[:-3]
            if stem == "__init__":
                module_parts = parts
            elif _valid_module_part(stem):
                module_parts = parts + [stem]
            else:
                continue
            if not module_parts:
                continue
            for length in range(1, len(module_parts) + 1):
                names.add(".".join(module_parts[:length]))
    return {
        name for name in names
        if name.split(".", 1)[0] not in _RESERVED_ROOT_MODULES
    }


def _local_root_names(local_names):
    return {name.split(".", 1)[0] for name in local_names}


def _name_matches(name, local_roots):
    return name.split(".", 1)[0] in local_roots


def _remove_importer_cache(paths):
    normalized_paths = {_normalized_path(path) for path in paths if path}
    normalized_paths.discard("")
    for key in tuple(sys.path_importer_cache):
        if _normalized_path(key) in normalized_paths:
            sys.path_importer_cache.pop(key, None)


class _FreshSourceLoader(importlib.machinery.SourceFileLoader):
    """Compile project source directly, bypassing timestamp-based ``.pyc``."""

    def get_code(self, fullname):
        source_path = self.get_filename(fullname)
        source = importlib.util.decode_source(self.get_data(source_path))
        return compile(
            source,
            source_path,
            "exec",
            dont_inherit=True,
            optimize=sys.flags.optimize,
        )


class _MiniAppSourceFinder(importlib.abc.MetaPathFinder):
    def __init__(self):
        self.roots = set()

    def find_spec(self, fullname, path=None, target=None):
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None or not spec.origin or not spec.origin.endswith(".py"):
            return spec
        with _LOCK:
            roots = tuple(self.roots)
        origin = _canonical(spec.origin)
        if not any(_normalized_contains(origin, root) for root in roots):
            return spec
        is_package = spec.submodule_search_locations is not None
        locations = list(spec.submodule_search_locations or ()) if is_package else None
        return importlib.util.spec_from_file_location(
            fullname,
            spec.origin,
            loader=_FreshSourceLoader(fullname, spec.origin),
            submodule_search_locations=locations,
        )


def _install_finder(roots):
    global _FINDER
    if _FINDER is None:
        _FINDER = _MiniAppSourceFinder()
        sys.meta_path.insert(0, _FINDER)
    _FINDER.roots = set(roots)


def _purge_modules(roots, local_names, *, inspect_module_locations=True):
    """Remove conflicting modules without filesystem I/O per loaded module.

    ``ips_exec`` owns project-root cleanup for normal MiniApp launches.  Its
    caller can therefore disable location inspection here and retain only the
    name-conflict pass needed to emulate a clean interpreter.  Hot reload and
    standalone callers keep location inspection, but it uses normalized module
    metadata rather than ``realpath``/``lstat``.
    """
    removed = {}
    local_roots = _local_root_names(local_names)
    normalized_roots = tuple(
        dict.fromkeys(
            value for value in (_normalized_path(root) for root in roots) if value
        )
    )
    for name, module in tuple(sys.modules.items()):
        if name == "__main__" or name.split(".", 1)[0] in _RESERVED_ROOT_MODULES:
            continue
        name_conflicts = _name_matches(name, local_roots)
        belongs_to_project = (
            inspect_module_locations
            and bool(normalized_roots)
            and _module_is_within(module, normalized_roots)
        )
        if name_conflicts or belongs_to_project:
            removed[name] = sys.modules.pop(name)
    return removed


def prepare_entry(
    source_root,
    entry_directory=None,
    *,
    project_modules_prepared=False,
):
    """Activate a fresh local-module domain before executing one MiniApp.

    ``project_modules_prepared`` is set by the managed MiniApp runner after
    ``ips_exec`` has already evicted modules belonging to the previous and
    current project roots.  The fast path still removes every cached module
    whose import name conflicts with the new MiniApp, but it deliberately does
    not inspect unrelated module paths a second time.
    """
    root = _canonical(source_root)
    entry = _canonical(entry_directory or source_root)
    if not os.path.isdir(root) or not _normalized_contains(entry, root):
        raise ValueError("MiniApp import paths must be directories inside source_root")

    global _ACTIVE_ROOTS, _ACTIVE_PATHS
    with _LOCK:
        _imp.acquire_lock()
        try:
            previous_roots = set(_ACTIVE_ROOTS)
            previous_paths = set(_ACTIVE_PATHS)
            roots = previous_roots | {root}
            local_names = _discover_local_module_names(root)
            _purge_modules(
                roots,
                local_names,
                inspect_module_locations=not project_modules_prepared,
            )

            normalized_previous_paths = {
                _normalized_path(value) for value in previous_paths
            }
            sys.path[:] = [
                value for value in sys.path
                if _normalized_path(value) not in normalized_previous_paths
            ]
            for value in reversed(tuple(dict.fromkeys((entry, root)))):
                sys.path.insert(0, value)

            _remove_importer_cache(previous_paths | {root, entry})
            _ACTIVE_ROOTS = {root}
            _ACTIVE_PATHS = {root, entry}
            _install_finder(_ACTIVE_ROOTS)
            importlib.invalidate_caches()
        finally:
            _imp.release_lock()
    return root


class LocalModuleTransaction:
    """Stage all project modules and restore the old graph on reload failure."""

    def __init__(self, source_root):
        self.root = _canonical(source_root)
        self.local_names = set()
        self.saved_modules = {}
        self.candidate_names = set()
        self.committed = False
        self.entered = False

    def __enter__(self):
        if self.entered:
            raise RuntimeError("MiniApp import transaction cannot be re-entered")
        _LOCK.acquire()
        _imp.acquire_lock()
        try:
            if not os.path.isdir(self.root):
                raise ValueError("MiniApp source root no longer exists")
            self.local_names = _discover_local_module_names(self.root)
            self.saved_modules = _purge_modules({self.root}, self.local_names)
            _remove_importer_cache({self.root})
            _install_finder({self.root})
            importlib.invalidate_caches()
            self.entered = True
            return self
        except BaseException:
            _imp.release_lock()
            _LOCK.release()
            raise

    def new_main_module(self, filepath, name):
        if not self.entered or self.committed:
            raise RuntimeError("MiniApp import transaction is not active")
        filepath = _canonical(filepath)
        if not _normalized_contains(filepath, self.root):
            raise ValueError("Hot-reload entry is outside the MiniApp source root")
        module = types.ModuleType(name)
        loader = _FreshSourceLoader(name, filepath)
        spec = importlib.util.spec_from_file_location(name, filepath, loader=loader)
        module.__file__ = filepath
        module.__loader__ = loader
        module.__package__ = ""
        module.__spec__ = spec
        sys.modules[name] = module
        self.candidate_names.add(name)
        return module

    def commit(self):
        if not self.entered:
            raise RuntimeError("MiniApp import transaction is not active")
        self.committed = True

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            if not self.committed or exc_type is not None:
                _purge_modules({self.root}, self.local_names)
                for name in self.candidate_names:
                    sys.modules.pop(name, None)
                sys.modules.update(self.saved_modules)
                importlib.invalidate_caches()
        finally:
            self.entered = False
            _imp.release_lock()
            _LOCK.release()
        return False


def local_module_transaction(source_root):
    return LocalModuleTransaction(source_root)


__all__ = ["prepare_entry", "local_module_transaction", "LocalModuleTransaction"]
