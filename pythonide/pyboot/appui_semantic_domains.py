"""R6 semantic-domain contracts shared by AppUI runtime views.

This module intentionally has no dependency on ``View`` or the native bridge.
It turns the historically permissive dictionary/iterator inputs into bounded,
deterministic values before the render tree crosses the Python/Swift boundary.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Callable

import appui_diagnostics as _diagnostics
from appui_contract_values import (
    normalize_bool,
    normalize_color,
    normalize_finite_number,
    normalize_sequence,
    normalize_wire_value,
)


_SCALAR_SEQUENCE_EXCLUSIONS = (str, bytes, bytearray, memoryview, Mapping)

SCROLL_AXES = frozenset({"vertical", "horizontal", "both"})
SCROLL_ANCHORS = frozenset({
    "top", "bottom", "leading", "trailing", "center",
    "top_leading", "top_trailing", "bottom_leading", "bottom_trailing",
})
EDIT_MODES = frozenset({"automatic", "active", "inactive"})
EDIT_ACTIONS = frozenset({"delete", "move", "insert"})

CANVAS_OPERATIONS = frozenset({
    "fill_rect", "stroke_rect", "fill_circle", "stroke_circle",
    "fill_ellipse", "stroke_ellipse", "line", "fill_text",
    "fill_path", "stroke_path", "arc", "rounded_rect", "gradient_rect",
})

_CANVAS_NUMERIC_FIELDS = frozenset({
    "x", "y", "w", "h", "cx", "cy", "r", "x1", "y1", "x2", "y2",
    "lw", "fs", "sa", "ea", "cr",
})


@dataclass(frozen=True)
class LazyPresentationContent:
    """Internal marker that keeps a presentation builder dormant while closed."""

    builder: Callable[[], Any]

    def materialize(self) -> Any:
        return self.builder()


def snapshot_iterable(
    value: Any,
    *,
    owner: str,
    field: str,
    max_items: int,
    allow_mapping: bool = False,
) -> list[Any]:
    """Consume any iterable exactly once into a bounded, reusable list."""

    if value is None:
        return []
    if isinstance(value, Mapping) and allow_mapping:
        values = list(value)
        if len(values) > max_items:
            raise ValueError(
                f"{owner}.{field} contains {len(values)} items; maximum is {max_items}"
            )
        return values
    if isinstance(value, _SCALAR_SEQUENCE_EXCLUSIONS):
        raise TypeError(f"{owner}.{field} must be an iterable of items")
    if isinstance(value, Sequence):
        values = list(value)
        if len(values) > max_items:
            raise ValueError(
                f"{owner}.{field} contains {len(values)} items; maximum is {max_items}"
            )
        return values
    if not isinstance(value, Iterable):
        raise TypeError(f"{owner}.{field} must be iterable")
    result = []
    iterator = iter(value)
    for item in iterator:
        if len(result) >= max_items:
            raise ValueError(f"{owner}.{field} exceeds {max_items} items")
        result.append(item)
    _diagnostics.record(
        "semantic.sequence_snapshotted",
        owner=owner,
        field=field,
        item_count=len(result),
        source_type=type(value).__name__,
    )
    return result


def normalize_scroll_axes(value: Any, *, owner: str) -> str:
    token = str(value).strip().lower().replace("-", "_")
    if token not in SCROLL_AXES:
        raise ValueError(f"{owner}.axes must be vertical, horizontal, or both")
    return token


def normalize_scroll_anchor(value: Any, *, owner: str, optional: bool = False):
    if value is None and optional:
        return None
    token = str(value).strip().lower().replace("-", "_")
    aliases = {
        "topleading": "top_leading",
        "toptrailing": "top_trailing",
        "bottomleading": "bottom_leading",
        "bottomtrailing": "bottom_trailing",
    }
    token = aliases.get(token, token)
    if token not in SCROLL_ANCHORS:
        raise ValueError(
            f"{owner}.anchor must be top, bottom, leading, trailing, center, "
            "or a corner anchor"
        )
    return token


def normalize_edit_mode(value: Any, *, owner: str):
    if value is None:
        return None
    if isinstance(value, bool):
        return "active" if value else "inactive"
    token = str(value).strip().lower().replace("-", "_")
    aliases = {
        "editing": "active",
        "edit": "active",
        "true": "active",
        "1": "active",
        "false": "inactive",
        "0": "inactive",
    }
    token = aliases.get(token, token)
    if token not in EDIT_MODES:
        raise ValueError(f"{owner}.edit_mode must be automatic, active, or inactive")
    return token


def normalize_edit_actions(value: Any, *, owner: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        values = [part.strip() for part in value.replace("|", ",").split(",")]
    else:
        values = normalize_sequence(
            value,
            owner=owner,
            field="edit_actions",
            optional=False,
            allow_scalar=True,
            max_items=8,
        )
    normalized = sorted({
        str(item).strip().lower().replace("-", "_")
        for item in values if str(item).strip()
    })
    unknown = sorted(set(normalized) - EDIT_ACTIONS)
    if unknown:
        raise ValueError(
            f"{owner}.edit_actions contains unsupported values: " + ", ".join(unknown)
        )
    return normalized


def stable_identity_token(value: Any) -> str | None:
    """Return a deterministic compatibility identity for JSON-like values."""

    if value is None:
        return None
    if isinstance(value, bool):
        payload = "bool:true" if value else "bool:false"
    elif isinstance(value, int):
        payload = f"int:{value}"
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
        payload = f"float:{value!r}"
    elif isinstance(value, str):
        payload = "str:" + value
    elif isinstance(value, Mapping):
        try:
            wire = normalize_wire_value(
                value,
                owner="collection",
                field="identity",
                max_items=256,
                max_depth=8,
            )
            payload = "json:" + json.dumps(
                wire,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        except (TypeError, ValueError):
            return None
    else:
        return None
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return f"value:{digest}"


def resolve_collection_identity(item: Any, key: Any) -> tuple[Any, str]:
    """Resolve an item's key and describe where that identity came from."""

    if callable(key):
        return key(item), "key_callback"
    if isinstance(key, str):
        if isinstance(item, Mapping):
            return item.get(key), "key_field"
        return getattr(item, key, None), "key_attribute"
    if key is not None:
        return key, "constant_key"
    if isinstance(item, Mapping):
        if "id" in item:
            return item["id"], "item_id"
        if "key" in item:
            return item["key"], "item_key"
    if hasattr(item, "id"):
        return getattr(item, "id"), "item_id"
    if hasattr(item, "key"):
        return getattr(item, "key"), "item_key"
    return stable_identity_token(item), "derived_value"


