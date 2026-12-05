"""Internal immutable MiniApp run context with thread provenance.

The embedded interpreter is shared, while ``os.environ`` and the process
working directory are process-global.  Runtime and capability adapters must
therefore read a snapshot captured by the Python execution thread, not the
environment of whichever MiniApp happens to run later.  ``ips_bootstrap``
copies this snapshot to Python child threads and revokes the corresponding
native token when the host replaces the run.
"""

from __future__ import annotations

import json
import os
import pathlib
import threading
from types import MappingProxyType


_THREAD_CONTEXT_ATTRIBUTE = "_pythonide_miniapp_execution_context_v1"
_LOCAL = threading.local()
_ORIGINAL_EXPANDUSER_ATTRIBUTE = "_pythonide_original_expanduser_v1"
_ORIGINAL_EXPANDUSER = getattr(
    os.path,
    _ORIGINAL_EXPANDUSER_ATTRIBUTE,
    os.path.expanduser,
)
if not hasattr(os.path, _ORIGINAL_EXPANDUSER_ATTRIBUTE):
    setattr(os.path, _ORIGINAL_EXPANDUSER_ATTRIBUTE, _ORIGINAL_EXPANDUSER)
_CONTRACT_PATH = os.path.join(
    os.path.dirname(__file__), "miniapp_capability_contract.json"
)
try:
    with open(_CONTRACT_PATH, "r", encoding="utf-8") as _contract_file:
        _ENVIRONMENT_KEYS = tuple(
            str(key) for key in json.load(_contract_file)["environment_keys"]
        )
except Exception:
    # Fail-safe bootstrap vocabulary. The generator/audit requires the JSON
    # source in production; this fallback keeps diagnostics importable if a
    # development bundle is temporarily incomplete.
    _ENVIRONMENT_KEYS = (
        "PYTHONIDE_MINIAPP_ID",
        "PYTHONIDE_MINIAPP_ACTIVE",
        "PYTHONIDE_MINIAPP_DIR",
        "PYTHONIDE_MINIAPP_DATA_DIR",
        "PYTHONIDE_MINIAPP_SOURCE_DIR",
        "PYTHONIDE_MINIAPP_RUN_TICKET",
        "PYTHONIDE_MINIAPP_GENERATION",
        "PYTHONIDE_MINIAPP_CAPABILITY_PROFILE",
        "PYTHONIDE_MINIAPP_CAPABILITIES_JSON",
        "PYTHONIDE_MINIAPP_NETWORK_HOSTS_JSON",
        "PYTHONIDE_MINIAPP_LAUNCH_REQUEST_PATH",
        "PYTHONIDE_MINIAPP_EXTERNAL_INPUT_ROOT",
        "PYTHONIDE_MINIAPP_HEALTH_PROTOCOL",
        "PYTHONIDE_MINIAPP_HEALTH_TOKEN",
        "PYTHONIDE_MINIAPP_HEALTH_PATH",
        "PYTHONIDE_MINIAPP_HEALTH_HEADER",
    )

_SENSITIVE_GLOBAL_KEYS = (
    "PYTHONIDE_MINIAPP_LAUNCH_REQUEST_PATH",
    "PYTHONIDE_MINIAPP_EXTERNAL_INPUT_ROOT",
)


def _normalized_snapshot(values):
    if not isinstance(values, dict):
        return None
    return MappingProxyType({
        key: str(value)
        for key, value in values.items()
        if key in _ENVIRONMENT_KEYS and value is not None
    })


def _install_snapshot(values):
    snapshot = _normalized_snapshot(values)
    if snapshot is None:
        clear_current()
        return None
    _LOCAL.snapshot = snapshot
    try:
        setattr(
            threading.current_thread(),
            _THREAD_CONTEXT_ATTRIBUTE,
            dict(snapshot),
        )
    except Exception:
        pass
    return snapshot


def install_from_environment(*, clear_sensitive=True):
    """Capture the managed runner environment on the execution thread."""
    snapshot = _install_snapshot({
        key: os.environ[key]
        for key in _ENVIRONMENT_KEYS
        if key in os.environ
    })
    if clear_sensitive:
        # These paths are host-issued, one-run secrets. Keeping them in the
        # process environment would expose the next request to an old worker.
        for key in _SENSITIVE_GLOBAL_KEYS:
            os.environ.pop(key, None)
    return snapshot


def current_snapshot():
    snapshot = getattr(_LOCAL, "snapshot", None)
    if snapshot is not None:
        return snapshot
    inherited = getattr(
        threading.current_thread(),
        _THREAD_CONTEXT_ATTRIBUTE,
        None,
    )
    snapshot = _normalized_snapshot(inherited)
    if snapshot is not None:
        _LOCAL.snapshot = snapshot
    return snapshot


def get(key, default=None):
    snapshot = current_snapshot()
    if snapshot is None:
        # Host scripts and tests keep their existing environment behavior.
        return os.environ.get(key, default)
    return snapshot.get(key, default)


def _expanduser_for_current_run(path):
    """Resolve ``~`` inside the current declared MiniApp's private root.

    ``HOME`` is process-global, but the embedded interpreter can execute more
    than one MiniApp over its lifetime.  A process environment override would
    therefore leak one app's home into another run.  This adapter uses the
    immutable thread-local execution snapshot instead and delegates unchanged
    for host scripts, legacy MiniApps, and named-user paths.
    """
    raw_path = os.fspath(path)
    is_bytes = isinstance(raw_path, bytes)
    text_path = os.fsdecode(raw_path) if is_bytes else raw_path
    snapshot = current_snapshot()
    if (
        snapshot is None
        or snapshot.get("PYTHONIDE_MINIAPP_ACTIVE") != "1"
        or snapshot.get("PYTHONIDE_MINIAPP_CAPABILITY_PROFILE") != "declared"
    ):
        return _ORIGINAL_EXPANDUSER(path)

    data_root_value = snapshot.get("PYTHONIDE_MINIAPP_DATA_DIR", "")
    if not data_root_value or (
        text_path != "~" and not text_path.startswith("~/")
    ):
        return _ORIGINAL_EXPANDUSER(path)

    private_root = os.path.realpath(os.path.abspath(data_root_value))
    suffix = "" if text_path == "~" else text_path[2:]
    candidate = os.path.realpath(os.path.abspath(os.path.join(
        private_root,
        suffix,
    )))
    try:
        remains_private = os.path.commonpath((candidate, private_root)) == private_root
    except (OSError, ValueError):
        remains_private = False
    if not remains_private:
        raise PermissionError(
            "MiniApp home paths must remain inside the private data directory."
        )
    return os.fsencode(candidate) if is_bytes else candidate


def _path_home_for_current_run(path_type):
    return path_type(_expanduser_for_current_run("~"))


def _capture_for_child():
    snapshot = current_snapshot()
    return dict(snapshot) if snapshot is not None else None


def clear_current():
    if hasattr(_LOCAL, "snapshot"):
        del _LOCAL.snapshot
    try:
        delattr(threading.current_thread(), _THREAD_CONTEXT_ATTRIBUTE)
    except (AttributeError, TypeError):
        pass


# Install once at the process path layer. The implementation itself is
# context-sensitive, so code outside an active declared MiniApp retains the
# platform's original ``expanduser`` behavior.
os.path.expanduser = _expanduser_for_current_run
pathlib.Path.home = classmethod(_path_home_for_current_run)


__all__ = []
