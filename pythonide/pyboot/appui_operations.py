"""R3 AppUI errors, operation handles, cache policy, and resource budgets.

The public types in this module are shared by declarative AppUI views and by
native-module async facades.  Native operations remain owned by the current
MiniApp lease; an operation identifier is an opaque lookup key, never an
authority token.
"""

from __future__ import annotations

import ctypes
import json
import math
import threading
import time
import uuid
from dataclasses import dataclass


OPERATION_SCHEMA = "pythonide.operation.v1"
ERROR_SCHEMA = "pythonide.error.v1"

_TERMINAL_STATUSES = frozenset({
    "succeeded",
    "failed",
    "cancelled",
    "timed_out",
    "budget_exceeded",
})
_OPERATION_STATUSES = frozenset({"pending", "running"}) | _TERMINAL_STATUSES
_CACHE_MODES = frozenset({
    "http",
    "reload",
    "no_store",
    "cache_only",
    "immutable",
})
_MAX_ERROR_DETAILS_BYTES = 32 * 1024
_MAX_ERROR_MESSAGE_BYTES = 4 * 1024
_MAX_CACHE_IDENTITY_BYTES = 512
_MAX_CACHE_VERSION_BYTES = 256
_MAX_OPERATION_RESPONSE_BYTES = 1024 * 1024


def _bounded_text(value, label, *, maximum, allow_empty=False):
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    if not allow_empty and not value:
        raise ValueError(f"{label} must not be empty")
    if value != value.strip():
        raise ValueError(f"{label} must not contain surrounding whitespace")
    if "\x00" in value:
        raise ValueError(f"{label} must not contain NUL bytes")
    if len(value.encode("utf-8")) > maximum:
        raise ValueError(f"{label} is too large")
    return value


def _optional_seconds(value, label, *, maximum=365 * 24 * 60 * 60):
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"{label} must be a finite nonnegative number or None")
    number = float(value)
    if not math.isfinite(number) or number < 0 or number > maximum:
        raise ValueError(
            f"{label} must be between 0 and {maximum} seconds"
        )
    return number


def _optional_positive_seconds(value, label, *, maximum):
    number = _optional_seconds(value, label, maximum=maximum)
    if number is not None and number <= 0:
        raise ValueError(f"{label} must be greater than 0 seconds")
    return number


def _optional_positive_int(value, label, *, maximum):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer or None")
    if value <= 0 or value > maximum:
        raise ValueError(f"{label} must be between 1 and {maximum}")
    return int(value)