def validate_identity(
    value: Any,
    *,
    owner: str,
    index: int,
    seen: set[str],
    source: str,
) -> str | None:
    if value is None:
        _diagnostics.record_fallback(
            "collection.missing_identity",
            owner=owner,
            index=index,
            source=source,
        )
        if _diagnostics.strict_enabled():
            raise ValueError(f"{owner} item at index {index} has no stable identity")
        return None
    token = str(value)
    if not token or "\x00" in token or len(token.encode("utf-8")) > 512:
        raise ValueError(f"{owner} item identity at index {index} is invalid")
    if token in seen:
        _diagnostics.record_fallback(
            "collection.duplicate_identity",
            owner=owner,
            index=index,
            identity=token,
        )
        if _diagnostics.strict_enabled():
            raise ValueError(f"{owner} contains duplicate identity {token!r}")
        return None
    seen.add(token)
    return token


def _point(value: Any, *, owner: str, field: str) -> list[float]:
    values = normalize_sequence(
        value,
        owner=owner,
        field=field,
        optional=False,
        max_items=2,
    )
    if len(values) != 2:
        raise ValueError(f"{owner}.{field} must contain exactly [x, y]")
    return [
        float(normalize_finite_number(values[0], owner=owner, field=field + ".x")),
        float(normalize_finite_number(values[1], owner=owner, field=field + ".y")),
    ]


