"""Unified AppUI runtime event dispatcher.

This is the migration point away from scattered direct rebuild scheduling.
State writes, binding callbacks, and Swift callbacks should flow through this
module first, then route to dynamic-slot pushes or a coalesced rebuild.
"""

from __future__ import annotations

from contextlib import contextmanager
import contextvars
from dataclasses import dataclass, field
import threading
from typing import Any, Callable, Iterable, Mapping

import appui_diagnostics as _diagnostics


@dataclass(frozen=True)
class AppUIEvent:
    """A normalized AppUI runtime event."""

    sequence: int
    kind: str
    source: str
    target: str
    transaction_id: str
    payload: Mapping[str, Any] = field(default_factory=dict)


_lock = threading.RLock()
_transaction_id = contextvars.ContextVar("appui_event_transaction_id", default="")
_transaction_kind = contextvars.ContextVar("appui_event_transaction_kind", default="")
_atomic_ui_batch = contextvars.ContextVar("appui_atomic_ui_batch", default=None)
_sequence = 0
_events: list[AppUIEvent] = []
_MAX_EVENTS = 512


@dataclass
class _AtomicUIBatch:
    depth: int = 1
    deferred_writes: int = 0


def begin_atomic_ui_transaction() -> bool:
    """Begin a thread-local UI transaction; return True for the outermost."""
    batch = _atomic_ui_batch.get()
    if batch is not None:
        batch.depth += 1
        return False
    _atomic_ui_batch.set(_AtomicUIBatch())
    dispatch(
        "ui_transaction.begin",
        source="appui.transaction",
        target="root",
    )
    return True


def end_atomic_ui_transaction(*, succeeded: bool) -> tuple[bool, int]:
    """End one nesting level and return ``(outermost, deferred_writes)``."""
    batch = _atomic_ui_batch.get()
    if batch is None:
        return False, 0
    batch.depth -= 1
    if batch.depth > 0:
        return False, batch.deferred_writes
    deferred = batch.deferred_writes
    _atomic_ui_batch.set(None)
    dispatch(
        "ui_transaction.end",
        source="appui.transaction",
        target="root",
        succeeded=bool(succeeded),
        deferred_writes=deferred,
    )
    return True, deferred


def atomic_ui_transaction_active() -> bool:
    return _atomic_ui_batch.get() is not None


def _defer_atomic_route(target: str, *, reason: str) -> bool:
    batch = _atomic_ui_batch.get()
    if batch is None:
        return False
    batch.deferred_writes += 1
    dispatch(
        "runtime.route",
        source="event_dispatcher",
        target=target,
        route="deferred_atomic_transaction",
        reason=reason,
    )
    return True


def reset() -> None:
    """Clear event history for focused tests."""
    global _sequence
    with _lock:
        _sequence = 0
        _events.clear()
    _transaction_id.set("")
    _transaction_kind.set("")
    _atomic_ui_batch.set(None)


def current_transaction_id() -> str:
    return _transaction_id.get()


@contextmanager
def transaction(kind: str, source: str = "runtime", **payload: Any):
    """Group related AppUI events under one transaction id."""
    existing = current_transaction_id()
    if existing:
        yield existing
        return

    transaction_id = _next_transaction_id()
    id_token = _transaction_id.set(transaction_id)
    kind_token = _transaction_kind.set(kind)
    dispatch("transaction.begin", source=source, target=kind, **payload)
    try:
        yield transaction_id
    finally:
        dispatch("transaction.end", source=source, target=kind)
        _transaction_id.reset(id_token)
        _transaction_kind.reset(kind_token)


def dispatch(kind: str, source: str, target: str = "", **payload: Any) -> AppUIEvent:
    """Record a normalized AppUI event and mirror it to diagnostics."""
    global _sequence
    with _lock:
        _sequence += 1
        event = AppUIEvent(
            sequence=_sequence,
            kind=kind,
            source=source,
            target=target,
            transaction_id=current_transaction_id(),
            payload=dict(payload),
        )
        _events.append(event)
        if len(_events) > _MAX_EVENTS:
            del _events[:len(_events) - _MAX_EVENTS]

    diagnostic_fields = {
        "event_kind": event.kind,
        "source": event.source,
        "target": event.target,
        "transaction_id": event.transaction_id,
        "sequence": event.sequence,
    }
    diagnostic_fields.update(_diagnostic_payload(payload))
    _diagnostics.record("event.dispatch", **diagnostic_fields)
    return event


