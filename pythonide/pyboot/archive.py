"""Native, MiniApp-scoped ZIP inspection, extraction, creation, and editing.

The module supports ZIP containers and common ZIP-derived
formats such as ``.ipa``, ``.whl``, ``.jar``, ``.apk``, and ``.npz``. Stored and
deflate entries are accepted. Encrypted archives, symbolic links, multi-disk
archives, and unknown compression methods fail closed with a stable
:class:`ArchiveError` code. ZIP64 containers are streamed by the native engine.
"""

from __future__ import annotations

import ctypes
import base64
import builtins
import json
import math
import os
import uuid

from _native_bridge_contract import (
    ARCHIVE_LIMITS,
    ARCHIVE_POLICIES,
    ARCHIVE_RESULT_FIELDS,
)

__all__ = [
    "ArchiveError",
    "inspect",
    "list",
    "extract",
    "read_entry",
    "extract_entry",
    "create",
    "update",
    "transaction",
    "ArchiveTransaction",
    "add",
    "replace",
    "remove",
    "cancel",
    "progress",
    "new_operation_id",
]

# These limits deliberately do not reuse the much smaller MiniApp-package
# import budget. Archive is a general file-processing primitive and must handle
# large user containers while retaining a finite bomb/disk-safety ceiling.
MAX_ENTRIES = int(ARCHIVE_LIMITS["maximumEntryCount"])
MAX_ENTRY_SIZE = int(ARCHIVE_LIMITS["maximumEntryBytes"])
MAX_TOTAL_SIZE = int(ARCHIVE_LIMITS["maximumExpandedBytes"])
MAX_ARCHIVE_SIZE = int(ARCHIVE_LIMITS["maximumContainerBytes"])
MAX_COMPRESSION_RATIO = float(ARCHIVE_LIMITS["maximumCompressionRatio"])
MAX_READ_SIZE = int(ARCHIVE_LIMITS["maximumInlineBytes"])
MAX_BRIDGE_PAYLOAD_BYTES = int(ARCHIVE_LIMITS["maximumBridgePayloadBytes"])
MAX_OPERATION_ID_BYTES = int(ARCHIVE_LIMITS["maximumOperationIDBytes"])
MAX_ENTRY_PATH_BYTES = int(ARCHIVE_LIMITS["maximumEntryPathBytes"])
MAX_PATH_COMPONENTS = int(ARCHIVE_LIMITS["maximumPathComponents"])
MAX_COMPONENT_BYTES = int(ARCHIVE_LIMITS["maximumComponentBytes"])
MAX_METADATA_BYTES = int(ARCHIVE_LIMITS["maximumMetadataBytes"])
MAX_BRIDGE_RESPONSE_BYTES = int(ARCHIVE_LIMITS["maximumBridgeResponseBytes"])
_UPDATE_ACTIONS = frozenset(ARCHIVE_POLICIES["updateOperationActions"])
_UPDATE_WRITE_ACTIONS = frozenset(
    ARCHIVE_POLICIES["updateWriteOperationActions"]
)
_UPDATE_CORE_FIELDS = frozenset(ARCHIVE_POLICIES["updateOperationCoreFields"])
_UPDATE_FACADE_CONTENT_FIELDS = frozenset(
    ARCHIVE_POLICIES["updateFacadeContentSourceFields"]
)
_UPDATE_METADATA_FIELDS = frozenset(ARCHIVE_POLICIES["updateMetadataFields"])
_UPDATE_COMPRESSION_POLICIES = frozenset(
    ARCHIVE_POLICIES["updateCompressionPolicies"]
)

_lib = None


