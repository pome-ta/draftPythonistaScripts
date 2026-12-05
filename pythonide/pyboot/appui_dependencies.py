"""State dependency graph for AppUI dynamic slots.

The graph tracks two kinds of state reads:
- broad body reads, which require a normal rebuild on write;
- dynamic slot reads, which can be pushed through Aurora/C without rebuilding
  when Aurora is active and no broad body read depends on the same field.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import threading
from typing import Any, Callable

import appui_diagnostics as _diagnostics
from appui_schema import MODIFIER_SPEC_BY_NAME, VIEW_SPEC_BY_TYPE


@dataclass(frozen=True)
class StateKey:
    state_id: int
    field: str


@dataclass(frozen=True)
class SlotBinding:
    node_id: str
    bridge_type: str
    slot_name: str
    prop_id: int
    value_type: str
    dynamic_value: "DynamicValue"
    dependencies: frozenset[StateKey]
    modifier_id: int = 0
    modifier_index: int = -1


class DynamicValue:
    """A state-backed expression that can be lowered to a typed slot."""

    __slots__ = ("func", "value_type")

    def __init__(self, func: Callable[[], Any], value_type: str = "auto"):
        if not callable(func):
            raise TypeError("dynamic() expects a zero-argument callable")
        self.func = func
        self.value_type = value_type

    def evaluate(self) -> tuple[Any, frozenset[StateKey]]:
        stack = getattr(_local, "evaluation_stack", None)
        if stack is None:
            stack = set()
            _local.evaluation_stack = stack
        identity = id(self)
        if identity in stack:
            _diagnostics.record(
                "appui.binding_cycle",
                value_type=self.value_type,
            )
            raise RuntimeError("AppUI dynamic binding cycle detected")
        stack.add(identity)
        try:
            with _capture_slot_dependencies() as deps:
                value = self.func()
            return value, frozenset(deps)
        finally:
            stack.remove(identity)


_lock = threading.RLock()
_local = threading.local()
_slot_bindings: dict[
    StateKey,
    dict[tuple[str, int, int, int], SlotBinding],
] = {}
_body_dependencies: set[StateKey] = set()


def _current_graph():
    staged = getattr(_local, "generation_graph", None)
    if staged is not None:
        return staged
    return _slot_bindings, _body_dependencies


def dynamic(func: Callable[[], Any], value_type: str = "auto") -> DynamicValue:
    return DynamicValue(func, value_type=value_type)


def is_dynamic(value: Any) -> bool:
    return isinstance(value, DynamicValue)


def begin_generation() -> None:
    # Build into a thread-confined candidate. The mounted dependency graph is
    # replaced only after the native UI transaction commits successfully.
    _local.generation_graph = ({}, set())
    try:
        import appui_impl_state as _state
        _state._begin_declaration_generation()
    except ImportError:
        pass
    except Exception:
        _local.generation_graph = None
        raise
    try:
        import appui_presentation as _presentation
        _presentation.begin_presentation_binding_capture()
    except Exception:
        pass
    _diagnostics.record("dependency_graph.begin_generation")


def commit_generation() -> None:
    global _slot_bindings, _body_dependencies
    staged = getattr(_local, "generation_graph", None)
    if staged is None:
        return
    candidate_slots, candidate_body = staged
    with _lock:
        _slot_bindings = candidate_slots
        _body_dependencies = candidate_body
    _local.generation_graph = None
    try:
        import appui_impl_state as _state
        _state._commit_declaration_generation()
    except ImportError:
        pass
    _diagnostics.record("dependency_graph.commit_generation")


def abort_generation() -> None:
    if getattr(_local, "generation_graph", None) is None:
        return
    _local.generation_graph = None
    try:
        import appui_impl_state as _state
        _state._abort_declaration_generation()
    except ImportError:
        pass
    _diagnostics.record("dependency_graph.abort_generation")


@contextmanager
def capture_body_reads():
    old = getattr(_local, "capture_body", False)
    _local.capture_body = True
    try:
        yield
    finally:
        _local.capture_body = old


def record_state_read(state: Any, field: str) -> None:
    key = StateKey(id(state), field)
    deps = getattr(_local, "slot_dependencies", None)
    if deps is not None:
        deps.add(key)
        return
    if getattr(_local, "capture_body", False):
        with _lock:
            _, body_dependencies = _current_graph()
            body_dependencies.add(key)
        try:
            import appui_presentation as _presentation
            _presentation.note_presentation_state_read(state, field)
        except Exception:
            pass


def evaluate_view_slot(
    value: Any,
    *,
    node_id: str,
    bridge_type: str,
    slot_name: str,
) -> Any:
    if not isinstance(value, DynamicValue):
        return value
    spec = VIEW_SPEC_BY_TYPE.get(bridge_type)
    if spec is None:
        _diagnostics.record("dynamic_slot.unregistered_view", bridge_type=bridge_type)
        result, _ = value.evaluate()
        return result
    slot = next((item for item in spec.aurora_slots if item.name == slot_name), None)
    if slot is None:
        result, deps = value.evaluate()
        _register_structural_dependencies(
            deps,
            bridge_type=bridge_type,
            slot=slot_name,
        )
        return result
    result, deps = value.evaluate()
    _register_binding(SlotBinding(
        node_id=node_id,
        bridge_type=bridge_type,
        slot_name=slot_name,
        prop_id=slot.prop_id,
        value_type=value.value_type if value.value_type != "auto" else slot.value_type,
        dynamic_value=value,
        dependencies=deps,
    ))
    return result


def evaluate_modifier_slot(
    value: Any,
    *,
    node_id: str,
    modifier_type: str,
    field_name: str,
    modifier_index: int,
) -> Any:
    if not isinstance(value, DynamicValue):
        return value
    spec = MODIFIER_SPEC_BY_NAME.get(modifier_type)
    if spec is None:
        _diagnostics.record("dynamic_slot.unregistered_modifier", modifier=modifier_type)
        result, _ = value.evaluate()
        return result
    slot = next((item for item in spec.aurora_slots if item.name == field_name), None)
    if slot is None:
        result, deps = value.evaluate()
        _register_structural_dependencies(
            deps,
            modifier=modifier_type,
            slot=field_name,
        )
        return result
    if modifier_index < 0:
        _diagnostics.record(
            "dynamic_slot.invalid_modifier_index",
            modifier=modifier_type,
            slot=field_name,
        )
        result, _ = value.evaluate()
        return result
    result, deps = value.evaluate()
    _register_binding(SlotBinding(
        node_id=node_id,
        bridge_type=f"modifier:{modifier_type}",
        slot_name=field_name,
        prop_id=slot.prop_id,
        value_type=value.value_type if value.value_type != "auto" else slot.value_type,
        dynamic_value=value,
        dependencies=deps,
        modifier_id=spec.modifier_id,
        modifier_index=modifier_index,
    ))
    return result


def push_state_change(state: Any, field: str) -> bool:
    try:
        from appui_impl_core import _callback_mutation_requires_snapshot
        if _callback_mutation_requires_snapshot():
            _diagnostics.record(
                "dynamic_slot.staged",
                reason="callback_transaction",
                field=field,
            )
            return False
    except ImportError:
        pass
    key = StateKey(id(state), field)
    with _lock:
        slot_bindings, body_dependencies = _current_graph()
        has_body_dependency = key in body_dependencies
        bindings = list((slot_bindings.get(key) or {}).values())

    if has_body_dependency:
        _diagnostics.record(
            "dynamic_slot.requires_rebuild",
            reason="body_dependency",
            field=field,
        )
        return False
    if not bindings:
        return False

    pushed = 0
    for binding in bindings:
        try:
            value, deps = binding.dynamic_value.evaluate()
        except Exception:
            _diagnostics.record(
                "dynamic_slot.requires_rebuild",
                reason="evaluation_exception",
                field=field,
                node_id=binding.node_id,
                slot=binding.slot_name,
            )
            return False
        if deps != binding.dependencies:
            _diagnostics.record(
                "dynamic_slot.requires_rebuild",
                reason="dependency_set_changed",
                field=field,
                node_id=binding.node_id,
                slot=binding.slot_name,
            )
            return False
        if not _push_binding(binding, value):
            return False
        pushed += 1

    _diagnostics.add_metric("dynamic_slot.push.success", pushed)
    return True


def state_change_requires_rebuild(state: Any, field: str) -> bool:
    """Return whether a mounted structural/body consumer reads this field.

    ReactiveState's direct Aurora channel uses this query before skipping a
    rebuild. Dynamic-slot consumers can be pushed independently; structural
    consumers cannot and must observe a new canonical tree snapshot.
    """
    key = StateKey(id(state), str(field))
    with _lock:
        _, body_dependencies = _current_graph()
        return key in body_dependencies


def snapshot() -> dict[str, Any]:
    with _lock:
        slot_bindings, body_dependencies = _current_graph()
        return {
            "body_dependencies": sorted(
                (key.state_id, key.field) for key in body_dependencies
            ),
            "slot_bindings": sum(len(bindings) for bindings in slot_bindings.values()),
        }


@contextmanager
def _capture_slot_dependencies():
    old = getattr(_local, "slot_dependencies", None)
    deps: set[StateKey] = set()
    _local.slot_dependencies = deps
    try:
        yield deps
    finally:
        _local.slot_dependencies = old


def _register_binding(binding: SlotBinding) -> None:
    with _lock:
        slot_bindings, _ = _current_graph()
        binding_key = (
            binding.node_id,
            binding.modifier_id,
            binding.modifier_index,
            binding.prop_id,
        )
        for dep in binding.dependencies:
            slot_bindings.setdefault(dep, {})[binding_key] = binding
    _diagnostics.add_metric("dynamic_slot.bindings", 1)


def _register_structural_dependencies(dependencies, **context) -> None:
    """Route dynamic semantic/static fields through the structural diff path.

    A schema-known field without an Aurora slot is intentional: presentation,
    navigation and other semantic operations must rebuild their canonical IR
    instead of being mislabeled as an unregistered fast-path failure.
    """
    with _lock:
        _, body_dependencies = _current_graph()
        body_dependencies.update(dependencies)
    _diagnostics.add_metric("dynamic_slot.structural_bindings", 1)
    _diagnostics.record(
        "dynamic_slot.structural_binding",
        dependency_count=len(dependencies),
        **context,
    )


def _push_binding(binding: SlotBinding, value: Any) -> bool:
    try:
        import appui_impl_core as _core

        am = _core._get_aurora()
        if not am or not am.is_active():
            _diagnostics.record(
                "dynamic_slot.push.miss",
                reason="aurora_inactive",
                node_id=binding.node_id,
                slot=binding.slot_name,
            )
            return False
        handle = am.handle_for_node(binding.node_id)
        if not handle:
            handle = am.register_node(binding.node_id)
        if not handle:
            _diagnostics.record(
                "dynamic_slot.push.miss",
                reason="missing_handle",
                node_id=binding.node_id,
                slot=binding.slot_name,
            )
            return False
        if binding.modifier_id:
            ok = am.set_modifier(
                handle,
                binding.modifier_id,
                binding.modifier_index,
                binding.prop_id,
                binding.value_type,
                value,
            )
        else:
            ok = _push_value(am, handle, binding.prop_id, binding.value_type, value)
        if not ok:
            _diagnostics.record(
                "dynamic_slot.push.miss",
                reason="push_failed",
                node_id=binding.node_id,
                slot=binding.slot_name,
            )
        return bool(ok)
    except Exception:
        _diagnostics.record(
            "dynamic_slot.push.miss",
            reason="exception",
            node_id=binding.node_id,
            slot=binding.slot_name,
        )
        return False


def _push_value(am, handle: int, prop_id: int, value_type: str, value: Any) -> bool:
    if value_type == "string":
        return am.set_string(handle, prop_id, str(value))
    if value_type in {"double", "float"}:
        return am.set_double(handle, prop_id, float(value))
    if value_type == "int":
        return am.set_int(handle, prop_id, int(value))
    if value_type == "bool":
        return am.set_bool(handle, prop_id, bool(value))
    if value_type == "json" and hasattr(am, "set_json"):
        return am.set_json(handle, prop_id, value)
    if isinstance(value, bool):
        return am.set_bool(handle, prop_id, value)
    if isinstance(value, int):
        return am.set_int(handle, prop_id, value)
    if isinstance(value, float):
        return am.set_double(handle, prop_id, value)
    if isinstance(value, str):
        return am.set_string(handle, prop_id, value)
    return False


__all__ = [
    "DynamicValue",
    "dynamic",
    "is_dynamic",
    "begin_generation",
    "commit_generation",
    "abort_generation",
    "capture_body_reads",
    "record_state_read",
    "evaluate_view_slot",
    "evaluate_modifier_slot",
    "push_state_change",
    "snapshot",
]