def emit_state_change(
    state: Any,
    field: str,
    *,
    force_rebuild: bool,
    schedule_rebuild: Callable[[], None],
    push_state_change: Callable[[Any, str], bool],
    push_presentation_change: Callable[[Any, Iterable[str]], bool] | None = None,
    source: str = "State.__setattr__",
) -> bool:
    """Route one State field mutation through the event dispatcher."""
    target = _state_target(state, field)
    dispatch(
        "state.write",
        source=source,
        target=target,
        state_id=id(state),
        field=field,
        force_rebuild=force_rebuild,
    )
    if _defer_atomic_route(target, reason="state_write"):
        return False
    if force_rebuild:
        dispatch("state.route", source="event_dispatcher", target=target, route="rebuild", reason="forced")
        schedule_rebuild()
        return False
    if push_presentation_change and push_presentation_change(state, (field,)):
        dispatch(
            "state.route",
            source="event_dispatcher",
            target=target,
            route="presentation_coordinator",
        )
        _diagnostics.record_route(_diagnostics.ROUTE_COORDINATOR)
        return True
    if push_state_change(state, field):
        dispatch("state.route", source="event_dispatcher", target=target, route="dynamic_slot")
        _diagnostics.record_route(_diagnostics.ROUTE_DYNAMIC_SLOT)
        return True
    dispatch("state.route", source="event_dispatcher", target=target, route="rebuild", reason="no_dynamic_slot")
    schedule_rebuild()
    return False


def emit_state_batch_change(
    state: Any,
    fields: Iterable[str],
    *,
    force_rebuild: bool,
    schedule_rebuild: Callable[[], None],
    push_state_change: Callable[[Any, str], bool],
    push_presentation_change: Callable[[Any, Iterable[str]], bool] | None = None,
    partition_presentation_fields: Callable[
        [Iterable[str]],
        tuple[tuple[str, ...], tuple[str, ...]],
    ] | None = None,
    source: str = "State.batch_update",
) -> bool:
    """Route a coalesced State batch mutation through one event."""
    field_tuple = tuple(fields)
    target = f"state:{id(state)}"
    dispatch(
        "state.batch_write",
        source=source,
        target=target,
        state_id=id(state),
        fields=field_tuple,
        force_rebuild=force_rebuild,
    )
    if _defer_atomic_route(target, reason="state_batch_write"):
        return False
    if force_rebuild:
        dispatch("state.route", source="event_dispatcher", target=target, route="rebuild", reason="forced")
        schedule_rebuild()
        return False

    if partition_presentation_fields is not None:
        presentation_fields, content_fields = partition_presentation_fields(field_tuple)
    else:
        import appui_presentation as _presentation
        presentation_fields, content_fields = _presentation.split_presentation_fields(field_tuple)

    coordinator_ok = False
    if presentation_fields and push_presentation_change:
        coordinator_ok = push_presentation_change(state, presentation_fields)
        if coordinator_ok:
            dispatch(
                "state.route",
                source="event_dispatcher",
                target=target,
                route="presentation_coordinator",
                fields=presentation_fields,
            )

    if not content_fields:
        if coordinator_ok:
            return True
        dispatch("state.route", source="event_dispatcher", target=target, route="rebuild", reason="no_dynamic_slot")
        schedule_rebuild()
        return False

    if all(push_state_change(state, field) for field in content_fields):
        dispatch(
            "state.route",
            source="event_dispatcher",
            target=target,
            route="dynamic_slot" if not coordinator_ok else "presentation_coordinator+content_slot",
            content_fields=content_fields,
        )
        if coordinator_ok:
            _diagnostics.record_route(_diagnostics.ROUTE_COORDINATOR)
        _diagnostics.record_route(_diagnostics.ROUTE_DYNAMIC_SLOT)
        return True

    dispatch(
        "state.route",
        source="event_dispatcher",
        target=target,
        route="rebuild",
        reason="mixed_batch_content",
        coordinator_ok=coordinator_ok,
    )
    schedule_rebuild()
    return coordinator_ok


def emit_state_collection_change(
    state: Any,
    field: str,
    *,
    schedule_rebuild: Callable[[], None],
    source: str = "ObservableCollection.mutate",
) -> bool:
    """Route an in-place State collection mutation through the dispatcher."""
    target = _state_target(state, field)
    dispatch(
        "state.collection_write",
        source=source,
        target=target,
        state_id=id(state),
        field=field,
    )
    if _defer_atomic_route(target, reason="state_collection_write"):
        return False
    dispatch("state.route", source="event_dispatcher", target=target, route="rebuild", reason="collection_mutation")
    schedule_rebuild()
    return False