class ArchiveError(RuntimeError):
    """Raised when a native archive operation fails.

    ``code`` is stable and suitable for UI branching. Typical values include
    ``invalid_archive``, ``unsafe_path``, ``encrypted_entry``,
    ``unsupported_compression``, ``archive_too_large``, and ``cancelled``.
    """

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        library = ctypes.CDLL(None)
        library.archive_invoke_json.restype = ctypes.c_void_p
        library.archive_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        library.archive_free_string.restype = None
        library.archive_free_string.argtypes = [ctypes.c_void_p]
        _lib = library
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    library = _init_lib()
    if not library:
        raise ArchiveError(
            "Native archive bridge is unavailable.",
            code="bridge_unavailable",
        )
    try:
        payload_bytes = json.dumps(
            payload or {},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ArchiveError(
            "Archive paths and text fields must be valid UTF-8.",
            code="invalid_input",
        ) from exc
    if len(payload_bytes) > MAX_BRIDGE_PAYLOAD_BYTES:
        raise ArchiveError(
            "Archive request exceeds the native bridge payload budget.",
            code="invalid_input",
        )
    pointer = library.archive_invoke_json(command.encode("utf-8"), payload_bytes)
    if not pointer:
        raise ArchiveError(
            "Native archive bridge returned no response.",
            code="empty_response",
        )
    try:
        text = ctypes.string_at(pointer).decode("utf-8")
    finally:
        library.archive_free_string(pointer)
    return _decode_response(text)


def _decode_response(text):
    try:
        response = json.loads(text)
    except Exception as exc:
        raise ArchiveError(
            "Native archive bridge returned invalid JSON.",
            code="decode_error",
        ) from exc
    if not isinstance(response, dict):
        raise ArchiveError(
            "Native archive bridge returned a non-object response.",
            code="decode_error",
        )
    if response.get("ok") is True:
        return response.get("result")
    raise ArchiveError(
        response.get("error") or "Archive operation failed.",
        code=response.get("code"),
    )


def _positive_int(value, name, ceiling):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a positive integer")
    normalized = value
    if normalized < 1 or normalized > ceiling:
        raise ValueError(f"{name} must be between 1 and {ceiling}")
    return normalized


def _positive_ratio(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("max_compression_ratio must be a positive number")
    normalized = float(value)
    if not math.isfinite(normalized) or not 1.0 <= normalized <= MAX_COMPRESSION_RATIO:
        raise ValueError(
            f"max_compression_ratio must be between 1 and {MAX_COMPRESSION_RATIO:g}"
        )
    return normalized


def _limits_payload(
    *,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    return {
        "max_entries": _positive_int(max_entries, "max_entries", MAX_ENTRIES),
        "max_entry_size": _positive_int(
            max_entry_size, "max_entry_size", MAX_ENTRY_SIZE
        ),
        "max_total_size": _positive_int(
            max_total_size, "max_total_size", MAX_TOTAL_SIZE
        ),
        "max_archive_size": _positive_int(
            max_archive_size, "max_archive_size", MAX_ARCHIVE_SIZE
        ),
        "max_compression_ratio": _positive_ratio(max_compression_ratio),
    }


def _operation_payload(operation_id):
    value = new_operation_id() if operation_id is None else operation_id
    if not isinstance(value, str):
        raise TypeError("operation_id must be a string")
    if (
        not value
        or value.isspace()
        or len(value.encode("utf-8")) > MAX_OPERATION_ID_BYTES
    ):
        raise ValueError(
            f"operation_id must contain 1...{MAX_OPERATION_ID_BYTES} UTF-8 bytes"
        )
    return value


def _entry_path(value, name="entry_path"):
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    normalized = value
    components = normalized.split("/")
    try:
        encoded_path = normalized.encode("utf-8", errors="strict")
        encoded_components = [
            component.encode("utf-8", errors="strict") for component in components
        ]
    except UnicodeEncodeError as exc:
        raise ValueError(f"{name} must contain valid UTF-8 text") from exc
    if (
        not normalized
        or "\x00" in normalized
        or normalized.startswith("/")
        or "\\" in normalized
        or normalized.endswith("/")
        or ":" in components[0]
        or any(component in {"", ".", ".."} for component in components)
        or len(encoded_path) > MAX_ENTRY_PATH_BYTES
        or len(components) > MAX_PATH_COMPONENTS
        or any(len(component) > MAX_COMPONENT_BYTES for component in encoded_components)
    ):
        raise ValueError(
            f"{name} must be a safe relative archive path within the native "
            "path, component-count, and component-size limits"
        )
    return normalized


def _optional_mode(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("mode must be an integer between 0 and 0o777")
    normalized = value
    if normalized < 0 or normalized > 0o777:
        raise ValueError("mode must be an integer between 0 and 0o777")
    return normalized


def _optional_modified_at(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("modified_at must be a finite Unix timestamp")
    normalized = float(value)
    if not math.isfinite(normalized) or normalized < 0:
        raise ValueError("modified_at must be a finite Unix timestamp")
    return normalized


def _read_size(value):
    return _positive_int(value, "max_bytes", MAX_READ_SIZE)


def _boolean(value, name):
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a boolean")
    return value


def _result_type_matches(value, expected_type):
    if expected_type in {"string", "path", "archive_path", "operation_id"}:
        return isinstance(value, str)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
        )
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, builtins.list)
    return False


def _validate_result_fields(value, command):
    contract = ARCHIVE_RESULT_FIELDS.get(command)
    if not isinstance(contract, dict):
        raise ArchiveError(
            f"Native archive.{command} has no generated result contract.",
            code="decode_error",
        )
    missing = [name for name in contract["required"] if name not in value]
    if missing:
        raise ArchiveError(
            f"Native archive.{command} omitted required result fields.",
            code="decode_error",
        )
    field_types = contract.get("types", {})
    for name in (*contract["required"], *contract["optional"]):
        if name in value and not _result_type_matches(value[name], field_types.get(name)):
            raise ArchiveError(
                f"Native archive.{command} returned invalid result metadata.",
                code="decode_error",
            )
    return value


def _mapping_result(value, operation):
    command = operation.rsplit(".", 1)[-1]
    contract = ARCHIVE_RESULT_FIELDS.get(command)
    if not isinstance(contract, dict) or contract.get("shape") != "object":
        raise ArchiveError(
            f"Native {operation} has no object result contract.",
            code="decode_error",
        )
    if not isinstance(value, dict):
        raise ArchiveError(
            f"Native {operation} returned a non-object result.",
            code="decode_error",
        )
    return _validate_result_fields(value, command)


def _entry_list_result(value):
    contract = ARCHIVE_RESULT_FIELDS.get("list")
    if not isinstance(contract, dict) or contract.get("shape") != "array":
        raise ArchiveError(
            "Native archive.list has no array result contract.",
            code="decode_error",
        )
    if not isinstance(value, builtins.list):
        raise ArchiveError(
            "Native archive.list returned a non-array result.",
            code="decode_error",
        )
    for entry in value:
        if not isinstance(entry, dict):
            raise ArchiveError(
                "Native archive.list returned an invalid entry.",
                code="decode_error",
            )
        _validate_result_fields(entry, "list")
    return value


def _secure_path(
    path,
    operation,
    *,
    write=False,
    allow_existing_directory=False,
):
    from miniapp_security import require_file_path

    raw_path = os.fspath(path)
    lexical_path = os.fsdecode(os.path.normpath(os.path.abspath(raw_path)))
    try:
        lexical_path.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError("archive filesystem paths must be valid UTF-8") from exc
    # ``require_file_path(write=True)`` deliberately models a regular-file
    # destination. Extraction is the one public native API whose atomic target
    # may already be a directory, so validate a non-existent child against the
    # same writable root and leave final directory/symlink checks to the native
    # broker and transaction engine. No probe file is created.
    if (
        write
        and allow_existing_directory
        and os.path.isdir(raw_path)
        and not os.path.islink(raw_path)
    ):
        probe_name = b".__pythonide_archive_write_scope__" \
            if isinstance(raw_path, bytes) \
            else ".__pythonide_archive_write_scope__"
        require_file_path(
            os.path.join(raw_path, probe_name),
            operation=operation,
            write=True,
        )
        return lexical_path

    # The resolved value is used only for capability authorization. Passing it
    # to native code would erase symlink components before the anchored
    # `openat(O_NOFOLLOW)` walk can reject them. Preserve the lexical absolute
    # path for transport so native remains the single filesystem truth.
    require_file_path(
        raw_path,
        operation=operation,
        write=write,
    )
    return lexical_path


def new_operation_id():
    """Return a unique ID that can be passed to an operation and ``cancel``."""

    return str(uuid.uuid4())


def inspect(
    path,
    *,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    """Validate a ZIP and return bounded container summary metadata.

    This validates paths, entry types, compression methods, encryption flags,
    central/local header bounds, and expansion budgets. Payload CRC values are
    verified when an entry is extracted.
    """

    archive_path = _secure_path(path, "archive.inspect")
    payload = _limits_payload(
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )
    payload.update(
        path=archive_path,
        operation_id=_operation_payload(operation_id),
    )
    return _mapping_result(_invoke("inspect", payload), "archive.inspect")


def list(
    path,
    *,
    include_directories=True,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    """Return validated ZIP entry metadata in deterministic path order."""

    normalized_include_directories = _boolean(
        include_directories,
        "include_directories",
    )
    archive_path = _secure_path(path, "archive.list")
    payload = _limits_payload(
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )
    payload.update(
        path=archive_path,
        include_directories=normalized_include_directories,
        operation_id=_operation_payload(operation_id),
    )
    entries = _entry_list_result(_invoke("list", payload))
    return entries


def extract(
    path,
    destination_path,
    *,
    overwrite=False,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    """Extract a ZIP into a new directory using an atomic target transaction.

    If ``overwrite`` is true, an existing destination directory is replaced
    only after every entry has passed checksum and safety validation. On any
    failure, the previous destination remains intact.
    """

    archive_path = _secure_path(path, "archive.extract source")
    destination = _secure_path(
        destination_path,
        "archive.extract destination",
        write=True,
        allow_existing_directory=True,
    )
    payload = _limits_payload(
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )
    payload.update(
        path=archive_path,
        destination_path=destination,
        overwrite=_boolean(overwrite, "overwrite"),
        operation_id=_operation_payload(operation_id),
    )
    return _mapping_result(_invoke("extract", payload), "archive.extract")


def read_entry(
    path,
    entry_path,
    *,
    max_bytes=MAX_READ_SIZE,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    """Return one regular archive entry as ``bytes``.

    This convenience API is intentionally bounded because bridge responses are
    encoded as JSON. Use :func:`extract_entry` for large entries; that path is
    streamed directly from native code to a destination file.
    """

    archive_path = _secure_path(path, "archive.read_entry")
    payload = _limits_payload(
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )
    payload.update(
        path=archive_path,
        entry_path=_entry_path(entry_path),
        max_bytes=_read_size(max_bytes),
        operation_id=_operation_payload(operation_id),
    )
    result = _mapping_result(_invoke("read_entry", payload), "archive.read_entry")
    encoded = result.get("data_base64")
    if not isinstance(encoded, str):
        raise ArchiveError("Native archive bridge returned invalid entry data.", "decode_error")
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ArchiveError("Native archive bridge returned invalid base64.", "decode_error") from exc
    if len(decoded) > max_bytes:
        raise ArchiveError(
            "Native archive bridge returned entry data above max_bytes.",
            "decode_error",
        )
    return decoded


def extract_entry(
    path,
    entry_path,
    destination_path,
    *,
    overwrite=False,
    preserve_metadata=True,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    """Stream one regular entry to an atomically installed destination file."""

    archive_path = _secure_path(path, "archive.extract_entry source")
    destination = _secure_path(
        destination_path,
        "archive.extract_entry destination",
        write=True,
    )
    payload = _limits_payload(
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )
    payload.update(
        path=archive_path,
        entry_path=_entry_path(entry_path),
        destination_path=destination,
        overwrite=_boolean(overwrite, "overwrite"),
        preserve_metadata=_boolean(preserve_metadata, "preserve_metadata"),
        operation_id=_operation_payload(operation_id),
    )
    return _mapping_result(
        _invoke("extract_entry", payload),
        "archive.extract_entry",
    )


def create(
    source_path,
    destination_path,
    *,
    compression="deflate",
    include_root=False,
    overwrite=False,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    """Create a deterministic native ZIP from one regular file or directory.

    Entries are sorted by relative path, safe portable timestamps and
    permissions are preserved, symbolic links are rejected, and the completed
    ZIP is validated before it atomically replaces ``destination_path``.
    """

    source = _secure_path(source_path, "archive.create source")
    destination = _secure_path(
        destination_path,
        "archive.create destination",
        write=True,
    )
    if not isinstance(compression, str):
        raise TypeError("compression must be a string")
    if compression != compression.strip():
        raise ValueError("compression must not contain surrounding whitespace")
    normalized_compression = compression.lower()
    if normalized_compression not in {"stored", "deflate"}:
        raise ValueError("compression must be 'stored' or 'deflate'")
    payload = _limits_payload(
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )
    payload.update(
        source_path=source,
        destination_path=destination,
        compression=normalized_compression,
        include_root=_boolean(include_root, "include_root"),
        overwrite=_boolean(overwrite, "overwrite"),
        operation_id=_operation_payload(operation_id),
    )
    return _mapping_result(_invoke("create", payload), "archive.create")


def _normalize_update_operation(operation):
    if not isinstance(operation, dict):
        raise TypeError("each archive update operation must be a dictionary")
    if any(not isinstance(key, str) for key in operation):
        raise TypeError("archive update operation field names must be strings")
    raw_action = operation.get("action")
    if not isinstance(raw_action, str):
        raise TypeError("operation action must be a string")
    if raw_action != raw_action.strip():
        raise ValueError("operation action must not contain surrounding whitespace")
    action = raw_action.lower()
    if action not in _UPDATE_ACTIONS:
        raise ValueError("operation action must be 'add', 'replace', or 'remove'")
    allowed_keys = _UPDATE_CORE_FIELDS
    if action in _UPDATE_WRITE_ACTIONS:
        allowed_keys = (
            allowed_keys | _UPDATE_FACADE_CONTENT_FIELDS | _UPDATE_METADATA_FIELDS
        )
    unknown = set(operation) - allowed_keys
    if unknown:
        raise ValueError(
            f"unknown {action} operation fields: {', '.join(sorted(unknown))}"
        )
    result = {
        "action": action,
        "entry_path": _entry_path(operation.get("entry_path")),
    }
    if action == "remove":
        return result

    source_path = operation.get("source_path")
    data = operation.get("data")
    encoded_data = operation.get("data_base64")
    directory_value = operation.get("is_directory", False)
    if not isinstance(directory_value, bool):
        raise TypeError("is_directory must be a boolean")
    directory = directory_value
    supplied = (
        int(source_path is not None)
        + int(data is not None)
        + int(encoded_data is not None)
        + int(directory)
    )
    if supplied != 1:
        raise ValueError(
            "add/replace operations require exactly one of source_path, data, "
            "data_base64, or is_directory=True"
        )
    if source_path is not None:
        result["source_path"] = _secure_path(
            source_path,
            f"archive.{action} source",
        )
    elif data is not None:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("operation data must be bytes-like")
        raw = bytes(data)
        if len(raw) > MAX_READ_SIZE:
            raise ValueError(
                "inline archive data exceeds MAX_READ_SIZE; use source_path for streaming"
            )
        result["data_base64"] = base64.b64encode(raw).decode("ascii")
    elif encoded_data is not None:
        if not isinstance(encoded_data, str):
            raise TypeError("operation data_base64 must be a string")
        try:
            raw = base64.b64decode(encoded_data, validate=True)
        except Exception as exc:
            raise ValueError("operation data_base64 is invalid") from exc
        if len(raw) > MAX_READ_SIZE:
            raise ValueError(
                "inline archive data exceeds MAX_READ_SIZE; use source_path for streaming"
            )
        result["data_base64"] = encoded_data
    else:
        result["is_directory"] = True

    raw_compression = operation.get("compression", "preserve")
    if not isinstance(raw_compression, str):
        raise TypeError("compression must be a string")
    if raw_compression != raw_compression.strip():
        raise ValueError("compression must not contain surrounding whitespace")
    compression = raw_compression.lower()
    if compression not in _UPDATE_COMPRESSION_POLICIES:
        raise ValueError("compression must be 'preserve', 'stored', or 'deflate'")
    result["compression"] = compression
    mode = _optional_mode(operation.get("mode"))
    if mode is not None:
        result["mode"] = mode
    modified_at = _optional_modified_at(operation.get("modified_at"))
    if modified_at is not None:
        result["modified_at"] = modified_at
    return result


def _resolve_update_paths(path, destination_path, overwrite):
    archive_path = _secure_path(path, "archive.update source")
    destination = archive_path if destination_path is None else _secure_path(
        destination_path,
        "archive.update destination",
        write=True,
    )
    # Updating in place requires explicit write authorization for the archive,
    # in addition to the read authorization established above.
    if destination_path is None:
        destination = _secure_path(path, "archive.update destination", write=True)
    normalized_overwrite = _boolean(overwrite, "overwrite")
    return archive_path, destination, normalized_overwrite


def _invoke_prepared_update(
    archive_path,
    destination,
    updates_in_place,
    normalized_overwrite,
    normalized_operations,
    estimated_payload_bytes,
    *,
    operation_id,
    max_entries,
    max_entry_size,
    max_total_size,
    max_archive_size,
    max_compression_ratio,
):
    if not normalized_operations:
        raise ValueError("operations must contain at least one update")
    if estimated_payload_bytes > MAX_BRIDGE_PAYLOAD_BYTES:
        raise ArchiveError(
            "Archive update operations exceed the bridge payload budget.",
            code="invalid_input",
        )
    payload = _limits_payload(
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )
    payload.update(
        path=archive_path,
        destination_path=destination,
        overwrite=True if updates_in_place else normalized_overwrite,
        operations=normalized_operations,
        operation_id=_operation_payload(operation_id),
    )
    return _mapping_result(_invoke("update", payload), "archive.update")


def _commit_prepared_update(
    path,
    normalized_operations,
    estimated_payload_bytes,
    *,
    destination_path=None,
    overwrite=False,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    archive_path, destination, normalized_overwrite = _resolve_update_paths(
        path,
        destination_path,
        overwrite,
    )
    return _invoke_prepared_update(
        archive_path,
        destination,
        destination_path is None,
        normalized_overwrite,
        normalized_operations,
        estimated_payload_bytes,
        operation_id=operation_id,
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )


def update(
    path,
    operations,
    *,
    destination_path=None,
    overwrite=False,
    operation_id=None,
    max_entries=MAX_ENTRIES,
    max_entry_size=MAX_ENTRY_SIZE,
    max_total_size=MAX_TOTAL_SIZE,
    max_archive_size=MAX_ARCHIVE_SIZE,
    max_compression_ratio=MAX_COMPRESSION_RATIO,
):
    """Atomically apply a batch of entry-level changes to a ZIP container.

    When ``destination_path`` is omitted the original archive is replaced only
    after the staged result has been completely written and validated. Passing
    a destination creates a modified copy and follows the usual ``overwrite``
    rule. Unchanged entries retain their compressed bytes and ZIP metadata.
    """

    archive_path, destination, normalized_overwrite = _resolve_update_paths(
        path,
        destination_path,
        overwrite,
    )
    normalized_operations = []
    estimated_payload_bytes = 4_096
    try:
        iterator = iter(operations)
    except TypeError as exc:
        raise TypeError("operations must be an iterable of dictionaries") from exc
    for item in iterator:
        if len(normalized_operations) >= MAX_ENTRIES:
            raise ValueError(
                f"operations cannot contain more than {MAX_ENTRIES} updates"
            )
        normalized = _normalize_update_operation(item)
        encoded_operation = json.dumps(
            normalized,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8", errors="strict")
        estimated_payload_bytes += len(encoded_operation) + 1
        if estimated_payload_bytes > MAX_BRIDGE_PAYLOAD_BYTES:
            raise ArchiveError(
                "Archive update operations exceed the bridge payload budget.",
                code="invalid_input",
            )
        normalized_operations.append(normalized)
    return _invoke_prepared_update(
        archive_path,
        destination,
        destination_path is None,
        normalized_overwrite,
        normalized_operations,
        estimated_payload_bytes,
        operation_id=operation_id,
        max_entries=max_entries,
        max_entry_size=max_entry_size,
        max_total_size=max_total_size,
        max_archive_size=max_archive_size,
        max_compression_ratio=max_compression_ratio,
    )


class ArchiveTransaction:
    """Collect archive mutations and commit them through one native transaction."""

    def __init__(self, path, **options):
        self.path = path
        self.options = dict(options)
        self.operations = []
        self._operation_snapshots = []
        self._estimated_payload_bytes = 4_096
        self.result = None
        self._closed = False

    def _append(self, action, entry_path, **options):
        if self._closed:
            raise RuntimeError("archive transaction is already closed")
        if len(self.operations) >= MAX_ENTRIES:
            raise ValueError(
                f"archive transaction cannot contain more than {MAX_ENTRIES} updates"
            )
        operation = {"action": action, "entry_path": entry_path}
        operation.update(options)
        # Normalize immediately so invalid paths/sources fail at the call site,
        # not after a long sequence has been assembled.
        normalized = _normalize_update_operation(operation)
        encoded = json.dumps(
            normalized,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8", errors="strict")
        projected = self._estimated_payload_bytes + len(encoded) + 1
        if projected > MAX_BRIDGE_PAYLOAD_BYTES:
            raise ArchiveError(
                "Archive transaction exceeds the bridge payload budget.",
                code="invalid_input",
            )
        self._estimated_payload_bytes = projected
        self.operations.append(normalized)
        self._operation_snapshots.append(dict(normalized))
        return self

    def add(self, entry_path, *, source_path=None, data=None, is_directory=False,
            compression="preserve", mode=None, modified_at=None):
        return self._append(
            "add", entry_path, source_path=source_path, data=data,
            is_directory=is_directory, compression=compression, mode=mode,
            modified_at=modified_at,
        )

    def replace(self, entry_path, *, source_path=None, data=None, is_directory=False,
                compression="preserve", mode=None, modified_at=None):
        return self._append(
            "replace", entry_path, source_path=source_path, data=data,
            is_directory=is_directory, compression=compression, mode=mode,
            modified_at=modified_at,
        )

    def remove(self, entry_path):
        return self._append("remove", entry_path)

    def commit(self):
        if self._closed:
            if self.result is not None:
                return self.result
            raise RuntimeError("archive transaction was rolled back")
        operations_are_prepared = (
            len(self.operations) == len(self._operation_snapshots)
            and all(
                type(current) is dict and current == snapshot
                for current, snapshot in zip(
                    self.operations,
                    self._operation_snapshots,
                )
            )
        )
        if operations_are_prepared:
            self.result = _commit_prepared_update(
                self.path,
                self.operations,
                self._estimated_payload_bytes,
                **self.options,
            )
        else:
            # `operations` remains a compatibility-facing mutable list. If a
            # caller edits it directly, fall back to the public validator rather
            # than trusting the append-time normalized snapshots.
            self.result = update(self.path, self.operations, **self.options)
        self._closed = True
        return self.result

    def rollback(self):
        if self._closed:
            if self.result is not None:
                raise RuntimeError("committed archive transaction cannot be rolled back")
            return
        self.operations.clear()
        self._operation_snapshots.clear()
        self._estimated_payload_bytes = 4_096
        self._closed = True

    def __enter__(self):
        if self._closed:
            raise RuntimeError("archive transaction is already closed")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is None:
            if not self._closed:
                self.commit()
        else:
            if not self._closed:
                self.rollback()
        return False


def transaction(path, **options):
    """Create an :class:`ArchiveTransaction` for an atomic update batch."""

    return ArchiveTransaction(path, **options)


_UPDATE_OPTION_KEYS = frozenset({
    "destination_path", "overwrite", "operation_id", "max_entries",
    "max_entry_size", "max_total_size", "max_archive_size",
    "max_compression_ratio",
})


def _single_entry_update(action, path, entry_path, options):
    update_options = {
        key: options.pop(key)
        for key in tuple(options)
        if key in _UPDATE_OPTION_KEYS
    }
    return update(
        path,
        [{"action": action, "entry_path": entry_path, **options}],
        **update_options,
    )


def add(path, entry_path, **options):
    """Atomically add one entry; a convenience wrapper around :func:`update`."""

    return _single_entry_update("add", path, entry_path, options)


def replace(path, entry_path, **options):
    """Atomically replace one entry; a convenience wrapper around :func:`update`."""

    return _single_entry_update("replace", path, entry_path, options)


def remove(path, entry_path, **options):
    """Atomically remove one entry; a convenience wrapper around :func:`update`."""

    return update(path, [{"action": "remove", "entry_path": entry_path}], **options)


def cancel(operation_id):
    """Request cancellation of an operation using its caller-provided ID."""

    result = _mapping_result(
        _invoke("cancel", {"operation_id": _operation_payload(operation_id)}),
        "archive.cancel",
    )
    cancelled = result.get("cancelled")
    if not isinstance(cancelled, bool):
        raise ArchiveError(
            "Native archive.cancel returned invalid cancellation state.",
            code="decode_error",
        )
    return cancelled


def progress(operation_id):
    """Return a thread-safe native progress snapshot for an operation ID."""

    return _mapping_result(
        _invoke("progress", {"operation_id": _operation_payload(operation_id)}),
        "archive.progress",
    )
