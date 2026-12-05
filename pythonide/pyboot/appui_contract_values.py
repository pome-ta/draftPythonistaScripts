"""Canonical AppUI value models, sequence normalization, and validation.

This module is intentionally independent from ``View`` and the renderer.  It
is the single compatibility boundary for values that cross the Python/native
bridge: legacy strings and dictionaries remain accepted, while new typed
values lower to one stable JSON representation.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Union

import appui_diagnostics as _diagnostics


ColorLike = Union[str, Sequence[float], int, float]

_MAX_SEQUENCE_ITEMS = 10_000
_MAX_NESTING_DEPTH = 64
_DEFAULT_WIRE_BYTES = 4 * 1024 * 1024


def _event(owner: str, field: str, reason: str, **fields: Any) -> None:
    _diagnostics.record(
        "validation.compatibility",
        owner=str(owner),
        field=str(field),
        reason=str(reason),
        **fields,
    )


def _fallback(
    owner: str,
    field: str,
    reason: str,
    fallback: Any,
    message: str,
) -> Any:
    _diagnostics.record_fallback(
        f"validation.{reason}",
        owner=str(owner),
        field=str(field),
    )
    if _diagnostics.strict_enabled():
        raise ValueError(message)
    return fallback


def first_present(*values: Any) -> Any:
    """Return the first non-``None`` value without testing truthiness."""
    for value in values:
        if value is not None:
            return value
    return None


def normalize_callback(
    value: Any,
    *,
    owner: str,
    field: str,
    optional: bool = True,
) -> Callable[..., Any] | None:
    """Validate callbacks without dropping callable objects that are falsey."""
    if value is None and optional:
        return None
    if not callable(value):
        raise TypeError(f"{owner}.{field} must be callable")
    return value


def normalize_sequence(
    value: Any,
    *,
    owner: str,
    field: str,
    optional: bool = True,
    allow_scalar: bool = False,
    allow_set: bool = False,
    max_items: int = _MAX_SEQUENCE_ITEMS,
    item_normalizer: Callable[[Any], Any] | None = None,
) -> list[Any] | None:
    """Return a bounded concrete list from any real ``Sequence``.

    Strings, bytes and mappings are deliberately not treated as sequences.
    Sets are accepted only on explicitly compatible legacy paths and are
    sorted deterministically before transport.
    """
    if value is None:
        return None if optional else []
    if isinstance(value, (str, bytes, bytearray, memoryview, Mapping)):
        if allow_scalar:
            values = [value]
        else:
            raise TypeError(f"{owner}.{field} must be a sequence")
    elif isinstance(value, (set, frozenset)):
        if not allow_set:
            raise TypeError(f"{owner}.{field} must be an ordered sequence")
        _event(owner, field, "unordered_set")
        values = sorted(value, key=lambda item: (type(item).__name__, repr(item)))
    elif isinstance(value, Sequence):
        values = list(value)
    elif allow_scalar:
        values = [value]
    else:
        raise TypeError(f"{owner}.{field} must be a sequence")
    if len(values) > max_items:
        raise ValueError(
            f"{owner}.{field} contains {len(values)} items; maximum is {max_items}"
        )
    if item_normalizer is not None:
        values = [item_normalizer(item) for item in values]
    return values


def normalize_children(
    value: Any,
    *,
    owner: str,
    field: str = "children",
    max_items: int = _MAX_SEQUENCE_ITEMS,
) -> list[Any]:
    """Flatten nested child sequences while keeping views/nodes atomic."""
    result: list[Any] = []
    active: set[int] = set()

    def append(item: Any, depth: int) -> None:
        if item is None:
            return
        if depth > _MAX_NESTING_DEPTH:
            raise ValueError(f"{owner}.{field} exceeds nesting depth")
        if isinstance(item, Action) or hasattr(item, "_build") or (
            isinstance(item, Mapping) and "type" in item and "id" in item
        ):
            result.append(item)
        elif isinstance(item, Sequence) and not isinstance(
            item, (str, bytes, bytearray, memoryview)
        ):
            identity = id(item)
            if identity in active:
                raise ValueError(f"{owner}.{field} contains a cycle")
            active.add(identity)
            try:
                for child in item:
                    append(child, depth + 1)
            finally:
                active.remove(identity)
        else:
            # Scalar children have historically rendered as Text. Preserve
            # that behavior but make the fallback visible to developers.
            _diagnostics.record_fallback(
                "validation.scalar_child_to_text",
                owner=str(owner),
                field=str(field),
                value_type=type(item).__name__,
            )
            if _diagnostics.strict_enabled():
                raise TypeError(
                    f"{owner}.{field} items must be View values, view nodes, "
                    "or nested sequences"
                )
            result.append(item)
        if len(result) > max_items:
            raise ValueError(f"{owner}.{field} exceeds {max_items} children")

    append(value, 0)
    return result


def normalize_bool(
    value: Any,
    *,
    owner: str,
    field: str,
    default: bool | None = None,
) -> bool:
    if isinstance(value, bool):
        return value
    if value in (0, 1) and not isinstance(value, str):
        _event(owner, field, "numeric_bool")
        return bool(value)
    if isinstance(value, str):
        token = value.strip().lower()
        if token in {"true", "yes", "on", "1"}:
            _event(owner, field, "string_bool")
            return True
        if token in {"false", "no", "off", "0"}:
            _event(owner, field, "string_bool")
            return False
    if default is not None:
        return _fallback(
            owner,
            field,
            "invalid_bool",
            default,
            f"{owner}.{field} must be a boolean",
        )
    raise TypeError(f"{owner}.{field} must be a boolean")


def normalize_finite_number(
    value: Any,
    *,
    owner: str,
    field: str,
    minimum: float | None = None,
    maximum: float | None = None,
    integer: bool = False,
    allow_infinity: bool = False,
) -> int | float | str:
    if isinstance(value, bool):
        raise TypeError(f"{owner}.{field} must be a number, not bool")
    if allow_infinity and isinstance(value, str) and value.strip().lower() in {
        "infinity", "inf", "+infinity", "+inf"
    }:
        return "infinity"
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise TypeError(f"{owner}.{field} must be a finite number") from None
    if not math.isfinite(number):
        if allow_infinity and number > 0:
            return "infinity"
        raise ValueError(f"{owner}.{field} must be finite")
    if minimum is not None and number < minimum:
        raise ValueError(f"{owner}.{field} must be >= {minimum}")
    if maximum is not None and number > maximum:
        raise ValueError(f"{owner}.{field} must be <= {maximum}")
    if integer:
        if not number.is_integer():
            raise ValueError(f"{owner}.{field} must be an integer")
        return int(number)
    return number


def normalize_numeric_range(
    minimum: Any,
    maximum: Any,
    step: Any = None,
    *,
    owner: str,
    integer: bool = False,
) -> tuple[int | float, int | float, int | float | None]:
    low = normalize_finite_number(
        minimum, owner=owner, field="minimum", integer=integer
    )
    high = normalize_finite_number(
        maximum, owner=owner, field="maximum", integer=integer
    )
    if high < low:
        raise ValueError(f"{owner}.maximum must be >= minimum")
    normalized_step = None
    if step is not None:
        normalized_step = normalize_finite_number(
            step, owner=owner, field="step", minimum=0, integer=integer
        )
        if normalized_step <= 0:
            raise ValueError(f"{owner}.step must be > 0")
    return low, high, normalized_step


_HEX_COLOR = re.compile(
    r"^(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8})$"
)
_RGB_COLOR = re.compile(r"^(rgba?)\s*\(([^()]*)\)$", re.IGNORECASE)
_KNOWN_COLOR_KEYS = frozenset({
    "red", "blue", "green", "orange", "yellow", "purple", "pink",
    "white", "black", "gray", "grey", "clear", "primary", "secondary",
    "tertiary", "quaternary", "mint", "teal", "cyan", "indigo", "brown",
    "accent", "accentcolor", "label", "secondarylabel", "tertiarylabel",
    "quaternarylabel", "placeholdertext", "separator", "opaqueseparator",
    "link", "systembackground", "secondarysystembackground",
    "tertiarysystembackground", "systemgroupedbackground",
    "secondarysystemgroupedbackground", "tertiarysystemgroupedbackground",
    "systemfill", "secondarysystemfill", "tertiarysystemfill",
    "quaternarysystemfill", "systemred", "systemorange", "systemyellow",
    "systemgreen", "systemmint", "systemteal", "systemcyan", "systemblue",
    "systemindigo", "systempurple", "systempink", "systembrown", "systemgray",
    "systemgray2", "systemgray3", "systemgray4", "systemgray5", "systemgray6",
    "lighttext", "darktext", "placeholder", "background",
    "secondarybackground", "tertiarybackground", "groupedbackground",
    "secondarygroupedbackground", "fill", "secondaryfill", "tertiaryfill",
    "cardbackground",
})


def _channel(value: Any, owner: str, field: str) -> int:
    number = normalize_finite_number(
        value, owner=owner, field=field, minimum=0, maximum=1
    )
    return max(0, min(255, int(round(float(number) * 255))))


def normalize_color(
    color: Any,
    *,
    owner: str = "Color",
    field: str = "color",
    default: str = "clear",
) -> str:
    if color is None:
        return default
    if isinstance(color, str):
        token = color.strip()
        if not token:
            return _fallback(
                owner, field, "empty_color", default, f"{owner}.{field} cannot be empty"
            )
        if token.startswith("#"):
            if not _HEX_COLOR.fullmatch(token):
                return _fallback(
                    owner,
                    field,
                    "invalid_hex_color",
                    default,
                    f"{owner}.{field} contains an invalid hex color",
                )
            return token
        rgb_match = _RGB_COLOR.fullmatch(token)
        if rgb_match is not None:
            parts = [part.strip() for part in rgb_match.group(2).split(",")]
            expected = 4 if rgb_match.group(1).lower() == "rgba" else 3
            if len(parts) != expected:
                raise ValueError(
                    f"{owner}.{field} {rgb_match.group(1)} color requires "
                    f"{expected} channels"
                )
            try:
                channels = [float(part) for part in parts]
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"{owner}.{field} contains an invalid rgb channel"
                ) from exc
            if not all(math.isfinite(channel) for channel in channels):
                raise ValueError(f"{owner}.{field} contains a non-finite rgb channel")
            rgb = channels[:3]
            divisor = 255.0 if any(channel > 1 for channel in rgb) else 1.0
            if any(channel < 0 or channel > divisor for channel in rgb):
                raise ValueError(f"{owner}.{field} rgb channel is out of range")
            alpha = channels[3] if expected == 4 else None
            alpha_divisor = 255.0 if alpha is not None and alpha > 1 else 1.0
            if alpha is not None and (alpha < 0 or alpha > alpha_divisor):
                raise ValueError(f"{owner}.{field} alpha channel is out of range")
            encoded = "".join(
                f"{int(round(channel / divisor * 255)):02x}" for channel in rgb
            )
            if alpha is not None:
                encoded += f"{int(round(alpha / alpha_divisor * 255)):02x}"
            return f"#{encoded}"
        compact = token.lower().replace("_", "").replace("-", "")
        if compact in _KNOWN_COLOR_KEYS:
            return token
        return _fallback(
            owner,
            field,
            "unknown_color",
            default,
            f"{owner}.{field} has unsupported color {color!r}",
        )
    if isinstance(color, Sequence) and not isinstance(
        color, (str, bytes, bytearray, memoryview)
    ):
        channels = list(color)
        if len(channels) not in {3, 4}:
            raise ValueError(f"{owner}.{field} color sequence must have 3 or 4 values")
        encoded = "".join(f"{_channel(v, owner, field):02x}" for v in channels)
        return f"#{encoded}"
    if isinstance(color, bool):
        raise TypeError(f"{owner}.{field} bool is not a color")
    if isinstance(color, int):
        if not 0 <= color <= 0xFFFFFFFF:
            raise ValueError(f"{owner}.{field} integer color is out of range")
        width = 8 if color > 0xFFFFFF else 6
        return f"#{color:0{width}x}"
    if isinstance(color, float):
        gray = _channel(color, owner, field)
        return f"#{gray:02x}{gray:02x}{gray:02x}"
    raise TypeError(f"{owner}.{field} has unsupported color type {type(color).__name__}")


def _snake_token(value: Any) -> str:
    token = str(value).strip()
    token = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", token)
    return token.lower().replace("-", "_").replace(" ", "_")


_XY_ALIGNMENTS = frozenset({
    "center", "top", "bottom", "leading", "trailing",
    "top_leading", "top_trailing", "bottom_leading", "bottom_trailing",
    "first_text_baseline", "last_text_baseline",
})
_H_ALIGNMENTS = frozenset({"leading", "center", "trailing"})
_V_ALIGNMENTS = frozenset({
    "top", "center", "bottom", "first_text_baseline", "last_text_baseline"
})


def normalize_alignment(
    value: Any,
    *,
    owner: str,
    field: str = "alignment",
    axis: str = "xy",
    default: str = "center",
) -> str:
    token = _snake_token(value if value is not None else default)
    allowed = {"xy": _XY_ALIGNMENTS, "horizontal": _H_ALIGNMENTS,
               "vertical": _V_ALIGNMENTS}.get(axis)
    if allowed is None:
        raise ValueError(f"unknown alignment axis {axis!r}")
    if token not in allowed:
        return _fallback(
            owner,
            field,
            "invalid_alignment",
            default,
            f"{owner}.{field} has unsupported {axis} alignment {value!r}",
        )
    return token


_EDGES = frozenset({
    "all", "top", "bottom", "leading", "trailing", "horizontal", "vertical"
})


def normalize_edge(
    value: Any,
    *,
    owner: str,
    field: str = "edge",
    default: str = "all",
) -> str:
    if isinstance(value, Sequence) and not isinstance(
        value, (str, bytes, bytearray, memoryview)
    ):
        parts = [normalize_edge(v, owner=owner, field=field) for v in value]
        return ",".join(dict.fromkeys(parts))
    token = _snake_token(value if value is not None else default)
    if token not in _EDGES:
        return _fallback(
            owner, field, "invalid_edge", default,
            f"{owner}.{field} has unsupported edge {value!r}",
        )
    return token


_KEYBOARD_TOKENS = {
    "keyboard_type": frozenset({
        "default", "ascii_capable", "numbers_and_punctuation", "url",
        "number_pad", "phone_pad", "name_phone_pad", "email_address",
        "decimal_pad", "twitter", "web_search", "ascii_capable_number_pad",
    }),
    "submit_label": frozenset({
        "done", "go", "send", "join", "route", "search", "return",
        "next", "continue",
    }),
    "autocapitalization": frozenset({"never", "words", "sentences", "characters"}),
    "scroll_dismisses_keyboard": frozenset({"automatic", "immediately", "interactively", "never"}),
}
_KEYBOARD_ALIASES = {
    "keyboard_type": {
        "number": "number_pad",
        "decimal": "decimal_pad",
        "email": "email_address",
        "phone": "phone_pad",
        "name_phone": "name_phone_pad",
        "ascii": "ascii_capable",
        "ascii_number": "ascii_capable_number_pad",
    },
    "autocapitalization": {
        "none": "never",
        "all": "characters",
    },
    "scroll_dismisses_keyboard": {
        "interactive": "interactively",
        "immediate": "immediately",
    },
}


def normalize_keyboard(
    value: Any,
    *,
    owner: str,
    field: str,
    kind: str | None = None,
    default: str = "default",
) -> str:
    domain = kind or field
    allowed = _KEYBOARD_TOKENS.get(domain)
    if allowed is None:
        raise ValueError(f"unknown keyboard token domain {domain!r}")
    token = _snake_token(value if value is not None else default)
    normalized = _KEYBOARD_ALIASES.get(domain, {}).get(token)
    if normalized is not None:
        _event(owner, field, "keyboard_token_alias", alias=token)
        token = normalized
    if token not in allowed:
        return _fallback(
            owner, field, "invalid_keyboard_token", default,
            f"{owner}.{field} has unsupported value {value!r}",
        )
    return token


def normalize_availability(
    value: Any,
    *,
    owner: str,
    field: str = "availability",
) -> dict[str, str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        return {"ios": value.strip()}
    if not isinstance(value, Mapping):
        raise TypeError(f"{owner}.{field} must be a version string or mapping")
    result: dict[str, str] = {}
    for platform, version in value.items():
        key = _snake_token(platform)
        if key not in {"ios", "ipados", "macos", "visionos", "tvos", "watchos"}:
            raise ValueError(f"{owner}.{field} has unsupported platform {platform!r}")
        token = str(version).strip()
        if not re.fullmatch(r"\d+(?:\.\d+){0,2}", token):
            raise ValueError(f"{owner}.{field}.{key} must be a version number")
        result[key] = token
    return result


def normalize_token(
    value: Any,
    *,
    owner: str,
    field: str,
    allowed: Sequence[str],
    default: str,
    aliases: Mapping[str, str] | None = None,
) -> str:
    token = _snake_token(value if value is not None else default)
    alias_map = {_snake_token(k): _snake_token(v) for k, v in (aliases or {}).items()}
    if token in alias_map:
        _event(owner, field, "token_alias", alias=token)
        token = alias_map[token]
    allowed_tokens = frozenset(_snake_token(item) for item in allowed)
    if token not in allowed_tokens:
        return _fallback(
            owner, field, "invalid_token", default,
            f"{owner}.{field} has unsupported value {value!r}",
        )
    return token


def normalize_wire_value(
    value: Any,
    *,
    owner: str,
    field: str,
    max_items: int = _MAX_SEQUENCE_ITEMS,
    max_depth: int = _MAX_NESTING_DEPTH,
) -> Any:
    """Lower a value to finite, bounded JSON data or fail before bridging."""
    active: set[int] = set()
    item_count = 0

    def lower(item: Any, depth: int) -> Any:
        nonlocal item_count
        item_count += 1
        if item_count > max_items:
            raise ValueError(f"{owner}.{field} exceeds {max_items} wire values")
        if depth > max_depth:
            raise ValueError(f"{owner}.{field} exceeds nesting depth {max_depth}")
        if item is None or isinstance(item, (str, bool, int)):
            return item
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError(f"{owner}.{field} contains a non-finite number")
            return item
        if isinstance(item, (date, datetime)):
            return item.isoformat()
        to_wire = getattr(item, "to_wire", None)
        if callable(to_wire):
            return lower(to_wire(), depth + 1)
        if callable(item):
            raise TypeError(f"{owner}.{field} contains an unregistered callback")
        identity = id(item)
        if isinstance(item, Mapping):
            if identity in active:
                raise ValueError(f"{owner}.{field} contains a cycle")
            active.add(identity)
            try:
                return {
                    str(key): lower(val, depth + 1)
                    for key, val in item.items()
                    if val is not None
                }
            finally:
                active.remove(identity)
        if isinstance(item, Sequence) and not isinstance(
            item, (str, bytes, bytearray, memoryview)
        ):
            if identity in active:
                raise ValueError(f"{owner}.{field} contains a cycle")
            active.add(identity)
            try:
                return [lower(val, depth + 1) for val in item]
            finally:
                active.remove(identity)
        if isinstance(item, (set, frozenset)):
            _event(owner, field, "unordered_set")
            return [lower(val, depth + 1) for val in sorted(
                item, key=lambda val: (type(val).__name__, repr(val))
            )]
        raise TypeError(
            f"{owner}.{field} contains unsupported {type(item).__name__} value"
        )

    return lower(value, 0)


_VIEW_LIMITS: dict[str, tuple[int, int]] = {
    "chart": (20_000, 8 * 1024 * 1024),
    "canvas": (20_000, 8 * 1024 * 1024),
    "path": (20_000, 8 * 1024 * 1024),
    "table": (50_000, 12 * 1024 * 1024),
    "attributed_text": (20_000, 4 * 1024 * 1024),
    "map": (30_000, 8 * 1024 * 1024),
}


def normalize_view_props(bridge_type: str, props: Mapping[str, Any]) -> dict[str, Any]:
    max_items, max_bytes = _VIEW_LIMITS.get(
        str(bridge_type), (_MAX_SEQUENCE_ITEMS, _DEFAULT_WIRE_BYTES)
    )
    result = normalize_wire_value(
        props,
        owner=str(bridge_type),
        field="props",
        max_items=max_items,
    )
    encoded_size = len(json.dumps(
        result, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8"))
    if encoded_size > max_bytes:
        raise ValueError(
            f"{bridge_type}.props encodes to {encoded_size} bytes; maximum is {max_bytes}"
        )
    return result


@dataclass(frozen=True)
class Option:
    """Stable picker option identity separated from its displayed label/value."""

    id: str
    value: Any
    label: str
    disabled: bool = False

    def __post_init__(self) -> None:
        identity = str(self.id).strip()
        if not identity:
            raise ValueError("Option.id cannot be empty")
        object.__setattr__(self, "id", identity)
        object.__setattr__(self, "label", str(self.label))
        object.__setattr__(
            self,
            "disabled",
            normalize_bool(
                self.disabled, owner="Option", field="disabled", default=False
            ),
        )
        object.__setattr__(
            self,
            "value",
            normalize_wire_value(self.value, owner="Option", field="value"),
        )

    def to_wire(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "value": self.value,
            "label": self.label,
            "disabled": self.disabled,
        }


def normalize_options(value: Any, *, owner: str) -> list[Any]:
    values = normalize_sequence(
        value, owner=owner, field="options", optional=False, max_items=10_000
    ) or []
    result: list[Any] = []
    identities: set[str] = set()
    for index, item in enumerate(values):
        if isinstance(item, Option):
            wire: Any = item.to_wire()
        elif isinstance(item, Mapping) and (
            "value" in item or "label" in item or "id" in item
        ):
            raw_value = item.get("value", item.get("id", item.get("label")))
            wire = Option(
                id=str(item.get("id", f"option:{index}")),
                value=raw_value,
                label=str(item.get("label", raw_value)),
                disabled=item.get("disabled", False),
            ).to_wire()
            _event(owner, "options", "legacy_option_mapping")
        else:
            # Preserve the legacy scalar wire shape exactly.
            wire = normalize_wire_value(
                item, owner=owner, field=f"options[{index}]", max_items=128
            )
        identity = (
            str(wire["id"])
            if isinstance(wire, Mapping)
            else "legacy:"
            + json.dumps(wire, ensure_ascii=False, sort_keys=True)
            + f":{index}"
        )
        if identity in identities:
            raise ValueError(f"{owner}.options contains duplicate identity {identity!r}")
        identities.add(identity)
        result.append(wire)
    return result


@dataclass(frozen=True)
class GridItem:
    kind: str = "flexible"
    minimum: float | None = None
    maximum: float | None = None
    count: int = 1
    spacing: float | None = None
    alignment: str = "center"

    def __post_init__(self) -> None:
        kind = normalize_token(
            self.kind,
            owner="GridItem",
            field="kind",
            allowed=("flexible", "fixed", "adaptive"),
            default="flexible",
        )
        object.__setattr__(self, "kind", kind)
        minimum = self.minimum
        maximum = self.maximum
        if minimum is not None:
            minimum = float(normalize_finite_number(
                minimum, owner="GridItem", field="minimum", minimum=0
            ))
        if maximum is not None:
            maximum = float(normalize_finite_number(
                maximum, owner="GridItem", field="maximum", minimum=0
            ))
        if minimum is not None and maximum is not None and maximum < minimum:
            raise ValueError("GridItem.maximum must be >= minimum")
        if kind == "fixed" and minimum is None:
            raise ValueError("GridItem.fixed requires a size/minimum")
        object.__setattr__(self, "minimum", minimum)
        object.__setattr__(self, "maximum", maximum)
        object.__setattr__(self, "count", int(normalize_finite_number(
            self.count, owner="GridItem", field="count", minimum=1,
            maximum=10_000, integer=True
        )))
        if self.spacing is not None:
            object.__setattr__(self, "spacing", float(normalize_finite_number(
                self.spacing, owner="GridItem", field="spacing", minimum=0
            )))
        object.__setattr__(self, "alignment", normalize_alignment(
            self.alignment, owner="GridItem", axis="xy", default="center"
        ))

    @classmethod
    def flexible(
        cls, minimum: float = 10, maximum: float | None = None, **kwargs: Any
    ) -> "GridItem":
        return cls("flexible", minimum=minimum, maximum=maximum, **kwargs)

    @classmethod
    def fixed(cls, size: float, **kwargs: Any) -> "GridItem":
        return cls("fixed", minimum=size, maximum=size, **kwargs)

    @classmethod
    def adaptive(
        cls, minimum: float = 50, maximum: float | None = None, **kwargs: Any
    ) -> "GridItem":
        return cls("adaptive", minimum=minimum, maximum=maximum, **kwargs)

    def to_wire(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "type": self.kind,
            "count": self.count,
            "alignment": self.alignment,
        }
        if self.minimum is not None:
            result["minimum"] = self.minimum
        if self.maximum is not None:
            result["maximum"] = self.maximum
        if self.spacing is not None:
            result["spacing"] = self.spacing
        return result


def normalize_grid_items(value: Any, *, owner: str, field: str) -> list[dict[str, Any]]:
    values = normalize_sequence(
        value, owner=owner, field=field, optional=False, max_items=256
    ) or []
    result: list[dict[str, Any]] = []
    expanded_count = 0
    for index, item in enumerate(values):
        if isinstance(item, GridItem):
            model = item
        elif isinstance(item, Mapping):
            model = GridItem(
                kind=item.get("type", item.get("kind", "flexible")),
                minimum=item.get("minimum", item.get("size")),
                maximum=item.get("maximum"),
                count=item.get("count", 1),
                spacing=item.get("spacing"),
                alignment=item.get("alignment", "center"),
            )
        else:
            raise TypeError(f"{owner}.{field}[{index}] must be GridItem or mapping")
        expanded_count += model.count
        if expanded_count > 256:
            raise ValueError(f"{owner}.{field} expands beyond 256 grid items")
        result.append(model.to_wire())
    return result


@dataclass(frozen=True)
class PresentationDetent:
    kind: str
    value: float | None = None

    def __post_init__(self) -> None:
        kind = normalize_token(
            self.kind,
            owner="PresentationDetent",
            field="kind",
            allowed=("medium", "large", "fraction", "height"),
            default="large",
        )
        object.__setattr__(self, "kind", kind)
        if kind in {"medium", "large"}:
            if self.value is not None:
                raise ValueError(f"PresentationDetent.{kind} does not take a value")
            return
        if self.value is None:
            raise ValueError(f"PresentationDetent.{kind} requires a value")
        minimum, maximum = ((0, 1) if kind == "fraction" else (0, None))
        number = float(normalize_finite_number(
            self.value,
            owner="PresentationDetent",
            field="value",
            minimum=minimum,
            maximum=maximum,
        ))
        if number <= 0:
            raise ValueError("PresentationDetent value must be > 0")
        object.__setattr__(self, "value", number)

    @classmethod
    def medium(cls) -> "PresentationDetent":
        return cls("medium")

    @classmethod
    def large(cls) -> "PresentationDetent":
        return cls("large")

    @classmethod
    def fraction(cls, value: float) -> "PresentationDetent":
        return cls("fraction", value)

    @classmethod
    def height(cls, value: float) -> "PresentationDetent":
        return cls("height", value)

    def to_wire(self) -> str | dict[str, float]:
        if self.kind in {"medium", "large"}:
            return self.kind
        return {self.kind: float(self.value)}


def normalize_presentation_detent(value: Any) -> str | dict[str, float]:
    if isinstance(value, PresentationDetent):
        return value.to_wire()
    if isinstance(value, str):
        token = value.strip().lower()
        if token in {"medium", "large"}:
            return token
        match = re.fullmatch(r"(fraction|height)\s*[:(]\s*([0-9.]+)\s*\)?", token)
        if match:
            return PresentationDetent(match.group(1), float(match.group(2))).to_wire()
        raise ValueError(f"unsupported presentation detent {value!r}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return PresentationDetent.height(value).to_wire()
    if isinstance(value, Mapping):
        if "fraction" in value:
            return PresentationDetent.fraction(value["fraction"]).to_wire()
        if "height" in value:
            return PresentationDetent.height(value["height"]).to_wire()
    raise TypeError("unsupported presentation detent value")


@dataclass(frozen=True)
class TableColumn:
    key: str
    title: str | None = None
    id: str | None = None
    alignment: str = "leading"
    width: float | None = None

    def __post_init__(self) -> None:
        key = str(self.key).strip()
        if not key:
            raise ValueError("TableColumn.key cannot be empty")
        identity = str(self.id if self.id is not None else key).strip()
        if not identity:
            raise ValueError("TableColumn.id cannot be empty")
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "id", identity)
        object.__setattr__(self, "title", str(self.title if self.title is not None else key))
        object.__setattr__(self, "alignment", normalize_alignment(
            self.alignment, owner="TableColumn", axis="horizontal", default="leading"
        ))
        if self.width is not None:
            object.__setattr__(self, "width", float(normalize_finite_number(
                self.width, owner="TableColumn", field="width", minimum=0
            )))

    def to_wire(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.id,
            "key": self.key,
            "title": self.title,
            "alignment": self.alignment,
        }
        if self.width is not None:
            result["width"] = self.width
        return result


def normalize_table_columns(value: Any, *, owner: str = "Table") -> list[dict[str, Any]]:
    values = normalize_sequence(
        value, owner=owner, field="columns", optional=False, max_items=256
    ) or []
    result: list[dict[str, Any]] = []
    identities: set[str] = set()
    for index, item in enumerate(values):
        if isinstance(item, TableColumn):
            column = item
        elif isinstance(item, Mapping):
            key = item.get("key")
            if key is None:
                raise ValueError(f"{owner}.columns[{index}] requires key")
            column = TableColumn(
                key=key,
                title=item.get("title"),
                id=item.get("id"),
                alignment=item.get("alignment", "leading"),
                width=item.get("width"),
            )
        else:
            raise TypeError(f"{owner}.columns[{index}] must be TableColumn or mapping")
        if column.id in identities:
            raise ValueError(f"{owner}.columns contains duplicate id {column.id!r}")
        identities.add(str(column.id))
        result.append(column.to_wire())
    return result


@dataclass(frozen=True)
class AttributedSpan:
    text: str
    font_size: float | None = None
    weight: str | None = None
    color: ColorLike | None = None
    italic: bool = False
    bold: bool = False
    strikethrough: bool = False
    underline: bool = False
    kern: float | None = None
    baseline_offset: float | None = None
    link: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", str(self.text))
        for field_name in ("italic", "bold", "strikethrough", "underline"):
            object.__setattr__(self, field_name, normalize_bool(
                getattr(self, field_name), owner="AttributedSpan", field=field_name,
                default=False
            ))
        for field_name in ("font_size", "kern", "baseline_offset"):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, float(normalize_finite_number(
                    value,
                    owner="AttributedSpan",
                    field=field_name,
                    minimum=0 if field_name == "font_size" else None,
                )))
        if self.color is not None:
            object.__setattr__(self, "color", normalize_color(
                self.color, owner="AttributedSpan", field="color"
            ))
        if self.weight is not None:
            object.__setattr__(self, "weight", _snake_token(self.weight))
        if self.link is not None:
            object.__setattr__(self, "link", str(self.link))

    def to_wire(self) -> dict[str, Any]:
        result = {"text": self.text}
        for field_name in (
            "font_size", "weight", "color", "italic", "bold",
            "strikethrough", "underline", "kern", "baseline_offset", "link",
        ):
            value = getattr(self, field_name)
            if value not in (None, False):
                result[field_name] = value
        return result


def normalize_attributed_spans(value: Any) -> list[dict[str, Any]]:
    values = normalize_sequence(
        value,
        owner="AttributedText",
        field="spans",
        optional=False,
        max_items=4096,
    ) or []
    result: list[dict[str, Any]] = []
    allowed = set(AttributedSpan.__dataclass_fields__)
    for index, item in enumerate(values):
        if isinstance(item, AttributedSpan):
            span = item
        elif isinstance(item, Mapping):
            unknown = set(item) - allowed
            if unknown:
                raise TypeError(
                    f"AttributedText.spans[{index}] has unsupported fields: "
                    + ", ".join(sorted(map(str, unknown)))
                )
            span = AttributedSpan(**item)
        else:
            raise TypeError(
                f"AttributedText.spans[{index}] must be AttributedSpan or mapping"
            )
        result.append(span.to_wire())
    return result


@dataclass(frozen=True)
class Action:
    """Typed action descriptor for alerts, dialogs, menus and toolbars."""

    title: str
    action: Callable[..., Any] | None = None
    id: str | None = None
    role: str | None = None
    system_image: str | None = None
    disabled: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", str(self.title))
        object.__setattr__(self, "action", normalize_callback(
            self.action, owner="Action", field="action", optional=True
        ))
        if self.id is not None:
            identity = str(self.id).strip()
            if not identity:
                raise ValueError("Action.id cannot be empty")
            object.__setattr__(self, "id", identity)
        if self.role is not None:
            object.__setattr__(self, "role", normalize_token(
                self.role,
                owner="Action",
                field="role",
                allowed=("cancel", "destructive"),
                default="cancel",
            ))
        if self.system_image is not None:
            object.__setattr__(self, "system_image", str(self.system_image))
        object.__setattr__(self, "disabled", normalize_bool(
            self.disabled, owner="Action", field="disabled", default=False
        ))


@dataclass(frozen=True)
class ShapeStyle:
    """Typed shape style that lowers consistently across fill/stroke/style APIs."""

    kind: str
    value: Any

    @classmethod
    def color(cls, value: ColorLike) -> "ShapeStyle":
        return cls("color", normalize_color(value, owner="ShapeStyle", field="value"))

    solid = color

    @classmethod
    def linear_gradient(
        cls,
        colors: Sequence[ColorLike],
        start_point: str = "top",
        end_point: str = "bottom",
    ) -> "ShapeStyle":
        return cls._gradient(
            "linear_gradient",
            colors,
            start_point=normalize_alignment(
                start_point, owner="ShapeStyle", field="start_point"
            ),
            end_point=normalize_alignment(
                end_point, owner="ShapeStyle", field="end_point"
            ),
        )

    @classmethod
    def radial_gradient(
        cls,
        colors: Sequence[ColorLike],
        center: str = "center",
        start_radius: float = 0,
        end_radius: float = 100,
    ) -> "ShapeStyle":
        return cls._gradient(
            "radial_gradient", colors,
            center=normalize_alignment(
                center, owner="ShapeStyle", field="center"
            ),
            start_radius=float(normalize_finite_number(
                start_radius, owner="ShapeStyle", field="start_radius", minimum=0
            )),
            end_radius=float(normalize_finite_number(
                end_radius, owner="ShapeStyle", field="end_radius", minimum=0
            )),
        )

    @classmethod
    def angular_gradient(
        cls,
        colors: Sequence[ColorLike],
        center: str = "center",
        start_angle: float = 0,
        end_angle: float = 360,
    ) -> "ShapeStyle":
        return cls._gradient(
            "angular_gradient", colors,
            center=normalize_alignment(
                center, owner="ShapeStyle", field="center"
            ),
            start_angle=float(normalize_finite_number(
                start_angle, owner="ShapeStyle", field="start_angle"
            )),
            end_angle=float(normalize_finite_number(
                end_angle, owner="ShapeStyle", field="end_angle"
            )),
        )

    @classmethod
    def _gradient(cls, kind: str, colors: Sequence[ColorLike], **parameters: Any) -> "ShapeStyle":
        values = normalize_sequence(
            colors, owner="ShapeStyle", field="colors", optional=False, max_items=64
        ) or []
        if len(values) < 2:
            raise ValueError("ShapeStyle gradient requires at least two colors")
        return cls(kind, {
            "colors": [normalize_color(v, owner="ShapeStyle", field="colors") for v in values],
            **parameters,
        })

    @classmethod
    def material(cls, kind: str = "regular") -> "ShapeStyle":
        return cls("material", normalize_token(
            kind,
            owner="ShapeStyle",
            field="material",
            allowed=("ultra_thin", "thin", "regular", "thick", "ultra_thick", "bar"),
            default="regular",
        ))

    @classmethod
    def hierarchical(cls, level: str = "primary") -> "ShapeStyle":
        return cls("hierarchical", normalize_token(
            level,
            owner="ShapeStyle",
            field="level",
            allowed=("primary", "secondary", "tertiary", "quaternary"),
            default="primary",
        ))

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", normalize_token(
            self.kind,
            owner="ShapeStyle",
            field="kind",
            allowed=(
                "color", "linear_gradient", "radial_gradient", "angular_gradient",
                "material", "hierarchical",
            ),
            default="color",
        ))
        object.__setattr__(self, "value", normalize_wire_value(
            self.value, owner="ShapeStyle", field="value", max_items=256
        ))

    def to_wire(self) -> dict[str, Any]:
        if self.kind == "color":
            return {"kind": "color", "color": self.value}
        if self.kind in {"material", "hierarchical"}:
            return {"kind": self.kind, "value": self.value}
        return {"kind": self.kind, **dict(self.value)}


def normalize_shape_style(value: Any, *, owner: str, field: str) -> Any:
    if isinstance(value, ShapeStyle):
        return value.to_wire()
    if isinstance(value, Mapping) and "kind" in value:
        return normalize_wire_value(value, owner=owner, field=field, max_items=256)
    if isinstance(value, str):
        material_aliases = {
            "regular": "regular",
            "regular_material": "regular",
            "regularmaterial": "regular",
            "thin": "thin",
            "thin_material": "thin",
            "thinmaterial": "thin",
            "ultra_thin": "ultra_thin",
            "ultra_thin_material": "ultra_thin",
            "ultrathinmaterial": "ultra_thin",
            "thick": "thick",
            "thick_material": "thick",
            "thickmaterial": "thick",
            "ultra_thick": "ultra_thick",
            "ultra_thick_material": "ultra_thick",
            "ultrathickmaterial": "ultra_thick",
            "bar": "bar",
            "bar_material": "bar",
            "barmaterial": "bar",
        }
        token = _snake_token(value)
        compact = token.replace("_", "")
        material = material_aliases.get(token) or material_aliases.get(compact)
        if material is not None:
            return ShapeStyle.material(material).to_wire()
    return normalize_color(value, owner=owner, field=field)


__all__ = [
    "Action",
    "AttributedSpan",
    "ColorLike",
    "GridItem",
    "Option",
    "PresentationDetent",
    "ShapeStyle",
    "TableColumn",
]
