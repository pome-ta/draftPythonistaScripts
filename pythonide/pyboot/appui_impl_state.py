"""State and reactivity internals for appui."""

from __future__ import annotations

import json
import os
import inspect
import ast
import copy
import functools
import threading
import weakref
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import appui_diagnostics as _diagnostics
import appui_events as _events
import miniapp_execution_context as _miniapp_execution_context
from appui_operations import AppUIError
from appui_contract_values import normalize_finite_number, normalize_sequence
from appui_dependencies import (
    dynamic,
    push_state_change,
    record_state_read,
    state_change_requires_rebuild,
)

_STATE_STORAGE = None
_SECURE_STATE_STORAGE = None
_PERSIST_SENTINEL = object()
_PERSISTENT_STATES = weakref.WeakSet()
_PERSISTENT_STATES_LOCK = threading.RLock()
_PERSIST_TEARDOWN_REGISTERED = False
_DEFAULT_PERSIST_KEY = "__appui_state__:default"
_DEFAULT_PERSIST_DELAY = 0.3
_SECURE_STATE_SERVICE = "pythonide.appui.secure-state.v1"
_BINDING_OWNER_LOCK = threading.Lock()
_NEXT_BINDING_OWNER_ID = 1
_DECLARATION_IDENTITY_CACHE = {}
_PERSIST_IDENTITY_LOCK = threading.RLock()
_PERSIST_IDENTITY_LEASES = {}
_REACTIVE_STATES = weakref.WeakSet()
_REACTIVE_STATES_LOCK = threading.RLock()


def _allocate_binding_owner_id():
    global _NEXT_BINDING_OWNER_ID
    with _BINDING_OWNER_LOCK:
        value = _NEXT_BINDING_OWNER_ID
        _NEXT_BINDING_OWNER_ID += 1
        return value


def _source_relative_path(filename):
    normalized = os.path.realpath(filename)
    marker = f"{os.sep}Root{os.sep}"
    if marker in normalized:
        return normalized.split(marker, 1)[1]
    for environment_key in (
        "PYTHONIDE_MINIAPP_SOURCE_DIR",
        "PYTHONIDE_MINIAPP_DIR",
    ):
        root = os.path.realpath(
            _miniapp_execution_context.get(environment_key, "")
        )
        if root and normalized.startswith(root.rstrip(os.sep) + os.sep):
            return os.path.relpath(normalized, root)
    return os.path.basename(normalized)


def _assignment_identity(filename, lineno):
    cache_key = (filename, os.path.getmtime(filename))
    assignments = _DECLARATION_IDENTITY_CACHE.get(cache_key)
    if assignments is None:
        assignments = []
        try:
            with open(filename, 'r', encoding='utf-8') as source_file:
                tree = ast.parse(source_file.read(), filename)
            for node in ast.walk(tree):
                value = None
                targets = []
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    value = node.value
                    targets = (
                        list(node.targets)
                        if isinstance(node, ast.Assign) else [node.target]
                    )
                if value is None:
                    continue
                start = getattr(value, 'lineno', -1)
                end = getattr(value, 'end_lineno', start)
                if start <= lineno <= end:
                    target = ','.join(ast.unparse(item) for item in targets)
                    assignments.append((start, end, target))
        except Exception:
            assignments = []
        _DECLARATION_IDENTITY_CACHE.clear()
        _DECLARATION_IDENTITY_CACHE[cache_key] = assignments
    matches = [item for item in assignments if item[0] <= lineno <= item[1]]
    if not matches:
        return None
    return min(matches, key=lambda item: item[1] - item[0])[2]


def _default_persist_identity():
    try:
        here = os.path.realpath(__file__)
        for frame in inspect.stack()[2:]:
            filename = os.path.realpath(frame.filename)
            if filename == here:
                continue
            base = os.path.splitext(os.path.basename(filename))[0] or "state"
            relative = _source_relative_path(filename).replace(os.sep, '/')
            declaration = _assignment_identity(filename, frame.lineno)
            declaration = declaration or frame.function or 'module'
            stable = f"__appui_state__:{relative}:{declaration}"
            legacy = f"__appui_state__:{base}:{frame.lineno}"
            return stable, legacy
    except Exception:
        pass
    return _DEFAULT_PERSIST_KEY, None


def _reserve_persist_identity(state, base_key, legacy_key):
    """Lease a deterministic implicit persistence key to one live State.

    A factory can create several State objects from the same source location.
    The old source-only key made those instances overwrite each other.  The
    first live instance keeps the historical key and later instances receive
    stable construction-order suffixes. Explicit ``persist_key`` values never
    pass through this allocator.
    """
    base_key = str(base_key)
    with _PERSIST_IDENTITY_LOCK:
        leases = _PERSIST_IDENTITY_LEASES.setdefault(base_key, {})
        stale = [ordinal for ordinal, ref in leases.items() if ref() is None]
        for ordinal in stale:
            leases.pop(ordinal, None)
        ordinal = 0
        while ordinal in leases:
            ordinal += 1
        leases[ordinal] = weakref.ref(state)
    if ordinal:
        _diagnostics.record(
            "state.persistence.implicit_identity_disambiguated",
            persist_key=base_key,
            instance=ordinal + 1,
        )
    key = base_key if ordinal == 0 else f"{base_key}:instance:{ordinal + 1}"
    # The legacy line-number key was intrinsically ambiguous. Only the first
    # instance may consume it; cloning it into every factory result corrupts
    # independent state identities.
    legacy = legacy_key if ordinal == 0 else None
    return key, legacy, base_key, ordinal


def _release_persist_identity(state):
    base_key = getattr(state, "_persist_identity_base", None)
    ordinal = getattr(state, "_persist_identity_ordinal", None)
    if base_key is None or ordinal is None:
        return
    with _PERSIST_IDENTITY_LOCK:
        leases = _PERSIST_IDENTITY_LEASES.get(base_key)
        if not leases:
            return
        ref = leases.get(ordinal)
        if ref is not None and ref() is state:
            leases.pop(ordinal, None)
        if not leases:
            _PERSIST_IDENTITY_LEASES.pop(base_key, None)


def _adopt_persist_identity(old_state, new_state):
    """Transfer an implicit persistence lease during transactional reload."""
    if (
        not getattr(old_state, "_persist_enabled", False)
        or not getattr(new_state, "_persist_enabled", False)
    ):
        return False
    base_key = getattr(old_state, "_persist_identity_base", None)
    ordinal = getattr(old_state, "_persist_identity_ordinal", None)
    if base_key is None or ordinal is None:
        return False
    old_lock = getattr(old_state, "_persist_lock", None)
    new_lock = getattr(new_state, "_persist_lock", None)
    if old_lock is None or new_lock is None:
        return False
    first_lock, second_lock = (
        (old_lock, new_lock)
        if id(old_lock) <= id(new_lock)
        else (new_lock, old_lock)
    )
    with first_lock:
        with second_lock:
            for state in (old_state, new_state):
                timer = getattr(state, "_persist_timer", None)
                if timer is not None:
                    timer.cancel()
                object.__setattr__(state, "_persist_timer", None)
                object.__setattr__(
                    state,
                    "_persist_epoch",
                    int(getattr(state, "_persist_epoch", 0)) + 1,
                )
            should_persist = bool(
                getattr(old_state, "_persist_dirty", False)
                or getattr(new_state, "_persist_dirty", False)
            )
            object.__setattr__(old_state, "_persist_dirty", False)
            object.__setattr__(old_state, "_persist_enabled", False)
            object.__setattr__(new_state, "_persist_dirty", should_persist)
    _release_persist_identity(new_state)
    with _PERSIST_IDENTITY_LOCK:
        leases = _PERSIST_IDENTITY_LEASES.setdefault(base_key, {})
        leases[ordinal] = weakref.ref(new_state)
    object.__setattr__(new_state, "_persist_identity_base", base_key)
    object.__setattr__(new_state, "_persist_identity_ordinal", ordinal)
    object.__setattr__(new_state, "_persist_key", old_state._persist_key)
    object.__setattr__(
        new_state,
        "_persist_legacy_key",
        getattr(old_state, "_persist_legacy_key", None),
    )
    object.__setattr__(old_state, "_persist_identity_base", None)
    object.__setattr__(old_state, "_persist_identity_ordinal", None)
    if should_persist:
        new_state._schedule_persist(None)
    return True


def _get_state_storage():
    if _STATE_STORAGE is not None:
        return _STATE_STORAGE
    try:
        import storage as _storage
        return _storage
    except Exception:
        return None


def _get_secure_state_storage():
    """Return the Keychain-compatible backend used by SecureState.

    The indirection keeps the public type testable without weakening the
    existing native capability and MiniApp namespace checks in ``keychain``.
    """
    if _SECURE_STATE_STORAGE is not None:
        return _SECURE_STATE_STORAGE
    try:
        import keychain as _keychain
        return _keychain
    except Exception:
        return None


