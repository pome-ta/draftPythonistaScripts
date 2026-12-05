import base64
import bdb
import contextlib
import importlib
import importlib.machinery
import itertools
import json
import linecache
import os
import sys
import threading
import types

from miniapp_security import environment_keys as _miniapp_environment_keys
from runtime import ips_pro_libraries, ips_shortcut_files


_PROJECT_MODULE_PATH_CACHE = {}
_PROJECT_MODULE_CANDIDATES = set()
_PROJECT_MODULE_SCAN_SNAPSHOT = None
_PROJECT_MODULE_PURGE_COUNT = 0
_PROJECT_MODULE_FULL_SCAN_EVERY = 25
_PROJECT_MODULE_ROOTS = ()
_MINIAPP_SNAPSHOT_PREFIX = "MiniAppRunSnapshot-"
_MINIAPP_ENVIRONMENT_KEYS = _miniapp_environment_keys()
_ACTIVE_NOTEBOOK_NAMESPACES = set()
_SCRIPT_ENVIRONMENT_KEYS = ("PY_SCRIPT_PATH", "PY_SCRIPT_DIR", "PY_WORKSPACE")
_MISSING = object()


def load_bundled_widget():
    """Bind the Widget API before executing a project named widget.py.

    Resolve from this installed runtime, never the project's import path.
    The temporary path also protects the API's own sibling dependencies;
    ordinary project imports retain their original precedence afterwards.
    """
    from importlib.util import module_from_spec, spec_from_file_location

    bundle_directory = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    module_path = os.path.join(bundle_directory, "widget.py")
    previous = sys.modules.get("widget")
    if getattr(previous, "__file__", None) == module_path:
        return previous
    spec = spec_from_file_location("widget", module_path)
    if spec is None or spec.loader is None:
        raise ImportError("The bundled Widget API is unavailable")
    module = module_from_spec(spec)
    previous_path = list(sys.path)
    sys.modules["widget"] = module
    try:
        sys.path.insert(0, bundle_directory)
        spec.loader.exec_module(module)
    except BaseException:
        if previous is None:
            sys.modules.pop("widget", None)
        else:
            sys.modules["widget"] = previous
        raise
    finally:
        sys.path[:] = previous_path
    return module


def _print_exc(diagnostic_labels=None, exception_observer=None):
    from runtime import ips_traceback

    error = sys.exception()
    if exception_observer is not None:
        exception_observer(error)
    ips_pro_libraries.prepare_traceback(error)
    ips_traceback.print_exception(error, labels=diagnostic_labels)
    return ips_pro_libraries.failure_status(error)


def _emit_stop_notice():
    try:
        from runtime import ips_stdio

        ips_stdio.emit_stop_notice_once()
    except Exception:
        print("\n已停止运行", file=sys.stderr)


def _set_runtime_context(filename, file_path, argv):
    main_module = sys.modules["__main__"]
    if file_path:
        setattr(main_module, "__file__", file_path)
    elif filename:
        setattr(main_module, "__file__", filename)
    if not argv:
        argv = [file_path or filename or ""]
    sys.argv = argv


def _disable_runtime_trace():
    # Helpers and expired workers must not invoke another run's appctrl or
    # clear the tracing policy inherited by that run's future threads.
    try:
        sys.settrace(None)
    except Exception:
        pass
    try:
        from runtime import ips_bootstrap

        if not ips_bootstrap.is_output_allowed(ips_bootstrap.current_run_generation()):
            return
    except Exception:
        return
    try:
        appctrl = sys.modules.get("appctrl")
        if appctrl is not None and hasattr(appctrl, "disable_trace"):
            appctrl.disable_trace()
            return
    except Exception:
        pass
    try:
        threading.settrace(None)
    except Exception:
        pass


def _cleanup_runtime_context():
    _disable_runtime_trace()
    main_module = sys.modules.get("__main__")
    if not main_module:
        return
    for name in ("__ips_code__", "__ips_filename__", "__ips_file_path__", "__ips_result__"):
        try:
            delattr(main_module, name)
        except Exception:
            pass


def _linecache_source_lines(code):
    lines = code.splitlines(True)
    if not lines:
        return [""]
    if not lines[-1].endswith(("\n", "\r")):
        lines[-1] += "\n"
    return lines


def _install_linecache_source(filename, code):
    global linecache
    if not isinstance(filename, str) or not filename:
        return
    if not isinstance(code, str):
        return
    try:
        linecache = importlib.import_module("linecache")
        linecache.cache[filename] = (
            len(code),
            None,
            _linecache_source_lines(code),
            filename,
        )
    except Exception:
        pass


def _normalize_compare_path(path):
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(path)))
    except Exception:
        return None


