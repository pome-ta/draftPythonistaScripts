"""Typed, composable SwiftUI semantics used by the AppUI compatibility API.

These values are immutable descriptions.  Python never drives animation
frames: the description is lowered once and SwiftUI owns timing, interruption,
layout, and rendering on the native side.
"""

from __future__ import annotations

import copy
import json
import uuid

from appui_contract_values import (
    normalize_alignment,
    normalize_bool,
    normalize_callback,
    normalize_finite_number,
    normalize_token,
)


_ANIMATION_PREFIX = "@appui.animation.v1:"
_TRANSITION_PREFIX = "@appui.transition.v1:"


def _finite(value, name, *, minimum=None, maximum=None):
    return float(normalize_finite_number(
        value,
        owner="AppUI",
        field=name,
        minimum=minimum,
        maximum=maximum,
    ))


def _positive_int(value, name, *, maximum=None):
    return int(normalize_finite_number(
        value,
        owner="AppUI",
        field=name,
        minimum=1,
        maximum=maximum,
        integer=True,
    ))


def _encode(prefix, value):
    return prefix + json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


class Animation:
    """A SwiftUI-native animation description.

    Existing strings remain valid everywhere.  This object adds parameterized
    springs, delay, speed, repeat policies, and Reduce Motion behavior without
    introducing Python-per-frame callbacks.
    """

    __slots__ = ("_spec",)

    def __init__(self, kind="default", **parameters):
        token = normalize_token(
            kind,
            owner="Animation",
            field="kind",
            allowed=(
                "default", "linear", "ease_in", "ease_out", "ease_in_out",
                "spring", "interactive_spring", "interpolating_spring",
                "smooth", "snappy", "bouncy",
            ),
            default="default",
            aliases={"easeIn": "ease_in", "easeOut": "ease_out", "easeInOut": "ease_in_out"},
        )
        self._spec = {
            "kind": token,
            "parameters": dict(parameters),
            "delay": 0.0,
            "speed": 1.0,
            "repeat_count": None,
            "repeat_forever": False,
            "autoreverses": True,
            "respects_reduce_motion": True,
        }

    @classmethod
    def default(cls):
        return cls("default")

    @classmethod
    def linear(cls, duration=0.35):
        return cls("linear", duration=_finite(duration, "duration", minimum=0))

    @classmethod
    def ease_in(cls, duration=0.35):
        return cls("ease_in", duration=_finite(duration, "duration", minimum=0))

    @classmethod
    def ease_out(cls, duration=0.35):
        return cls("ease_out", duration=_finite(duration, "duration", minimum=0))

    @classmethod
    def ease_in_out(cls, duration=0.35):
        return cls("ease_in_out", duration=_finite(duration, "duration", minimum=0))

    @classmethod
    def spring(cls, response=0.45, damping_fraction=0.82,
               blend_duration=0.0):
        return cls(
            "spring",
            response=_finite(response, "response", minimum=0.01),
            damping_fraction=_finite(
                damping_fraction, "damping_fraction", minimum=0.01
            ),
            blend_duration=_finite(
                blend_duration, "blend_duration", minimum=0
            ),
        )

    @classmethod
    def interactive_spring(cls, response=0.32, damping_fraction=0.86,
                           blend_duration=0.0):
        return cls(
            "interactive_spring",
            response=_finite(response, "response", minimum=0.01),
            damping_fraction=_finite(
                damping_fraction, "damping_fraction", minimum=0.01
            ),
            blend_duration=_finite(
                blend_duration, "blend_duration", minimum=0
            ),
        )

    @classmethod
    def interpolating_spring(cls, mass=1.0, stiffness=170.0, damping=15.0,
                             initial_velocity=0.0):
        return cls(
            "interpolating_spring",
            mass=_finite(mass, "mass", minimum=0.0001),
            stiffness=_finite(stiffness, "stiffness", minimum=0),
            damping=_finite(damping, "damping", minimum=0),
            initial_velocity=_finite(initial_velocity, "initial_velocity"),
        )

    @classmethod
    def smooth(cls, duration=0.5, extra_bounce=0.0):
        return cls(
            "smooth",
            duration=_finite(duration, "duration", minimum=0),
            extra_bounce=_finite(extra_bounce, "extra_bounce"),
        )

    @classmethod
    def snappy(cls, duration=0.5, extra_bounce=0.0):
        return cls(
            "snappy",
            duration=_finite(duration, "duration", minimum=0),
            extra_bounce=_finite(extra_bounce, "extra_bounce"),
        )

    @classmethod
    def bouncy(cls, duration=0.5, extra_bounce=0.0):
        return cls(
            "bouncy",
            duration=_finite(duration, "duration", minimum=0),
            extra_bounce=_finite(extra_bounce, "extra_bounce"),
        )

    def _copy(self, **changes):
        value = object.__new__(Animation)
        value._spec = copy.deepcopy(self._spec)
        value._spec.update(changes)
        return value

    def delay(self, seconds):
        return self._copy(delay=_finite(seconds, "delay", minimum=0))

    def speed(self, factor):
        return self._copy(speed=_finite(factor, "speed", minimum=0.0001))

    def repeat_count(self, count, autoreverses=True):
        return self._copy(
            repeat_count=_positive_int(count, "count"),
            repeat_forever=False,
            autoreverses=normalize_bool(
                autoreverses, owner="Animation", field="autoreverses", default=True
            ),
        )

    def repeat_forever(self, autoreverses=True):
        return self._copy(
            repeat_count=None,
            repeat_forever=True,
            autoreverses=normalize_bool(
                autoreverses, owner="Animation", field="autoreverses", default=True
            ),
        )

    def respecting_reduce_motion(self, enabled=True):
        return self._copy(respects_reduce_motion=normalize_bool(
            enabled, owner="Animation", field="respects_reduce_motion", default=True
        ))

    def to_wire(self):
        return copy.deepcopy(self._spec)

    def _appui_token(self):
        return _encode(_ANIMATION_PREFIX, self._spec)

    def __repr__(self):
        return f"Animation({self._spec!r})"