def _normalize_state_schema_version(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise TypeError("schema_version must be a non-empty string, integer, or None")
    if isinstance(value, str):
        value = value.strip()
        if not value:
            raise ValueError("schema_version must not be empty")
    return value


def _invoke_state_migrator(migrate, values, from_version, to_version):
    """Invoke one explicit state migrator and validate its atomic result."""
    if not callable(migrate):
        raise TypeError("migrate must be callable")
    migrated = migrate(
        _detached_state_value(dict(values)),
        from_version,
        to_version,
    )
    if not isinstance(migrated, Mapping):
        raise TypeError("PersistentState migrate() must return a mapping")
    migrated = _detached_state_value(dict(migrated))
    converted = _plain_json_value(migrated)
    if converted is _PERSIST_SENTINEL or not isinstance(converted, dict):
        raise TypeError("PersistentState migrate() returned non-JSON state")
    json.dumps(converted, ensure_ascii=False)
    return converted


def _state_persistence_default_enabled(storage_module=None):
    value = os.environ.get("APPUI_STATE_PERSISTENCE", "")
    if value.lower() in {"1", "true", "yes", "on"}:
        return True
    if value.lower() in {"0", "false", "no", "off"}:
        return False
    storage_module = storage_module or _get_state_storage()
    try:
        return bool(storage_module and storage_module._active_namespace_prefix())
    except Exception:
        return False


def _register_persistent_state(state):
    global _PERSIST_TEARDOWN_REGISTERED
    with _PERSISTENT_STATES_LOCK:
        _PERSISTENT_STATES.add(state)
        if _PERSIST_TEARDOWN_REGISTERED:
            return
        try:
            from _appui_native import _register_teardown_callback
            _register_teardown_callback(_flush_all_persistent_states)
            _PERSIST_TEARDOWN_REGISTERED = True
        except Exception:
            pass


def _flush_all_persistent_states():
    with _PERSISTENT_STATES_LOCK:
        states = list(_PERSISTENT_STATES)
    for state in states:
        try:
            state.flush_persisted()
        except Exception as exc:
            _diagnostics.record(
                "state.persistence.flush_failed",
                persist_key=getattr(state, "_persist_key", ""),
                error=str(exc),
            )


def _plain_json_value(value):
    if isinstance(value, ObservableList):
        value = list(value)
    elif isinstance(value, ObservableDict):
        value = dict(value.items())

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        result = []
        for item in value:
            converted = _plain_json_value(item)
            if converted is _PERSIST_SENTINEL:
                return _PERSIST_SENTINEL
            result.append(converted)
        return result
    if isinstance(value, tuple):
        result = []
        for item in value:
            converted = _plain_json_value(item)
            if converted is _PERSIST_SENTINEL:
                return _PERSIST_SENTINEL
            result.append(converted)
        return result
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if not isinstance(key, (str, int, float, bool)):
                return _PERSIST_SENTINEL
            converted = _plain_json_value(item)
            if converted is _PERSIST_SENTINEL:
                return _PERSIST_SENTINEL
            result[str(key)] = converted
        return result
    return _PERSIST_SENTINEL


def _detached_state_value(value, memo=None):
    """Return a mutation-detached snapshot without observable owner hooks."""
    if memo is None:
        memo = {}
    identity = id(value)
    if identity in memo:
        return memo[identity]
    if isinstance(value, ObservableList):
        value = list(value)
    elif isinstance(value, ObservableDict):
        value = dict(value.items())
    if isinstance(value, list):
        result = []
        memo[identity] = result
        result.extend(_detached_state_value(item, memo) for item in value)
        return result
    if isinstance(value, tuple):
        result = tuple(_detached_state_value(item, memo) for item in value)
        memo[identity] = result
        return result
    if isinstance(value, dict):
        result = {}
        memo[identity] = result
        for key, item in value.items():
            result[_detached_state_value(key, memo)] = _detached_state_value(
                item, memo
            )
        return result
    if isinstance(value, set):
        result = {_detached_state_value(item, memo) for item in value}
        memo[identity] = result
        return result
    try:
        return copy.deepcopy(value, memo)
    except Exception:
        return value


def _field_name_set(value):
    if value is None:
        return set()
    if isinstance(value, str):
        return {value}
    return {str(k) for k in value}
from appui_impl_core import (
    Timer,
    _aurora_active,
    _aurora_fallback_rebuild,
    _callback_mutation_requires_snapshot,
    _get_aurora,
    _mark_presentation_fields_animated,
    _partition_presentation_fields,
    _adopt_state_owner_on_read,
    _report_error,
    _schedule_rebuild,
    _schedule_rebuild_force,
    _state_mutation_scope,
    _stop_timeline_refresh,
    push_presentation_state_changes,
)


def _serialized_state_mutation(method):
    """Guard one mutation against concurrent body()/IR snapshot reads."""
    @functools.wraps(method)
    def guarded(*args, **kwargs):
        owner = args[0] if args else None
        if method.__name__ == '__set__' and len(args) > 1:
            owner = args[1]
        state_ref = getattr(owner, '_state_ref', None)
        if callable(state_ref):
            owner = state_ref()
        with _state_mutation_scope(owner):
            return method(*args, **kwargs)
    return guarded


@dataclass(frozen=True)
class TextSelection:
    """An explicit UTF-16 text range for ``TextEditor.selection``.

    ``start`` and ``end`` are offsets in UTF-16 code units, matching
    ``NSRange`` and the existing ``{"start", "length"}`` wire contract.
    Existing tuple and mapping selections remain fully supported.
    """

    start: int
    end: int
    unit: str = "utf16"

    def __post_init__(self):
        if isinstance(self.start, bool) or not isinstance(self.start, int):
            raise TypeError("TextSelection start must be an integer")
        if isinstance(self.end, bool) or not isinstance(self.end, int):
            raise TypeError("TextSelection end must be an integer")
        unit = str(self.unit).strip().lower().replace("-", "")
        if unit != "utf16":
            raise ValueError("TextSelection unit must be 'utf16'")
        if self.start < 0:
            raise ValueError("TextSelection start must be zero or greater")
        if self.end < self.start:
            raise ValueError("TextSelection end must be greater than or equal to start")
        object.__setattr__(self, "unit", "utf16")

    @property
    def length(self):
        return self.end - self.start

    def to_dict(self):
        return {
            "start": self.start,
            "length": self.length,
            "unit": self.unit,
        }


class ValueCodec:
    """Bidirectional value conversion used by a :class:`Binding`.

    ``decode`` converts a native/user value into the stored representation;
    ``encode`` converts the stored representation back to the display value.
    ``validate`` runs on the decoded value.  All hooks are optional and the
    identity codec preserves classic Binding behavior.
    """

    __slots__ = ("name", "_decode", "_encode", "_validate")

    def __init__(self, *, decode=None, encode=None, validate=None,
                 name="custom"):
        for label, callback in (
            ("decode", decode),
            ("encode", encode),
            ("validate", validate),
        ):
            if callback is not None and not callable(callback):
                raise TypeError(f"ValueCodec {label} must be callable or None")
        name = str(name).strip()
        if not name:
            raise ValueError("ValueCodec name must not be empty")
        self.name = name
        self._decode = decode
        self._encode = encode
        self._validate = validate

    def decode(self, value):
        return self._decode(value) if self._decode is not None else value

    def encode(self, value):
        return self._encode(value) if self._encode is not None else value

    def validate(self, value):
        return True if self._validate is None else bool(self._validate(value))

    def __repr__(self):
        return f"ValueCodec(name={self.name!r})"


_BINDING_RESULT_STATUSES = frozenset({
    "accepted",
    "canonicalized",
    "rejected",
    "stale",
    "error",
})


@dataclass(frozen=True)
class BindingResult:
    """Immutable acknowledgement for one proposed Binding mutation."""

    status: str
    value: object = None
    canonical_value: object = None
    revision: int = 0
    mutation_id: object = None
    error: object = None

    def __post_init__(self):
        status = str(self.status).strip().lower().replace("-", "_")
        if status not in _BINDING_RESULT_STATUSES:
            raise ValueError(f"Unsupported BindingResult status: {self.status!r}")
        error = self.error
        if error is not None and not isinstance(error, AppUIError):
            error = AppUIError.from_payload(error)
        if status in {"rejected", "stale", "error"} and error is None:
            error = AppUIError(
                "appui.binding",
                status,
                f"Binding mutation was {status}.",
                recoverable=True,
            )
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "revision", max(0, int(self.revision)))
        object.__setattr__(self, "error", error)

    @property
    def accepted(self):
        return self.status in {"accepted", "canonicalized"}

    @property
    def rejected(self):
        return not self.accepted

    def to_dict(self):
        payload = {
            "$binding": "pythonide.binding-result.v1",
            "status": self.status,
            "value": self.value,
            "canonical_value": self.canonical_value,
            "revision": self.revision,
            "mutation_id": self.mutation_id,
        }
        if self.error is not None:
            payload["error"] = self.error.to_dict()
        return payload


def _values_equal(left, right):
    """Collapse arbitrary equality results into one safe state decision.

    Array-like and user-defined values may raise while comparing or return an
    object whose truth value is ambiguous.  Those cases are conservatively
    treated as changed so a required update is never suppressed.
    """
    if left is right:
        return True
    try:
        return bool(left == right)
    except Exception:
        return False


# Private compatibility alias retained for older internal imports/tests.
_binding_values_equal = _values_equal


class Binding(dict):
    """Stable two-way state handle with legacy ``dict`` compatibility.

    Existing code can keep using ``Control(**appui.bind(state, "field"))``.
    New code may pass the Binding directly to supported control values or use
    ``state.bind.field``.  The mapping intentionally exposes only ``value``
    and ``on_change`` so old constructor unpacking is never broken; native
    identity metadata is carried on the object itself.
    """

    __slots__ = (
        "_state_ref",
        "field_name",
        "binding_id",
        "_parse",
        "_format",
        "_validate",
        "_codec",
        "_dynamic_value",
    )

    def __init__(self, state, field_name, *, parse=None, format=None,
                 validate=None, codec=None):
        if not isinstance(field_name, str) or not field_name:
            raise ValueError("Binding field_name must be a non-empty string")
        try:
            state_ref = weakref.ref(state)
        except TypeError as exc:
            raise TypeError("Binding state must support weak references") from exc
        owner_id = object.__getattribute__(state, "_binding_owner_id")
        self._state_ref = state_ref
        self.field_name = field_name
        self.binding_id = f"b{owner_id}:{field_name}"
        self._parse = parse
        self._format = format
        self._validate = validate
        if codec is not None and not isinstance(codec, ValueCodec):
            raise TypeError("Binding codec must be a ValueCodec or None")
        self._codec = codec
        self._dynamic_value = dynamic(self.read)
        dict.__init__(self, value=self._dynamic_value, on_change=self.set)

    @property
    def value(self):
        return self.read()

    @value.setter
    def value(self, new_value):
        self.set(new_value)

    @property
    def wrapped_value(self):
        return self.read()

    @wrapped_value.setter
    def wrapped_value(self, new_value):
        self.set(new_value)

    @property
    def dynamic_value(self):
        return self._dynamic_value

    @property
    def revision(self):
        state = self._state()
        lock = object.__getattribute__(state, "_lock")
        with lock:
            revisions = object.__getattribute__(state, "_field_revisions")
            return int(revisions.get(self.field_name, 0))

    def _state(self):
        state = self._state_ref()
        if state is None:
            raise RuntimeError(f"Binding {self.binding_id} outlived its State")
        return state

    def read(self):
        raw = getattr(self._state(), self.field_name)
        if self._codec is not None:
            try:
                raw = self._codec.encode(raw)
            except Exception as exc:
                _diagnostics.record(
                    "binding.codec_encode_rejected",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    codec=self._codec.name,
                    reason=exc.__class__.__name__,
                )
        if self._format is not None:
            try:
                return self._format(raw)
            except Exception as exc:
                _diagnostics.record(
                    "binding.format_rejected",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    reason=exc.__class__.__name__,
                )
        return raw

    def _prepare_incoming(self, new_value):
        incoming = new_value
        if self._validate is not None:
            try:
                if not self._validate(incoming):
                    _diagnostics.record(
                        "binding.validation_rejected",
                        binding_id=self.binding_id,
                        field=self.field_name,
                    )
                    return _BINDING_REJECTED, "validation_rejected"
            except Exception as exc:
                _diagnostics.record(
                    "binding.validation_failed",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    reason=exc.__class__.__name__,
                )
                return _BINDING_REJECTED, "validation_failed"
        if self._codec is not None:
            try:
                incoming = self._codec.decode(incoming)
            except Exception as exc:
                _diagnostics.record(
                    "binding.codec_decode_rejected",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    codec=self._codec.name,
                    reason=exc.__class__.__name__,
                )
                return _BINDING_REJECTED, "codec_decode_rejected"
        if self._parse is not None:
            try:
                incoming = self._parse(incoming)
            except Exception as exc:
                _diagnostics.record(
                    "binding.parse_rejected",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    reason=exc.__class__.__name__,
                )
                return _BINDING_REJECTED, "parse_rejected"
        if self._codec is not None:
            try:
                if not self._codec.validate(incoming):
                    _diagnostics.record(
                        "binding.codec_validation_rejected",
                        binding_id=self.binding_id,
                        field=self.field_name,
                        codec=self._codec.name,
                    )
                    return _BINDING_REJECTED, "codec_validation_rejected"
            except Exception as exc:
                _diagnostics.record(
                    "binding.codec_validation_failed",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    codec=self._codec.name,
                    reason=exc.__class__.__name__,
                )
                return _BINDING_REJECTED, "codec_validation_failed"
            try:
                # Prove that the accepted stored value can be represented on
                # the return path before mutating State.  A decoder-only
                # success followed by an encoder failure would otherwise
                # commit a value that cannot be acknowledged canonically.
                self._codec.encode(incoming)
            except Exception as exc:
                _diagnostics.record(
                    "binding.codec_encode_rejected",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    codec=self._codec.name,
                    reason=exc.__class__.__name__,
                )
                return _BINDING_REJECTED, "codec_encode_rejected"
        return incoming, None

    def _coerce_incoming(self, new_value):
        incoming, _ = self._prepare_incoming(new_value)
        return incoming

    @_serialized_state_mutation
    def propose(self, new_value, *, source_revision=None, mutation_id=None):
        """Validate, apply, and acknowledge one proposed user mutation."""
        current_revision = self.revision
        if source_revision is not None:
            try:
                source_revision = int(source_revision)
            except (TypeError, ValueError):
                source_revision = -1
            if source_revision != current_revision:
                canonical = self.read()
                _diagnostics.record(
                    "binding.mutation_stale",
                    binding_id=self.binding_id,
                    field=self.field_name,
                    source_revision=source_revision,
                    current_revision=current_revision,
                )
                return BindingResult(
                    "stale",
                    value=new_value,
                    canonical_value=canonical,
                    revision=current_revision,
                    mutation_id=mutation_id,
                    error=AppUIError(
                        "appui.binding",
                        "stale_revision",
                        "The control proposed a value from an outdated binding revision.",
                        recoverable=True,
                        details={
                            "binding_id": self.binding_id,
                            "source_revision": source_revision,
                            "current_revision": current_revision,
                        },
                    ),
                )

        incoming, rejection = self._prepare_incoming(new_value)
        if incoming is _BINDING_REJECTED:
            canonical = self.read()
            return BindingResult(
                "rejected",
                value=new_value,
                canonical_value=canonical,
                revision=self.revision,
                mutation_id=mutation_id,
                error=AppUIError(
                    "appui.binding",
                    rejection or "rejected",
                    "The proposed value did not satisfy the binding contract.",
                    recoverable=True,
                    details={
                        "binding_id": self.binding_id,
                        "field": self.field_name,
                    },
                ),
            )

        state = self._state()

        def apply_change(value):
            if hasattr(state, "_accept_callback"):
                return state._accept_callback(self.field_name, value)
            return setattr(state, self.field_name, value)

        try:
            _events.emit_binding_change(
                state,
                self.field_name,
                incoming,
                apply_change,
            )
            canonical = self.read()
        except Exception as exc:
            _diagnostics.record(
                "binding.mutation_failed",
                binding_id=self.binding_id,
                field=self.field_name,
                reason=exc.__class__.__name__,
            )
            return BindingResult(
                "error",
                value=new_value,
                canonical_value=self.read(),
                revision=self.revision,
                mutation_id=mutation_id,
                error=AppUIError(
                    "appui.binding",
                    "mutation_failed",
                    str(exc) or "The binding mutation failed.",
                    recoverable=True,
                    details={"binding_id": self.binding_id},
                ),
            )
        status = (
            "accepted"
            if _binding_values_equal(canonical, new_value)
            else "canonicalized"
        )
        return BindingResult(
            status,
            value=incoming,
            canonical_value=canonical,
            revision=self.revision,
            mutation_id=mutation_id,
        )

    def set(self, new_value):
        # Preserve the historical setter return shape. Call ``propose`` when
        # the caller needs an explicit acceptance/rejection acknowledgement.
        self.propose(new_value)
        return None

    @_serialized_state_mutation
    def set_silently(self, new_value):
        """Apply an acknowledged native binding edge without echoing it."""
        incoming = self._coerce_incoming(new_value)
        if incoming is _BINDING_REJECTED:
            return False
        state = self._state()
        secure_setter = getattr(state, '_set_binding_silently', None)
        if callable(secure_setter):
            return bool(secure_setter(self.field_name, incoming))
        lock = object.__getattribute__(state, '_lock')
        try:
            data = object.__getattribute__(state, '_data')
        except AttributeError:
            data = None
        if data is not None:
            with lock:
                data[self.field_name] = _wrap_value(
                    incoming,
                    state._make_field_notify(self.field_name),
                    state,
                )
                revisions = object.__getattribute__(state, '_field_revisions')
                revisions[self.field_name] = revisions.get(self.field_name, 0) + 1
            return True
        fields = object.__getattribute__(state, '_fields')
        with lock:
            field = fields.get(self.field_name)
            if field is None:
                return False
            field._suppress = True
            try:
                field.value = incoming
                revisions = object.__getattribute__(state, '_field_revisions')
                revisions[self.field_name] = revisions.get(self.field_name, 0) + 1
            finally:
                field._suppress = False
        return True

    def native_metadata(self):
        return {
            "binding_id": self.binding_id,
            "binding_field": self.field_name,
            "binding_revision": self.revision,
        }

    def _callback_adapter(self, observer=None):
        return _BindingCallback(self, observer)

    def __repr__(self):
        return f"Binding(id={self.binding_id!r}, value={self.read()!r})"