def _json_details(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError("AppUIError details must be a dict")
    if not all(isinstance(key, str) for key in value):
        raise TypeError("AppUIError detail keys must be strings")
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise TypeError("AppUIError details must be JSON-serializable") from exc
    if len(encoded) > _MAX_ERROR_DETAILS_BYTES:
        raise ValueError("AppUIError details are limited to 32 KiB")
    return dict(value)


class AppUIError(Exception):
    """Stable, structured error delivered by AppUI and native operations."""

    __slots__ = ("domain", "code", "message", "recoverable", "details")

    def __init__(
        self,
        domain,
        code,
        message,
        recoverable=False,
        details=None,
    ):
        self.domain = _bounded_text(
            domain, "AppUIError domain", maximum=128
        )
        self.code = _bounded_text(
            code, "AppUIError code", maximum=128
        )
        self.message = _bounded_text(
            message,
            "AppUIError message",
            maximum=_MAX_ERROR_MESSAGE_BYTES,
            allow_empty=True,
        )
        self.recoverable = bool(recoverable)
        self.details = _json_details(details)
        super().__init__(self.message)

    def to_dict(self):
        return {
            "$error": ERROR_SCHEMA,
            "domain": self.domain,
            "code": self.code,
            "message": self.message,
            "recoverable": self.recoverable,
            "details": dict(self.details),
        }

    @classmethod
    def from_payload(cls, payload):
        if isinstance(payload, cls):
            return payload
        if not isinstance(payload, dict):
            return cls(
                "appui.operation",
                "invalid_error_payload",
                "The native operation returned an invalid error payload.",
            )
        return cls(
            str(payload.get("domain") or "appui.operation"),
            str(payload.get("code") or "unknown"),
            str(payload.get("message") or "The AppUI operation failed."),
            bool(payload.get("recoverable", False)),
            payload.get("details") if isinstance(payload.get("details"), dict) else {},
        )

    def __repr__(self):
        return (
            f"AppUIError(domain={self.domain!r}, code={self.code!r}, "
            f"message={self.message!r}, recoverable={self.recoverable!r}, "
            f"details={self.details!r})"
        )


@dataclass(frozen=True)
class OperationResult:
    """One immutable terminal or in-progress operation snapshot."""

    status: str
    value: object = None
    error: object = None
    partial: bool = False

    def __post_init__(self):
        status = str(self.status).strip().lower().replace("-", "_")
        if status not in _OPERATION_STATUSES:
            raise ValueError(f"Unsupported operation status: {self.status!r}")
        error = self.error
        if error is not None and not isinstance(error, AppUIError):
            error = AppUIError.from_payload(error)
        if status in {"failed", "timed_out", "budget_exceeded"} and error is None:
            raise ValueError(f"OperationResult status={status!r} requires an error")
        if status == "succeeded" and error is not None:
            raise ValueError("Successful OperationResult cannot contain an error")
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "error", error)
        object.__setattr__(self, "partial", bool(self.partial))

    @property
    def done(self):
        return self.status in _TERMINAL_STATUSES

    @property
    def ok(self):
        return self.status == "succeeded"

    def unwrap(self):
        if self.ok:
            return self.value
        if self.error is not None:
            raise self.error
        raise AppUIError(
            "appui.operation",
            self.status,
            f"Operation ended with status {self.status}.",
        )

    def to_dict(self):
        payload = {
            "$operation": OPERATION_SCHEMA,
            "status": self.status,
            "value": self.value,
            "partial": self.partial,
        }
        if self.error is not None:
            payload["error"] = self.error.to_dict()
        return payload

    @classmethod
    def from_payload(cls, payload):
        if isinstance(payload, cls):
            return payload
        if not isinstance(payload, dict):
            return cls(
                "failed",
                error=AppUIError(
                    "appui.operation",
                    "invalid_result_payload",
                    "The native operation returned an invalid result payload.",
                ),
            )
        return cls(
            str(payload.get("status") or "failed"),
            value=payload.get("value"),
            error=(
                AppUIError.from_payload(payload["error"])
                if payload.get("error") is not None else None
            ),
            partial=bool(payload.get("partial", False)),
        )