def normalize_path_commands(value: Any, *, max_items: int = 10_000) -> list[dict]:
    commands = snapshot_iterable(
        [] if value is None else value,
        owner="Path",
        field="commands",
        max_items=max_items,
    )
    result: list[dict] = []
    for index, raw in enumerate(commands):
        if not isinstance(raw, Mapping):
            raise TypeError(f"Path.commands[{index}] must be a mapping")
        present = [name for name in ("move", "line", "curve", "arc", "close") if name in raw]
        if len(present) != 1:
            raise ValueError(
                f"Path.commands[{index}] must contain exactly one path operation"
            )
        operation = present[0]
        owner = f"Path.commands[{index}]"
        if operation in {"move", "line"}:
            result.append({operation: _point(raw[operation], owner=owner, field=operation)})
            continue
        if operation == "close":
            result.append({"close": normalize_bool(
                raw[operation], owner=owner, field="close", default=True
            )})
            continue
        if operation == "curve":
            curve = raw[operation]
            if isinstance(curve, Mapping):
                allowed = {"to", "control", "control1", "control2"}
                unknown = set(curve) - allowed
                if unknown:
                    raise ValueError(
                        f"{owner}.curve has unsupported fields: " + ", ".join(sorted(unknown))
                    )
                control1 = curve.get("control1", curve.get("control"))
                if control1 is None or curve.get("to") is None:
                    raise ValueError(f"{owner}.curve requires to and control/control1")
                descriptor = {
                    "to": _point(curve["to"], owner=owner, field="curve.to"),
                    "control1": _point(control1, owner=owner, field="curve.control1"),
                }
                if curve.get("control2") is not None:
                    descriptor["control2"] = _point(
                        curve["control2"], owner=owner, field="curve.control2"
                    )
            else:
                values = normalize_sequence(
                    curve,
                    owner=owner,
                    field="curve",
                    optional=False,
                    max_items=6,
                )
                if len(values) not in (4, 6):
                    raise ValueError(
                        f"{owner}.curve must be [cx, cy, x, y] or "
                        "[cx1, cy1, cx2, cy2, x, y]"
                    )
                numbers = [float(normalize_finite_number(
                    item, owner=owner, field="curve"
                )) for item in values]
                if len(numbers) == 4:
                    descriptor = {
                        "control1": numbers[0:2],
                        "to": numbers[2:4],
                    }
                else:
                    descriptor = {
                        "control1": numbers[0:2],
                        "control2": numbers[2:4],
                        "to": numbers[4:6],
                    }
            result.append({"curve": descriptor})
            continue
        arc = raw[operation]
        if isinstance(arc, Mapping):
            aliases = {
                "radius": "r", "start_angle": "start", "end_angle": "end",
            }
            normalized = {aliases.get(str(key), str(key)): val for key, val in arc.items()}
            required = {"cx", "cy", "r", "start", "end"}
            if not required.issubset(normalized):
                raise ValueError(f"{owner}.arc requires cx, cy, r, start, and end")
            unknown = set(normalized) - required - {"clockwise"}
            if unknown:
                raise ValueError(
                    f"{owner}.arc has unsupported fields: " + ", ".join(sorted(unknown))
                )
            descriptor = {
                key: float(normalize_finite_number(
                    normalized[key], owner=owner, field="arc." + key,
                    minimum=0 if key == "r" else None,
                ))
                for key in required
            }
            descriptor["clockwise"] = normalize_bool(
                normalized.get("clockwise", False),
                owner=owner,
                field="arc.clockwise",
                default=False,
            )
        else:
            values = normalize_sequence(
                arc,
                owner=owner,
                field="arc",
                optional=False,
                max_items=6,
            )
            if len(values) not in (5, 6):
                raise ValueError(
                    f"{owner}.arc must be [cx, cy, r, startDeg, endDeg, clockwise?]"
                )
            numbers = [float(normalize_finite_number(
                item, owner=owner, field="arc"
            )) for item in values[:5]]
            if numbers[2] < 0:
                raise ValueError(f"{owner}.arc radius must be non-negative")
            descriptor = dict(zip(("cx", "cy", "r", "start", "end"), numbers))
            descriptor["clockwise"] = normalize_bool(
                values[5] if len(values) == 6 else False,
                owner=owner,
                field="arc.clockwise",
                default=False,
            )
        result.append({"arc": descriptor})
    return result


