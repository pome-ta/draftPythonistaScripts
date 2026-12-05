"""Per-run file-write capture for the headless Shortcuts runtime.

The hook is installed once because CPython audit hooks cannot be removed. It is
otherwise dormant, and the active capture is scoped to one exclusive PythonIDE
run. The Swift artifact store remains responsible for validating and copying
the final files.
"""

import contextlib
import json
import os
import stat
import sys
from urllib.parse import unquote, urlsplit


_MANIFEST_ENV = "PYTHONIDE_SHORTCUT_RUN_MANIFEST"
_CAPTURE_LOG_ENV = "PYTHONIDE_SHORTCUT_CAPTURE_LOG"
_CAPTURE_ROOT_ENV = "PYTHONIDE_SHORTCUT_CAPTURE_ROOT"
_RUN_ID_ENV = "PYTHONIDE_SHORTCUT_RUN_ID"
_MAX_TRACKED_PATHS = 256
_NOISE_COMPONENTS = frozenset(
    {
        ".git",
        ".svn",
        ".venv",
        "__pycache__",
        "dist-packages",
        "node_modules",
        "site-packages",
        "venv",
    }
)
_NOISE_SUFFIXES = (".pyc", ".pyo")

_active_capture = None
_audit_hook_installed = False


def _absolute_path(value):
    if isinstance(value, int):
        return None
    try:
        raw = os.fsdecode(os.fspath(value))
    except (TypeError, ValueError, UnicodeError):
        return None
    if not raw or raw == ":memory:":
        return None
    try:
        return os.path.realpath(os.path.abspath(raw))
    except (OSError, ValueError):
        return None


def _absolute_sqlite_path(value):
    """Resolve sqlite3 file paths, including supported ``file:`` URIs."""
    try:
        raw = os.fsdecode(os.fspath(value))
    except (TypeError, ValueError, UnicodeError):
        return None
    if not raw or raw == ":memory:":
        return None
    if not raw.startswith("file:"):
        return _absolute_path(raw)
    try:
        parsed = urlsplit(raw)
        if parsed.netloc not in ("", "localhost"):
            return None
        path = unquote(parsed.path)
    except (TypeError, ValueError, UnicodeError):
        return None
    if not path or path == ":memory:":
        return None
    return _absolute_path(path)


def _contains(root, path):
    try:
        return os.path.commonpath((root, path)) == root
    except (OSError, ValueError):
        return False