@dataclass(frozen=True)
class CachePolicy:
    """Explicit AsyncImage cache freshness and offline behavior."""

    mode: str = "http"
    ttl: object = None
    stale_if_error: object = 24 * 60 * 60

    def __post_init__(self):
        aliases = {
            "default": "http",
            "network_only": "reload",
            "none": "no_store",
            "legacy": "immutable",
        }
        mode = str(self.mode).strip().lower().replace("-", "_")
        mode = aliases.get(mode, mode)
        if mode not in _CACHE_MODES:
            raise ValueError(
                "CachePolicy mode must be 'http', 'reload', 'no_store', "
                "'cache_only', or 'immutable'"
            )
        ttl = _optional_seconds(self.ttl, "CachePolicy ttl")
        stale = _optional_seconds(
            self.stale_if_error,
            "CachePolicy stale_if_error",
        )
        if mode in {"no_store", "cache_only", "immutable"} and ttl is not None:
            raise ValueError(f"CachePolicy mode={mode!r} does not accept ttl")
        if mode in {"no_store", "cache_only"} and stale not in (None, 0.0):
            raise ValueError(
                f"CachePolicy mode={mode!r} does not accept stale_if_error"
            )
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "ttl", ttl)
        object.__setattr__(self, "stale_if_error", stale)

    @classmethod
    def http(cls, ttl=None, stale_if_error=24 * 60 * 60):
        return cls("http", ttl=ttl, stale_if_error=stale_if_error)

    @classmethod
    def reload(cls, stale_if_error=0):
        return cls("reload", stale_if_error=stale_if_error)

    @classmethod
    def no_store(cls):
        return cls("no_store", stale_if_error=0)

    @classmethod
    def cache_only(cls):
        return cls("cache_only", stale_if_error=0)

    @classmethod
    def immutable(cls):
        return cls("immutable", stale_if_error=None)

    @classmethod
    def from_value(cls, value):
        if value is None:
            return cls.http()
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            if value.strip().lower().replace("-", "_") in {"no_store", "none"}:
                return cls.no_store()
            if value.strip().lower().replace("-", "_") == "cache_only":
                return cls.cache_only()
            if value.strip().lower().replace("-", "_") in {"immutable", "legacy"}:
                return cls.immutable()
            return cls(value)
        if isinstance(value, dict):
            unknown = set(value) - {"mode", "ttl", "stale_if_error"}
            if unknown:
                raise TypeError(
                    "Unknown CachePolicy fields: " + ", ".join(sorted(unknown))
                )
            return cls(**value)
        raise TypeError("cache_policy must be CachePolicy, string, mapping, or None")

    def to_dict(self):
        return {
            "mode": self.mode,
            "ttl": self.ttl,
            "stale_if_error": self.stale_if_error,
        }


@dataclass(frozen=True)
class ResourceBudget:
    """Per-operation limits that may tighten, never widen, host defaults."""

    max_bytes: object = None
    timeout_seconds: object = None
    max_concurrent: object = None

    def __post_init__(self):
        object.__setattr__(self, "max_bytes", _optional_positive_int(
            self.max_bytes,
            "ResourceBudget max_bytes",
            maximum=256 * 1024 * 1024,
        ))
        object.__setattr__(self, "timeout_seconds", _optional_positive_seconds(
            self.timeout_seconds,
            "ResourceBudget timeout_seconds",
            maximum=10 * 60,
        ))
        object.__setattr__(self, "max_concurrent", _optional_positive_int(
            self.max_concurrent,
            "ResourceBudget max_concurrent",
            maximum=64,
        ))

    def to_dict(self):
        return {
            "max_bytes": self.max_bytes,
            "timeout_seconds": self.timeout_seconds,
            "max_concurrent": self.max_concurrent,
        }

    @classmethod
    def from_value(cls, value):
        if value is None:
            return cls()
        if isinstance(value, cls):
            return value
        if isinstance(value, dict):
            unknown = set(value) - {
                "max_bytes", "timeout_seconds", "max_concurrent"
            }
            if unknown:
                raise TypeError(
                    "Unknown ResourceBudget fields: "
                    + ", ".join(sorted(unknown))
                )
            return cls(**value)
        raise TypeError("budget must be ResourceBudget, mapping, or None")