_BINDING_REJECTED = object()


class _BindingCallback:
    """Callable compatibility adapter with inspectable transaction semantics."""

    __slots__ = ("binding", "observer")

    def __init__(self, binding, observer=None):
        self.binding = binding
        self.observer = observer

    def propose(self, value, *, source_revision=None, mutation_id=None):
        return self.binding.propose(
            value,
            source_revision=source_revision,
            mutation_id=mutation_id,
        )

    def notify(self, result):
        if not result.accepted or self.observer is None:
            return None
        return self.observer(result.canonical_value)

    def __call__(self, value):
        result = self.propose(value)
        if not result.accepted:
            # Legacy native hosts do not understand binding receipts. A forced
            # snapshot still guarantees eventual canonical rollback.
            _schedule_rebuild_force()
            return None
        return self.notify(result)


class _BindingNamespace:
    """Callable attribute namespace backing ``state.bind``."""

    __slots__ = ("_state_ref", "_cache", "_lock")

    def __init__(self, state):
        self._state_ref = weakref.ref(state)
        self._cache = {}
        self._lock = threading.RLock()

    def __call__(self, field_name, *, parse=None, format=None, validate=None,
                 codec=None):
        state = self._state_ref()
        if state is None:
            raise RuntimeError("Binding namespace outlived its State")
        field_name = str(field_name)
        # Default bindings are cached so identity and callback closure remain
        # stable across body recomputation. Hook closures are intentionally
        # not cached: inline lambdas would otherwise grow the cache every time
        # body() is evaluated. Their native binding id still stays stable.
        if (parse is not None or format is not None or validate is not None
                or codec is not None):
            return Binding(
                state,
                field_name,
                parse=parse,
                format=format,
                validate=validate,
                codec=codec,
            )
        with self._lock:
            binding = self._cache.get(field_name)
            if binding is None:
                binding = Binding(state, field_name)
                self._cache[field_name] = binding
            return binding

    def __getattr__(self, field_name):
        if field_name.startswith("_"):
            raise AttributeError(field_name)
        return self(field_name)


class _BindingDescriptor:
    """Expose one binding namespace while preserving the legacy class call.

    ``state.bind.field`` and ``state.bind("field")`` resolve through the
    per-state namespace.  Access through the class remains callable, so old
    code such as ``ReactiveState.bind(state, "field")`` keeps working.
    """

    def __get__(self, instance, owner=None):
        if instance is None:
            return self
        return object.__getattribute__(instance, '_binding_namespace')

    def __call__(self, state, field_name, *, parse=None, format=None,
                 validate=None, codec=None):
        namespace = object.__getattribute__(state, '_binding_namespace')
        return namespace(
            field_name,
            parse=parse,
            format=format,
            validate=validate,
            codec=codec,
        )

# ==================== Deep State Observation ====================

class ObservableList(list):
    """List subclass that triggers UI rebuild on any mutation.

    Thread-safe: all mutating operations are serialized by an internal lock
    so that background threads can safely modify the list while the rebuild
    thread reads it for serialization.
    """

    def __init__(self, data, notify, owner=None):
        super().__init__(data)
        object.__setattr__(self, '_notify', notify)
        object.__setattr__(self, '_lock', threading.Lock())
        object.__setattr__(
            self,
            '_appui_state_owner_ref',
            weakref.ref(owner) if owner is not None else lambda: None,
        )
        for i, v in enumerate(self):
            wrapped = _wrap_value(v, notify, owner)
            if wrapped is not v:
                super().__setitem__(i, wrapped)

    @_serialized_state_mutation
    def append(self, v):
        with self._lock:
            super().append(_wrap_value(v, self._notify, self._appui_state_owner_ref()))
        self._notify()

    @_serialized_state_mutation
    def insert(self, i, v):
        with self._lock:
            super().insert(i, _wrap_value(v, self._notify, self._appui_state_owner_ref()))
        self._notify()

    @_serialized_state_mutation
    def extend(self, iterable):
        values = list(iterable)
        if not values:
            return
        owner = self._appui_state_owner_ref()
        wrapped = [_wrap_value(v, self._notify, owner) for v in values]
        with self._lock:
            super().extend(wrapped)
        self._notify()

    @_serialized_state_mutation
    def remove(self, v):
        with self._lock:
            super().remove(v)
        self._notify()

    @_serialized_state_mutation
    def pop(self, i=-1):
        with self._lock:
            result = super().pop(i)
        self._notify()
        return result

    @_serialized_state_mutation
    def clear(self):
        with self._lock:
            changed = super().__len__() > 0
            super().clear()
        if changed:
            self._notify()

    @_serialized_state_mutation
    def __setitem__(self, key, value):
        with self._lock:
            super().__setitem__(
                key,
                _wrap_value(value, self._notify, self._appui_state_owner_ref()),
            )
        self._notify()

    @_serialized_state_mutation
    def __delitem__(self, key):
        with self._lock:
            super().__delitem__(key)
        self._notify()

    @_serialized_state_mutation
    def __iadd__(self, other):
        values = list(other)
        if not values:
            return self
        owner = self._appui_state_owner_ref()
        wrapped = [_wrap_value(v, self._notify, owner) for v in values]
        with self._lock:
            result = super().__iadd__(wrapped)
        self._notify()
        return result

    @_serialized_state_mutation
    def __imul__(self, count):
        with self._lock:
            old_length = super().__len__()
            result = super().__imul__(count)
            changed = super().__len__() != old_length
        if changed:
            self._notify()
        return result

    @_serialized_state_mutation
    def sort(self, **kwargs):
        with self._lock:
            super().sort(**kwargs)
        self._notify()

    @_serialized_state_mutation
    def reverse(self):
        with self._lock:
            super().reverse()
        self._notify()

    def __getitem__(self, key):
        with self._lock:
            return super().__getitem__(key)

    def __iter__(self):
        with self._lock:
            return iter(list(super().__iter__()))

    def __len__(self):
        with self._lock:
            return super().__len__()