def emit_binding_change(
    state: Any,
    field: str,
    value: Any,
    apply_change: Callable[[Any], Any],
    *,
    source: str = "bind.on_change",
) -> Any:
    """Normalize a Swift control binding callback before applying it."""
    with transaction("binding.change", source=source, state_id=id(state), field=field):
        dispatch(
            "binding.change",
            source=source,
            target=_state_target(state, field),
            state_id=id(state),
            field=field,
            value_type=type(value).__name__,
        )
        return apply_change(value)


def emit_prop_change(
    owner: Any,
    field: str,
    value: Any,
    *,
    push_prop_change: Callable[[], bool],
    schedule_rebuild: Callable[[], None],
    source: str = "Prop.__set__",
) -> bool:
    """Route legacy Prop descriptor writes through the event dispatcher."""
    target = f"view:{id(owner)}.{field}"
    dispatch(
        "prop.write",
        source=source,
        target=target,
        view_type=type(owner).__name__,
        field=field,
        value_type=type(value).__name__,
    )
    if _defer_atomic_route(target, reason="prop_write"):
        return False
    if push_prop_change():
        dispatch("prop.route", source="event_dispatcher", target=target, route="aurora_prop")
        return True
    dispatch("prop.route", source="event_dispatcher", target=target, route="rebuild", reason="no_aurora_prop")
    schedule_rebuild()
    return False


def emit_rebuild_request(
    kind: str,
    *,
    source: str,
    target: str,
    schedule_rebuild: Callable[[], None],
    reason: str,
    **payload: Any,
) -> bool:
    """Record a runtime event that deliberately routes to a rebuild."""
    dispatch(kind, source=source, target=target, **payload)
    if _defer_atomic_route(target, reason=reason):
        return False
    dispatch("runtime.route", source="event_dispatcher", target=target, route="rebuild", reason=reason)
    schedule_rebuild()
    return False


def emit_rebuild_route(
    route_kind: str,
    *,
    source: str,
    target: str,
    schedule_rebuild: Callable[[], None],
    reason: str,
    **payload: Any,
) -> bool:
    """Record an already-classified route that requires a rebuild."""
    if _defer_atomic_route(target, reason=reason):
        dispatch(
            route_kind,
            source=source,
            target=target,
            route="deferred_atomic_transaction",
            reason=reason,
            **payload,
        )
        return False
    dispatch(route_kind, source=source, target=target, route="rebuild", reason=reason, **payload)
    schedule_rebuild()
    return False


def emit_reactive_state_change(
    state: Any,
    field: str,
    value: Any,
    *,
    binary_available: bool,
    push_binary_change: Callable[[], bool] | None,
    push_state_change: Callable[[Any, str], bool] | None,
    push_presentation_change: Callable[[Any, Iterable[str]], bool] | None = None,
    requires_rebuild: Callable[[Any, str], bool] | None = None,
    schedule_rebuild: Callable[[], None],
    fallback_rebuild: Callable[[], None] | None = None,
    source: str = "ReactiveState.__setattr__",
) -> bool:
    """Route ReactiveState mutations through one event path."""
    target = _state_target(state, field)
    dispatch(
        "reactive_state.write",
        source=source,
        target=target,
        state_id=id(state),
        field=field,
        value_type=type(value).__name__,
        binary_available=binary_available,
    )
    if _defer_atomic_route(target, reason="reactive_state_write"):
        return False
    if binary_available:
        if push_binary_change is not None and push_binary_change():
            presentation_pushed = bool(
                push_presentation_change
                and push_presentation_change(state, (field,))
            )
            if requires_rebuild is not None and requires_rebuild(state, field):
                dispatch(
                    "reactive_state.route",
                    source="event_dispatcher",
                    target=target,
                    route="rebuild",
                    reason="dependent_consumer",
                )
                schedule_rebuild()
                return False
            dynamic_pushed = bool(
                push_state_change is not None
                and push_state_change(state, field)
            )
            dispatch(
                "reactive_state.route",
                source="event_dispatcher",
                target=target,
                route="aurora_fanout" if dynamic_pushed else "aurora_binary",
                presentation_pushed=presentation_pushed,
            )
            if dynamic_pushed:
                _diagnostics.record_route(_diagnostics.ROUTE_DYNAMIC_SLOT)
            return True
        dispatch("reactive_state.route", source="event_dispatcher", target=target, route="rebuild", reason="binary_push_failed")
        if fallback_rebuild is not None:
            fallback_rebuild()
        else:
            schedule_rebuild()
        return False
    if push_presentation_change and push_presentation_change(state, (field,)):
        dispatch("reactive_state.route", source="event_dispatcher", target=target, route="presentation_coordinator")
        return True
    if push_state_change is not None and push_state_change(state, field):
        dispatch("reactive_state.route", source="event_dispatcher", target=target, route="dynamic_slot")
        _diagnostics.record_route(_diagnostics.ROUTE_DYNAMIC_SLOT)
        return True
    reason = "no_dynamic_slot" if push_state_change is not None else "json_field"
    dispatch("reactive_state.route", source="event_dispatcher", target=target, route="rebuild", reason=reason)
    schedule_rebuild()
    return False