@contextlib.contextmanager
def _scoped_script_environment(file_path, working_directory):
    """Install file-execution semantics for one run and restore host state."""
    try:
        previous_cwd = os.getcwd()
    except FileNotFoundError:
        # A completed temporary run can retire its old process cwd. The new
        # explicit run directory must still be valid; do not invent a fallback.
        previous_cwd = None
    previous_sys_path = list(sys.path)
    previous_argv = sys.argv
    main_module = sys.modules.get("__main__")
    previous_main_file = (
        getattr(main_module, "__file__", _MISSING) if main_module is not None else _MISSING
    )
    previous_environment = {
        key: os.environ.get(key, _MISSING) for key in _SCRIPT_ENVIRONMENT_KEYS
    }

    normalized_file_path = None
    script_directory = None
    if isinstance(file_path, str) and file_path:
        normalized_file_path = os.path.abspath(file_path)
        script_directory = os.path.dirname(normalized_file_path)

    target_working_directory = None
    if isinstance(working_directory, str) and working_directory:
        target_working_directory = os.path.abspath(working_directory)
    elif script_directory:
        target_working_directory = script_directory

    previous_importer = _MISSING
    if script_directory:
        previous_importer = sys.path_importer_cache.get(script_directory, _MISSING)

    try:
        if script_directory:
            normalized_script_directory = _normalize_compare_path(script_directory)
            retained_paths = [
                entry
                for entry in previous_sys_path
                if _normalize_compare_path(entry) != normalized_script_directory
            ]
            sys.path[:] = [script_directory] + retained_paths

        if target_working_directory:
            os.chdir(target_working_directory)

        if normalized_file_path:
            os.environ["PY_SCRIPT_PATH"] = normalized_file_path
            os.environ["PY_SCRIPT_DIR"] = script_directory
        else:
            os.environ.pop("PY_SCRIPT_PATH", None)
            os.environ.pop("PY_SCRIPT_DIR", None)
        os.environ["PY_WORKSPACE"] = os.getcwd()
        importlib.invalidate_caches()
        yield
    finally:
        try:
            if previous_cwd is not None:
                os.chdir(previous_cwd)
        except Exception:
            pass
        sys.path[:] = previous_sys_path
        sys.argv = previous_argv

        if main_module is not None:
            if previous_main_file is _MISSING:
                try:
                    delattr(main_module, "__file__")
                except Exception:
                    pass
            else:
                setattr(main_module, "__file__", previous_main_file)

        for key, value in previous_environment.items():
            if value is _MISSING:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

        if script_directory:
            if previous_importer is _MISSING:
                sys.path_importer_cache.pop(script_directory, None)
            else:
                sys.path_importer_cache[script_directory] = previous_importer
        importlib.invalidate_caches()


@contextlib.contextmanager
def _scoped_environment(overrides):
    """Apply arbitrary per-run environment values without leaking to later runs."""
    normalized = (
        {
            key: value
            for key, value in overrides.items()
            if isinstance(key, str) and isinstance(value, str)
        }
        if isinstance(overrides, dict)
        else {}
    )
    previous = {key: os.environ.get(key, _MISSING) for key in normalized}
    try:
        os.environ.update(normalized)
        yield
    finally:
        for key, value in previous.items():
            if value is _MISSING:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _path_contains(root, path):
    if not root or not path:
        return False
    root = root.rstrip(os.path.sep)
    if not root:
        return path == os.path.sep
    return path == root or path.startswith(root + os.path.sep)


def _project_roots_for_run(file_path):
    roots = []

    def add_dir(path):
        if not path:
            return
        try:
            candidate = _normalize_compare_path(path)
            if not candidate:
                return
            if not os.path.isdir(candidate):
                candidate = os.path.dirname(candidate)
            if not candidate or candidate == os.path.sep:
                return
            if candidate not in roots:
                roots.append(candidate)
        except Exception:
            pass

    # MiniApp entries may live below Root (for example ``src/main.py``), while
    # imports are intentionally resolved from the entire immutable snapshot.
    # Treating only the entry directory as the project root would leave sibling
    # modules such as ``Root/state.py`` cached across launches.
    snapshot_root = _miniapp_snapshot_root(file_path)
    add_dir(snapshot_root or file_path)

    if file_path:
        try:
            cwd = _normalize_compare_path(os.getcwd())
            script_dir = snapshot_root or _normalize_compare_path(os.path.dirname(file_path))
            if _path_contains(cwd, script_dir):
                add_dir(cwd)
        except Exception:
            pass

    return roots


def _is_uuid_text(value):
    if not isinstance(value, str) or len(value) != 36:
        return False
    if any(value[index] != "-" for index in (8, 13, 18, 23)):
        return False
    compact = value.replace("-", "")
    return len(compact) == 32 and all(
        character.lower() in "0123456789abcdef" for character in compact
    )


def _miniapp_snapshot_root(path):
    """Return the host-owned MiniApp snapshot root containing *path*."""
    if not isinstance(path, str) or not path:
        return None
    candidate = _normalize_compare_path(path)
    outermost_match = None
    while candidate:
        parent = os.path.dirname(candidate)
        if os.path.basename(candidate) == "Root":
            container_name = os.path.basename(parent)
            if container_name.startswith(_MINIAPP_SNAPSHOT_PREFIX):
                identifier = container_name[len(_MINIAPP_SNAPSHOT_PREFIX):]
                if _is_uuid_text(identifier):
                    # A user project can itself contain a directory that looks
                    # like a snapshot.  The real host snapshot is the outermost
                    # valid container, so keep walking instead of returning the
                    # first (innermost) match.
                    outermost_match = candidate
        if parent == candidate:
            break
        candidate = parent
    return outermost_match


def _remove_stale_miniapp_snapshot_paths(keeping_roots=()):
    """Remove interpreter search paths whose immutable run snapshot has expired."""
    preserved = {
        normalized
        for normalized in (_normalize_compare_path(path) for path in keeping_roots)
        if normalized
    }
    retained = []
    removed_roots = set()
    for entry in sys.path:
        snapshot_root = _miniapp_snapshot_root(entry)
        if snapshot_root is not None and snapshot_root not in preserved:
            removed_roots.add(snapshot_root)
            continue
        retained.append(entry)

    sys.path[:] = retained
    for cache_path in list(sys.path_importer_cache):
        snapshot_root = _miniapp_snapshot_root(cache_path)
        if snapshot_root is not None and snapshot_root not in preserved:
            removed_roots.add(snapshot_root)
            sys.path_importer_cache.pop(cache_path, None)
    if not removed_roots:
        return 0
    try:
        importlib.invalidate_caches()
    except Exception:
        pass
    return len(removed_roots)