class ObservableDict(dict):
    """Dict subclass that triggers UI rebuild on any mutation.

    Thread-safe: all mutating operations are serialized by an internal lock.
    """

    def __init__(self, data, notify, owner=None):
        super().__init__(data)
        object.__setattr__(self, '_notify', notify)
        object.__setattr__(self, '_lock', threading.Lock())
        object.__setattr__(
            self,
            '_appui_state_owner_ref',
            weakref.ref(owner) if owner is not None else lambda: None,
        )
        for k, v in list(self.items()):
            wrapped = _wrap_value(v, notify, owner)
            if wrapped is not v:
                super().__setitem__(k, wrapped)

    @_serialized_state_mutation
    def __setitem__(self, key, value):
        with self._lock:
            super().__setitem__(
                key,
                _wrap_value(value, self._notify, self._appui_state_owner_ref()),
            )
        self._notify()

    @_serialized_state_mutation
    def __delitem__(self, key):
        with self._lock:
            super().__delitem__(key)
        self._notify()

    @_serialized_state_mutation
    def pop(self, key, *args):
        with self._lock:
            changed = super().__contains__(key)
            result = super().pop(key, *args)
        if changed:
            self._notify()
        return result

    @_serialized_state_mutation
    def popitem(self):
        with self._lock:
            result = super().popitem()
        self._notify()
        return result

    @_serialized_state_mutation
    def update(self, *args, **kwargs):
        tmp = dict(*args, **kwargs)
        if not tmp:
            return
        owner = self._appui_state_owner_ref()
        wrapped = {
            k: _wrap_value(v, self._notify, owner) for k, v in tmp.items()
        }
        with self._lock:
            changed = any(
                not super(ObservableDict, self).__contains__(key)
                or not _values_equal(
                    super(ObservableDict, self).__getitem__(key), value
                )
                for key, value in wrapped.items()
            )
            super().update(wrapped)
        if changed:
            self._notify()

    def __ior__(self, other):
        self.update(other)
        return self

    @_serialized_state_mutation
    def clear(self):
        with self._lock:
            changed = super().__len__() > 0
            super().clear()
        if changed:
            self._notify()

    @_serialized_state_mutation
    def setdefault(self, key, default=None):
        inserted = False
        with self._lock:
            if not super().__contains__(key):
                super().__setitem__(
                    key,
                    _wrap_value(
                        default,
                        self._notify,
                        self._appui_state_owner_ref(),
                    ),
                )
                inserted = True
            result = super().__getitem__(key)
        # Persistence snapshots this dictionary synchronously when debounce is
        # zero. Never invoke observers while holding the non-reentrant data
        # lock, otherwise snapshotting re-enters items() and deadlocks.
        if inserted:
            self._notify()
        return result

    def __getitem__(self, key):
        with self._lock:
            return super().__getitem__(key)

    def __contains__(self, key):
        with self._lock:
            return super().__contains__(key)

    def __iter__(self):
        with self._lock:
            return iter(list(super().keys()))

    def __len__(self):
        with self._lock:
            return super().__len__()

    def items(self):
        with self._lock:
            return list(super().items())

    def keys(self):
        with self._lock:
            return list(super().keys())

    def values(self):
        with self._lock:
            return list(super().values())

    def copy(self):
        with self._lock:
            # dict.copy() on a subclass may consult the overridden keys()
            # method and re-enter this non-recursive lock. Materialize from
            # the base dict view directly instead.
            return {key: value for key, value in super().items()}


def _wrap_value(v, notify, owner=None):
    """Recursively wrap list/dict values for deep observation."""
    if isinstance(v, ObservableList):
        existing_owner = v._appui_state_owner_ref()
        if owner is None or existing_owner is owner:
            return v
        v = list(v)
    elif isinstance(v, ObservableDict):
        existing_owner = v._appui_state_owner_ref()
        if owner is None or existing_owner is owner:
            return v
        v = dict(v.items())
    if isinstance(v, list):
        return ObservableList(v, notify, owner)
    if isinstance(v, dict):
        return ObservableDict(v, notify, owner)
    return v


# ==================== State ====================

class State:
    """
    Reactive state — attribute changes automatically trigger UI refresh.
    Supports deep observation for nested lists and dicts.

    By default, MiniApp runs persist JSON-compatible fields automatically using
    miniapp-scoped storage. Use ``transient=[...]`` for ephemeral UI fields
    such as search text, loading flags, and sheet visibility.

    Usage:
        state = appui.State(count=0, name='', items=[])
        state.count += 1          # triggers rebuild
        state.items.append('x')   # triggers rebuild (deep observation)
    """

    bind = _BindingDescriptor()

    def __init__(self, persist=None, persist_key=None, transient=None,
                 debounce=0.3, **kwargs):
        try:
            persist_schema_version = object.__getattribute__(
                self, '_persist_schema_version_requested'
            )
            persist_migrate = object.__getattribute__(
                self, '_persist_migrate_requested'
            )
        except AttributeError:
            persist_schema_version = None
            persist_migrate = None
        storage_module = _get_state_storage()
        persist_fields = None
        if isinstance(persist, str) or isinstance(persist, (set, frozenset)) or (
            isinstance(persist, Sequence)
            and not isinstance(persist, (bytes, bytearray, memoryview))
        ):
            persist_fields = _field_name_set(persist)
            persist_enabled = True
        elif persist is None:
            persist_enabled = _state_persistence_default_enabled(storage_module)
        else:
            persist_enabled = bool(persist)

        transient_fields = _field_name_set(transient)
        implicit_identity = persist_key is None
        if implicit_identity:
            key, legacy_key = _default_persist_identity()
            if persist_enabled:
                key, legacy_key, identity_base, identity_ordinal = (
                    _reserve_persist_identity(self, key, legacy_key)
                )
            else:
                identity_base, identity_ordinal = None, None
        else:
            key, legacy_key = str(persist_key), None
            identity_base, identity_ordinal = None, None
        capture_owner = getattr(storage_module, '_capture_namespace_owner', None)
        storage_owner = capture_owner() if callable(capture_owner) else None
        restored, migrated_legacy = self._load_persisted_values(
            storage_module,
            key,
            persist_enabled,
            storage_owner=storage_owner,
            legacy_key=legacy_key,
            schema_version=persist_schema_version,
            migrate=persist_migrate,
        )

        data = {}
        object.__setattr__(self, '_data', data)
        object.__setattr__(self, '_lock', threading.Lock())
        object.__setattr__(self, '_field_revisions', {})
        object.__setattr__(self, '_binding_owner_id', _allocate_binding_owner_id())
        object.__setattr__(self, '_appui_owner_session_token', 0)
        object.__setattr__(self, '_appui_owner_generation', 0)
        object.__setattr__(self, '_binding_namespace', _BindingNamespace(self))
        object.__setattr__(self, '_persist_enabled', bool(persist_enabled))
        object.__setattr__(self, '_persist_key', key)
        object.__setattr__(self, '_persist_legacy_key', legacy_key)
        object.__setattr__(self, '_persist_identity_base', identity_base)
        object.__setattr__(self, '_persist_identity_ordinal', identity_ordinal)
        object.__setattr__(self, '_persist_fields', persist_fields)
        object.__setattr__(self, '_transient_fields', transient_fields)
        object.__setattr__(self, '_persist_storage', storage_module)
        object.__setattr__(self, '_persist_storage_owner', storage_owner)
        object.__setattr__(self, '_persist_schema_version', persist_schema_version)
        object.__setattr__(self, '_persist_migrate', persist_migrate)
        object.__setattr__(self, '_persist_delay', max(0.0, float(debounce)))
        object.__setattr__(self, '_persist_timer', None)
        object.__setattr__(self, '_persist_dirty', bool(migrated_legacy))
        object.__setattr__(self, '_persist_lock', threading.RLock())
        object.__setattr__(self, '_persist_epoch', 0)
        object.__setattr__(
            self,
            '_notify',
            lambda: _events.emit_state_collection_change(
                self,
                "*",
                schedule_rebuild=_schedule_rebuild,
                source="State._notify",
            ),
        )
        for k, v in kwargs.items():
            if (
                persist_enabled
                and k not in transient_fields
                and (persist_fields is None or k in persist_fields)
                and isinstance(restored, dict)
                and k in restored
            ):
                v = restored[k]
            data[k] = _wrap_value(v, self._make_field_notify(k), self)
            object.__getattribute__(self, '_field_revisions')[k] = 0
        if persist_enabled:
            _register_persistent_state(self)
            if migrated_legacy:
                self._schedule_persist(None)

    @staticmethod
    def _load_persisted_values(
        storage_module,
        persist_key,
        persist_enabled,
        *,
        storage_owner=None,
        legacy_key=None,
        schema_version=None,
        migrate=None,
    ):
        if not persist_enabled or not storage_module:
            return {}, False
        getter = getattr(storage_module, '_get_json_for_owner', None)
        def load(key):
            if callable(getter):
                return getter(storage_owner, key, default=None)
            return storage_module.get_json(key, default=None)
        try:
            snapshot = load(persist_key)
            migrated_legacy = False
            if snapshot is None and legacy_key:
                snapshot = load(legacy_key)
                migrated_legacy = snapshot is not None
        except Exception as exc:
            _diagnostics.record(
                "state.persistence.load_failed",
                persist_key=persist_key,
                error=str(exc),
            )
            return {}, False
        if not isinstance(snapshot, dict):
            return {}, False
        schema = snapshot.get("schema")
        if schema not in (None, "pythonide.appui.state.v1"):
            _diagnostics.record(
                "state.persistence.unsupported_schema",
                persist_key=persist_key,
                schema=str(schema),
            )
            return {}, False
        envelope_values = snapshot.get("values")
        has_envelope_values = "values" in snapshot
        values = envelope_values if has_envelope_values else snapshot
        if isinstance(values, dict):
            stored_version = (
                snapshot.get("state_schema_version")
                if has_envelope_values else None
            )
            needs_rewrite = bool(migrated_legacy)
            if schema_version is not None and stored_version != schema_version:
                if migrate is None:
                    _diagnostics.record(
                        "state.persistence.migration_required",
                        persist_key=persist_key,
                        from_version=stored_version,
                        to_version=schema_version,
                    )
                    return {}, False
                try:
                    values = _invoke_state_migrator(
                        migrate,
                        values,
                        stored_version,
                        schema_version,
                    )
                except Exception as exc:
                    _diagnostics.record(
                        "state.persistence.migration_failed",
                        persist_key=persist_key,
                        from_version=stored_version,
                        to_version=schema_version,
                        error=str(exc),
                    )
                    return {}, False
                needs_rewrite = True
                _diagnostics.record(
                    "state.persistence.migrated",
                    persist_key=persist_key,
                    from_version=stored_version,
                    to_version=schema_version,
                    field_count=len(values),
                )
            _diagnostics.record(
                "state.persistence.loaded",
                persist_key=persist_key,
                field_count=len(values),
            )
            return values, needs_rewrite
        _diagnostics.record(
            "state.persistence.invalid_snapshot",
            persist_key=persist_key,
            snapshot_type=type(snapshot).__name__,
        )
        return {}, False

    def _make_field_notify(self, key):
        def notify():
            lock = object.__getattribute__(self, '_lock')
            with lock:
                revisions = object.__getattribute__(self, '_field_revisions')
                revisions[key] = revisions.get(key, 0) + 1
            _events.emit_state_collection_change(
                self,
                key,
                schedule_rebuild=_schedule_rebuild,
            )
            self._schedule_persist(key)
        return notify

    def __getattr__(self, key):
        _adopt_state_owner_on_read(self)
        lock = object.__getattribute__(self, '_lock')
        with lock:
            data = object.__getattribute__(self, '_data')
            if key in data:
                value = data[key]
                record_state_read(self, key)
                return value
        raise AttributeError(f"State has no attribute '{key}'")

    def get(self, key, default=None):
        """Safe access that never raises, suitable for hot-reload resilience."""
        _adopt_state_owner_on_read(self)
        lock = object.__getattribute__(self, '_lock')
        with lock:
            data = object.__getattribute__(self, '_data')
            if key in data:
                record_state_read(self, key)
                return data[key]
            return default

    @_serialized_state_mutation
    def __setattr__(self, key, value):
        changed = False
        force_rebuild = False
        lock = object.__getattribute__(self, '_lock')
        with lock:
            data = object.__getattribute__(self, '_data')
            old = data.get(key)
            value = _wrap_value(value, self._make_field_notify(key), self)
            data[key] = value
            if old is value:
                return
            if isinstance(value, (ObservableList, ObservableDict)):
                changed = True
                force_rebuild = True
            else:
                try:
                    changed = not _values_equal(old, value)
                except Exception:
                    changed = True
        if not changed:
            return
        with lock:
            revisions = object.__getattribute__(self, '_field_revisions')
            revisions[key] = revisions.get(key, 0) + 1
        _mark_presentation_fields_animated([key])
        _events.emit_state_change(
            self,
            key,
            force_rebuild=force_rebuild,
            schedule_rebuild=_schedule_rebuild,
            push_state_change=push_state_change,
            push_presentation_change=push_presentation_state_changes,
        )
        self._schedule_persist(key)

    def __getitem__(self, key):
        lock = object.__getattribute__(self, '_lock')
        with lock:
            value = object.__getattribute__(self, '_data')[key]
        record_state_read(self, key)
        return value

    def __setitem__(self, key, value):
        self.__setattr__(key, value)

    @_serialized_state_mutation
    def batch_update(self, **kwargs):
        """Update multiple values in one pass, triggering only one rebuild."""
        changed_keys = []
        force_rebuild = False
        lock = object.__getattribute__(self, '_lock')
        with lock:
            data = object.__getattribute__(self, '_data')
            for k, v in kwargs.items():
                v = _wrap_value(v, self._make_field_notify(k), self)
                old = data.get(k)
                data[k] = v
                if isinstance(v, (ObservableList, ObservableDict)):
                    changed_keys.append(k)
                    force_rebuild = True
                    continue
                try:
                    if not _values_equal(old, v):
                        changed_keys.append(k)
                except Exception:
                    changed_keys.append(k)
            revisions = object.__getattribute__(self, '_field_revisions')
            for key in changed_keys:
                revisions[key] = revisions.get(key, 0) + 1
        if not changed_keys:
            return
        _mark_presentation_fields_animated(changed_keys)
        _events.emit_state_batch_change(
            self,
            changed_keys,
            force_rebuild=force_rebuild,
            schedule_rebuild=_schedule_rebuild,
            push_state_change=push_state_change,
            push_presentation_change=push_presentation_state_changes,
            partition_presentation_fields=_partition_presentation_fields,
        )
        self._schedule_persist_many(changed_keys)

    def to_dict(self):
        _adopt_state_owner_on_read(self)
        lock = object.__getattribute__(self, '_lock')
        with lock:
            return _detached_state_value(
                dict(object.__getattribute__(self, '_data'))
            )

    def _field_should_persist(self, key):
        if not object.__getattribute__(self, '_persist_enabled'):
            return False
        key = str(key)
        if key in object.__getattribute__(self, '_transient_fields'):
            return False
        persist_fields = object.__getattribute__(self, '_persist_fields')
        return persist_fields is None or key in persist_fields

    def _schedule_persist_many(self, keys):
        if any(self._field_should_persist(key) for key in keys):
            self._schedule_persist(None)

    def _schedule_persist(self, key=None):
        if key is not None and not self._field_should_persist(key):
            return
        if key is None and not object.__getattribute__(self, '_persist_enabled'):
            return
        storage_module = object.__getattribute__(self, '_persist_storage')
        if storage_module is None:
            return
        persist_lock = object.__getattribute__(self, '_persist_lock')
        with persist_lock:
            object.__setattr__(self, '_persist_dirty', True)
            timer = object.__getattribute__(self, '_persist_timer')
            if timer is not None:
                timer.cancel()
            delay = object.__getattribute__(self, '_persist_delay')
            if delay <= 0:
                object.__setattr__(self, '_persist_timer', None)
                self.flush_persisted()
                return
            epoch = object.__getattribute__(self, '_persist_epoch')
            timer = threading.Timer(
                delay,
                lambda: self._flush_persisted_epoch(epoch),
            )
            timer.daemon = True
            object.__setattr__(self, '_persist_timer', timer)
            timer.start()

    def _persist_snapshot(self):
        values = {}
        skipped = []
        lock = object.__getattribute__(self, '_lock')
        with lock:
            data = dict(object.__getattribute__(self, '_data'))
        for key, value in data.items():
            if not self._field_should_persist(key):
                continue
            converted = _plain_json_value(value)
            if converted is _PERSIST_SENTINEL:
                skipped.append(key)
                _diagnostics.record(
                    "state.persistence.unsupported_field",
                    persist_key=object.__getattribute__(self, '_persist_key'),
                    field=key,
                    value_type=type(value).__name__,
                )
                continue
            values[key] = converted
        try:
            json.dumps(values, ensure_ascii=False)
        except Exception as exc:
            _diagnostics.record(
                "state.persistence.encode_failed",
                persist_key=object.__getattribute__(self, '_persist_key'),
                error=str(exc),
            )
            return None
        snapshot = {
            "schema": "pythonide.appui.state.v1",
            "values": values,
            "skipped": skipped,
        }
        schema_version = object.__getattribute__(
            self, '_persist_schema_version'
        )
        if schema_version is not None:
            snapshot["state_schema_version"] = schema_version
        return snapshot

    def _flush_persisted_epoch(self, expected_epoch):
        return self._flush_persisted(expected_epoch=expected_epoch)

    def flush_persisted(self):
        """Synchronously write pending persistent state."""
        return self._flush_persisted(expected_epoch=None)

    def _flush_persisted(self, *, expected_epoch):
        if not object.__getattribute__(self, '_persist_enabled'):
            return False
        storage_module = object.__getattribute__(self, '_persist_storage')
        if storage_module is None:
            return False
        persist_lock = object.__getattribute__(self, '_persist_lock')
        with persist_lock:
            if (expected_epoch is not None
                    and expected_epoch != object.__getattribute__(
                        self, '_persist_epoch'
                    )):
                return False
            timer = object.__getattribute__(self, '_persist_timer')
            if timer is not None:
                timer.cancel()
                object.__setattr__(self, '_persist_timer', None)
            dirty = object.__getattribute__(self, '_persist_dirty')
            if not dirty:
                return False
            snapshot = self._persist_snapshot()
            if snapshot is None:
                return False
            try:
                owner = object.__getattribute__(self, '_persist_storage_owner')
                owned_set = getattr(storage_module, '_set_json_for_owner', None)
                if callable(owned_set):
                    owned_set(
                        owner,
                        object.__getattribute__(self, '_persist_key'),
                        snapshot,
                    )
                else:
                    storage_module.set_json(
                        object.__getattribute__(self, '_persist_key'),
                        snapshot,
                    )
                object.__setattr__(self, '_persist_dirty', False)
                legacy_key = object.__getattribute__(self, '_persist_legacy_key')
                if legacy_key and legacy_key != object.__getattribute__(
                    self, '_persist_key'
                ):
                    self._remove_persisted_key(storage_module, owner, legacy_key)
                    object.__setattr__(self, '_persist_legacy_key', None)
                _diagnostics.record(
                    "state.persistence.saved",
                    persist_key=object.__getattribute__(self, '_persist_key'),
                    field_count=len(snapshot.get("values", {})),
                )
                return True
            except Exception as exc:
                _diagnostics.record(
                    "state.persistence.save_failed",
                    persist_key=object.__getattribute__(self, '_persist_key'),
                    error=str(exc),
                )
                return False

    def clear_persisted(self):
        """Remove the stored snapshot for this state."""
        storage_module = object.__getattribute__(self, '_persist_storage')
        if storage_module is None:
            return False
        persist_lock = object.__getattribute__(self, '_persist_lock')
        try:
            with persist_lock:
                object.__setattr__(
                    self,
                    '_persist_epoch',
                    object.__getattribute__(self, '_persist_epoch') + 1,
                )
                timer = object.__getattribute__(self, '_persist_timer')
                if timer is not None:
                    timer.cancel()
                object.__setattr__(self, '_persist_timer', None)
                object.__setattr__(self, '_persist_dirty', False)
                owner = object.__getattribute__(self, '_persist_storage_owner')
                keys = {
                    object.__getattribute__(self, '_persist_key'),
                    object.__getattribute__(self, '_persist_legacy_key'),
                }
                for key in keys:
                    if key:
                        self._remove_persisted_key(storage_module, owner, key)
            _diagnostics.record(
                "state.persistence.cleared",
                persist_key=object.__getattribute__(self, '_persist_key'),
            )
            return True
        except Exception as exc:
            _diagnostics.record(
                "state.persistence.clear_failed",
                persist_key=object.__getattribute__(self, '_persist_key'),
                error=str(exc),
            )
            return False

    @staticmethod
    def _remove_persisted_key(storage_module, owner, key):
        owned_remove = getattr(storage_module, '_remove_for_owner', None)
        if callable(owned_remove):
            owned_remove(owner, key)
        else:
            storage_module.remove(key)

    def __del__(self):
        try:
            timer = object.__getattribute__(self, '_persist_timer')
            if timer is not None:
                timer.cancel()
        except Exception:
            pass
        _release_persist_identity(self)