def emit_reactive_callback_change(
    state: Any,
    field: str,
    value: Any,
    *,
    skip_rebuild: bool,
    push_binary_change: Callable[[], bool] | None,
    push_state_change: Callable[[Any, str], bool] | None,
    push_presentation_change: Callable[[Any, Iterable[str]], bool] | None = None,
    requires_rebuild: Callable[[Any, str], bool] | None = None,
    schedule_rebuild: Callable[[], None],
    source: str = "ReactiveState._accept_callback",
) -> bool:
    """Route ReactiveState callback writes without write-back loops."""
    target = _state_target(state, field)
    dispatch(
        "reactive_state.callback_write",
        source=source,
        target=target,
        state_id=id(state),
        field=field,
        value_type=type(value).__name__,
        skip_rebuild=skip_rebuild,
    )
    if _defer_atomic_route(target, reason="reactive_callback_write"):
        return False
    if skip_rebuild:
        if push_binary_change is None or not push_binary_change():
            dispatch(
                "reactive_state.route",
                source="event_dispatcher",
                target=target,
                route="rebuild",
                reason="binary_fanout_failed",
            )
            schedule_rebuild()
            return False
        presentation_pushed = bool(
            push_presentation_change
            and push_presentation_change(state, (field,))
        )
        if requires_rebuild is not None and requires_rebuild(state, field):
            dispatch(
                "reactive_state.route",
                source="event_dispatcher",
                target=target,
                route="rebuild",
                reason="dependent_consumer",
            )
            schedule_rebuild()
            return False
        dynamic_pushed = bool(
            push_state_change is not None
            and push_state_change(state, field)
        )
        dispatch(
            "reactive_state.route",
            source="event_dispatcher",
            target=target,
            route=(
                "aurora_callback_fanout"
                if dynamic_pushed else "aurora_bound_callback"
            ),
            presentation_pushed=presentation_pushed,
        )
        if dynamic_pushed:
            _diagnostics.record_route(_diagnostics.ROUTE_DYNAMIC_SLOT)
        return True
    if push_state_change is not None and push_state_change(state, field):
        dispatch("reactive_state.route", source="event_dispatcher", target=target, route="dynamic_slot")
        _diagnostics.record_route(_diagnostics.ROUTE_DYNAMIC_SLOT)
        return True
    dispatch("reactive_state.route", source="event_dispatcher", target=target, route="rebuild", reason="callback_json_field")
    schedule_rebuild()
    return False


