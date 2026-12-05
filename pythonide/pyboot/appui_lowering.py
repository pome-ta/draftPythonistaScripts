"""Schema-driven immutable Typed IR for the AppUI reconciler.

The public JSON tree remains the compatibility and recovery representation.
Every normal rebuild is additionally lowered into this immutable form so the
hot diff path compares validated property slots instead of repeatedly walking
and comparing dynamic dictionaries.  Unknown or invalid values are retained
in ``residual_props`` and therefore continue through the JSON compatibility
path rather than being guessed or discarded.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from types import MappingProxyType
from typing import Any, Mapping

from appui_schema import MODIFIER_SPEC_BY_NAME, VIEW_SPEC_BY_TYPE


@dataclass(frozen=True)
class LoweringStats:
    nodes: int = 0
    schema_nodes: int = 0
    unknown_nodes: int = 0
    aurora_nodes: int = 0
    prop_slots_declared: int = 0
    prop_slots_present: int = 0
    modifier_slots_declared: int = 0
    modifier_slots_present: int = 0
    unkeyed_collection_nodes: int = 0

    def add(self, other: "LoweringStats") -> "LoweringStats":
        return LoweringStats(
            nodes=self.nodes + other.nodes,
            schema_nodes=self.schema_nodes + other.schema_nodes,
            unknown_nodes=self.unknown_nodes + other.unknown_nodes,
            aurora_nodes=self.aurora_nodes + other.aurora_nodes,
            prop_slots_declared=self.prop_slots_declared + other.prop_slots_declared,
            prop_slots_present=self.prop_slots_present + other.prop_slots_present,
            modifier_slots_declared=self.modifier_slots_declared + other.modifier_slots_declared,
            modifier_slots_present=self.modifier_slots_present + other.modifier_slots_present,
            unkeyed_collection_nodes=self.unkeyed_collection_nodes + other.unkeyed_collection_nodes,
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "nodes": self.nodes,
            "schema_nodes": self.schema_nodes,
            "unknown_nodes": self.unknown_nodes,
            "aurora_nodes": self.aurora_nodes,
            "prop_slots_declared": self.prop_slots_declared,
            "prop_slots_present": self.prop_slots_present,
            "modifier_slots_declared": self.modifier_slots_declared,
            "modifier_slots_present": self.modifier_slots_present,
            "unkeyed_collection_nodes": self.unkeyed_collection_nodes,
        }


@dataclass(frozen=True)
class TypedSlotValue:
    name: str
    prop_id: int
    value_type: str
    present: bool
    valid: bool
    value: Any = None


@dataclass(frozen=True)
class TypedModifierIR:
    modifier_id: int
    modifier_type: str
    modifier_index: int
    slots: tuple[TypedSlotValue, ...]
    residual_fields: tuple[tuple[str, Any], ...]


@dataclass(frozen=True)
class TypedModifierSlotChange:
    modifier_id: int
    modifier_type: str
    modifier_index: int
    slot: TypedSlotValue


@dataclass(frozen=True)
class TypedIRNode:
    type_id: int
    bridge_type: str
    node_id: str
    slots: tuple[TypedSlotValue, ...]
    residual_props: tuple[tuple[str, Any], ...]
    modifiers: tuple[TypedModifierIR, ...]
    children: tuple["TypedIRNode", ...]

    @property
    def property_signature(self):
        return self.slots, self.residual_props, self.modifiers


@dataclass(frozen=True)
class TypedIRTree:
    root: TypedIRNode
    nodes_by_id: Mapping[str, TypedIRNode]
    stats: LoweringStats


def lower_tree_to_typed_ir(tree: dict[str, Any]) -> TypedIRTree:
    """Lower ``tree`` without changing it or accepting ill-typed slot data."""
    if not isinstance(tree, dict):
        raise TypeError("AppUI Typed IR root must be a dict")

    index: dict[str, TypedIRNode] = {}

    def lower(node: dict[str, Any], fallback_id: str) -> TypedIRNode:
        bridge_type = str(node.get("type") or "")
        node_id = str(node.get("id") or fallback_id)
        spec = VIEW_SPEC_BY_TYPE.get(bridge_type)
        props = node.get("props") if isinstance(node.get("props"), dict) else {}

        slots: list[TypedSlotValue] = []
        consumed: set[str] = set()
        if spec is not None:
            for slot in spec.aurora_slots:
                present, raw = _slot_source_value(slot.name, props)
                valid, value = _coerce_slot_value(slot.value_type, raw) if present else (True, None)
                slots.append(TypedSlotValue(
                    name=slot.name,
                    prop_id=slot.prop_id,
                    value_type=slot.value_type,
                    present=present,
                    valid=valid,
                    value=_freeze(value),
                ))
                if present and valid:
                    consumed.update(_slot_source_names(slot.name, props))

        residual = tuple(
            (str(key), _freeze(value))
            for key, value in sorted(props.items(), key=lambda item: str(item[0]))
            if key not in consumed
        )
        modifiers_raw = node.get("modifiers") if isinstance(node.get("modifiers"), list) else []
        modifiers: list[TypedModifierIR] = []
        for modifier_index, modifier in enumerate(modifiers_raw):
            if not isinstance(modifier, dict):
                modifiers.append(TypedModifierIR(
                    modifier_id=0,
                    modifier_type="",
                    modifier_index=modifier_index,
                    slots=(),
                    residual_fields=(("value", _freeze(modifier)),),
                ))
                continue
            modifier_type = str(modifier.get("type") or "")
            modifier_spec = MODIFIER_SPEC_BY_NAME.get(modifier_type)
            modifier_slots: list[TypedSlotValue] = []
            modifier_consumed = {"type"}
            if modifier_spec is not None:
                for slot in modifier_spec.aurora_slots:
                    present = slot.name in modifier
                    raw = modifier.get(slot.name)
                    valid, value = (
                        _coerce_slot_value(slot.value_type, raw)
                        if present else (True, None)
                    )
                    modifier_slots.append(TypedSlotValue(
                        name=slot.name,
                        prop_id=slot.prop_id,
                        value_type=slot.value_type,
                        present=present,
                        valid=valid,
                        value=_freeze(value),
                    ))
                    if present and valid:
                        modifier_consumed.add(slot.name)
            modifier_residual = tuple(
                (str(key), _freeze(value))
                for key, value in sorted(modifier.items(), key=lambda item: str(item[0]))
                if key not in modifier_consumed
            )
            modifiers.append(TypedModifierIR(
                modifier_id=modifier_spec.modifier_id if modifier_spec is not None else 0,
                modifier_type=modifier_type,
                modifier_index=modifier_index,
                slots=tuple(modifier_slots),
                residual_fields=modifier_residual,
            ))
        children_raw = node.get("children") if isinstance(node.get("children"), list) else []
        children = tuple(
            lower(child, f"{node_id}.{position}")
            for position, child in enumerate(children_raw)
            if isinstance(child, dict)
        )
        lowered = TypedIRNode(
            type_id=spec.type_id if spec is not None else 0,
            bridge_type=bridge_type,
            node_id=node_id,
            slots=tuple(slots),
            residual_props=residual,
            modifiers=tuple(modifiers),
            children=children,
        )
        index[node_id] = lowered
        return lowered

    root = lower(tree, "0")
    return TypedIRTree(
        root=root,
        nodes_by_id=MappingProxyType(index),
        stats=collect_tree_lowering_stats(tree),
    )


def typed_slot_changes(old: TypedIRNode | None, new: TypedIRNode | None):
    """Return slot writes, or ``None`` when JSON patching is required.

    Removing a slot cannot be represented by ``SET_PROP`` and residual/modifier
    changes deliberately stay on UPDATE_PROPS.  Additions and type-correct value
    changes are safe typed writes.
    """
    if old is None or new is None:
        return None
    if (old.type_id != new.type_id or old.bridge_type != new.bridge_type
            or old.node_id != new.node_id):
        return None
    if old.residual_props != new.residual_props:
        return None
    if len(old.slots) != len(new.slots):
        return None

    changes: list[TypedSlotValue] = []
    for previous, current in zip(old.slots, new.slots):
        if (previous.name != current.name
                or previous.prop_id != current.prop_id
                or previous.value_type != current.value_type
                or not previous.valid or not current.valid):
            return None
        if previous.present and not current.present:
            return None
        if (previous.present != current.present
                or previous.value != current.value):
            changes.append(current)
    return tuple(changes)


def typed_modifier_slot_changes(old: TypedIRNode | None, new: TypedIRNode | None):
    """Return typed modifier field writes, or ``None`` for JSON fallback.

    Modifier insert/remove/reorder and unknown residual-field changes remain on
    the compatibility patch.  When modifier identity is stable, validated
    field changes use ``SET_MOD`` and update the canonical Swift ViewNode.
    """
    if old is None or new is None:
        return None
    if (old.type_id != new.type_id or old.bridge_type != new.bridge_type
            or old.node_id != new.node_id):
        return None
    if len(old.modifiers) != len(new.modifiers):
        return None

    changes: list[TypedModifierSlotChange] = []
    for previous, current in zip(old.modifiers, new.modifiers):
        if (previous.modifier_id != current.modifier_id
                or previous.modifier_type != current.modifier_type
                or previous.modifier_index != current.modifier_index
                or previous.residual_fields != current.residual_fields
                or len(previous.slots) != len(current.slots)):
            return None
        for old_slot, new_slot in zip(previous.slots, current.slots):
            if (old_slot.name != new_slot.name
                    or old_slot.prop_id != new_slot.prop_id
                    or old_slot.value_type != new_slot.value_type
                    or not old_slot.valid or not new_slot.valid):
                return None
            if old_slot.present and not new_slot.present:
                return None
            if (old_slot.present != new_slot.present
                    or old_slot.value != new_slot.value):
                changes.append(TypedModifierSlotChange(
                    modifier_id=current.modifier_id,
                    modifier_type=current.modifier_type,
                    modifier_index=current.modifier_index,
                    slot=new_slot,
                ))
    return tuple(changes)


def _slot_source_names(name: str, props: dict[str, Any]) -> set[str]:
    if name == "center" and "latitude" in props and "longitude" in props:
        return {"latitude", "longitude"}
    return {name}


def _slot_source_value(name: str, props: dict[str, Any]):
    if name == "center" and "latitude" in props and "longitude" in props:
        return True, (props["latitude"], props["longitude"])
    if name in props:
        return True, props[name]
    return False, None


def _coerce_slot_value(value_type: str, value: Any):
    if value_type == "bool":
        return (True, value) if isinstance(value, bool) else (False, value)
    if value_type == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            return False, value
        return (-0x80000000 <= value <= 0x7FFFFFFF), value
    if value_type in {"double", "float"}:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False, value
        number = float(value)
        return math.isfinite(number), number
    if value_type == "string":
        return (True, value) if isinstance(value, str) else (False, value)
    if value_type == "latlon":
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            return False, value
        try:
            latitude, longitude = float(value[0]), float(value[1])
        except (TypeError, ValueError, OverflowError):
            return False, value
        return math.isfinite(latitude) and math.isfinite(longitude), (latitude, longitude)
    if value_type in {"json", "auto"}:
        return _is_json_value(value), value
    return False, value


def _is_json_value(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_value(item)
                   for key, item in value.items())
    return False


def _freeze(value: Any):
    if isinstance(value, dict):
        return ("__dict__", tuple(
            (str(key), _freeze(item))
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        ))
    if isinstance(value, list):
        return ("__list__", tuple(_freeze(item) for item in value))
    if isinstance(value, tuple):
        return ("__tuple__", tuple(_freeze(item) for item in value))
    if isinstance(value, set):
        return ("__set__", tuple(sorted((_freeze(item) for item in value), key=repr)))
    return value


def thaw_typed_value(value: Any):
    """Convert the private immutable representation back to a wire value."""
    if (isinstance(value, tuple) and len(value) == 2
            and isinstance(value[0], str) and value[0].startswith("__")):
        tag, payload = value
        if tag == "__dict__":
            return {key: thaw_typed_value(item) for key, item in payload}
        if tag in {"__list__", "__set__"}:
            return [thaw_typed_value(item) for item in payload]
        if tag == "__tuple__":
            return tuple(thaw_typed_value(item) for item in payload)
    return value


def collect_tree_lowering_stats(tree: dict[str, Any]) -> LoweringStats:
    if not isinstance(tree, dict):
        return LoweringStats()

    bridge_type = tree.get("type")
    spec = VIEW_SPEC_BY_TYPE.get(bridge_type)
    props = tree.get("props") or {}
    modifiers = tree.get("modifiers") or []
    children = tree.get("children") or []

    current = LoweringStats(
        nodes=1,
        schema_nodes=1 if spec else 0,
        unknown_nodes=0 if spec else 1,
        aurora_nodes=1 if spec and spec.auto_register else 0,
        prop_slots_declared=len(spec.aurora_slots) if spec else 0,
        prop_slots_present=_count_present_prop_slots(spec, props),
        modifier_slots_declared=_count_declared_modifier_slots(modifiers),
        modifier_slots_present=_count_present_modifier_slots(modifiers),
        unkeyed_collection_nodes=_is_unkeyed_collection(tree),
    )

    for child in children:
        if isinstance(child, dict):
            current = current.add(collect_tree_lowering_stats(child))
    return current


def _count_present_prop_slots(spec, props: dict[str, Any]) -> int:
    if spec is None:
        return 0
    return sum(1 for slot in spec.aurora_slots if slot.name in props)


def _count_declared_modifier_slots(modifiers: list[dict[str, Any]]) -> int:
    total = 0
    for modifier in modifiers:
        spec = MODIFIER_SPEC_BY_NAME.get(modifier.get("type"))
        if spec:
            total += len(spec.aurora_slots)
    return total


def _count_present_modifier_slots(modifiers: list[dict[str, Any]]) -> int:
    total = 0
    for modifier in modifiers:
        spec = MODIFIER_SPEC_BY_NAME.get(modifier.get("type"))
        if not spec:
            continue
        total += sum(1 for slot in spec.aurora_slots if slot.name in modifier)
    return total


def _is_unkeyed_collection(tree: dict[str, Any]) -> int:
    if tree.get("type") not in {"for_each", "list"}:
        return 0
    children = tree.get("children") or []
    for index, child in enumerate(children):
        if not isinstance(child, dict):
            continue
        child_id = child.get("id")
        if child_id is None or str(child_id).endswith(f".{index}"):
            return 1
    return 0


__all__ = [
    "LoweringStats",
    "TypedSlotValue",
    "TypedModifierIR",
    "TypedModifierSlotChange",
    "TypedIRNode",
    "TypedIRTree",
    "collect_tree_lowering_stats",
    "lower_tree_to_typed_ir",
    "thaw_typed_value",
    "typed_slot_changes",
    "typed_modifier_slot_changes",
]