class PersistentState(State):
    """Explicit persistent AppUI state.

    ``State`` persists automatically for MiniApps. Use ``PersistentState`` when
    a normal script or test wants persistence regardless of MiniApp detection.
    """

    def __init__(self, persist_key=None, transient=None, debounce=0.3,
                 schema_version=None, migrate=None, **kwargs):
        schema_version = _normalize_state_schema_version(schema_version)
        if migrate is not None and not callable(migrate):
            raise TypeError("PersistentState migrate must be callable or None")
        if migrate is not None and schema_version is None:
            raise ValueError(
                "PersistentState migrate requires an explicit schema_version"
            )
        object.__setattr__(
            self, '_persist_schema_version_requested', schema_version
        )
        object.__setattr__(self, '_persist_migrate_requested', migrate)
        super().__init__(
            persist=True,
            persist_key=persist_key,
            transient=transient,
            debounce=debounce,
            **kwargs,
        )


class SecureState(State):
    """A single Keychain-backed reactive value.

    The value is stored synchronously as a versioned JSON envelope in the
    existing owner-namespaced Keychain bridge. It never enters AppUI's normal
    UserDefaults-backed State persistence. Bind it with ``secure.bind.value``
    or read/write ``secure.value`` directly.
    """

    def __init__(self, key, default=None):
        if not isinstance(key, str) or not key.strip():
            raise ValueError("SecureState key must be a non-empty string")
        normalized_key = key.strip()
        default_value = _detached_state_value(default)
        self._encode_secure_value(default_value)
        object.__setattr__(self, '_secure_key', normalized_key)
        object.__setattr__(self, '_secure_default', default_value)
        object.__setattr__(self, '_secure_storage', _get_secure_state_storage())
        object.__setattr__(self, '_secure_lock', threading.RLock())
        loaded = self._load_secure_value(default_value)
        super().__init__(persist=False, value=loaded)

    @property
    def key(self):
        return object.__getattribute__(self, '_secure_key')

    @staticmethod
    def _encode_secure_value(value):
        converted = _plain_json_value(value)
        if converted is _PERSIST_SENTINEL:
            raise TypeError("SecureState value must be JSON-compatible")
        try:
            return json.dumps(
                {
                    "schema": "pythonide.appui.secure-state.v1",
                    "value": converted,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
        except (TypeError, ValueError, RecursionError) as exc:
            raise TypeError(
                "SecureState value must be JSON-compatible"
            ) from exc

    def _load_secure_value(self, default):
        storage = object.__getattribute__(self, '_secure_storage')
        if storage is None:
            return _detached_state_value(default)
        try:
            payload = storage.get_password(_SECURE_STATE_SERVICE, self.key)
            if payload is None:
                return _detached_state_value(default)
            decoded = json.loads(payload)
            if (
                not isinstance(decoded, dict)
                or decoded.get("schema") != "pythonide.appui.secure-state.v1"
                or "value" not in decoded
            ):
                raise ValueError("unsupported secure-state envelope")
            _diagnostics.record(
                "state.secure.loaded",
                key=self.key,
            )
            return _detached_state_value(decoded["value"])
        except Exception as exc:
            _diagnostics.record(
                "state.secure.load_failed",
                key=self.key,
                error=str(exc),
            )
            return _detached_state_value(default)

    def _write_secure_value(self, value):
        payload = self._encode_secure_value(value)
        storage = object.__getattribute__(self, '_secure_storage')
        if storage is None:
            raise RuntimeError("SecureState Keychain storage is unavailable")
        if not storage.set_password(_SECURE_STATE_SERVICE, self.key, payload):
            _diagnostics.record("state.secure.save_failed", key=self.key)
            raise RuntimeError("SecureState could not save the Keychain value")
        _diagnostics.record("state.secure.saved", key=self.key)

    def _make_field_notify(self, key):
        notify = super()._make_field_notify(key)

        def secure_notify():
            if key == 'value':
                lock = object.__getattribute__(self, '_lock')
                with lock:
                    value = _detached_state_value(
                        object.__getattribute__(self, '_data')['value']
                    )
                with object.__getattribute__(self, '_secure_lock'):
                    self._write_secure_value(value)
            notify()

        return secure_notify

    def __setattr__(self, key, value):
        if key.startswith('_'):
            object.__setattr__(self, key, value)
            return
        if key != 'value':
            raise AttributeError("SecureState exposes only the 'value' field")
        lock = object.__getattribute__(self, '_secure_lock')
        with lock:
            state_lock = object.__getattribute__(self, '_lock')
            with state_lock:
                current = object.__getattribute__(self, '_data').get('value')
            if _binding_values_equal(current, value):
                return
            self._write_secure_value(value)
            State.__setattr__(self, 'value', value)

    def batch_update(self, **kwargs):
        if set(kwargs) != {'value'}:
            raise ValueError("SecureState.batch_update() accepts only value=...")
        self.value = kwargs['value']

    def _set_binding_silently(self, field_name, value):
        if field_name != 'value':
            return False
        with object.__getattribute__(self, '_secure_lock'):
            self._write_secure_value(value)
            lock = object.__getattribute__(self, '_lock')
            with lock:
                object.__getattribute__(self, '_data')['value'] = _wrap_value(
                    value,
                    self._make_field_notify('value'),
                    self,
                )
                revisions = object.__getattribute__(self, '_field_revisions')
                revisions['value'] = revisions.get('value', 0) + 1
        return True

    def flush_persisted(self):
        """Secure writes are synchronous, so no pending write is flushed."""
        return False

    def clear_persisted(self):
        """Delete the Keychain item and restore the in-memory default."""
        storage = object.__getattribute__(self, '_secure_storage')
        if storage is None:
            return False
        with object.__getattribute__(self, '_secure_lock'):
            if not storage.delete_password(_SECURE_STATE_SERVICE, self.key):
                _diagnostics.record("state.secure.clear_failed", key=self.key)
                return False
            State.__setattr__(
                self,
                'value',
                _detached_state_value(
                    object.__getattribute__(self, '_secure_default')
                ),
            )
        _diagnostics.record("state.secure.cleared", key=self.key)
        return True


# ==================== Prop Descriptor (Binary Fast-Path) ====================


class Prop:
    """Descriptor that intercepts attribute writes and routes to Aurora binary path.

    When the owning view has a live Aurora handle, writes go directly to
    the binary command buffer (50us) instead of triggering a full tree
    rebuild (~2-5ms).

    Usage on a View subclass::

        class Text(View):
            content = Prop(aurora.PROP_TEXT_CONTENT, val_type='string', attr='_content')

    When ``text_instance.content = "new"`` is called:
    - If the view has a live Aurora handle → binary ``SET_PROP`` push.
    - Otherwise → store the value and schedule a rebuild.
    """

    __slots__ = ('name', 'prop_id', 'val_type', 'default', 'attr')

    def __init__(self, prop_id, val_type='auto', default=None, attr=None):
        self.prop_id = prop_id
        self.val_type = val_type
        self.default = default
        self.attr = attr
        self.name = None

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        if self.attr:
            return getattr(obj, self.attr, self.default)
        return getattr(obj, f'_prop_{self.name}', self.default)

    @_serialized_state_mutation
    def __set__(self, obj, value):
        storage = self.attr or f'_prop_{self.name}'
        old = getattr(obj, storage, _SENTINEL)
        if old is not _SENTINEL:
            if old is value:
                return
            try:
                if _values_equal(old, value):
                    return
            except Exception:
                pass
        object.__setattr__(obj, storage, value)

        handle = getattr(obj, '_aurora_handle', 0)
        def push_prop_change():
            return bool(
                not _callback_mutation_requires_snapshot()
                and handle
                and _aurora_active()
                and self._push_binary(handle, value)
            )

        _events.emit_prop_change(
            obj,
            self.name or storage,
            value,
            push_prop_change=push_prop_change,
            schedule_rebuild=_schedule_rebuild,
        )

    def _push_binary(self, handle, value):
        am = _get_aurora()
        if not am:
            return False
        if isinstance(value, bool):
            return am.set_bool(handle, self.prop_id, value)
        elif isinstance(value, int):
            return am.set_int(handle, self.prop_id, value)
        elif isinstance(value, float):
            return am.set_double(handle, self.prop_id, value)
        elif isinstance(value, str):
            return am.set_string(handle, self.prop_id, str(value))
        return False


_SENTINEL = object()


# ==================== Reactive State (Aurora Channel Routing) ====================


@dataclass(frozen=True)
class BinaryField:
    """Explicit ReactiveState field routed through an Aurora property.

    Legacy ``(initial_value, prop_id)`` declarations remain valid.  This
    descriptor removes tuple ambiguity for new code and validates the native
    property identifier and scalar value before the state becomes observable.
    """

    value: object
    prop_id: int

    def __post_init__(self):
        prop_id = int(normalize_finite_number(
            self.prop_id,
            owner="BinaryField",
            field="prop_id",
            minimum=1,
            maximum=0xFFFF,
            integer=True,
        ))
        value = self.value
        if not isinstance(value, (bool, int, float, str)):
            raise TypeError(
                "BinaryField.value must be bool, int, float, or str"
            )
        if isinstance(value, float):
            value = float(normalize_finite_number(
                value, owner="BinaryField", field="value"
            ))
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "prop_id", prop_id)


@dataclass(frozen=True)
class StateValue:
    """Force a ReactiveState initial value onto the normal JSON route.

    This is the additive escape for a legitimate two-item tuple whose second
    member is an integer, a shape historically interpreted as an Aurora field
    declaration.
    """

    value: object


def _reactive_state_requires_rebuild(state, field):
    if state_change_requires_rebuild(state, field):
        return True
    try:
        with _effect_registry_lock:
            declarations = []
            declarations.extend(_active_effects.values())
            declarations.extend(_active_computed_props.values())
            if _staged_effects is not None:
                declarations.extend(_staged_effects.values())
            if _staged_computed_props is not None:
                declarations.extend(_staged_computed_props.values())
            return any(
                declaration._state is state and str(field) in declaration._deps
                for declaration in declarations
            )
    except NameError:
        return False


def _prune_reactive_handle_subscriptions(
    session_token,
    generation=None,
    *,
    clear_session=False,
):
    """Eagerly release ReactiveState handles retired by an epoch change."""
    session_token = int(session_token or 0)
    target_generation = None if generation is None else int(generation)
    with _REACTIVE_STATES_LOCK:
        states = tuple(_REACTIVE_STATES)
    removed = 0
    for state in states:
        try:
            lock = object.__getattribute__(state, '_lock')
            with lock:
                fields = object.__getattribute__(state, '_fields')
                for field in fields.values():
                    doomed = [
                        handle
                        for handle, epoch in field.handles.items()
                        if epoch[0] == session_token
                        and (
                            clear_session
                            or target_generation is None
                            or epoch[1] != target_generation
                        )
                    ]
                    for handle in doomed:
                        field.handles.pop(handle, None)
                    removed += len(doomed)
        except (AttributeError, TypeError):
            continue
    if removed:
        _diagnostics.record(
            "reactive_state.handles_pruned",
            count=removed,
            session_token=session_token,
            generation=target_generation,
            clear_session=bool(clear_session),
        )
    return removed


class ReactiveState:
    """State with automatic binary/JSON channel routing per field.

    Fields declared as ``(initial_value, prop_id)`` tuples are routed
    through the Aurora binary fast-path when a handle is bound.  Plain
    values use the normal JSON rebuild path.

    Usage::

        state = appui.ReactiveState(
            count=0,                                    # JSON path
            slider_val=(0.5, aurora.PROP_SLIDER_VALUE), # binary path
        )
        state.slider_val = 0.75   # binary push (no rebuild)
        state.count = 42          # JSON rebuild
    """

    bind = _BindingDescriptor()

    class _Field:
        __slots__ = ('value', 'channel', 'handles', 'prop_id', '_suppress')

        def __init__(self, value, channel='json', handle=0, prop_id=0):
            self.value = value
            self.channel = channel
            self.handles = OrderedDict()
            if handle:
                self.handles[int(handle)] = (0, 0)
            self.prop_id = prop_id
            self._suppress = False

        @property
        def handle(self):
            """Compatibility view of the most recently bound handle."""
            return next(reversed(self.handles), 0) if self.handles else 0

        @handle.setter
        def handle(self, value):
            self.handles.clear()
            if value:
                self.handles[int(value)] = (0, 0)

    def __init__(self, **kwargs):
        fields = {}
        for k, v in kwargs.items():
            if isinstance(v, BinaryField):
                fields[k] = self._Field(v.value, 'auto', prop_id=v.prop_id)
            elif isinstance(v, StateValue):
                fields[k] = self._Field(v.value, 'json')
            elif isinstance(v, tuple) and len(v) == 2 and isinstance(v[1], int):
                fields[k] = self._Field(v[0], 'auto', prop_id=v[1])
            else:
                fields[k] = self._Field(v, 'json')
        object.__setattr__(self, '_fields', fields)
        object.__setattr__(self, '_lock', threading.Lock())
        object.__setattr__(
            self,
            '_field_revisions',
            {key: 0 for key in fields},
        )
        object.__setattr__(self, '_binding_owner_id', _allocate_binding_owner_id())
        object.__setattr__(self, '_appui_owner_session_token', 0)
        object.__setattr__(self, '_appui_owner_generation', 0)
        object.__setattr__(self, '_binding_namespace', _BindingNamespace(self))
        with _REACTIVE_STATES_LOCK:
            _REACTIVE_STATES.add(self)

    def __getattr__(self, key):
        _adopt_state_owner_on_read(self)
        lock = object.__getattribute__(self, '_lock')
        with lock:
            fields = object.__getattribute__(self, '_fields')
            if key in fields:
                value = fields[key].value
                record_state_read(self, key)
                return value
        raise AttributeError(f"ReactiveState has no attribute '{key}'")

    def get(self, key, default=None):
        """Safe access that never raises."""
        _adopt_state_owner_on_read(self)
        lock = object.__getattribute__(self, '_lock')
        with lock:
            fields = object.__getattribute__(self, '_fields')
            f = fields.get(key)
            if f is not None:
                record_state_read(self, key)
                return f.value
            return default

    @_serialized_state_mutation
    def __setattr__(self, key, value):
        binary_available = False
        push_binary_change = None
        lock = object.__getattribute__(self, '_lock')
        with lock:
            fields = object.__getattribute__(self, '_fields')
            if key not in fields:
                fields[key] = self._Field(value, 'json')
            else:
                field = fields[key]

                if field._suppress:
                    field.value = value
                    revisions = object.__getattribute__(self, '_field_revisions')
                    revisions[key] = revisions.get(key, 0) + 1
                    return

                old = field.value
                if old is value:
                    return
                try:
                    if _values_equal(old, value):
                        return
                except Exception:
                    pass
                field.value = value
                handles = self._live_handles_locked(field)
                binary_available = self._uses_live_binary_field(
                    field, handles=handles
                )
                if binary_available:
                    push_binary_change = (
                        lambda field=field, value=value, handles=handles:
                        self._push_field(field, value, handles=handles)
                    )
            revisions = object.__getattribute__(self, '_field_revisions')
            revisions[key] = revisions.get(key, 0) + 1

        _mark_presentation_fields_animated([key])
        _events.emit_reactive_state_change(
            self,
            key,
            value,
            binary_available=binary_available,
            push_binary_change=push_binary_change,
            push_state_change=push_state_change,
            push_presentation_change=push_presentation_state_changes,
            requires_rebuild=_reactive_state_requires_rebuild,
            schedule_rebuild=_schedule_rebuild,
            fallback_rebuild=_aurora_fallback_rebuild,
        )

    def __getitem__(self, key):
        return self.__getattr__(key)

    def __setitem__(self, key, value):
        self.__setattr__(key, value)

    def _live_handles_locked(self, field):
        owner_epoch = (
            int(object.__getattribute__(self, '_appui_owner_session_token')),
            int(object.__getattribute__(self, '_appui_owner_generation')),
        )
        stale = []
        live = []
        for handle, epoch in field.handles.items():
            if epoch == (0, 0) and owner_epoch != (0, 0):
                field.handles[handle] = owner_epoch
                epoch = owner_epoch
            if owner_epoch != (0, 0) and epoch != owner_epoch:
                stale.append(handle)
            else:
                live.append(handle)
        for handle in stale:
            field.handles.pop(handle, None)
        if stale:
            _diagnostics.record(
                "reactive_state.handles_pruned",
                count=len(stale),
                session_token=owner_epoch[0],
                generation=owner_epoch[1],
            )
        return tuple(live)

    def _uses_live_binary_field(self, field, *, handles=None):
        handles = (
            self._live_handles_locked(field)
            if handles is None else tuple(handles)
        )
        return (
            not _callback_mutation_requires_snapshot()
            and field.channel in ('binary', 'auto')
            and bool(handles)
            and _aurora_active()
        )

    @_serialized_state_mutation
    def _accept_callback(self, key, value):
        """Update a field from Swift without write-back loops.

        JSON-routed fields still schedule a rebuild so sibling views,
        computed values, and effects stay in sync. Live Aurora-bound
        fields skip the rebuild and let Swift keep rendering locally.
        """
        skip_rebuild = False
        push_binary_change = None
        lock = object.__getattribute__(self, '_lock')
        with lock:
            fields = object.__getattribute__(self, '_fields')
            if key not in fields:
                return
            field = fields[key]
            old = field.value
            if old is value:
                return
            try:
                if _values_equal(old, value):
                    return
            except Exception:
                pass
            field._suppress = True
            try:
                field.value = value
            finally:
                field._suppress = False
            revisions = object.__getattribute__(self, '_field_revisions')
            revisions[key] = revisions.get(key, 0) + 1
            handles = self._live_handles_locked(field)
            skip_rebuild = self._uses_live_binary_field(
                field, handles=handles
            )
            if skip_rebuild:
                push_binary_change = (
                    lambda field=field, value=value, handles=handles:
                    self._push_field(field, value, handles=handles)
                )
        _events.emit_reactive_callback_change(
            self,
            key,
            value,
            skip_rebuild=skip_rebuild,
            push_binary_change=push_binary_change,
            push_state_change=push_state_change,
            push_presentation_change=push_presentation_state_changes,
            requires_rebuild=_reactive_state_requires_rebuild,
            schedule_rebuild=_schedule_rebuild,
        )

    def bind_handles(self, **bindings):
        """Bind Aurora handles to binary-routed fields.

        Call after Aurora is activated::

            state.bind_handles(slider_val=aurora.register_node("0.1"))
        """
        lock = object.__getattribute__(self, '_lock')
        _adopt_state_owner_on_read(self)
        with lock:
            fields = object.__getattribute__(self, '_fields')
            for key, handle in bindings.items():
                if key in fields:
                    field = fields[key]
                    self._live_handles_locked(field)
                    try:
                        handle = int(handle)
                    except (TypeError, ValueError, OverflowError) as exc:
                        raise TypeError(
                            f"ReactiveState handle for {key!r} must be an integer"
                        ) from exc
                    if handle < 0:
                        raise ValueError(
                            f"ReactiveState handle for {key!r} must be zero or greater"
                        )
                    if handle == 0:
                        field.handles.clear()
                        continue
                    epoch = (
                        int(object.__getattribute__(
                            self, '_appui_owner_session_token'
                        )),
                        int(object.__getattribute__(
                            self, '_appui_owner_generation'
                        )),
                    )
                    field.handles[handle] = epoch
                    field.handles.move_to_end(handle)
                    if field.channel == 'json':
                        field.channel = 'auto'

    def _push_field(self, field, value, *, handles=None):
        am = _get_aurora()
        if not am:
            return False
        if handles is None:
            lock = object.__getattribute__(self, '_lock')
            with lock:
                handles = self._live_handles_locked(field)
        handles = tuple(handles)
        if not handles:
            return False
        failed = []
        for handle in handles:
            if isinstance(value, bool):
                ok = am.set_bool(handle, field.prop_id, value)
            elif isinstance(value, float):
                ok = am.set_double(handle, field.prop_id, value)
            elif isinstance(value, int):
                ok = am.set_int(handle, field.prop_id, value)
            elif isinstance(value, str):
                ok = am.set_string(handle, field.prop_id, str(value))
            else:
                return False
            if not ok:
                failed.append(handle)
        if failed:
            lock = object.__getattribute__(self, '_lock')
            with lock:
                for handle in failed:
                    field.handles.pop(handle, None)
            _diagnostics.record(
                "reactive_state.handle_push_failed",
                failed=len(failed),
                subscribed=len(handles),
            )
            return False
        return True

    @_serialized_state_mutation
    def batch_update(self, **kwargs):
        """Update multiple values in one pass, triggering only one rebuild."""
        changes = []
        lock = object.__getattribute__(self, '_lock')
        with lock:
            fields = object.__getattribute__(self, '_fields')
            for k, v in kwargs.items():
                if k not in fields:
                    fields[k] = self._Field(v, 'json')
                    changes.append((k, v, False, None))
                    continue
                field = fields[k]
                old = field.value
                if _values_equal(old, v):
                    continue
                field.value = v
                handles = self._live_handles_locked(field)
                binary_available = self._uses_live_binary_field(
                    field, handles=handles
                )
                push_binary_change = None
                if binary_available:
                    push_binary_change = (
                        lambda field=field, value=v, handles=handles:
                        self._push_field(field, value, handles=handles)
                    )
                changes.append((k, v, binary_available, push_binary_change))
            revisions = object.__getattribute__(self, '_field_revisions')
            for key, _, _, _ in changes:
                revisions[key] = revisions.get(key, 0) + 1
        if not changes:
            return
        _mark_presentation_fields_animated([field for field, _, _, _ in changes])
        _events.emit_reactive_state_batch_change(
            self,
            changes,
            push_state_change=push_state_change,
            push_presentation_change=push_presentation_state_changes,
            partition_presentation_fields=_partition_presentation_fields,
            requires_rebuild=_reactive_state_requires_rebuild,
            schedule_rebuild=_schedule_rebuild,
            fallback_rebuild=_aurora_fallback_rebuild,
        )

    def to_dict(self):
        _adopt_state_owner_on_read(self)
        lock = object.__getattribute__(self, '_lock')
        with lock:
            fields = object.__getattribute__(self, '_fields')
            return _detached_state_value({k: f.value for k, f in fields.items()})


def bind(state, field_name, *, parse=None, format=None, validate=None,
         codec=None):
    """Create a stable two-way Binding for interactive components.

    Binding is a ``dict`` subclass exposing ``value`` and ``on_change``, so
    existing unpacking into Slider, Toggle, TextField, etc. remains valid.

    With ``ReactiveState``, callback updates avoid Aurora write-back
    loops. JSON-routed fields still rebuild the Python tree; active
    Aurora-bound fields stay on the fast-path::

        Slider(**bind(state, 'volume'))

    Optional hooks (all backward compatible — omit them for the classic
    behavior):

    - ``parse``: ``incoming -> stored`` transform applied before write-back
      (e.g. ``parse=int`` for a numeric TextField). If it raises, the write is
      rejected so the field keeps its last valid value.
    - ``format``: ``stored -> display`` transform applied when reading.
    - ``validate``: ``incoming -> bool`` guard; a falsy result rejects the
      write without mutating state.
    """
    try:
        namespace = object.__getattribute__(state, '_binding_namespace')
    except (AttributeError, TypeError):
        namespace = None
    if not isinstance(namespace, _BindingNamespace):
        raise TypeError("bind() state must be an appui.State or ReactiveState")
    return namespace(
        field_name,
        parse=parse,
        format=format,
        validate=validate,
        codec=codec,
    )


# ==================== Computed / Effect / Ref ====================

_effect_registry_lock = threading.RLock()
_pending_effects = OrderedDict()
_active_effects = OrderedDict()
_staged_effects = None
_pending_computed_props = OrderedDict()
_active_computed_props = OrderedDict()
_staged_computed_props = None
_effect_session_active = False
_active_static_effect_keys = set()
_active_static_computed_keys = set()
_staged_static_effect_keys = None
_staged_static_computed_keys = None
_effect_stage_thread_id = None
_declaration_local = threading.local()


def _declaration_identity(kind, state, func):
    code = getattr(func, "__code__", None)
    owner = getattr(state, "_binding_owner_id", id(state))
    if code is None:
        return (kind, owner, id(func))
    return (
        kind,
        owner,
        os.path.realpath(code.co_filename),
        int(code.co_firstlineno),
        str(getattr(func, "__qualname__", getattr(func, "__name__", ""))),
        bytes(code.co_code),
    )


def _validated_dependencies(state, depends_on):
    values = normalize_sequence(
        depends_on,
        owner="computed/effect",
        field="depends_on",
        optional=False,
        allow_set=True,
        max_items=1024,
    )
    deps = tuple(str(name) for name in values)
    if not deps or any(not name for name in deps):
        raise ValueError("depends_on must contain at least one non-empty field name")
    try:
        known = set(object.__getattribute__(state, "_data"))
    except AttributeError:
        try:
            known = set(object.__getattribute__(state, "_fields"))
        except AttributeError:
            raise TypeError(
                "computed/effect state must be an appui.State or ReactiveState"
            ) from None
    missing = tuple(name for name in deps if name not in known)
    if missing:
        raise ValueError(
            "Unknown reactive dependency field(s): " + ", ".join(missing)
        )
    return deps


def _declaration_generation_active():
    return bool(getattr(_declaration_local, "active", False))


def _normal_generation_buckets():
    return (
        getattr(_declaration_local, "effects", None),
        getattr(_declaration_local, "computed", None),
    )


def _effect_cleanup(effect, reason):
    try:
        effect.teardown()
    except Exception as exc:
        _diagnostics.record(
            "effect.cleanup_failed",
            reason=str(reason),
            error=str(exc),
        )
        _report_error()


def _cleanup_effects(effects, reason):
    seen = set()
    for effect in effects:
        if id(effect) in seen:
            continue
        seen.add(id(effect))
        _effect_cleanup(effect, reason)


class Ref:
    """A mutable reference that does NOT trigger rebuilds.

    Usage::

        counter = appui.Ref(0)
        counter.current = 42   # no rebuild
        print(counter.current)  # 42
    """
    __slots__ = ('current',)

    def __init__(self, initial=None):
        self.current = initial


class _ComputedProp:
    __slots__ = ('_state', '_deps', '_func', '_cache', '_dep_snapshot', '_key')

    def __init__(self, state, deps, func, key):
        self._state = state
        self._deps = deps
        self._func = func
        self._cache = _UNSET
        self._dep_snapshot = None
        self._key = key

    def get(self):
        snap = self._take_snapshot()
        if self._cache is not _UNSET and _values_equal(snap, self._dep_snapshot):
            return self._cache
        self._dep_snapshot = snap
        self._cache = self._func()
        return self._cache

    def _take_snapshot(self):
        try:
            data = object.__getattribute__(self._state, '_data')
            return tuple(_detached_state_value(data[k]) for k in self._deps)
        except AttributeError:
            fields = object.__getattribute__(self._state, '_fields')
            return tuple(
                _detached_state_value(fields[k].value) for k in self._deps
            )

_UNSET = object()


def computed(state, depends_on):
    """Decorator: cached derived value, recomputed only when deps change.

    Usage::

        @appui.computed(state, depends_on=['items', 'filter_text'])
        def filtered():
            return [i for i in state.items if state.filter_text in str(i)]

        # In body():  filtered()  -> returns cached list
    """
    deps = _validated_dependencies(state, depends_on)

    def decorator(func):
        if not callable(func):
            raise TypeError("@computed can only decorate a callable")
        key = _declaration_identity("computed", state, func)
        with _effect_registry_lock:
            staged_owned = (
                _staged_computed_props is not None
                and _effect_stage_thread_id == threading.get_ident()
            )
            if staged_owned:
                prop = _ComputedProp(state, deps, func, key)
                _staged_computed_props[key] = prop
                if not _declaration_generation_active():
                    _staged_static_computed_keys.add(key)
            elif _declaration_generation_active():
                _, candidate = _normal_generation_buckets()
                prop = _active_computed_props.get(key)
                if prop is None or prop._state is not state or prop._deps != deps:
                    prop = _ComputedProp(state, deps, func, key)
                else:
                    prop._func = func
                candidate[key] = prop
            elif _effect_session_active:
                prop = _active_computed_props.get(key)
                if prop is None:
                    prop = _ComputedProp(state, deps, func, key)
                else:
                    prop._func = func
                _active_computed_props[key] = prop
                _active_static_computed_keys.add(key)
            else:
                prop = _pending_computed_props.get(key)
                if prop is None:
                    prop = _ComputedProp(state, deps, func, key)
                else:
                    prop._func = func
                _pending_computed_props[key] = prop
        def wrapper():
            return prop.get()
        wrapper._computed = prop
        return wrapper
    return decorator


class _Effect:
    __slots__ = ('_state', '_deps', '_func', '_cleanup', '_dep_snapshot', '_key')

    def __init__(self, state, deps, func, key):
        self._state = state
        self._deps = deps
        self._func = func
        self._cleanup = None
        self._dep_snapshot = None
        self._key = key

    def check_and_run(self):
        try:
            data = object.__getattribute__(self._state, '_data')
            snap = tuple(_detached_state_value(data[k]) for k in self._deps)
        except AttributeError:
            fields = object.__getattribute__(self._state, '_fields')
            snap = tuple(
                _detached_state_value(fields[k].value) for k in self._deps
            )
        if _values_equal(snap, self._dep_snapshot):
            return
        self._dep_snapshot = snap
        if self._cleanup and callable(self._cleanup):
            try:
                self._cleanup()
            except Exception as exc:
                _diagnostics.record(
                    "effect.cleanup_failed",
                    reason="dependency_changed",
                    error=str(exc),
                )
                _report_error()
        try:
            result = self._func()
            self._cleanup = result if callable(result) else None
        except Exception:
            _report_error()

    def teardown(self):
        if self._cleanup and callable(self._cleanup):
            try:
                self._cleanup()
            except Exception as exc:
                _diagnostics.record(
                    "effect.cleanup_failed",
                    reason="teardown",
                    error=str(exc),
                )
                _report_error()
            self._cleanup = None


def effect(state, depends_on):
    """Decorator: run a side-effect when deps change (after each rebuild).

    The decorated function may return a cleanup callable, which is invoked
    before the next run or on teardown::

        @appui.effect(state, depends_on=['tab'])
        def on_tab_change():
            print(f'Switched to tab {state.tab}')
            return lambda: print('cleanup')
    """
    deps = _validated_dependencies(state, depends_on)

    def decorator(func):
        if not callable(func):
            raise TypeError("@effect can only decorate a callable")
        key = _declaration_identity("effect", state, func)
        with _effect_registry_lock:
            staged_owned = (
                _staged_effects is not None
                and _effect_stage_thread_id == threading.get_ident()
            )
            if staged_owned:
                eff = _Effect(state, deps, func, key)
                _staged_effects[key] = eff
                if not _declaration_generation_active():
                    _staged_static_effect_keys.add(key)
            elif _declaration_generation_active():
                candidate, _ = _normal_generation_buckets()
                eff = _active_effects.get(key)
                if eff is None or eff._state is not state or eff._deps != deps:
                    eff = _Effect(state, deps, func, key)
                else:
                    eff._func = func
                candidate[key] = eff
            elif _effect_session_active:
                eff = _active_effects.get(key)
                if eff is None:
                    eff = _Effect(state, deps, func, key)
                else:
                    eff._func = func
                _active_effects[key] = eff
                _active_static_effect_keys.add(key)
            else:
                eff = _pending_effects.get(key)
                if eff is None:
                    eff = _Effect(state, deps, func, key)
                else:
                    eff._func = func
                _pending_effects[key] = eff
        return func
    return decorator


def _begin_declaration_generation():
    """Start one body-declaration candidate alongside dependency capture."""
    if _declaration_generation_active():
        raise RuntimeError("AppUI declaration generation is already active")
    _declaration_local.active = True
    _declaration_local.effects = OrderedDict()
    _declaration_local.computed = OrderedDict()


def _commit_declaration_generation():
    """Publish normal body declarations after native generation commit."""
    global _active_effects, _active_computed_props
    effects, computed_props = _normal_generation_buckets()
    if not _declaration_generation_active():
        return
    staged_owned = (
        _staged_effects is not None
        and _effect_stage_thread_id == threading.get_ident()
    )
    try:
        if staged_owned:
            return
        with _effect_registry_lock:
            static_effects = OrderedDict(
                (key, value) for key, value in _active_effects.items()
                if key in _active_static_effect_keys
            )
            next_effects = OrderedDict(static_effects)
            next_effects.update(effects or {})
            retired = [
                value for key, value in _active_effects.items()
                if key not in next_effects
            ]
            static_computed = OrderedDict(
                (key, value) for key, value in _active_computed_props.items()
                if key in _active_static_computed_keys
            )
            next_computed = OrderedDict(static_computed)
            next_computed.update(computed_props or {})
            _active_effects = next_effects
            _active_computed_props = next_computed
        _cleanup_effects(retired, "declaration_retired")
    finally:
        _declaration_local.active = False
        _declaration_local.effects = None
        _declaration_local.computed = None


def _abort_declaration_generation():
    """Discard a failed body-declaration candidate without touching active."""
    effects, _ = _normal_generation_buckets()
    if not _declaration_generation_active():
        return
    staged_owned = (
        _staged_effects is not None
        and _effect_stage_thread_id == threading.get_ident()
    )
    _declaration_local.active = False
    _declaration_local.effects = None
    _declaration_local.computed = None
    if not staged_owned:
        active_ids = {id(value) for value in _active_effects.values()}
        _cleanup_effects(
            (value for value in (effects or {}).values()
             if id(value) not in active_ids),
            "declaration_aborted",
        )


def _activate_pending_effects():
    """Atomically make declarations created before run() session-owned."""
    global _pending_effects, _active_effects
    global _pending_computed_props, _active_computed_props
    global _effect_session_active
    global _active_static_effect_keys, _active_static_computed_keys
    with _effect_registry_lock:
        stale = tuple(_active_effects.values())
        _active_effects = _pending_effects
        _pending_effects = OrderedDict()
        _active_computed_props = _pending_computed_props
        _pending_computed_props = OrderedDict()
        _active_static_effect_keys = set(_active_effects)
        _active_static_computed_keys = set(_active_computed_props)
        _effect_session_active = True
    _cleanup_effects(stale, "session_replaced")


def _begin_effect_stage():
    """Route hot-reload declarations into an isolated candidate registry."""
    global _staged_effects, _staged_computed_props
    global _staged_static_effect_keys, _staged_static_computed_keys
    global _effect_stage_thread_id
    with _effect_registry_lock:
        if _staged_effects is not None:
            raise RuntimeError("AppUI effect hot-reload stage is already active")
        _staged_effects = OrderedDict()
        _staged_computed_props = OrderedDict()
        _staged_static_effect_keys = set()
        _staged_static_computed_keys = set()
        _effect_stage_thread_id = threading.get_ident()


def _commit_effect_stage():
    """Replace active effects only after the candidate generation validates."""
    global _active_effects, _active_computed_props
    global _staged_effects, _staged_computed_props
    global _active_static_effect_keys, _active_static_computed_keys
    global _staged_static_effect_keys, _staged_static_computed_keys
    global _effect_stage_thread_id
    with _effect_registry_lock:
        if _staged_effects is None:
            raise RuntimeError("AppUI effect hot-reload stage is not active")
        retired = tuple(_active_effects.values())
        _active_effects = _staged_effects
        _active_computed_props = _staged_computed_props or OrderedDict()
        _active_static_effect_keys = set(_staged_static_effect_keys or ())
        _active_static_computed_keys = set(
            _staged_static_computed_keys or ()
        )
        _staged_effects = None
        _staged_computed_props = None
        _staged_static_effect_keys = None
        _staged_static_computed_keys = None
        _effect_stage_thread_id = None
    _cleanup_effects(retired, "hot_reload_committed")


def _abort_effect_stage():
    """Discard a failed candidate without disturbing mounted effects."""
    global _staged_effects, _staged_computed_props
    global _staged_static_effect_keys, _staged_static_computed_keys
    global _effect_stage_thread_id
    with _effect_registry_lock:
        discarded = tuple((_staged_effects or {}).values())
        _staged_effects = None
        _staged_computed_props = None
        _staged_static_effect_keys = None
        _staged_static_computed_keys = None
        _effect_stage_thread_id = None
    _cleanup_effects(discarded, "hot_reload_aborted")


def _abort_pending_effects():
    """Discard top-level declarations when a script never reached run()."""
    global _pending_effects, _pending_computed_props
    with _effect_registry_lock:
        discarded = tuple(_pending_effects.values())
        _pending_effects = OrderedDict()
        _pending_computed_props = OrderedDict()
    _cleanup_effects(discarded, "pending_run_aborted")


def _run_effects():
    """Run all registered effects whose deps have changed."""
    with _effect_registry_lock:
        effects = tuple(_active_effects.values())
    for eff in effects:
        eff.check_and_run()


def _teardown_effects():
    """Clean up declarations owned by the session that just ended."""
    global _pending_effects, _active_effects, _staged_effects
    global _pending_computed_props, _active_computed_props
    global _staged_computed_props, _effect_session_active
    global _active_static_effect_keys, _active_static_computed_keys
    global _staged_static_effect_keys, _staged_static_computed_keys
    global _effect_stage_thread_id
    with _effect_registry_lock:
        effects = (
            tuple(_active_effects.values())
            + tuple((_staged_effects or {}).values())
            + tuple(_pending_effects.values())
        )
        _pending_effects = OrderedDict()
        _active_effects = OrderedDict()
        _staged_effects = None
        _pending_computed_props = OrderedDict()
        _active_computed_props = OrderedDict()
        _staged_computed_props = None
        _active_static_effect_keys = set()
        _active_static_computed_keys = set()
        _staged_static_effect_keys = None
        _staged_static_computed_keys = None
        _effect_stage_thread_id = None
        _effect_session_active = False
    _cleanup_effects(effects, "session_teardown")
    _abort_declaration_generation()
    _stop_timeline_refresh()