class Transition:
    """Composable native SwiftUI transition description."""

    __slots__ = ("_spec",)

    def __init__(self, kind="opacity", **parameters):
        token = normalize_token(
            kind,
            owner="Transition",
            field="kind",
            allowed=(
                "identity", "opacity", "slide", "scale", "move", "push",
                "offset", "blur_replace", "asymmetric", "combined", "animated",
                "reduce_motion",
            ),
            default="opacity",
        )
        self._spec = {"kind": token, **copy.deepcopy(parameters)}

    @classmethod
    def identity(cls):
        return cls("identity")

    @classmethod
    def opacity(cls):
        return cls("opacity")

    @classmethod
    def slide(cls):
        return cls("slide")

    @classmethod
    def scale(cls, scale=0.0, anchor="center"):
        return cls(
            "scale",
            scale=_finite(scale, "scale", minimum=0),
            anchor=normalize_alignment(anchor, owner="Transition", field="anchor"),
        )

    @classmethod
    def move(cls, edge="trailing"):
        return cls("move", edge=str(edge))

    @classmethod
    def push(cls, edge="trailing"):
        return cls("push", edge=str(edge))

    @classmethod
    def offset(cls, x=0.0, y=0.0):
        return cls(
            "offset",
            x=_finite(x, "x"),
            y=_finite(y, "y"),
        )

    @classmethod
    def blur_replace(cls):
        return cls("blur_replace")

    @classmethod
    def asymmetric(cls, insertion, removal):
        return cls(
            "asymmetric",
            insertion=_transition_spec(insertion),
            removal=_transition_spec(removal),
        )

    def combined(self, other):
        return Transition(
            "combined",
            first=self.to_wire(),
            second=_transition_spec(other),
        )

    def animation(self, animation):
        value = Transition("animated", transition=self.to_wire())
        value._spec["animation"] = _animation_spec(animation)
        return value

    def respecting_reduce_motion(self, enabled=True):
        value = Transition("reduce_motion", transition=self.to_wire())
        value._spec["enabled"] = normalize_bool(
            enabled, owner="Transition", field="enabled", default=True
        )
        return value

    def to_wire(self):
        return copy.deepcopy(self._spec)

    def _appui_token(self):
        return _encode(_TRANSITION_PREFIX, self._spec)

    def __repr__(self):
        return f"Transition({self._spec!r})"