def _clear_miniapp_environment():
    if os.environ.get("PYTHONIDE_MINIAPP_ACTIVE") == "1":
        try:
            import miniapp_security
            miniapp_security.uninstall_import_guard()
        except Exception:
            pass
        try:
            import miniapp_execution_context
            miniapp_execution_context.clear_current()
        except Exception:
            pass
    for key in _MINIAPP_ENVIRONMENT_KEYS:
        os.environ.pop(key, None)


def _abort_pending_appui_run_context():
    """Prevent declarations from a failed script leaking into the next run."""
    module = sys.modules.get("appui_impl_core")
    abort = getattr(module, "_abort_pending_run_context", None)
    if callable(abort):
        try:
            abort()
        except Exception:
            pass


def _metadata_namespace(value):
    """Read stored import metadata without evaluating lazy module attributes."""
    value_type = type(value)
    if issubclass(value_type, types.ModuleType):
        owner = types.ModuleType
    elif issubclass(value_type, importlib.machinery.ModuleSpec):
        owner = importlib.machinery.ModuleSpec
    else:
        return {}
    return owner.__dict__["__dict__"].__get__(value)


def _module_paths(module):
    namespace = _metadata_namespace(module)
    paths = []
    for attr in ("__file__", "__cached__"):
        value = namespace.get(attr)
        if isinstance(value, str) and value:
            paths.append(value)

    spec = _metadata_namespace(namespace.get("__spec__"))
    origin = spec.get("origin")
    if isinstance(origin, str) and origin and origin not in ("built-in", "frozen"):
        paths.append(origin)

    locations = spec.get("submodule_search_locations")
    if locations:
        for location in locations:
            if isinstance(location, str) and location:
                paths.append(location)

    return paths


def _module_signature(module):
    namespace = _metadata_namespace(module)
    spec = _metadata_namespace(namespace.get("__spec__"))
    locations = spec.get("submodule_search_locations")
    if locations:
        try:
            locations = tuple(location for location in locations if isinstance(location, str) and location)
        except Exception:
            locations = ()
    else:
        locations = ()

    def string_attr(obj, attr):
        value = obj.get(attr)
        return value if isinstance(value, str) and value else None

    return (
        id(module),
        string_attr(namespace, "__file__"),
        string_attr(namespace, "__cached__"),
        string_attr(spec, "origin"),
        locations,
    )


def _normalized_module_paths(name, module):
    signature = _module_signature(module)
    cached = _PROJECT_MODULE_PATH_CACHE.get(name)
    if cached and cached[0] == signature:
        return cached[1]

    normalized = []
    seen = set()
    for path in _module_paths(module):
        candidate = _normalize_compare_path(path)
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        normalized.append(candidate)

    result = tuple(normalized)
    _PROJECT_MODULE_PATH_CACHE[name] = (signature, result)
    return result


def _module_belongs_to_roots(name, module, roots):
    for path in _normalized_module_paths(name, module):
        if any(_path_contains(root, path) for root in roots):
            return True
    return False


def _module_names_to_scan(force_full_scan=False):
    global _PROJECT_MODULE_PURGE_COUNT
    current_names = set(sys.modules)
    full_scan = (
        force_full_scan
        or _PROJECT_MODULE_SCAN_SNAPSHOT is None
        or _PROJECT_MODULE_PURGE_COUNT % _PROJECT_MODULE_FULL_SCAN_EVERY == 0
    )
    _PROJECT_MODULE_PURGE_COUNT += 1

    if full_scan:
        names = set(current_names)
    else:
        names = current_names - _PROJECT_MODULE_SCAN_SNAPSHOT
    names.update(_PROJECT_MODULE_CANDIDATES)
    names.intersection_update(current_names)
    return names


def _refresh_project_module_scan_snapshot():
    global _PROJECT_MODULE_SCAN_SNAPSHOT
    current_names = set(sys.modules)
    _PROJECT_MODULE_SCAN_SNAPSHOT = current_names

    if len(_PROJECT_MODULE_PATH_CACHE) > len(current_names) + 256:
        stale = set(_PROJECT_MODULE_PATH_CACHE) - current_names
        for name in stale:
            _PROJECT_MODULE_PATH_CACHE.pop(name, None)


def _delete_modules_belonging_to_roots(roots, names):
    to_delete = set()
    notebook_runtime = sys.modules.get("runtime.ips_notebook")
    for name in names:
        module = sys.modules.get(name)
        if name == "__main__" or module is None:
            continue
        if notebook_runtime is not None and notebook_runtime.owns_module(module):
            continue
        if _module_belongs_to_roots(name, module, roots):
            _PROJECT_MODULE_CANDIDATES.add(name)
            to_delete.add(name)

    for name in sorted(to_delete, key=lambda value: value.count("."), reverse=True):
        sys.modules.pop(name, None)
        _PROJECT_MODULE_PATH_CACHE.pop(name, None)
    return to_delete


def _invalidate_import_caches_if_needed(deleted_modules):
    if not deleted_modules:
        return
    try:
        importlib.invalidate_caches()
    except Exception:
        pass