def normalize_canvas_commands(value: Any, *, max_items: int = 10_000) -> list[dict]:
    commands = snapshot_iterable(
        [] if value is None else value,
        owner="Canvas",
        field="commands",
        max_items=max_items,
    )
    result: list[dict] = []
    for index, raw in enumerate(commands):
        if not isinstance(raw, Mapping):
            raise TypeError(f"Canvas.commands[{index}] must be a mapping")
        command = dict(raw)
        operation = str(command.get("op", "")).strip().lower()
        if operation not in CANVAS_OPERATIONS:
            raise ValueError(f"Canvas.commands[{index}] has unsupported op {operation!r}")
        command["op"] = operation
        # Canonicalize every operation into a complete typed transport model.
        # Missing legacy fields retain their historical zero/default rendering
        # instead of becoming a source-breaking validation error.
        rect_operations = {
            "fill_rect", "stroke_rect", "fill_ellipse", "stroke_ellipse",
            "rounded_rect", "gradient_rect",
        }
        circle_operations = {"fill_circle", "stroke_circle"}
        stroke_operations = {
            "stroke_rect", "stroke_circle", "stroke_ellipse", "line",
            "stroke_path", "arc", "rounded_rect",
        }
        if operation in rect_operations:
            for field in ("x", "y", "w", "h"):
                command.setdefault(field, 0)
        if operation in circle_operations or operation == "arc":
            for field in ("cx", "cy", "r"):
                command.setdefault(field, 0)
        if operation == "line":
            for field in ("x1", "y1", "x2", "y2"):
                command.setdefault(field, 0)
        if operation == "fill_text":
            command.setdefault("t", "")
            command.setdefault("x", 0)
            command.setdefault("y", 0)
            command.setdefault("fs", 16)
        if operation in {"fill_path", "stroke_path"}:
            command.setdefault("pts", [])
            command.setdefault("close", operation == "fill_path")
        if operation == "arc":
            command.setdefault("sa", 0)
            command.setdefault("ea", 360)
            command.setdefault("fill", False)
        if operation == "rounded_rect":
            command.setdefault("cr", 8)
            command.setdefault("fill", True)
        if operation == "gradient_rect":
            command.setdefault("colors", ["primary", "secondary"])
            command.setdefault("vertical", True)
        if operation not in {"gradient_rect"}:
            command.setdefault("c", "primary")
        if operation in stroke_operations:
            command.setdefault("lw", 1)
        for field in _CANVAS_NUMERIC_FIELDS & command.keys():
            minimum = 0 if field in {"w", "h", "r", "lw", "fs", "cr"} else None
            command[field] = float(normalize_finite_number(
                command[field],
                owner=f"Canvas.commands[{index}]",
                field=field,
                minimum=minimum,
            ))
        if "c" in command:
            command["c"] = normalize_color(
                command["c"], owner=f"Canvas.commands[{index}]", field="c"
            )
        if "fill" in command:
            command["fill"] = normalize_bool(
                command["fill"], owner=f"Canvas.commands[{index}]", field="fill"
            )
        if "close" in command:
            command["close"] = normalize_bool(
                command["close"], owner=f"Canvas.commands[{index}]", field="close"
            )
        if "vertical" in command:
            command["vertical"] = normalize_bool(
                command["vertical"], owner=f"Canvas.commands[{index}]", field="vertical"
            )
        if "pts" in command:
            points = snapshot_iterable(
                command["pts"],
                owner=f"Canvas.commands[{index}]",
                field="pts",
                max_items=4096,
            )
            command["pts"] = [
                _point(point, owner=f"Canvas.commands[{index}]", field="pts")
                for point in points
            ]
        if "colors" in command:
            colors = normalize_sequence(
                command["colors"],
                owner=f"Canvas.commands[{index}]",
                field="colors",
                optional=False,
                max_items=64,
            )
            if len(colors) < 2:
                raise ValueError(f"Canvas.commands[{index}].colors requires two colors")
            command["colors"] = [normalize_color(
                color,
                owner=f"Canvas.commands[{index}]",
                field="colors",
            ) for color in colors]
        if "t" in command:
            encoded = str(command["t"])
            if len(encoded.encode("utf-8")) > 1_048_576:
                raise ValueError(
                    f"Canvas.commands[{index}].t exceeds the 1 MiB UTF-8 budget"
                )
            command["t"] = encoded
        result.append(normalize_wire_value(
            command,
            owner="Canvas",
            field=f"commands[{index}]",
            max_items=5000,
            max_depth=8,
        ))
    return result


def normalize_table_rows(value: Any, *, max_items: int = 5000) -> list[dict]:
    rows = snapshot_iterable(
        [] if value is None else value,
        owner="Table",
        field="data",
        max_items=max_items,
    )
    result = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise TypeError(f"Table.data[{index}] must be a mapping")
        result.append(normalize_wire_value(
            row,
            owner="Table",
            field=f"data[{index}]",
            max_items=2048,
            max_depth=12,
        ))
    return result


def normalize_chart_rows(value: Any, *, max_items: int = 10_000) -> list[dict]:
    rows = snapshot_iterable(
        [] if value is None else value,
        owner="Chart",
        field="data",
        max_items=max_items,
    )
    result = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise TypeError(f"Chart.data[{index}] must be a mapping")
        result.append(normalize_wire_value(
            row,
            owner="Chart",
            field=f"data[{index}]",
            max_items=512,
            max_depth=8,
        ))
    return result


__all__ = [
    "LazyPresentationContent",
    "normalize_canvas_commands",
    "normalize_chart_rows",
    "normalize_edit_actions",
    "normalize_edit_mode",
    "normalize_path_commands",
    "normalize_scroll_anchor",
    "normalize_scroll_axes",
    "normalize_table_rows",
    "resolve_collection_identity",
    "snapshot_iterable",
    "stable_identity_token",
    "validate_identity",
]