class Gesture:
    """First-class gesture description with callbacks and composition.

    AppUI preserves the recursive gesture tree and lowers it into one native
    SwiftUI gesture graph. Continuous values are delivered by the reliable
    callback envelope and are explicitly marked continuous by the renderer.
    """

    __slots__ = ("_spec", "_changed", "_ended", "_pressing")

    def __init__(self, kind, **parameters):
        self._spec = {"kind": str(kind), **dict(parameters)}
        self._changed = None
        self._ended = None
        self._pressing = None

    @classmethod
    def tap(cls, count=1):
        return cls("tap", count=_positive_int(count, "count", maximum=10))

    @classmethod
    def long_press(cls, minimum_duration=0.5, maximum_distance=10.0):
        return cls(
            "long_press",
            minimum_duration=_finite(
                minimum_duration, "minimum_duration", minimum=0, maximum=60
            ),
            maximum_distance=_finite(
                maximum_distance, "maximum_distance", minimum=0, maximum=100_000
            ),
        )

    @classmethod
    def drag(cls, minimum_distance=10.0, coordinate_space="local"):
        return cls(
            "drag",
            minimum_distance=_finite(
                minimum_distance, "minimum_distance", minimum=0, maximum=100_000
            ),
            coordinate_space=str(coordinate_space),
        )

    @classmethod
    def magnify(cls, minimum_scale_delta=0.01):
        return cls(
            "magnify",
            minimum_scale_delta=_finite(
                minimum_scale_delta, "minimum_scale_delta", minimum=0, maximum=100
            ),
        )

    @classmethod
    def rotate(cls, minimum_angle_delta=0.01):
        return cls(
            "rotate",
            minimum_angle_delta=_finite(
                minimum_angle_delta,
                "minimum_angle_delta",
                minimum=0,
                maximum=360_000,
            ),
        )

    def _copy(self):
        value = object.__new__(Gesture)
        value._spec = copy.deepcopy(self._spec)
        value._changed = self._changed
        value._ended = self._ended
        value._pressing = self._pressing
        return value

    def on_changed(self, action):
        value = self._copy()
        value._changed = normalize_callback(
            action, owner="Gesture", field="on_changed", optional=False
        )
        return value

    def on_ended(self, action):
        value = self._copy()
        value._ended = normalize_callback(
            action, owner="Gesture", field="on_ended", optional=False
        )
        return value

    def on_pressing(self, action):
        if self._spec.get("kind") != "long_press":
            raise ValueError("on_pressing() is available only for long_press gestures")
        value = self._copy()
        value._pressing = normalize_callback(
            action, owner="Gesture", field="on_pressing", optional=False
        )
        return value

    def simultaneously(self, other):
        return self._composed("simultaneous", other, "simultaneously")

    simultaneously_with = simultaneously

    def sequenced(self, before):
        """Require this gesture to succeed before ``before`` begins."""
        return self._composed("sequence", before, "sequenced")

    def exclusively(self, before):
        """Recognize this gesture or, if it fails, ``before``."""
        return self._composed("exclusive", before, "exclusively")

    def _composed(self, kind, other, operation):
        if not isinstance(other, Gesture):
            raise TypeError(f"{operation}() requires another Gesture")
        value = Gesture(kind)
        value._spec["gestures"] = [self, other]
        return value

    def to_wire(self):
        result = {}
        for key, value in self._spec.items():
            if key == "gestures":
                result[key] = [item.to_wire() for item in value]
            else:
                result[key] = copy.deepcopy(value)
        return result

    def _runtime_wire(self, *, _depth=0, _budget=None, _seen=None):
        """Serialize callbacks and composition without flattening semantics."""
        if _depth > 16:
            raise ValueError("gesture composition depth cannot exceed 16")
        if _budget is None:
            _budget = [0]
        if _seen is None:
            _seen = set()
        identity = id(self)
        if identity in _seen:
            raise ValueError("gesture composition cannot contain a cycle")
        _seen.add(identity)
        try:
            result = {}
            for key, value in self._spec.items():
                if key == "gestures":
                    children = list(value)
                    if len(children) != 2:
                        raise ValueError(
                            "composed gestures require exactly two children"
                        )
                    result[key] = [
                        item._runtime_wire(
                            _depth=_depth + 1,
                            _budget=_budget,
                            _seen=_seen,
                        )
                        for item in children
                    ]
                else:
                    result[key] = copy.deepcopy(value)
            if "gestures" not in self._spec:
                _budget[0] += 1
                if _budget[0] > 32:
                    raise ValueError("gesture composition cannot exceed 32 leaves")
            if self._changed is not None:
                result["on_changed_id"] = self._changed
            if self._ended is not None:
                result["on_ended_id"] = self._ended
            if self._pressing is not None:
                result["on_pressing_id"] = self._pressing
            return result
        finally:
            _seen.remove(identity)

    def __repr__(self):
        return f"Gesture({self.to_wire()!r})"


class Namespace:
    """Stable logical namespace for matched geometry and zoom navigation."""

    __slots__ = ("identifier",)

    def __init__(self, identifier=None):
        self.identifier = str(identifier or uuid.uuid4().hex)

    def __str__(self):
        return self.identifier

    def __repr__(self):
        return f"Namespace({self.identifier!r})"


def _animation_spec(value):
    if isinstance(value, Animation):
        return value.to_wire()
    if isinstance(value, dict):
        return copy.deepcopy(value)
    return {"kind": str(value or "default"), "parameters": {}}


def _animation_wire_value(value):
    return value._appui_token() if isinstance(value, Animation) else value


def _transition_spec(value):
    if isinstance(value, Transition):
        return value.to_wire()
    return {"kind": str(value or "opacity")}


def _transition_wire_value(value):
    return value._appui_token() if isinstance(value, Transition) else value


__all__ = ["Animation", "Transition", "Gesture", "Namespace"]
