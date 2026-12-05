"""Runtime metadata helpers for PythonIDE MiniApps.

Existing server MiniApps require no changes.  New servers can expose the
per-launch health challenge to let the host prove that the HTTP listener
belongs to the current interpreter generation instead of merely accepting
whatever process happens to answer the configured port.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from collections.abc import Mapping
from types import MappingProxyType

import miniapp_execution_context as _execution_context


_PROTOCOL_ENV = "PYTHONIDE_MINIAPP_HEALTH_PROTOCOL"
_TOKEN_ENV = "PYTHONIDE_MINIAPP_HEALTH_TOKEN"
_PATH_ENV = "PYTHONIDE_MINIAPP_HEALTH_PATH"
_HEADER_ENV = "PYTHONIDE_MINIAPP_HEALTH_HEADER"
_DEFAULT_HEADER = "X-PythonIDE-MiniApp-Token"
_LAUNCH_REQUEST_PATH_ENV = "PYTHONIDE_MINIAPP_LAUNCH_REQUEST_PATH"
_EXTERNAL_INPUT_ROOT_ENV = "PYTHONIDE_MINIAPP_EXTERNAL_INPUT_ROOT"
_RUN_TICKET_ENV = "PYTHONIDE_MINIAPP_RUN_TICKET"
_LAUNCH_ACK_FILE_NAME = ".launch-request-delivered"
_MAX_LAUNCH_PAYLOAD_BYTES = 1024 * 1024
_MAX_CONVENIENCE_READ_BYTES = 64 * 1024 * 1024
_LAUNCH_CACHE = threading.local()


def _env(name, default=None):
    return _execution_context.get(name, default)


class LaunchRequestError(RuntimeError):
    """Raised when a managed external launch request is missing or invalid."""


class LaunchItem(Mapping):
    """Immutable item delivered to a MiniApp for one managed launch."""

    __slots__ = ("_values",)

    def __init__(self, values):
        object.__setattr__(self, "_values", MappingProxyType(dict(values)))

    def __setattr__(self, name, value):
        raise AttributeError("LaunchItem is immutable")

    def __getitem__(self, key):
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return f"<LaunchItem kind={self.kind!r} name={self.name!r}>"

    @property
    def id(self):
        return self._values["id"]

    @property
    def kind(self):
        return self._values["kind"]

    @property
    def name(self):
        return self._values["name"]

    @property
    def content_type(self):
        return self._values["content_type"]

    @property
    def size(self):
        return self._values["size"]

    @property
    def path(self):
        return self._values["path"]

    @property
    def url(self):
        return self._values.get("url")

    def open(self, mode="rb", *, encoding="utf-8", errors="strict"):
        """Open the granted input read-only; write/update modes are rejected."""
        if mode not in {"r", "rt", "rb"}:
            raise ValueError("Launch inputs are read-only; mode must be 'r', 'rt', or 'rb'")
        _validate_external_file(self.path)
        if "b" in mode:
            return open(self.path, "rb")
        return open(self.path, "r", encoding=encoding, errors=errors)

    def read_bytes(self, max_bytes=_MAX_CONVENIENCE_READ_BYTES):
        limit = _validated_read_limit(max_bytes)
        if self.size > limit:
            raise LaunchRequestError("Launch input exceeds max_bytes")
        with self.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise LaunchRequestError("Launch input exceeds max_bytes")
        return data

    def read_text(
        self,
        encoding="utf-8",
        errors="strict",
        max_bytes=_MAX_CONVENIENCE_READ_BYTES,
    ):
        return self.read_bytes(max_bytes=max_bytes).decode(encoding, errors=errors)


class LaunchRequest(Mapping):
    """Immutable, one-run request created by Share Sheet or a future deep link."""

    __slots__ = ("_values", "_items")

    def __init__(self, values, items):
        immutable_items = tuple(items)
        normalized = dict(values)
        normalized["items"] = immutable_items
        object.__setattr__(self, "_items", immutable_items)
        object.__setattr__(self, "_values", MappingProxyType(normalized))

    def __setattr__(self, name, value):
        raise AttributeError("LaunchRequest is immutable")

    def __getitem__(self, key):
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return f"<LaunchRequest id={self.id!r} items={len(self.items)}>"

    @property
    def id(self):
        return self._values["id"]

    @property
    def source(self):
        return self._values["source"]

    @property
    def created_at(self):
        return self._values["created_at"]

    @property
    def target_miniapp_id(self):
        return self._values["target_miniapp_id"]

    @property
    def items(self):
        return self._items

    @property
    def first(self):
        return self._items[0] if self._items else None

    @property
    def files(self):
        return tuple(item.path for item in self._items)

    @property
    def urls(self):
        return tuple(item.url for item in self._items if item.url)


def launch_request(required=False):
    """Return this run's immutable external input, or None on normal launch.

    The host owns and validates every returned path. Grants are read-only and
    disappear when the current MiniApp run stops.
    """
    path = _env(_LAUNCH_REQUEST_PATH_ENV, "").strip()
    identity = (_env(_RUN_TICKET_ENV, ""), path)
    if identity != getattr(_LAUNCH_CACHE, "identity", None):
        _LAUNCH_CACHE.value = _load_launch_request(path) if path else None
        _LAUNCH_CACHE.identity = identity
    value = getattr(_LAUNCH_CACHE, "value", None)
    if required and value is None:
        raise LaunchRequestError("This MiniApp was not started with external input")
    return value


def has_launch_request():
    """Return whether this managed run contains external input."""
    return launch_request() is not None


def durable_tasks(*, kind=None, state=None, limit=100):
    """Return host-owned durable tasks visible to the current MiniApp.

    The first task-center provider is ``background_download``. Records include
    their owning app, origin run, bounded events, retry metadata, and durable
    operation state. An ``origin_run_state`` of ``interrupted`` is explicit:
    the old Python stack ended and is not restored, while the host operation
    can continue independently.
    """
    import background_download

    return background_download.list(kind=kind, state=state, limit=limit)


def durable_task(task_id):
    """Return one durable host-task record visible to this MiniApp."""
    import background_download

    return background_download.status(task_id)


def _load_launch_request(path):
    root = _env(_EXTERNAL_INPUT_ROOT_ENV, "").strip()
    normalized_path = _validate_external_path(path, root=root, require_file=True)
    try:
        size = os.path.getsize(normalized_path)
    except OSError as exc:
        raise LaunchRequestError("Launch request metadata is unavailable") from exc
    if size < 2 or size > _MAX_LAUNCH_PAYLOAD_BYTES:
        raise LaunchRequestError("Launch request metadata has an invalid size")
    try:
        with open(normalized_path, "r", encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, UnicodeError, ValueError) as exc:
        raise LaunchRequestError("Launch request metadata is invalid") from exc
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise LaunchRequestError("Unsupported MiniApp launch request version")
    required_keys = {
        "id", "source", "created_at", "target_miniapp_id", "items"
    }
    if not required_keys.issubset(payload):
        raise LaunchRequestError("Launch request metadata is incomplete")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items or len(raw_items) > 64:
        raise LaunchRequestError("Launch request items are invalid")
    items = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise LaunchRequestError("Launch request item is invalid")
        item = {
            "id": _required_string(raw, "id"),
            "kind": _required_string(raw, "kind"),
            "name": _required_string(raw, "name"),
            "content_type": _required_string(raw, "content_type"),
            "size": _required_nonnegative_integer(raw, "size"),
            "path": _validate_external_path(
                _required_string(raw, "path"),
                root=root,
                require_file=True,
            ),
        }
        url = raw.get("url")
        if url is not None:
            if not isinstance(url, str) or not url.strip() or "\x00" in url:
                raise LaunchRequestError("Launch request URL is invalid")
            item["url"] = url
        items.append(LaunchItem(item))
    created_at = payload["created_at"]
    if isinstance(created_at, bool) or not isinstance(created_at, (int, float)):
        raise LaunchRequestError("Launch request field 'created_at' is invalid")
    values = {
        "version": 1,
        "id": _required_string(payload, "id"),
        "source": _required_string(payload, "source"),
        "created_at": float(created_at),
        "target_miniapp_id": _required_string(payload, "target_miniapp_id"),
    }
    _acknowledge_launch_request(
        root=root,
        request_id=values["id"],
    )
    return LaunchRequest(values, items)


def _acknowledge_launch_request(*, root, request_id):
    """Persist the exact point at which Python accepted a validated payload.

    The marker lives in the host-owned grant root, outside the shared Files
    directory. On process-start recovery the native store replays an active
    request only when this marker is absent.
    """
    normalized_root = os.path.realpath(os.path.abspath(root))
    marker = os.path.join(normalized_root, _LAUNCH_ACK_FILE_NAME)
    encoded = request_id.encode("utf-8")
    if not encoded or len(encoded) > 64:
        raise LaunchRequestError("Launch request delivery marker is invalid")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(marker, flags, 0o600)
    except FileExistsError:
        read_flags = os.O_RDONLY
        if hasattr(os, "O_CLOEXEC"):
            read_flags |= os.O_CLOEXEC
        if hasattr(os, "O_NOFOLLOW"):
            read_flags |= os.O_NOFOLLOW
        try:
            existing_descriptor = os.open(marker, read_flags)
            try:
                metadata = os.fstat(existing_descriptor)
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 64:
                    raise OSError("invalid launch acknowledgement file")
                chunks = []
                remaining = 65
                while remaining > 0:
                    chunk = os.read(existing_descriptor, remaining)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
                existing = b"".join(chunks)
            finally:
                os.close(existing_descriptor)
        except OSError as exc:
            raise LaunchRequestError(
                "Launch request delivery could not be acknowledged"
            ) from exc
        if existing != encoded:
            raise LaunchRequestError("Launch request delivery marker is invalid")
        return
    except OSError as exc:
        raise LaunchRequestError(
            "Launch request delivery could not be acknowledged"
        ) from exc
    try:
        offset = 0
        while offset < len(encoded):
            written = os.write(descriptor, encoded[offset:])
            if written <= 0:
                raise OSError("short launch acknowledgement write")
            offset += written
        os.fsync(descriptor)
    except OSError as exc:
        try:
            os.unlink(marker)
        except OSError:
            pass
        raise LaunchRequestError(
            "Launch request delivery could not be acknowledged"
        ) from exc
    finally:
        os.close(descriptor)


def _validate_external_file(path):
    return _validate_external_path(
        path,
        root=_env(_EXTERNAL_INPUT_ROOT_ENV, "").strip(),
        require_file=True,
    )


def _validate_external_path(path, *, root, require_file):
    if not isinstance(path, str) or not path or "\x00" in path or not root:
        raise LaunchRequestError("External input path is invalid")
    normalized_root = os.path.realpath(os.path.abspath(root))
    normalized_path = os.path.realpath(os.path.abspath(path))
    try:
        contained = (
            normalized_path != normalized_root
            and os.path.commonpath((normalized_path, normalized_root))
            == normalized_root
        )
    except (OSError, ValueError):
        contained = False
    if not contained or (require_file and not os.path.isfile(normalized_path)):
        raise LaunchRequestError("External input is outside its read-only grant")
    if os.path.islink(path):
        raise LaunchRequestError("External input cannot be a symbolic link")
    return normalized_path


def _required_string(mapping, key):
    value = mapping.get(key)
    if not isinstance(value, str) or not value or "\x00" in value:
        raise LaunchRequestError(f"Launch request field '{key}' is invalid")
    return value


def _required_nonnegative_integer(mapping, key):
    value = mapping.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise LaunchRequestError(f"Launch request field '{key}' is invalid")
    return value


def _validated_read_limit(value):
    if isinstance(value, bool):
        raise TypeError("max_bytes must be an integer")
    limit = int(value)
    if limit < 0 or limit > _MAX_CONVENIENCE_READ_BYTES:
        raise ValueError("max_bytes must be between 0 and 64 MiB")
    return limit


def health_config():
    """Return immutable health-handshake metadata for the current run."""
    token = _env(_TOKEN_ENV, "").strip()
    path = _env(_PATH_ENV, "").strip()
    header = _env(_HEADER_ENV, _DEFAULT_HEADER).strip() or _DEFAULT_HEADER
    protocol = _env(_PROTOCOL_ENV, "").strip()
    enabled = bool(protocol == "1" and token and path.startswith("/"))
    return MappingProxyType({
        "enabled": enabled,
        "protocol": protocol,
        "token": token,
        "path": path,
        "header": header,
    })


def is_health_request(path, headers=None):
    """Return True only for this run's challenge path and optional token header."""
    config = health_config()
    if not config["enabled"] or str(path).split("?", 1)[0] != config["path"]:
        return False
    if headers is None:
        return True
    get = getattr(headers, "get", None)
    if not callable(get):
        return False
    supplied = get(config["header"])
    if supplied is None:
        supplied = get(config["header"].lower())
    return supplied == config["token"]


def health_payload():
    """Return the JSON-serializable token response expected by the host."""
    config = health_config()
    if not config["enabled"]:
        raise RuntimeError("MiniApp health handshake is unavailable outside a managed server run")
    return {"status": "ready", "token": config["token"], "protocol": 1}


def health_headers():
    """Return no-cache response headers including the launch token."""
    config = health_config()
    if not config["enabled"]:
        raise RuntimeError("MiniApp health handshake is unavailable outside a managed server run")
    return {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store",
        config["header"]: config["token"],
    }


def health_response():
    """Return ``(body, status, headers)`` suitable for Flask-like servers."""
    return (
        json.dumps(health_payload(), ensure_ascii=False, separators=(",", ":")),
        200,
        health_headers(),
    )


__all__ = [
    "LaunchItem",
    "LaunchRequest",
    "LaunchRequestError",
    "launch_request",
    "has_launch_request",
    "durable_tasks",
    "durable_task",
    "health_config",
    "is_health_request",
    "health_payload",
    "health_headers",
    "health_response",
]