def _purge_project_modules(file_path, current_roots=None):
    global _PROJECT_MODULE_ROOTS
    if current_roots is None:
        current_roots = _project_roots_for_run(file_path)
    current_roots = tuple(current_roots)
    previous_roots = tuple(_PROJECT_MODULE_ROOTS)
    roots = tuple(dict.fromkeys(previous_roots + current_roots))
    roots_changed = set(previous_roots) != set(current_roots)
    _PROJECT_MODULE_ROOTS = current_roots
    if not roots:
        return

    to_delete = _delete_modules_belonging_to_roots(
        roots,
        _module_names_to_scan(force_full_scan=roots_changed),
    )
    _refresh_project_module_scan_snapshot()
    _invalidate_import_caches_if_needed(to_delete)


def _purge_finished_miniapp_snapshot_modules(current_roots):
    global _PROJECT_MODULE_ROOTS
    snapshot_roots = tuple(
        root for root in current_roots if _miniapp_snapshot_root(root) == root
    )
    if not snapshot_roots:
        return 0

    to_delete = _delete_modules_belonging_to_roots(
        snapshot_roots,
        set(sys.modules),
    )
    _PROJECT_MODULE_ROOTS = tuple(
        root for root in _PROJECT_MODULE_ROOTS if root not in snapshot_roots
    )
    for cached_filename in list(linecache.cache):
        normalized = _normalize_compare_path(cached_filename)
        if any(_path_contains(root, normalized) for root in snapshot_roots):
            linecache.cache.pop(cached_filename, None)
    _refresh_project_module_scan_snapshot()
    _invalidate_import_caches_if_needed(to_delete)
    return len(to_delete)


def run_module_as_main(module_name):
    """Run one ``python -m`` target with fresh project imports and scoped paths."""
    if not isinstance(module_name, str):
        raise TypeError("module_name must be a string")

    working_directory = os.path.abspath(os.getcwd())
    normalized_root = _normalize_compare_path(working_directory)
    project_roots = (
        (normalized_root,)
        if normalized_root and normalized_root != os.path.sep
        else ()
    )
    _purge_project_modules(None, current_roots=project_roots)

    previous_sys_path = list(sys.path)
    try:
        # Desktop `python -m` resolves the target from the current directory
        # before installed packages. Embedded Python does not establish that
        # command-line path automatically, so scope it to this run.
        sys.path.insert(0, working_directory)
        importlib.invalidate_caches()
        runpy = importlib.import_module("runpy")
        return runpy.run_module(module_name, run_name="__main__", alter_sys=True)
    finally:
        sys.path[:] = previous_sys_path
        importlib.invalidate_caches()


def _safe_repr(value):
    try:
        return repr(value)
    except Exception as exc:
        return f"<repr failed: {exc!r}>"