def _signature(path):
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        return None
    return (
        stat.S_IFMT(info.st_mode),
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _is_regular_file(path):
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except (OSError, ValueError):
        return False


def _write_capable_open(arguments):
    mode = arguments[1] if len(arguments) > 1 else None
    flags = arguments[2] if len(arguments) > 2 else 0
    if isinstance(mode, str) and any(token in mode for token in ("w", "a", "x", "+")):
        return True
    if isinstance(flags, int):
        write_flags = (
            os.O_WRONLY
            | os.O_RDWR
            | os.O_CREAT
            | os.O_TRUNC
            | os.O_APPEND
        )
        return bool(flags & write_flags)
    return False


def _destination_for_event(event, arguments):
    if event == "open":
        path = arguments[0] if arguments and _write_capable_open(arguments) else None
        return (path, "file")
    if event in {"os.rename", "os.link", "os.symlink"}:
        return (arguments[1] if len(arguments) > 1 else None, "file")
    if event == "os.truncate":
        return (arguments[0] if arguments else None, "file")
    if event == "sqlite3.connect":
        return (arguments[0] if arguments else None, "sqlite")
    if event in {"shutil.copyfile", "shutil.copytree"}:
        return (arguments[1] if len(arguments) > 1 else None, "file")
    return (None, None)


def _capture_signature(path, kind):
    if kind == "sqlite":
        # A committed WAL transaction may leave the main database untouched.
        # Include journal sidecars so those writes are still observable.
        return (
            _signature(path),
            _signature(path + "-wal"),
            _signature(path + "-journal"),
        )
    return _signature(path)


class _FileWriteCapture:
    def __init__(self, run_id, capture_log, allowed_roots, output_root):
        self.run_id = run_id
        self.capture_log = capture_log
        self.allowed_roots = tuple(allowed_roots)
        self.output_root = output_root
        self.baselines = {}
        self.overflowed = False

    def record(self, event, arguments):
        raw_path, kind = _destination_for_event(event, arguments)
        if raw_path is None:
            return
        path = (
            _absolute_sqlite_path(raw_path)
            if kind == "sqlite"
            else _absolute_path(raw_path)
        )
        if path is None or not self._is_candidate(path):
            return
        if path in self.baselines:
            if kind == "sqlite" and self.baselines[path]["kind"] != "sqlite":
                self.baselines[path]["kind"] = "sqlite"
                self.baselines[path]["signature"] = _capture_signature(
                    path, "sqlite"
                )
            return
        if len(self.baselines) >= _MAX_TRACKED_PATHS:
            self.overflowed = True
            return
        self.baselines[path] = {
            "kind": kind,
            "signature": _capture_signature(path, kind),
        }

    def changed_files(self):
        changed = []
        for path, baseline in self.baselines.items():
            kind = baseline["kind"]
            before = baseline["signature"]
            after = _capture_signature(path, kind)
            if after != before and after is not None and _is_regular_file(path):
                changed.append({"path": path, "kind": kind})
        changed.sort(key=lambda value: (value["path"].casefold(), value["path"]))
        return changed

    def write_log(self):
        payload = {
            "schemaVersion": 2,
            "runID": self.run_id,
            "entries": self.changed_files(),
            "overflowed": self.overflowed,
        }
        temporary = self.capture_log + ".tmp"
        try:
            with open(temporary, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
            os.replace(temporary, self.capture_log)
        except Exception:
            try:
                os.remove(temporary)
            except Exception:
                pass

    def _is_candidate(self, path):
        if path == self.capture_log:
            return False
        if self.output_root and _contains(self.output_root, path):
            return False
        if not any(_contains(root, path) for root in self.allowed_roots):
            return False
        components = set(path.split(os.path.sep))
        if components.intersection(_NOISE_COMPONENTS):
            return False
        return not path.casefold().endswith(_NOISE_SUFFIXES)


def _audit_hook(event, arguments):
    capture = _active_capture
    if capture is None:
        return
    try:
        capture.record(event, arguments)
    except Exception:
        # An observability helper must never alter user-code execution.
        pass


def _install_audit_hook_once():
    global _audit_hook_installed
    if _audit_hook_installed:
        return
    sys.addaudithook(_audit_hook)
    _audit_hook_installed = True


def _capture_from_environment():
    manifest_path = _absolute_path(os.environ.get(_MANIFEST_ENV, ""))
    capture_log = _absolute_path(os.environ.get(_CAPTURE_LOG_ENV, ""))
    capture_root = _absolute_path(os.environ.get(_CAPTURE_ROOT_ENV, ""))
    run_id = os.environ.get(_RUN_ID_ENV, "")
    if not manifest_path or not capture_log or not capture_root or not run_id:
        return None
    try:
        with open(manifest_path, "r", encoding="utf-8") as stream:
            manifest = json.load(stream)
    except (OSError, ValueError, TypeError):
        return None
    if manifest.get("schemaVersion") != 1 or str(manifest.get("runID", "")) != run_id:
        return None
    input_root = _absolute_path(manifest.get("inputDirectory", ""))
    output_root = _absolute_path(manifest.get("outputDirectory", ""))
    allowed_roots = [capture_root]
    if input_root:
        allowed_roots.append(input_root)
    return _FileWriteCapture(run_id, capture_log, allowed_roots, output_root)


@contextlib.contextmanager
def capture_from_environment():
    """Capture files written by one configured Shortcuts run."""
    global _active_capture
    capture = _capture_from_environment()
    if capture is None:
        yield
        return

    _install_audit_hook_once()
    previous = _active_capture
    _active_capture = capture
    try:
        yield
    finally:
        if _active_capture is capture:
            _active_capture = previous
        capture.write_log()