def _native_operation_command(payload):
    """Execute one bounded JSON command through the native R3 broker."""
    from appui_impl_core import _init_lib

    library = _init_lib()
    function = getattr(library, "appui_operation_command", None) if library else None
    free = getattr(library, "bridge_free_cstring", None) if library else None
    if function is None or free is None:
        raise AppUIError(
            "appui.bridge",
            "native_bridge_unavailable",
            "The native AppUI operation bridge is unavailable.",
            recoverable=True,
        )
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(encoded) > 64 * 1024:
        raise AppUIError(
            "appui.operation",
            "command_too_large",
            "The AppUI operation command exceeds 64 KiB.",
        )
    function.argtypes = [ctypes.c_char_p]
    function.restype = ctypes.c_void_p
    free.argtypes = [ctypes.c_void_p]
    free.restype = None
    pointer = function(encoded)
    if not pointer:
        raise AppUIError(
            "appui.bridge",
            "empty_native_response",
            "The native AppUI operation bridge returned no response.",
            recoverable=True,
        )
    try:
        raw = ctypes.string_at(pointer)
        if len(raw) > _MAX_OPERATION_RESPONSE_BYTES:
            raise AppUIError(
                "appui.bridge",
                "native_response_too_large",
                "The native AppUI operation response exceeds 1 MiB.",
            )
        response = json.loads(raw.decode("utf-8", errors="strict"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise AppUIError(
            "appui.bridge",
            "invalid_native_response",
            "The native AppUI operation bridge returned invalid JSON.",
        ) from exc
    finally:
        free(pointer)
    if not isinstance(response, dict):
        raise AppUIError(
            "appui.bridge",
            "invalid_native_response",
            "The native AppUI operation response must be an object.",
        )
    return response


class OperationHandle:
    """Cancellation and terminal-result handle for one owner-scoped task."""

    def __init__(self, operation_id=None, *, cancel=None, scope="session"):
        self.id = _bounded_text(
            operation_id or uuid.uuid4().hex,
            "OperationHandle id",
            maximum=128,
        )
        self._native = operation_id is not None and cancel is None
        self._cancel_callback = cancel
        self._condition = threading.Condition(threading.RLock())
        self._snapshot = OperationResult("pending")
        self._lease = None
        self._register_session_ownership(scope)

    def _register_session_ownership(self, scope):
        try:
            from appui_impl_core import _register_session_resource

            self._lease = _register_session_resource(
                "operation",
                lambda: self.cancel(reason="session_cancelled"),
                label=self.id,
                scope=scope,
            )
        except (ImportError, RuntimeError):
            self._lease = None

    @classmethod
    def _from_native_response(cls, response):
        operation_id = response.get("operation_id")
        if not isinstance(operation_id, str) or not operation_id:
            result = OperationResult.from_payload(response)
            result.unwrap()
            raise AppUIError(
                "appui.operation",
                "missing_operation_id",
                "The native operation did not return an identifier.",
            )
        handle = cls(operation_id)
        handle._adopt_payload(response)
        return handle

    def status(self):
        if self._native:
            self._refresh("status")
        with self._condition:
            return self._snapshot.status

    def snapshot(self, refresh=True):
        """Return the latest immutable result without consuming it.

        Native handles refresh by default.  Local module adapters use the same
        method for running partial results, so callers never need to inspect
        private fields or distinguish the transport used by an operation.
        """
        if self._native and refresh:
            self._refresh("status")
        with self._condition:
            return self._snapshot

    def done(self):
        return self.status() in _TERMINAL_STATUSES

    def cancel(self, reason="explicit_cancel"):
        with self._condition:
            if self._snapshot.done:
                return False
        if self._native:
            response = _native_operation_command({
                "action": "cancel",
                "operation_id": self.id,
                "reason": str(reason),
            })
            self._adopt_payload(response)
            return self._snapshot.status == "cancelled"
        callback = self._cancel_callback
        if callable(callback):
            callback()
        self._finish(OperationResult(
            "cancelled",
            error=AppUIError(
                "appui.operation",
                "cancelled",
                "The operation was cancelled.",
                recoverable=True,
                details={"reason": str(reason)},
            ),
        ))
        return True

    def result(self, timeout=None):
        deadline = None
        if timeout is not None:
            timeout = _optional_seconds(timeout, "OperationHandle result timeout", maximum=24 * 60 * 60)
            deadline = time.monotonic() + timeout
        while True:
            if self._native:
                self._refresh("status")
                with self._condition:
                    terminal = self._snapshot.done
                if terminal:
                    self._refresh("take")
            with self._condition:
                if self._snapshot.done:
                    return self._snapshot
                remaining = (
                    None if deadline is None else deadline - time.monotonic()
                )
                if remaining is not None and remaining <= 0:
                    raise AppUIError(
                        "appui.operation",
                        "wait_timeout",
                        "Timed out while waiting for the operation result.",
                        recoverable=True,
                    )
                self._condition.wait(
                    0.025 if remaining is None else min(0.025, remaining)
                )

    def _refresh(self, action):
        response = _native_operation_command({
            "action": action,
            "operation_id": self.id,
        })
        self._adopt_payload(response)

    def _adopt_payload(self, payload):
        result = OperationResult.from_payload(payload)
        with self._condition:
            self._snapshot = result
            self._condition.notify_all()
        if result.done and self._lease is not None:
            self._lease.release()
            self._lease = None
        return result

    def _finish(self, result):
        result = OperationResult.from_payload(result)
        if not result.done:
            raise ValueError("OperationHandle can finish only with a terminal result")
        with self._condition:
            if self._snapshot.done:
                return False
            self._snapshot = result
            self._condition.notify_all()
        if self._lease is not None:
            self._lease.release()
            self._lease = None
        return True

    def _update(self, result):
        """Adopt a non-terminal running snapshot for trusted runtime adapters."""
        result = OperationResult.from_payload(result)
        if result.done or result.status not in {"pending", "running"}:
            raise ValueError("OperationHandle update requires a pending/running result")
        with self._condition:
            if self._snapshot.done:
                return False
            self._snapshot = result
            self._condition.notify_all()
        return True


def _validate_cache_identity(value, label, maximum):
    return _bounded_text(value, label, maximum=maximum)


class _ImageCacheController:
    """Owner-scoped AsyncImage cache management facade."""

    @staticmethod
    def _submit(command, arguments):
        return OperationHandle._from_native_response(_native_operation_command({
            "action": "submit",
            "command": command,
            "arguments": arguments,
        }))

    def remove_async(self, key, *, version=None):
        key = _validate_cache_identity(
            key, "image cache key", _MAX_CACHE_IDENTITY_BYTES
        )
        if version is not None:
            version = _validate_cache_identity(
                version, "image cache version", _MAX_CACHE_VERSION_BYTES
            )
        return self._submit("image_cache.remove", {
            "key": key,
            "version": version,
        })

    def remove(self, key, *, version=None, timeout=10):
        value = self.remove_async(key, version=version).result(timeout).unwrap()
        return int((value or {}).get("removed", 0))

    def clear_async(self, scope="miniapp"):
        scope = str(scope).strip().lower().replace("-", "_")
        if scope not in {"miniapp", "session"}:
            raise ValueError("image_cache.clear scope must be 'miniapp' or 'session'")
        return self._submit("image_cache.clear", {"scope": scope})

    def clear(self, scope="miniapp", *, timeout=10):
        value = self.clear_async(scope).result(timeout).unwrap()
        return int((value or {}).get("removed", 0))

    def trim_async(self, max_bytes=None):
        if max_bytes is not None:
            max_bytes = _optional_positive_int(
                max_bytes,
                "image_cache.trim max_bytes",
                maximum=256 * 1024 * 1024,
            )
        return self._submit("image_cache.trim", {"max_bytes": max_bytes})

    def trim(self, max_bytes=None, *, timeout=10):
        return self.trim_async(max_bytes).result(timeout).unwrap()

    def stats_async(self):
        return self._submit("image_cache.stats", {})

    def stats(self, *, timeout=10):
        return self.stats_async().result(timeout).unwrap()


class _ResourceBudgetController:
    """Read-only native budget limits and current owner usage."""

    def stats_async(self):
        return _ImageCacheController._submit("resource_budget.stats", {})

    def stats(self, *, timeout=10):
        return self.stats_async().result(timeout).unwrap()


image_cache = _ImageCacheController()
resource_budget = _ResourceBudgetController()


__all__ = [
    "AppUIError",
    "OperationResult",
    "OperationHandle",
    "CachePolicy",
    "ResourceBudget",
    "image_cache",
    "resource_budget",
]