class _IPSDebugger(bdb.Bdb):
    _MAX_STACK_FRAMES = 40
    _MAX_LOCALS_PER_FRAME = 200
    _MAX_VARIABLE_CHILDREN = 100
    _MAX_OBJECT_REFERENCES = 2000

    def __init__(self, target_file, command_fd, event_fd, workspace_root=None):
        try:
            # The sys.monitoring backend introduced by Python 3.14 does not
            # reliably report registered breakpoints in the embedded iOS
            # interpreter.  The trace backend is a little slower, but debug
            # runs are opt-in and correctness matters more here.
            super().__init__(backend="settrace")
        except TypeError:
            # Compatibility for development runtimes older than Python 3.14.
            super().__init__()
        self.target_file = self.canonic(target_file)
        self.workspace_root = os.path.realpath(workspace_root) if workspace_root else None
        self._project_paths = {}
        self.command_fd = int(command_fd)
        self.event_fd = int(event_fd)
        self.command_buffer = b""
        self.started = False
        self.user_requested_stop = False
        self.pause_id = 0
        self.frame_registry = {}
        self.frame_payloads = {}
        self.object_registry = {}
        self.object_reference_by_id = {}
        self.next_object_reference = 1
        self.next_variable_id = 1
        self.previous_fingerprints = {}
        self.current_pause_reason = None

    @staticmethod
    def _truncate(text, limit=500):
        text = str(text)
        if len(text) > limit:
            return text[: max(0, limit - 3)] + "..."
        return text

    @classmethod
    def _safe_type_name(cls, value):
        try:
            return cls._truncate(type(value).__name__, 120)
        except Exception:
            return "unknown"

    @classmethod
    def _primitive_repr(cls, value):
        value_type = type(value)
        if value is None:
            return "None"
        if value_type in (bool, int, float, complex, str, bytes, bytearray):
            try:
                return cls._truncate(repr(value))
            except Exception:
                return "<unavailable>"
        return None

    @classmethod
    def _object_attributes(cls, value):
        try:
            mapping = object.__getattribute__(value, "__dict__")
        except Exception:
            return []
        if not isinstance(mapping, dict):
            return []
        return sorted(
            ((str(name), item) for name, item in mapping.items() if not str(name).startswith("__ips_")),
            key=lambda pair: pair[0],
        )

    @classmethod
    def _value_shape(cls, value):
        value_type = type(value)
        primitive = cls._primitive_repr(value)
        if primitive is not None:
            return "scalar", primitive, 0
        if value_type is list:
            return "list", "[…]", len(value)
        if value_type is tuple:
            return "tuple", "(…)", len(value)
        if value_type is dict:
            return "dict", "{…}", len(value)
        if value_type is set:
            return "set", "{…}", len(value)
        if value_type is frozenset:
            return "frozenset", "frozenset(…)", len(value)
        attributes = cls._object_attributes(value)
        if attributes:
            return "object", "<%s>" % cls._safe_type_name(value), len(attributes)
        if isinstance(value, types.ModuleType):
            return "module", "<module %s>" % cls._truncate(getattr(value, "__name__", ""), 160), 0
        if isinstance(value, (types.FunctionType, types.BuiltinFunctionType, types.MethodType)):
            return "function", "<function %s>" % cls._truncate(getattr(value, "__name__", ""), 160), 0
        return "object", "<%s>" % cls._safe_type_name(value), 0

    @classmethod
    def _fingerprint(cls, value, depth=0):
        primitive = cls._primitive_repr(value)
        if primitive is not None:
            return "%s:%s" % (cls._safe_type_name(value), primitive)
        if depth >= 2:
            try:
                length = len(value)
            except Exception:
                length = -1
            return "%s:%d" % (cls._safe_type_name(value), length)

        value_type = type(value)
        try:
            if value_type in (list, tuple):
                parts = [cls._fingerprint(item, depth + 1) for item in value[:24]]
                return "%s:%d:%s" % (value_type.__name__, len(value), "|".join(parts))
            if value_type in (set, frozenset):
                parts = sorted(
                    cls._fingerprint(item, depth + 1)
                    for item in itertools.islice(value, 24)
                )
                return "%s:%d:%s" % (value_type.__name__, len(value), "|".join(parts))
            if value_type is dict:
                parts = []
                for key, item in itertools.islice(value.items(), 24):
                    parts.append("%s=%s" % (
                        cls._fingerprint(key, depth + 1),
                        cls._fingerprint(item, depth + 1),
                    ))
                return "dict:%d:%s" % (len(value), "|".join(parts))
            attributes = cls._object_attributes(value)
            parts = [
                "%s=%s" % (name, cls._fingerprint(item, depth + 1))
                for name, item in attributes[:24]
            ]
            return "%s:%d:%s" % (cls._safe_type_name(value), len(attributes), "|".join(parts))
        except Exception:
            return "%s:<unavailable>" % cls._safe_type_name(value)

    def _register_object(self, value):
        if len(self.object_registry) >= self._MAX_OBJECT_REFERENCES:
            return 0
        identity = id(value)
        existing = self.object_reference_by_id.get(identity)
        if existing is not None and self.object_registry.get(existing) is value:
            return existing
        reference = self.next_object_reference
        self.next_object_reference += 1
        self.object_registry[reference] = value
        self.object_reference_by_id[identity] = reference
        return reference

    def _variable_payload(self, name, value, change="unchanged"):
        kind, rendered, child_count = self._value_shape(value)
        reference = self._register_object(value) if child_count > 0 else 0
        payload = {
            "id": self.next_variable_id,
            "name": self._truncate(name, 240),
            "type": self._safe_type_name(value),
            "value": rendered,
            "kind": kind,
            "reference": int(reference),
            "child_count": int(child_count),
            "change": change,
        }
        self.next_variable_id += 1
        return payload

    def _is_target_frame(self, frame):
        try:
            return self._is_project_path(frame.f_code.co_filename)
        except Exception:
            return False

    def _is_project_path(self, path):
        if path not in self._project_paths:
            target = self.canonic(path)
            inside = False
            if self.workspace_root and os.path.isabs(path) and path.endswith((".py", ".pyw")):
                inside = os.path.commonpath((self.workspace_root, os.path.realpath(path))) == self.workspace_root
            self._project_paths[path] = target == self.target_file or inside
        return self._project_paths[path]

    def _user_stack(self, frame):
        stack = []
        current = frame
        while current is not None:
            if self._is_target_frame(current):
                stack.append(current)
            current = current.f_back
        stack.reverse()
        return stack[-self._MAX_STACK_FRAMES :]

    def _frame_signature(self, frame, ordinal):
        return "%s:%s:%d:%d" % (
            self.canonic(frame.f_code.co_filename),
            frame.f_code.co_name,
            int(frame.f_code.co_firstlineno),
            int(ordinal),
        )

    def _build_frame_variables(self, frame, signature):
        items = []
        for name in sorted(frame.f_locals):
            if name == "__builtins__" or name.startswith("__ips_"):
                continue
            items.append((str(name), frame.f_locals[name]))
            if len(items) >= self._MAX_LOCALS_PER_FRAME:
                break

        previous = self.previous_fingerprints.get(signature)
        current_fingerprints = {}
        payloads = []
        for name, value in items:
            fingerprint = self._fingerprint(value)
            current_fingerprints[name] = fingerprint
            if previous is None:
                change = "unchanged"
            elif name not in previous:
                change = "new"
            elif previous[name] != fingerprint:
                change = "changed"
            else:
                change = "unchanged"
            payloads.append(self._variable_payload(name, value, change))
        self.previous_fingerprints[signature] = current_fingerprints
        return payloads

    def _begin_pause(self, frame, reason, exception_info=None):
        self.pause_id += 1
        self.current_pause_reason = reason
        self.frame_registry = {}
        self.frame_payloads = {}
        self.object_registry = {}
        self.object_reference_by_id = {}
        self.next_object_reference = 1
        self.next_variable_id = 1

        frames = self._user_stack(frame)
        if not frames:
            frames = [frame]

        occurrences = {}
        stack_payload = []
        selected_frame_id = None
        for frame_id, stack_frame in enumerate(frames, start=1):
            code_key = (
                self.canonic(stack_frame.f_code.co_filename),
                stack_frame.f_code.co_name,
                int(stack_frame.f_code.co_firstlineno),
            )
            ordinal = occurrences.get(code_key, 0)
            occurrences[code_key] = ordinal + 1
            signature = self._frame_signature(stack_frame, ordinal)
            self.frame_registry[frame_id] = stack_frame
            self.frame_payloads[frame_id] = self._build_frame_variables(stack_frame, signature)
            file_name = stack_frame.f_code.co_filename
            line_number = int(stack_frame.f_lineno)
            stack_payload.append({
                "id": frame_id,
                "file": file_name,
                "line": line_number,
                "function": stack_frame.f_code.co_name,
                "source": linecache.getline(file_name, line_number).strip(),
            })
            if stack_frame is frame:
                selected_frame_id = frame_id

        if selected_frame_id is None:
            selected_frame_id = stack_payload[-1]["id"]
        selected = self.frame_registry[selected_frame_id]
        file_name = selected.f_code.co_filename
        line_number = int(selected.f_lineno)
        payload = {
            "type": "stopped",
            "pause_id": self.pause_id,
            "reason": reason,
            "file": file_name,
            "line": line_number,
            "function": selected.f_code.co_name,
            "source": linecache.getline(file_name, line_number).strip(),
            "selected_frame_id": selected_frame_id,
            "locals": self.frame_payloads[selected_frame_id][ : self._MAX_VARIABLE_CHILDREN],
            "locals_total": len(self.frame_payloads[selected_frame_id]),
            "stack": stack_payload,
        }
        if exception_info is not None:
            exc_type, exc_value, _ = exception_info
            try:
                message = str(exc_value)
            except Exception:
                message = "<unavailable>"
            payload["exception"] = {
                "type": self._truncate(getattr(exc_type, "__name__", "Exception"), 160),
                "message": self._truncate(message, 1000),
            }
        return payload

    def _clear_pause_references(self):
        # Frames keep their complete local namespaces alive. Release the
        # inspector's strong references as soon as execution resumes so a
        # long-running debug session does not retain every inspected object.
        self.frame_registry = {}
        self.frame_payloads = {}
        self.object_registry = {}
        self.object_reference_by_id = {}
        self.current_pause_reason = None

    @staticmethod
    def _child_name(value, index, key=None):
        if key is None:
            return "[%d]" % index
        if type(key) is str:
            return "[%s]" % repr(key)
        primitive = _IPSDebugger._primitive_repr(key)
        return "[%s]" % (primitive if primitive is not None else "key %d" % index)

    def _children_page(self, reference, start, count):
        value = self.object_registry.get(reference)
        if value is None:
            return [], 0
        value_type = type(value)
        try:
            if value_type in (list, tuple):
                end = min(len(value), start + count)
                return [
                    (self._child_name(value, index), value[index])
                    for index in range(start, end)
                ], len(value)
            if value_type is dict:
                items = itertools.islice(value.items(), start, start + count)
                return [
                    (self._child_name(value, start + offset, key), item)
                    for offset, (key, item) in enumerate(items)
                ], len(value)
            if value_type in (set, frozenset):
                items = itertools.islice(value, start, start + count)
                return [
                    (self._child_name(value, start + offset), item)
                    for offset, item in enumerate(items)
                ], len(value)
            attributes = self._object_attributes(value)
            return attributes[start : start + count], len(attributes)
        except Exception:
            return [], 0

    def _write_variables_event(self, command):
        try:
            requested_pause = int(command.get("pause_id", 0))
        except Exception:
            return
        if requested_pause != self.pause_id:
            return
        try:
            frame_id = int(command.get("frame_id", 0))
            reference = int(command.get("reference", 0))
            start = max(0, int(command.get("start", 0)))
            count = min(self._MAX_VARIABLE_CHILDREN, max(1, int(command.get("count", self._MAX_VARIABLE_CHILDREN))))
        except Exception:
            return

        if reference > 0:
            page, total = self._children_page(reference, start, count)
            variables = [self._variable_payload(name, value) for name, value in page]
        else:
            all_variables = self.frame_payloads.get(frame_id, [])
            variables = all_variables[start : start + count]
            total = len(all_variables)
        self._write_event({
            "type": "variables",
            "pause_id": self.pause_id,
            "frame_id": frame_id,
            "reference": reference,
            "start": start,
            "total": total,
            "variables": variables,
        })

    def _write_event(self, payload):
        try:
            data = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
                "utf-8", "replace"
            )
            offset = 0
            while offset < len(data):
                written = os.write(self.event_fd, data[offset:])
                if written <= 0:
                    break
                offset += written
        except Exception:
            pass

    def _read_command(self):
        while b"\n" not in self.command_buffer:
            try:
                chunk = os.read(self.command_fd, 256)
            except InterruptedError:
                continue
            except Exception:
                return {"command": "stop"}
            if not chunk:
                return {"command": "stop"}
            self.command_buffer += chunk
        line, self.command_buffer = self.command_buffer.split(b"\n", 1)
        decoded = line.decode("utf-8", "replace").strip()
        if not decoded:
            return {"command": "stop"}
        try:
            payload = json.loads(decoded)
            if isinstance(payload, dict):
                payload["command"] = str(payload.get("command", "")).strip().lower()
                return payload
        except Exception:
            pass
        return {"command": decoded.lower()}

    def _interact(self, frame, reason, exception_info=None):
        self._write_event(self._begin_pause(frame, reason, exception_info))
        try:
            while True:
                payload = self._read_command()
                command = payload.get("command", "")
                if command == "variables":
                    self._write_variables_event(payload)
                    continue
                if command == "continue":
                    if reason != "exception":
                        self.set_continue()
                    return "continue"
                if command == "step_over":
                    if reason != "exception":
                        self.set_next(frame)
                    return "continue"
                if command == "step_into":
                    if reason != "exception":
                        self.set_step()
                    return "continue"
                if command == "step_out":
                    if reason != "exception":
                        self.set_return(frame)
                    return "continue"
                if command == "stop":
                    self.user_requested_stop = True
                    if reason != "exception":
                        self.set_quit()
                        raise bdb.BdbQuit
                    return "stop"
        finally:
            self._clear_pause_references()

    def user_line(self, frame):
        if not self._is_target_frame(frame):
            return

        # bdb normally stops on the first executable line. For an IDE run we
        # continue immediately unless that line is itself a breakpoint.
        if not self.started:
            self.started = True
            if not getattr(self, "currentbp", 0) and not self.break_here(frame):
                self.set_continue()
                return

        reason = "breakpoint" if getattr(self, "currentbp", 0) else "step"
        # bdb leaves currentbp set when a later step stop short-circuits
        # break_here(). Consume it once so stepping is not mislabeled as a
        # repeated breakpoint hit.
        self.currentbp = 0
        self._interact(frame, reason)

    def pause_after_exception(self, exception_info):
        _, _, tb = exception_info
        selected_frame = None
        current = tb
        while current is not None:
            if self._is_target_frame(current.tb_frame):
                selected_frame = current.tb_frame
            current = current.tb_next
        if selected_frame is None:
            return "continue"
        return self._interact(selected_frame, "exception", exception_info)


