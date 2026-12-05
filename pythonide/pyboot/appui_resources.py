"""Typed AppUI file, media, and sharing resource contracts.

The public objects in this module are deliberately small immutable value
objects.  They never grant authority by themselves: every conversion to the
AppUI wire format or to a legacy bridge string revalidates the current
MiniApp capability profile.  Native renderers repeat the same check against
the immutable run lease.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse


RESOURCE_SCHEMA = "pythonide.resource.v1"
_FILE_ACCESS = frozenset({"read", "write", "read_write"})
_RESOURCE_SCOPES = frozenset({"session"})
_MEDIA_KINDS = frozenset({"remote", "file", "asset", "data"})
_SHARE_KINDS = frozenset({"text", "url", "file"})
_MAX_INLINE_DATA_BYTES = 8 * 1024 * 1024
_MAX_HEADER_COUNT = 64
_MAX_HEADER_BYTES = 32 * 1024


def _stable_identity(payload):
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _text(value, label, *, allow_empty=False):
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    if not allow_empty and not value:
        raise ValueError(f"{label} must not be empty")
    if "\x00" in value:
        raise ValueError(f"{label} must not contain NUL bytes")
    return value


def _normalized_header_pairs(pairs):
    result = []
    seen = set()
    byte_count = 0
    for raw_name, raw_value in pairs:
        name = _text(raw_name, "HTTP header name").strip()
        value = _text(raw_value, f"HTTP header {name!r} value", allow_empty=True)
        if not name or any(character.isspace() for character in name):
            raise ValueError("HTTP header names must be non-empty tokens")
        if any(character in name for character in "():<>@,;\\\"/[]?={}"):
            raise ValueError(f"Invalid HTTP header name: {name!r}")
        if "\r" in value or "\n" in value:
            raise ValueError("HTTP header values must not contain line breaks")
        if any(
            (ord(character) < 0x20 and character != "\t")
            or ord(character) == 0x7F
            for character in value
        ):
            raise ValueError("HTTP header values must not contain control bytes")
        key = name.lower()
        if key in seen:
            raise ValueError(f"Duplicate HTTP header name: {name!r}")
        seen.add(key)
        byte_count += len(name.encode("utf-8")) + len(value.encode("utf-8"))
        if len(result) >= _MAX_HEADER_COUNT:
            raise ValueError("MediaSource.remote supports at most 64 headers")
        if byte_count > _MAX_HEADER_BYTES:
            raise ValueError("MediaSource.remote headers are limited to 32 KiB")
        result.append((name, value))
    return tuple(sorted(result, key=lambda item: item[0].lower()))


def _normalized_headers(headers):
    if headers is None:
        return ()
    if not hasattr(headers, "items"):
        raise TypeError("MediaSource.remote headers must be a mapping")
    return _normalized_header_pairs(headers.items())


def _validated_http_url(value, label):
    raw = _text(value, label)
    if raw != raw.strip() or any(character.isspace() for character in raw):
        raise ValueError(f"{label} must not contain whitespace")
    try:
        parsed = urlparse(raw)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(f"{label} is malformed") from exc
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError(f"{label} requires an absolute HTTP or HTTPS URL")
    return raw


def _access_allows(declared, required):
    if required == "read":
        return declared in {"read", "read_write"}
    if required == "write":
        return declared in {"write", "read_write"}
    raise ValueError(f"Unsupported required file access: {required!r}")


@dataclass(frozen=True)
class FileResource:
    """A file reference whose authority is rechecked for the current run.

    ``scope='session'`` means the object can be consumed only while the
    creating MiniApp run is current.  It is a descriptor, not a persistent
    security-scoped bookmark and not a transferable permission token.
    """

    path: str
    access: str = "read"
    scope: str = "session"

    def __post_init__(self):
        try:
            path = os.fspath(self.path)
        except TypeError as exc:
            raise TypeError("FileResource path must be path-like") from exc
        if not isinstance(path, str):
            raise TypeError("FileResource path must resolve to a string")
        _text(path, "FileResource path")
        access = str(self.access).strip().lower().replace("-", "_")
        scope = str(self.scope).strip().lower().replace("-", "_")
        if access not in _FILE_ACCESS:
            raise ValueError(
                "FileResource access must be 'read', 'write', or 'read_write'"
            )
        if scope not in _RESOURCE_SCOPES:
            raise ValueError("FileResource currently supports only scope='session'")
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "access", access)
        object.__setattr__(self, "scope", scope)

    def __fspath__(self):
        return self.path

    def __str__(self):
        return self.path


@dataclass(frozen=True)
class MediaSource:
    """Typed media input created with ``remote``, ``file``, ``asset`` or ``data``."""

    kind: str
    value: object
    headers: tuple = ()

    def __post_init__(self):
        if self.kind not in _MEDIA_KINDS:
            raise ValueError(f"Unsupported MediaSource kind: {self.kind!r}")
        if self.kind == "remote":
            value = _validated_http_url(self.value, "MediaSource remote URL")
            if isinstance(self.headers, tuple):
                headers = _normalized_header_pairs(self.headers)
            else:
                headers = _normalized_headers(self.headers)
        else:
            if self.headers not in ((), None):
                raise ValueError("Only MediaSource.remote accepts HTTP headers")
            headers = ()
            if self.kind == "file":
                value = (
                    self.value
                    if isinstance(self.value, FileResource)
                    else FileResource(self.value)
                )
            elif self.kind == "asset":
                value = _text(self.value, "MediaSource asset name")
                if value != value.strip() or "/" in value or "\\" in value:
                    raise ValueError(
                        "MediaSource asset names must be simple bundle asset names"
                    )
            else:
                if not isinstance(self.value, (bytes, bytearray, memoryview)):
                    raise TypeError("MediaSource.data requires a bytes-like value")
                value = bytes(self.value)
                if len(value) > _MAX_INLINE_DATA_BYTES:
                    raise ValueError("MediaSource.data is limited to 8 MiB")
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "headers", headers)

    @classmethod
    def remote(cls, url, headers=None):
        return cls(
            "remote",
            _validated_http_url(url, "MediaSource remote URL"),
            _normalized_headers(headers),
        )

    @classmethod
    def file(cls, file_resource):
        if not isinstance(file_resource, FileResource):
            file_resource = FileResource(file_resource)
        return cls("file", file_resource)

    @classmethod
    def asset(cls, name):
        name = _text(name, "MediaSource asset name")
        if name != name.strip() or "/" in name or "\\" in name:
            raise ValueError("MediaSource asset names must be simple bundle asset names")
        return cls("asset", name)

    @classmethod
    def data(cls, data):
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("MediaSource.data requires a bytes-like value")
        value = bytes(data)
        if len(value) > _MAX_INLINE_DATA_BYTES:
            raise ValueError("MediaSource.data is limited to 8 MiB")
        return cls("data", value)

    def __str__(self):
        if self.kind == "remote":
            return self.value
        if self.kind == "file":
            return str(self.value)
        if self.kind == "asset":
            return self.value
        raise TypeError("Inline MediaSource.data has no legacy string representation")

    def __fspath__(self):
        if self.kind != "file":
            raise TypeError("Only MediaSource.file is path-like")
        return os.fspath(self.value)


@dataclass(frozen=True)
class ShareItem:
    """Typed item for ``ShareLink`` created with ``text``, ``url`` or ``file``."""

    kind: str
    value: object

    def __post_init__(self):
        if self.kind not in _SHARE_KINDS:
            raise ValueError(f"Unsupported ShareItem kind: {self.kind!r}")
        if self.kind == "text":
            value = _text(self.value, "ShareItem text", allow_empty=True)
        elif self.kind == "url":
            value = _validated_http_url(self.value, "ShareItem URL")
        else:
            value = (
                self.value
                if isinstance(self.value, FileResource)
                else FileResource(self.value)
            )
        object.__setattr__(self, "value", value)

    @classmethod
    def text(cls, value):
        return cls("text", _text(value, "ShareItem text", allow_empty=True))

    @classmethod
    def url(cls, url):
        return cls("url", _validated_http_url(url, "ShareItem URL"))

    @classmethod
    def file(cls, file_resource):
        if not isinstance(file_resource, FileResource):
            file_resource = FileResource(file_resource)
        return cls("file", file_resource)


def resolve_file_resource(
    value,
    *,
    operation,
    access="read",
    must_exist=False,
    allow_directory=False,
):
    """Return a current-run-authorized canonical path for a typed or legacy value."""
    from miniapp_security import require_file_path

    resource = value if isinstance(value, FileResource) else FileResource(
        value,
        access=access,
    )
    if not _access_allows(resource.access, access):
        raise PermissionError(
            f"FileResource access={resource.access!r} does not grant {access!r}"
        )
    path = require_file_path(
        resource.path,
        operation=operation,
        write=(access == "write"),
        allow_root_directory=allow_directory,
    )
    if must_exist:
        if allow_directory:
            exists = os.path.exists(path)
        else:
            exists = os.path.isfile(path) and not os.path.islink(path)
        if not exists:
            raise ValueError(f"FileResource for {operation} is not an existing regular file")
    return path


def file_resource_payload(value, *, operation, access="read", must_exist=False):
    resource = value if isinstance(value, FileResource) else FileResource(
        value,
        access=access,
    )
    path = resolve_file_resource(
        resource,
        operation=operation,
        access=access,
        must_exist=must_exist,
    )
    body = {
        "$resource": RESOURCE_SCHEMA,
        "type": "file",
        "path": path,
        "access": resource.access,
        "scope": resource.scope,
    }
    body["identity"] = _stable_identity(body)
    return body


def _remote_payload(source, operation):
    from miniapp_security import require_network_url

    raw = _validated_http_url(source.value, "MediaSource remote URL")
    require_network_url(raw, operation=operation)
    return {
        "$resource": RESOURCE_SCHEMA,
        "type": "media_source",
        "kind": "remote",
        "scope": "session",
        "url": raw,
        "headers": dict(source.headers),
    }


def media_source_payload(
    value,
    *,
    operation,
    relative_is_file=False,
    asset_names_allowed=False,
    require_media=False,
):
    """Normalize a typed or legacy media source into one R2 wire envelope."""
    from miniapp_security import require

    if require_media:
        require("media", operation=operation)
    source = value if isinstance(value, MediaSource) else _legacy_media_source(
        value,
        relative_is_file=relative_is_file,
        asset_names_allowed=asset_names_allowed,
    )
    if source.kind == "remote":
        body = _remote_payload(source, operation)
    elif source.kind == "file":
        body = {
            "$resource": RESOURCE_SCHEMA,
            "type": "media_source",
            "kind": "file",
            "scope": "session",
            "file": file_resource_payload(
                source.value,
                operation=operation,
                access="read",
                must_exist=True,
            ),
        }
    elif source.kind == "asset":
        if not asset_names_allowed:
            raise ValueError(f"Bundle assets are not supported for {operation}")
        body = {
            "$resource": RESOURCE_SCHEMA,
            "type": "media_source",
            "kind": "asset",
            "scope": "session",
            "name": source.value,
        }
    else:
        body = {
            "$resource": RESOURCE_SCHEMA,
            "type": "media_source",
            "kind": "data",
            "scope": "session",
            "data_base64": base64.b64encode(source.value).decode("ascii"),
            "byte_count": len(source.value),
        }
    identity_body = dict(body)
    if "file" in identity_body:
        identity_body["file"] = dict(identity_body["file"])
        identity_body["file"].pop("identity", None)
    body["identity"] = _stable_identity(identity_body)
    return body


def media_source_legacy_value(
    value,
    *,
    operation,
    relative_is_file=False,
    asset_names_allowed=False,
    require_media=False,
    allow_headers=False,
    allow_data=False,
):
    """Return the compatibility string while enforcing the typed contract."""
    source = value if isinstance(value, MediaSource) else _legacy_media_source(
        value,
        relative_is_file=relative_is_file,
        asset_names_allowed=asset_names_allowed,
    )
    payload = media_source_payload(
        source,
        operation=operation,
        relative_is_file=relative_is_file,
        asset_names_allowed=asset_names_allowed,
        require_media=require_media,
    )
    if source.kind == "remote":
        if source.headers and not allow_headers:
            raise ValueError(
                f"Custom MediaSource headers are not supported by {operation}"
            )
        return payload["url"]
    if source.kind == "file":
        return Path(payload["file"]["path"]).as_uri()
    if source.kind == "asset":
        return payload["name"]
    if not allow_data:
        raise ValueError(f"Inline MediaSource.data is not supported by {operation}")
    return "data:application/octet-stream;base64," + payload["data_base64"]


def media_source_wire_values(
    value,
    *,
    operation,
    relative_is_file=False,
    asset_names_allowed=False,
    require_media=False,
):
    """Return ``(legacy_string, typed_payload)`` for an AppUI view node.

    The legacy value keeps old native hosts operational. Inline data has no
    safe legacy spelling, so its compatibility value is the empty string and
    current hosts consume the structured payload.
    """
    source = value if isinstance(value, MediaSource) else _legacy_media_source(
        value,
        relative_is_file=relative_is_file,
        asset_names_allowed=asset_names_allowed,
    )
    payload = media_source_payload(
        source,
        operation=operation,
        relative_is_file=relative_is_file,
        asset_names_allowed=asset_names_allowed,
        require_media=require_media,
    )
    if source.kind == "remote":
        legacy = payload["url"]
    elif source.kind == "file":
        legacy = Path(payload["file"]["path"]).as_uri()
    elif source.kind == "asset":
        legacy = payload["name"]
    else:
        legacy = ""
    return legacy, payload


def share_item_payload(value, *, operation):
    item = value if isinstance(value, ShareItem) else ShareItem.text(str(value))
    if item.kind == "text":
        body = {
            "$resource": RESOURCE_SCHEMA,
            "type": "share_item",
            "kind": "text",
            "scope": "session",
            "value": item.value,
        }
    elif item.kind == "url":
        body = {
            "$resource": RESOURCE_SCHEMA,
            "type": "share_item",
            "kind": "url",
            "scope": "session",
            "url": item.value,
        }
    else:
        body = {
            "$resource": RESOURCE_SCHEMA,
            "type": "share_item",
            "kind": "file",
            "scope": "session",
            "file": file_resource_payload(
                item.value,
                operation=operation,
                access="read",
                must_exist=True,
            ),
        }
    identity_body = dict(body)
    if "file" in identity_body:
        identity_body["file"] = dict(identity_body["file"])
        identity_body["file"].pop("identity", None)
    body["identity"] = _stable_identity(identity_body)
    return body


def _legacy_media_source(value, *, relative_is_file, asset_names_allowed):
    raw = str(value or "")
    if not raw:
        raise ValueError("Media source must not be empty")
    if raw != raw.strip():
        raise ValueError("Media source must not contain surrounding whitespace")
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme in {"http", "https"}:
        return MediaSource.remote(raw)
    if scheme == "file":
        if parsed.hostname not in (None, "", "localhost"):
            raise ValueError("Media file URLs cannot name a remote host")
        path = unquote(parsed.path)
        if not path.startswith("/"):
            raise ValueError("Media file URLs must contain an absolute path")
        return MediaSource.file(FileResource(path))
    if scheme:
        raise ValueError("Media source must use https://, file://, or a local path")
    if os.path.isabs(raw) or relative_is_file:
        return MediaSource.file(FileResource(raw))
    if asset_names_allowed:
        return MediaSource.asset(raw)
    raise ValueError("Media source must be a URL or local file path")


__all__ = [
    "FileResource",
    "MediaSource",
    "ShareItem",
]