def emit_reactive_state_batch_change(
    state: Any,
    changes: Iterable[tuple[str, Any, bool, Callable[[], bool] | None]],
    *,
    push_state_change: Callable[[Any, str], bool] | None,
    push_presentation_change: Callable[[Any, Iterable[str]], bool] | None = None,
    partition_presentation_fields: Callable[
        [Iterable[str]],
        tuple[tuple[str, ...], tuple[str, ...]],
    ] | None = None,
    requires_rebuild: Callable[[Any, str], bool] | None = None,
    schedule_rebuild: Callable[[], None],
    fallback_rebuild: Callable[[], None] | None = None,
    source: str = "ReactiveState.batch_update",
) -> bool:
    """Route a ReactiveState batch mutation through one event."""
    change_tuple = tuple(changes)
    fields = tuple(field for field, _, _, _ in change_tuple)
    target = f"state:{id(state)}"
    dispatch(
        "reactive_state.batch_write",
        source=source,
        target=target,
        state_id=id(state),
        fields=fields,
    )
    if change_tuple and _defer_atomic_route(target, reason="reactive_state_batch_write"):
        return False
    if not change_tuple:
        dispatch("reactive_state.route", source="event_dispatcher", target=target, route="noop")
        return True

    registered_presentation_fields: set[str] = set()
    if partition_presentation_fields is not None:
        registered, _ = partition_presentation_fields(fields)
        registered_presentation_fields = {str(field) for field in registered}
    else:
        import appui_presentation as _presentation

    fallback_needed = False
    rebuild_needed = False
    presentation_fields = []
    content_fields = []
    for field, _, binary_available, push_binary_change in change_tuple:
        if binary_available:
            if push_binary_change is None or not push_binary_change():
                fallback_needed = True
                rebuild_needed = True
                continue
            if requires_rebuild is not None and requires_rebuild(state, field):
                rebuild_needed = True
                continue
            if (
                str(field) in registered_presentation_fields
                if partition_presentation_fields is not None
                else _presentation.is_presentation_field(field)
            ):
                presentation_fields.append(field)
            elif push_state_change is not None:
                push_state_change(state, field)
            continue
        if (
            str(field) in registered_presentation_fields
            if partition_presentation_fields is not None
            else _presentation.is_presentation_field(field)
        ):
            presentation_fields.append(field)
            continue
        content_fields.append(field)

    coordinator_ok = False
    if presentation_fields and push_presentation_change:
        coordinator_ok = push_presentation_change(state, tuple(presentation_fields))

    for field in content_fields:
        if push_state_change is not None and push_state_change(state, field):
            continue
        rebuild_needed = True

    if fallback_needed:
        dispatch("reactive_state.route", source="event_dispatcher", target=target, route="rebuild", reason="binary_push_failed")
        if fallback_rebuild is not None:
            fallback_rebuild()
        else:
            schedule_rebuild()
        return False
    if rebuild_needed:
        dispatch(
            "reactive_state.route",
            source="event_dispatcher",
            target=target,
            route="rebuild",
            reason="no_dynamic_slot",
            coordinator_ok=coordinator_ok,
        )
        schedule_rebuild()
        return coordinator_ok
    route = "presentation_coordinator" if coordinator_ok and not content_fields else "fast_path"
    dispatch("reactive_state.route", source="event_dispatcher", target=target, route=route)
    return True


def emit_rebuild_schedule(
    source: str,
    *,
    force: bool = False,
    coalesced_in_callback: bool = False,
    coalesced_in_async_callback: bool = False,
) -> None:
    dispatch(
        "rebuild.schedule",
        source=source,
        target="root",
        force=force,
        coalesced_in_callback=coalesced_in_callback,
        coalesced_in_async_callback=coalesced_in_async_callback,
    )


def snapshot() -> dict[str, Any]:
    with _lock:
        return {
            "events": [
                {
                    "sequence": event.sequence,
                    "kind": event.kind,
                    "source": event.source,
                    "target": event.target,
                    "transaction_id": event.transaction_id,
                    "payload": dict(event.payload),
                }
                for event in _events
            ],
            "current_transaction_id": current_transaction_id(),
        }


def _state_target(state: Any, field: str) -> str:
    return f"state:{id(state)}.{field}"


def _next_transaction_id() -> str:
    with _lock:
        return f"tx-{_sequence + 1:x}"


def _diagnostic_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in payload.items():
        if isinstance(value, (str, int, float, bool, type(None), tuple)):
            fields[key] = value
        elif isinstance(value, list):
            fields[key] = tuple(value)
        else:
            fields[key] = type(value).__name__
    return fields


__all__ = [
    "atomic_ui_transaction_active",
    "begin_atomic_ui_transaction",
    "AppUIEvent",
    "current_transaction_id",
    "dispatch",
    "end_atomic_ui_transaction",
    "emit_binding_change",
    "emit_prop_change",
    "emit_reactive_callback_change",
    "emit_reactive_state_batch_change",
    "emit_reactive_state_change",
    "emit_rebuild_schedule",
    "emit_rebuild_request",
    "emit_rebuild_route",
    "emit_state_batch_change",
    "emit_state_collection_change",
    "emit_state_change",
    "reset",
    "snapshot",
    "transaction",
]