def _debug_executable_lines(compiled):
    import dis

    lines = set()
    pending = [compiled]
    while pending:
        code = pending.pop()
        if hasattr(code, "co_lines"):
            for _, _, line in code.co_lines():
                if isinstance(line, int) and line > 0:
                    lines.add(line)
        else:
            for _, line in dis.findlinestarts(code):
                if isinstance(line, int) and line > 0:
                    lines.add(line)
        for constant in code.co_consts:
            if isinstance(constant, types.CodeType):
                pending.append(constant)
    return lines


def _resolve_debug_breakpoints(compiled, requested):
    executable = sorted(_debug_executable_lines(compiled))
    executable_set = set(executable)
    resolved = []
    statuses = []
    requested_lines = set()
    for item in requested:
        try:
            line = int(item)
        except (TypeError, ValueError):
            continue
        if line > 0:
            requested_lines.add(line)
    for requested_line in sorted(requested_lines):
        actual = requested_line if requested_line in executable_set else next(
            (line for line in executable if line > requested_line),
            None,
        )
        verified = actual is not None
        if verified:
            resolved.append(actual)
        statuses.append({
            "requested_line": requested_line,
            "line": actual,
            "verified": verified,
            "message": None if verified else "这里没有可执行代码",
        })
    return sorted(set(resolved)), statuses


def _run_debugger(compiled, namespace, debug):
    target_file = debug.get("file_path") or getattr(compiled, "co_filename", "<script>")
    debugger = _IPSDebugger(target_file, debug["command_fd"], debug["event_fd"], debug.get("workspace_root"))
    try:
        requested = dict(debug.get("file_breakpoints") or {})
        requested[target_file] = debug.get("breakpoints", ())
        registered = 0
        for path, lines in requested.items():
            if not lines or not debugger._is_project_path(path):
                continue
            if debugger.canonic(path) == debugger.target_file:
                module_code = compiled
            else:
                try:
                    with open(path, "rb") as source:
                        module_code = compile(source.read(), path, "exec", dont_inherit=True)
                except (OSError, SyntaxError, ValueError):
                    continue
            resolved, statuses = _resolve_debug_breakpoints(module_code, lines)
            debugger._write_event({"type": "breakpoints", "file": path, "breakpoints": statuses})
            for line in resolved:
                error = debugger.set_break(path, line)
                if error:
                    raise RuntimeError("无法设置第 %d 行断点：%s" % (line, error))
                registered += 1
        if not registered:
            raise RuntimeError("当前没有可执行的断点")
        try:
            debugger.run(compiled, namespace, namespace)
        except Exception:
            if debugger.pause_after_exception(sys.exc_info()) == "stop":
                return "interrupted"
            raise
    finally:
        try:
            debugger.clear_all_breaks()
        except Exception:
            pass
    return "interrupted" if debugger.user_requested_stop else "ok"


def run_main(
    code,
    filename,
    file_path,
    argv,
    profiler=False,
    debug=None,
    working_directory=None,
    profiler_labels=None,
    environment=None,
    diagnostic_labels=None,
    exception_observer=None,
):
    filename = filename or "<script>"
    _install_linecache_source(filename, code)
    if debug and file_path:
        _install_linecache_source(file_path, code)
    result = "ok"
    current_roots = ()
    try:
        ips_pro_libraries.install()
        with (
            _scoped_environment(environment),
            _scoped_script_environment(file_path, working_directory),
            ips_shortcut_files.capture_from_environment(),
        ):
            _set_runtime_context(filename, file_path, argv)
            current_roots = _project_roots_for_run(file_path)
            _remove_stale_miniapp_snapshot_paths(keeping_roots=current_roots)
            _purge_project_modules(file_path, current_roots=current_roots)
            _install_linecache_source(filename, code)
            if debug and file_path:
                _install_linecache_source(file_path, code)
            compile_filename = (debug or {}).get("file_path") or filename
            compiled = compile(code, compile_filename, "exec")
            if debug:
                result = _run_debugger(compiled, vars(sys.modules["__main__"]), debug)
            elif profiler:
                import cProfile
                from runtime import ips_profiler

                profiler_instance = cProfile.Profile()
                profiler_instance.enable()
                try:
                    exec(compiled, vars(sys.modules["__main__"]))
                except (SystemExit, KeyboardInterrupt):
                    raise
                except Exception:
                    result = _print_exc(diagnostic_labels, exception_observer)
                finally:
                    profiler_instance.disable()

                report = ips_profiler.render_report(
                    profiler_instance,
                    entry_filename=compile_filename,
                    entry_file_path=file_path,
                    project_roots=current_roots,
                    labels=profiler_labels,
                )
                print("\n" + report)
            else:
                exec(compiled, vars(sys.modules["__main__"]))
    except SystemExit as exc:
        exit_code = getattr(exc, "code", None)
        if isinstance(exit_code, int):
            result = "exit:" + str(exit_code)
        elif exit_code is not None:
            result = "exit:1:" + str(exit_code)
        else:
            result = "exit:0"
    except KeyboardInterrupt:
        _emit_stop_notice()
        result = "interrupted"
    except Exception:
        result = _print_exc(diagnostic_labels, exception_observer)
    finally:
        _purge_finished_miniapp_snapshot_modules(current_roots)
        _remove_stale_miniapp_snapshot_paths()
        _abort_pending_appui_run_context()
        _clear_miniapp_environment()
        _cleanup_runtime_context()
    return result


def _notebook_namespaces():
    from runtime import ips_notebook
    return ips_notebook.namespaces()


def reset_notebook_namespace(namespace_id):
    from runtime import ips_notebook
    key = str(namespace_id or "default")
    ips_notebook.reset_session(key)
    _ACTIVE_NOTEBOOK_NAMESPACES.discard(key)


def notebook_namespace_status_json(namespace_id):
    from runtime import ips_notebook
    return json.dumps(ips_notebook.session_status(namespace_id), separators=(",", ":"))


def set_notebook_namespace_active(namespace_id, active):
    key = str(namespace_id or "default")
    if active:
        _ACTIVE_NOTEBOOK_NAMESPACES.add(key)
    else:
        _ACTIVE_NOTEBOOK_NAMESPACES.discard(key)


def release_runtime_caches(preserve_active_notebooks=True):
    global _PROJECT_MODULE_SCAN_SNAPSHOT

    project_cache_entries = len(_PROJECT_MODULE_PATH_CACHE) + len(_PROJECT_MODULE_CANDIDATES)
    _PROJECT_MODULE_PATH_CACHE.clear()
    _PROJECT_MODULE_CANDIDATES.clear()
    _PROJECT_MODULE_SCAN_SNAPSHOT = None

    namespaces = getattr(sys.modules["__main__"], "__ips_notebook_namespaces__", None)
    inactive_notebooks = 0
    if isinstance(namespaces, dict):
        active = set(_ACTIVE_NOTEBOOK_NAMESPACES) if preserve_active_notebooks else set()
        for key in list(namespaces):
            if key not in active:
                from runtime import ips_notebook
                ips_notebook.reset_session(key)
                inactive_notebooks += 1

    linecache.clearcache()
    importlib.invalidate_caches()
    return {
        "inactive_notebooks": inactive_notebooks,
        "project_cache_entries": project_cache_entries,
    }


def run_notebook_cell(
    namespace_id,
    code,
    filename,
    file_path,
    argv,
    profiler=False,
    profiler_labels=None,
    environment=None,
    cell_id=None,
    diagnostic_labels=None,
):
    from runtime import ips_notebook
    ips_pro_libraries.install()
    with _scoped_environment(environment):
        _set_runtime_context(filename, file_path, argv)
        _ACTIVE_NOTEBOOK_NAMESPACES.add(str(namespace_id or "default"))
        result = "ok"
        try:
            if profiler:
                import cProfile
                from runtime import ips_profiler

                profiler_instance = cProfile.Profile()
                profiler_instance.enable()
                try:
                    result = ips_notebook.run_cell(namespace_id, code, filename, file_path, cell_id, diagnostic_labels)
                except (SystemExit, KeyboardInterrupt):
                    raise
                except Exception:
                    result = _print_exc(diagnostic_labels)
                finally:
                    profiler_instance.disable()

                report = ips_profiler.render_report(
                    profiler_instance,
                    entry_filename=filename,
                    entry_file_path=file_path,
                    project_roots=_project_roots_for_run(file_path),
                    labels=profiler_labels,
                )
                print("\n" + report)
            else:
                result = ips_notebook.run_cell(namespace_id, code, filename, file_path, cell_id, diagnostic_labels)
            if result == "interrupted":
                _emit_stop_notice()
        except SystemExit as exc:
            exit_code = getattr(exc, "code", None)
            if isinstance(exit_code, int):
                result = "exit:" + str(exit_code)
            elif exit_code is not None:
                result = "exit:1:" + str(exit_code)
            else:
                result = "exit:0"
        except KeyboardInterrupt:
            _emit_stop_notice()
            result = "interrupted"
        except Exception:
            result = _print_exc(diagnostic_labels)
        finally:
            _cleanup_runtime_context()
    return result
