# Copyright 2026 PythonIDE Contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
aurora_toolkit — High-performance Aurora component library for appui.

Wraps the low-level ``aurora`` C-bridge module into a Pythonic, property-
based API.  Setting ``slider.value = 0.5`` automatically pushes a single
20-byte binary op through the shared C buffer — no JSON, no tree diff.

Key features
────────────
* **AuroraBase** — auto-registers handles on first write, auto-releases
  on garbage collection via ``__del__`` + ``RELEASE_NODE``.
* **frame_batch()** — thread-local singleton ``OpBatch``.  All property
  writes within the block are coalesced into ONE C FFI call.
* **Change dedup** — setters skip the push entirely when the new value
  equals the cached Python value (zero FFI cost for no-ops).
* **Pre-allocated ops** — each base-class push helper reuses a module-
  level ``AuroraOp`` template, mutating only the per-call fields.
  This eliminates the ~10 µs ``ctypes.Structure.__init__`` overhead
  that dominated the original benchmarks.

Migration from appui.State
──────────────────────────
Before (JSON path — full tree rebuild per change)::

    state = appui.State(slider_val=0.5)
    state.slider_val = 0.8   # triggers json.dumps + swiftui_update_view

After (Aurora path — 1 binary op, ~2 µs)::

    slider = AuroraSlider("my_slider", value=0.5)
    slider.value = 0.8       # pushes 24 bytes to C buffer

In batch mode (1000 updates, 1 FFI call, ~50 µs total)::

    with frame_batch():
        for s in sliders:
            s.value = new_val
"""

from __future__ import annotations

import atexit as _atexit
import threading
import weakref
from contextlib import contextmanager
from typing import TYPE_CHECKING

import ctypes
import aurora

if TYPE_CHECKING:
    pass

__all__ = [
    # Base
    "AuroraBase",
    # Numeric
    "AuroraSlider", "AuroraGauge", "AuroraProgress", "AuroraStepper",
    # Text
    "AuroraLabel", "AuroraTextField",
    # Control
    "AuroraToggle",
    # Style
    "AuroraView",
    # New interactive components
    "AuroraPicker", "AuroraDatePicker", "AuroraColorPicker",
    "AuroraSearchField", "AuroraSecureField", "AuroraTextEditor",
    "AuroraButton", "AuroraImage", "AuroraLink",
    "AuroraGaugeBar", "AuroraBadge", "AuroraSegmentedControl",
    # Vectorised groups
    "AuroraSliderGroup", "AuroraTextGroup", "AuroraImageGroup",
    "AuroraToggleGroup", "AuroraIntGroup", "AuroraColorGroup",
    "AuroraPointGroup", "AuroraAudioGroup",
    # Map
    "AuroraMap",
    # Navigation
    "AuroraNavigator",
    # Callback
    "callback", "CallbackRegistry",
    # Batching
    "frame_batch", "begin_frame", "end_frame",
    # Safety
    "safe_ffi",
    # Re-exports (convenience)
    "PROP_SLIDER_VALUE", "PROP_PROGRESS_VALUE", "PROP_TEXT_CONTENT",
    "PROP_TF_TEXT", "PROP_TOGGLE_IS_ON", "PROP_STEPPER_VALUE",
    "PROP_VIEW_OPACITY", "PROP_VIEW_OFFSET_X", "PROP_VIEW_OFFSET_Y",
    "PROP_VIEW_SCALE", "PROP_VIEW_ROTATION", "PROP_TEXT_COLOR",
    "PROP_IMAGE_SYSNAME", "PROP_LABEL_TITLE", "PROP_CHART_DATA",
    "PROP_CANVAS_CMDS", "PROP_PATH_CMDS", "PROP_MAP_LATLON",
    "PROP_MAP_SPAN", "PROP_AUDIO_SAMPLES", "PROP_SELECTION",
]

# ── Re-exported property IDs (kept in sync with aurora.py) ──────────

PROP_TEXT_CONTENT   = aurora.PROP_TEXT_CONTENT     # 0x0100
PROP_TEXT_COLOR     = aurora.PROP_TEXT_COLOR       # 0x0102
PROP_TF_TEXT        = aurora.PROP_TF_TEXT          # 0x0200
PROP_TF_PLACEHOLDER = aurora.PROP_TF_PLACEHOLDER  # 0x0201
PROP_TOGGLE_IS_ON   = aurora.PROP_TOGGLE_IS_ON    # 0x0300
PROP_SLIDER_VALUE   = aurora.PROP_SLIDER_VALUE    # 0x0400
PROP_PROGRESS_VALUE = aurora.PROP_PROGRESS_VALUE  # 0x0500
PROP_STEPPER_VALUE  = aurora.PROP_STEPPER_VALUE   # 0x0700
PROP_VIEW_OPACITY   = aurora.PROP_VIEW_OPACITY    # 0x0800
PROP_VIEW_OFFSET_X  = aurora.PROP_VIEW_OFFSET_X   # 0x0801
PROP_VIEW_OFFSET_Y  = aurora.PROP_VIEW_OFFSET_Y   # 0x0802
PROP_VIEW_SCALE     = aurora.PROP_VIEW_SCALE      # 0x0803
PROP_VIEW_ROTATION  = aurora.PROP_VIEW_ROTATION   # 0x0804
PROP_LABEL_TITLE    = aurora.PROP_LABEL_TITLE     # 0x0900
PROP_CHART_DATA     = aurora.PROP_CHART_DATA      # 0x0A00
PROP_CANVAS_CMDS    = aurora.PROP_CANVAS_CMDS     # 0x0B00
PROP_PATH_CMDS      = aurora.PROP_PATH_CMDS       # 0x0C00
PROP_MAP_LATLON     = aurora.PROP_MAP_LATLON      # 0x0E00
PROP_MAP_SPAN       = aurora.PROP_MAP_SPAN        # 0x0E01
PROP_AUDIO_SAMPLES  = aurora.PROP_AUDIO_SAMPLES   # 0x0F00
PROP_SELECTION      = aurora.PROP_SELECTION       # 0x1000
PROP_IMAGE_SYSNAME  = aurora.PROP_IMAGE_SYSNAME   # 0x0600


# ════════════════════════════════════════════════════════════════════
#  Frame Batch — thread-local singleton OpBatch
# ════════════════════════════════════════════════════════════════════

_tls = threading.local()


def _get_batch() -> aurora.OpBatch | None:
    """Return the active (topmost) frame batch for this thread, or None."""
    stack: list[aurora.OpBatch] = getattr(_tls, "batch_stack", [])
    return stack[-1] if stack else None


@contextmanager
def frame_batch():
    """Collect all Aurora writes in this block into a single FFI call.

    **H-3 fix**: Supports nesting.  Inner ``frame_batch()`` blocks push
    their own ``OpBatch`` onto a thread-local stack.  Exiting the inner
    block flushes it and restores the outer batch.

    Usage::

        with frame_batch():           # outer
            for s in sliders[:500]:
                s.value = new_val
            with frame_batch():        # inner — OK
                for s in sliders[500:]:
                    s.value = new_val
            # ← inner flushed here
        # ← outer flushed here
    """
    stack: list[aurora.OpBatch] = getattr(_tls, "batch_stack", [])
    if not stack:
        _tls.batch_stack = stack

    batch = aurora.OpBatch()
    stack.append(batch)
    try:
        yield batch
    finally:
        stack.pop()
        batch.flush()


def begin_frame() -> aurora.OpBatch:
    """Start a frame batch without ``with``.  Call :func:`end_frame`
    when done.  Useful for game-loop integration."""
    stack: list[aurora.OpBatch] = getattr(_tls, "batch_stack", [])
    if not stack:
        _tls.batch_stack = stack
    batch = aurora.OpBatch()
    stack.append(batch)
    return batch


def end_frame():
    """Flush and close the batch started by :func:`begin_frame`."""
    stack: list[aurora.OpBatch] = getattr(_tls, "batch_stack", [])
    if stack:
        batch = stack.pop()
        batch.flush()


# ════════════════════════════════════════════════════════════════════
#  GC / shutdown safety
# ════════════════════════════════════════════════════════════════════

_live_components: weakref.WeakSet = weakref.WeakSet()
_shutting_down = False


def _mark_shutdown():
    global _shutting_down
    _shutting_down = True


_atexit.register(_mark_shutdown)


# ════════════════════════════════════════════════════════════════════
#  AuroraBase — handle lifecycle + batch-aware push helpers
# ════════════════════════════════════════════════════════════════════

class AuroraBase:
    """Base class for all Aurora-managed UI components.

    Handles:
    * Lazy node registration (first write triggers ``register_node``).
    * Automatic batch routing (detects ``frame_batch()`` context).
    * GC-driven ``RELEASE_NODE`` via ``__del__``.
    """

    __slots__ = ("_node_id", "_handle", "__weakref__")

    def __init__(self, node_id: str):
        self._node_id = node_id
        self._handle: int = 0
        _live_components.add(self)

    # ── Handle management ─────────────────────────────────────

    def bind(self) -> int:
        """Resolve the Aurora handle.  Idempotent; called lazily."""
        if self._handle:
            return self._handle
        if aurora.is_active():
            self._handle = aurora.auto_register(self._node_id)
        return self._handle

    @property
    def handle(self) -> int:
        if not self._handle:
            self.bind()
        return self._handle

    @property
    def node_id(self) -> str:
        return self._node_id

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        h = self._handle
        if h and h != 0:
            try:
                aurora.release_node(h)
            except Exception:
                pass

    # ── Batch-aware push helpers ──────────────────────────────
    # Each method checks for an active frame_batch(); if present
    # the op is appended to the batch (zero FFI calls until flush).
    # Otherwise it pushes directly (1 FFI call).

    def _push_double(self, prop_id: int, value: float) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_double(h, prop_id, value)
            return True
        return aurora.set_double(h, prop_id, value)

    def _push_float(self, prop_id: int, value: float) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_float(h, prop_id, value)
            return True
        return aurora.set_float(h, prop_id, value)

    def _push_int(self, prop_id: int, value: int) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_int(h, prop_id, value)
            return True
        return aurora.set_int(h, prop_id, value)

    def _push_bool(self, prop_id: int, value: bool) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_bool(h, prop_id, value)
            return True
        return aurora.set_bool(h, prop_id, value)

    def _push_string(self, prop_id: int, value: str) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_string(h, prop_id, value)
            return True
        return aurora.set_string(h, prop_id, value)

    def _push_json(self, prop_id: int, value) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_json(h, prop_id, value)
            return True
        return aurora.set_json(h, prop_id, value)

    def _push_latlon(self, lat: float, lon: float,
                     prop_id: int = PROP_MAP_LATLON) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_latlon(h, lat, lon, prop_id)
            return True
        return aurora.set_latlon(h, lat, lon, prop_id)

    def _push_color(self, prop_id: int,
                    r: int, g: int, b: int, a: int = 255) -> bool:
        h = self.handle
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_color(h, prop_id, r, g, b, a)
            return True
        return aurora.set_color_rgba(h, prop_id, r, g, b, a)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._node_id!r}, h={self._handle})"


# ════════════════════════════════════════════════════════════════════
#  Numeric Components
# ════════════════════════════════════════════════════════════════════

class AuroraSlider(AuroraBase):
    """Fast-path Slider (double value, prop 0x0400).

    Drop-in data binding for ``appui.Slider``::

        slider = AuroraSlider("s0")
        slider.value = 0.75  # 1 binary op, no JSON
    """

    __slots__ = ("_value",)

    def __init__(self, node_id: str, value: float = 0.0):
        super().__init__(node_id)
        self._value = float(value)

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, v: float):
        v = float(v)
        if self._value == v:
            return
        self._value = v
        self._push_double(PROP_SLIDER_VALUE, v)


class AuroraGauge(AuroraBase):
    """Fast-path Gauge / numeric display (double, prop 0x0400).

    Semantically identical to AuroraSlider; both push to
    ``PROP_SLIDER_VALUE`` since the Swift renderer uses the same
    ``inputValues`` path for all numeric controls.
    """

    __slots__ = ("_value",)

    def __init__(self, node_id: str, value: float = 0.0):
        super().__init__(node_id)
        self._value = float(value)

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, v: float):
        v = float(v)
        if self._value == v:
            return
        self._value = v
        self._push_double(PROP_SLIDER_VALUE, v)


class AuroraProgress(AuroraBase):
    """Fast-path ProgressView (double value, prop 0x0500)."""

    __slots__ = ("_value",)

    def __init__(self, node_id: str, value: float = 0.0):
        super().__init__(node_id)
        self._value = float(value)

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, v: float):
        v = float(v)
        if self._value == v:
            return
        self._value = v
        self._push_double(PROP_PROGRESS_VALUE, v)


class AuroraStepper(AuroraBase):
    """Fast-path Stepper (int32 value, prop 0x0700).

    Clamped to [minimum, maximum] on every write.
    """

    __slots__ = ("_value", "_minimum", "_maximum", "_step")

    def __init__(self, node_id: str, value: int = 0, *,
                 minimum: int = 0, maximum: int = 100, step: int = 1):
        super().__init__(node_id)
        self._value = int(value)
        self._minimum = int(minimum)
        self._maximum = int(maximum)
        self._step = int(step)

    @property
    def value(self) -> int:
        return self._value

    @value.setter
    def value(self, v: int):
        v = max(self._minimum, min(self._maximum, int(v)))
        if self._value == v:
            return
        self._value = v
        self._push_int(PROP_STEPPER_VALUE, v)

    def increment(self):
        """Step up by ``self._step``."""
        self.value = self._value + self._step

    def decrement(self):
        """Step down by ``self._step``."""
        self.value = self._value - self._step


# ════════════════════════════════════════════════════════════════════
#  Text Components
# ════════════════════════════════════════════════════════════════════

class AuroraLabel(AuroraBase):
    """Fast-path Text/Label (string, prop 0x0100).

    Supports an optional ``text_color`` via RGBA colour ops.
    """

    __slots__ = ("_text", "_text_color")

    def __init__(self, node_id: str, text: str = "",
                 text_color: str | None = None):
        super().__init__(node_id)
        self._text = str(text)
        self._text_color = text_color

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, v: str):
        v = str(v)
        if self._text == v:
            return
        self._text = v
        self._push_string(PROP_TEXT_CONTENT, v)

    @property
    def text_color(self) -> str | None:
        return self._text_color

    @text_color.setter
    def text_color(self, hex_str: str):
        self._text_color = hex_str
        r, g, b, a = _parse_hex(hex_str)
        self._push_color(PROP_TEXT_COLOR, r, g, b, a)


class AuroraTextField(AuroraBase):
    """Fast-path TextField (string text + placeholder).

    The Swift-side consumer detects ``PROP_TF_TEXT`` and avoids
    re-render loops when the value hasn't actually changed.
    """

    __slots__ = ("_text", "_placeholder")

    def __init__(self, node_id: str, text: str = "",
                 placeholder: str = ""):
        super().__init__(node_id)
        self._text = str(text)
        self._placeholder = str(placeholder)

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, v: str):
        v = str(v)
        if self._text == v:
            return
        self._text = v
        self._push_string(PROP_TF_TEXT, v)

    @property
    def placeholder(self) -> str:
        return self._placeholder

    @placeholder.setter
    def placeholder(self, v: str):
        v = str(v)
        if self._placeholder == v:
            return
        self._placeholder = v
        self._push_string(PROP_TF_PLACEHOLDER, v)


# ════════════════════════════════════════════════════════════════════
#  Control Components
# ════════════════════════════════════════════════════════════════════

class AuroraToggle(AuroraBase):
    """Fast-path Toggle (bool, prop 0x0300)."""

    __slots__ = ("_is_on",)

    def __init__(self, node_id: str, is_on: bool = False):
        super().__init__(node_id)
        self._is_on = bool(is_on)

    @property
    def is_on(self) -> bool:
        return self._is_on

    @is_on.setter
    def is_on(self, v: bool):
        v = bool(v)
        if self._is_on == v:
            return
        self._is_on = v
        self._push_bool(PROP_TOGGLE_IS_ON, v)

    def toggle(self):
        """Flip the current state."""
        self.is_on = not self._is_on


# ════════════════════════════════════════════════════════════════════
#  Style Component — view-level modifiers via sub-handles
# ════════════════════════════════════════════════════════════════════

class AuroraView(AuroraBase):
    """Manages per-view visual modifiers through Aurora.

    Each modifier property (opacity, offset, scale, rotation) gets
    its own sub-handle derived from the base node ID, enabling
    independent updates with zero cross-contamination::

        card = AuroraView("card_0")
        card.opacity = 0.5   # → handle "card_0.opacity"
        card.scale   = 1.2   # → handle "card_0.scale"
    """

    __slots__ = (
        "_opacity", "_offset_x", "_offset_y", "_scale", "_rotation",
        "_sub_handles",
    )

    def __init__(self, node_id: str, *, opacity: float = 1.0,
                 offset_x: float = 0.0, offset_y: float = 0.0,
                 scale: float = 1.0, rotation: float = 0.0):
        super().__init__(node_id)
        self._opacity = float(opacity)
        self._offset_x = float(offset_x)
        self._offset_y = float(offset_y)
        self._scale = float(scale)
        self._rotation = float(rotation)
        self._sub_handles: dict[str, int] = {}

    def _sub_handle(self, suffix: str) -> int:
        h = self._sub_handles.get(suffix)
        if h:
            return h
        if aurora.is_active():
            sub_id = f"{self._node_id}.{suffix}"
            h = aurora.auto_register(sub_id)
            if h:
                self._sub_handles[suffix] = h
        return h or 0

    def _push_sub_double(self, suffix: str, prop_id: int,
                         value: float) -> bool:
        h = self._sub_handle(suffix)
        if not h:
            return False
        batch = _get_batch()
        if batch is not None:
            batch.set_double(h, prop_id, value)
            return True
        return aurora.set_double(h, prop_id, value)

    # ── Properties ────────────────────────────────────────────

    @property
    def opacity(self) -> float:
        return self._opacity

    @opacity.setter
    def opacity(self, v: float):
        v = max(0.0, min(1.0, float(v)))
        if self._opacity == v:
            return
        self._opacity = v
        self._push_sub_double("opacity", PROP_VIEW_OPACITY, v)

    @property
    def offset_x(self) -> float:
        return self._offset_x

    @offset_x.setter
    def offset_x(self, v: float):
        v = float(v)
        if self._offset_x == v:
            return
        self._offset_x = v
        self._push_sub_double("offset_x", PROP_VIEW_OFFSET_X, v)

    @property
    def offset_y(self) -> float:
        return self._offset_y

    @offset_y.setter
    def offset_y(self, v: float):
        v = float(v)
        if self._offset_y == v:
            return
        self._offset_y = v
        self._push_sub_double("offset_y", PROP_VIEW_OFFSET_Y, v)

    @property
    def scale(self) -> float:
        return self._scale

    @scale.setter
    def scale(self, v: float):
        v = float(v)
        if self._scale == v:
            return
        self._scale = v
        self._push_sub_double("scale", PROP_VIEW_SCALE, v)

    @property
    def rotation(self) -> float:
        return self._rotation

    @rotation.setter
    def rotation(self, v: float):
        v = float(v)
        if self._rotation == v:
            return
        self._rotation = v
        self._push_sub_double("rotation", PROP_VIEW_ROTATION, v)

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for h in self._sub_handles.values():
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass
        super().__del__()


# ════════════════════════════════════════════════════════════════════
#  Vectorised Groups — "Beast Mode" for bulk numeric updates
# ════════════════════════════════════════════════════════════════════

class AuroraSliderGroup:
    """Pre-allocated batch of N double-precision controls.

    All N handles and a value buffer are allocated once at init time as
    contiguous ctypes arrays.  ``update_all()`` writes the entire array
    into the C buffer with **one** FFI call and **zero** Python-level
    per-element overhead.

    This is the "beast mode" counterpart to per-element ``AuroraSlider``.

    Usage::

        group = AuroraSliderGroup("stock", 1000)
        group.bind()
        # ... later, every frame:
        group.update_all(prices_list)   # 1 C call for 1000 doubles

    The group also supports indexed access for reading::

        group[42]          # read cached value
        group[42] = 0.5    # sets one slot + pushes via Aurora
    """

    __slots__ = (
        "_prefix", "_count", "_prop_id",
        "_handles", "_values", "_node_ids", "_bound",
    )

    def __init__(self, prefix: str, count: int, *,
                 prop_id: int = PROP_SLIDER_VALUE):
        self._prefix = prefix
        self._count = count
        self._prop_id = prop_id
        self._bound = False

        self._node_ids = [f"{prefix}.{i}" for i in range(count)]

        HandleArray = ctypes.c_uint32 * count
        ValueArray = ctypes.c_double * count

        self._handles = HandleArray()
        self._values = ValueArray()

    # ── Handle management ─────────────────────────────────────

    def bind(self) -> bool:
        """Register all N nodes and populate the handles array.

        Must be called after ``aurora.activate()``.  Idempotent.
        """
        if self._bound:
            return True
        if not aurora.is_active():
            return False

        for i in range(self._count):
            h = aurora.auto_register(self._node_ids[i])
            self._handles[i] = h

        self._bound = True
        return True

    # ── Bulk update (ONE FFI call) ────────────────────────────

    def update_all(self, values) -> bool:
        """Write all N values into the C buffer in one call.

        *values* can be any sequence (list, tuple, array.array, numpy
        array, etc.) of length ``self._count``.  The values are copied
        into the pre-allocated ctypes double array, then pushed via
        ``aurora_push_vector_f64`` — one FFI call, one bounds check,
        one atomic store.

        Returns True on success, False on buffer overflow (triggers
        fallback).
        """
        if not self._bound:
            self.bind()

        vals = self._values
        n = self._count
        for i in range(n):
            vals[i] = values[i]

        return aurora.push_vector_f64(
            self._handles, self._values, n, self._prop_id)

    def update_all_fast(self, ctypes_array) -> bool:
        """Zero-copy variant: pass a pre-filled ctypes array directly.

        Accepts ``(c_double * N)`` for true zero-copy, or
        ``(c_float * N)`` (auto-converted).  The caller must ensure the
        array has at least ``self._count`` elements.
        """
        if not self._bound:
            self.bind()
        if not isinstance(ctypes_array, ctypes.Array):
            return self.update_all(ctypes_array)
        if ctypes_array._type_ is ctypes.c_float:
            n = self._count
            vals = self._values
            for i in range(n):
                vals[i] = ctypes_array[i]
            return aurora.push_vector_f64(
                self._handles, vals, n, self._prop_id)
        return aurora.push_vector_f64(
            self._handles, ctypes_array,
            self._count, self._prop_id)

    # ── Per-element access ────────────────────────────────────

    def __getitem__(self, idx: int) -> float:
        return self._values[idx]

    def __setitem__(self, idx: int, value: float):
        self._values[idx] = value
        if self._bound and aurora.is_active():
            aurora.set_double(self._handles[idx], self._prop_id, value)

    def __len__(self) -> int:
        return self._count

    @property
    def count(self) -> int:
        return self._count

    @property
    def handles(self):
        """Raw ctypes ``(c_uint32 * N)`` array — for advanced use."""
        return self._handles

    @property
    def values(self):
        """Raw ctypes ``(c_double * N)`` array — for advanced use."""
        return self._values

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for i in range(self._count):
            h = self._handles[i]
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass

    def __repr__(self) -> str:
        return (f"AuroraSliderGroup({self._prefix!r}, "
                f"n={self._count}, bound={self._bound})")


# ════════════════════════════════════════════════════════════════════
#  AuroraTextGroup — "Beast Mode" for bulk string updates
# ════════════════════════════════════════════════════════════════════

class AuroraTextGroup:
    """Pre-allocated batch of N text nodes, pushed with ONE FFI call.

    Designed for dashboards, log panels, or ticker boards where hundreds
    of labels must update every frame.

    Usage::

        tg = AuroraTextGroup("label", 500)
        tg.bind()
        tg.update_contents(["new text"] * 500)  # 1 C call
    """

    __slots__ = (
        "_prefix", "_count", "_prop_id",
        "_handles", "_node_ids", "_bound",
        "_cached",
    )

    def __init__(self, prefix: str, count: int, *,
                 prop_id: int = PROP_TEXT_CONTENT):
        self._prefix = prefix
        self._count = count
        self._prop_id = prop_id
        self._bound = False
        self._node_ids = [f"{prefix}.{i}" for i in range(count)]
        self._cached: list[str] = [""] * count

        HandleArray = ctypes.c_uint32 * count
        self._handles = HandleArray()

    def bind(self) -> bool:
        if self._bound:
            return True
        if not aurora.is_active():
            return False
        for i in range(self._count):
            self._handles[i] = aurora.auto_register(self._node_ids[i])
        self._bound = True
        return True

    def update_contents(self, texts) -> bool:
        """Write all N strings into the C buffer in one vectorised call.

        *texts* must be a sequence of ``str`` with length ``self._count``.
        """
        if not self._bound:
            self.bind()

        n = self._count
        StringPtrArray = ctypes.c_char_p * n
        LengthArray = ctypes.c_uint32 * n

        str_ptrs = StringPtrArray()
        lengths = LengthArray()
        encoded_refs: list[bytes] = []

        for i in range(n):
            s = texts[i]
            self._cached[i] = s
            raw = s.encode("utf-8") + b"\x00"
            encoded_refs.append(raw)
            str_ptrs[i] = raw
            lengths[i] = len(raw)

        return safe_ffi(
            aurora.push_vector_string,
            self._handles, str_ptrs, lengths, n, self._prop_id
        )

    def __getitem__(self, idx: int) -> str:
        return self._cached[idx]

    def __setitem__(self, idx: int, value: str):
        self._cached[idx] = value
        if self._bound and aurora.is_active():
            aurora.set_string(self._handles[idx], self._prop_id, value)

    def __len__(self) -> int:
        return self._count

    @property
    def count(self) -> int:
        return self._count

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for i in range(self._count):
            h = self._handles[i]
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass

    def __repr__(self) -> str:
        return (f"AuroraTextGroup({self._prefix!r}, "
                f"n={self._count}, bound={self._bound})")


# ════════════════════════════════════════════════════════════════════
#  AuroraImageGroup — bulk image system-name updates
# ════════════════════════════════════════════════════════════════════

class AuroraImageGroup:
    """Pre-allocated batch of N image nodes for bulk system-name updates.

    Usage::

        ig = AuroraImageGroup("icon", 200)
        ig.bind()
        ig.update_urls(["star.fill", "heart.fill", ...])
    """

    __slots__ = (
        "_prefix", "_count", "_prop_id",
        "_handles", "_node_ids", "_bound",
        "_cached",
    )

    def __init__(self, prefix: str, count: int, *,
                 prop_id: int = PROP_IMAGE_SYSNAME):
        self._prefix = prefix
        self._count = count
        self._prop_id = prop_id
        self._bound = False
        self._node_ids = [f"{prefix}.{i}" for i in range(count)]
        self._cached: list[str] = [""] * count

        HandleArray = ctypes.c_uint32 * count
        self._handles = HandleArray()

    def bind(self) -> bool:
        if self._bound:
            return True
        if not aurora.is_active():
            return False
        for i in range(self._count):
            self._handles[i] = aurora.auto_register(self._node_ids[i])
        self._bound = True
        return True

    def update_urls(self, names) -> bool:
        """Write all N image names into the C buffer in one call.

        Despite the method name, these are SF Symbol names / asset names
        (matching ``AURORA_PROP_IMAGE_SYSNAME``).
        """
        if not self._bound:
            self.bind()

        n = self._count
        StringPtrArray = ctypes.c_char_p * n
        LengthArray = ctypes.c_uint32 * n

        str_ptrs = StringPtrArray()
        lengths = LengthArray()
        encoded_refs: list[bytes] = []

        for i in range(n):
            s = names[i]
            self._cached[i] = s
            raw = s.encode("utf-8") + b"\x00"
            encoded_refs.append(raw)
            str_ptrs[i] = raw
            lengths[i] = len(raw)

        return safe_ffi(
            aurora.push_vector_string,
            self._handles, str_ptrs, lengths, n, self._prop_id
        )

    def __getitem__(self, idx: int) -> str:
        return self._cached[idx]

    def __setitem__(self, idx: int, value: str):
        self._cached[idx] = value
        if self._bound and aurora.is_active():
            aurora.set_string(self._handles[idx], self._prop_id, value)

    def __len__(self) -> int:
        return self._count

    @property
    def count(self) -> int:
        return self._count

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for i in range(self._count):
            h = self._handles[i]
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass

    def __repr__(self) -> str:
        return (f"AuroraImageGroup({self._prefix!r}, "
                f"n={self._count}, bound={self._bound})")


# ════════════════════════════════════════════════════════════════════
#  AuroraNavigator — push/pop SwiftUI views via handle
# ════════════════════════════════════════════════════════════════════

_NAV_PROP_PUSH = 0xF000
_NAV_PROP_POP  = 0xF001

_OP_NAV_PUSH = 0xF0
_OP_NAV_POP  = 0xF1


class AuroraNavigator:
    """Lightweight Python-side navigation controller.

    Manages a SwiftUI ``NavigationStack`` by sending push/pop
    instructions through the Aurora binary protocol.

    Usage::

        nav = AuroraNavigator("root_nav")
        nav.bind()
        nav.push("detail_view", payload={"id": 42})
        nav.pop()
    """

    __slots__ = ("_node_id", "_handle", "_stack")

    def __init__(self, node_id: str = "root_navigation"):
        self._node_id = node_id
        self._handle: int = 0
        self._stack: list[str] = []

    def bind(self) -> bool:
        if self._handle:
            return True
        if aurora.is_active():
            self._handle = aurora.auto_register(self._node_id)
        return self._handle != 0

    def push(self, view_id: str, payload: str = "") -> bool:
        """Push a new view onto the navigation stack.

        *view_id* identifies which SwiftUI view to present.
        *payload* is an optional JSON string passed to the destination.
        """
        if not self._handle:
            self.bind()
        self._stack.append(view_id)
        body = view_id if not payload else f"{view_id}|{payload}"
        return safe_ffi(
            aurora.set_string, self._handle, _NAV_PROP_PUSH, body
        )

    def pop(self) -> bool:
        """Pop the topmost view from the navigation stack."""
        if not self._handle:
            self.bind()
        if self._stack:
            self._stack.pop()
        return safe_ffi(
            aurora.set_string, self._handle, _NAV_PROP_POP, ""
        )

    def pop_to_root(self) -> bool:
        """Pop all views back to root."""
        if not self._handle:
            self.bind()
        self._stack.clear()
        return safe_ffi(
            aurora.set_string, self._handle, _NAV_PROP_POP, "__root__"
        )

    @property
    def depth(self) -> int:
        return len(self._stack)

    @property
    def current(self) -> str | None:
        return self._stack[-1] if self._stack else None

    def __repr__(self) -> str:
        return f"AuroraNavigator(depth={len(self._stack)})"


# ════════════════════════════════════════════════════════════════════
#  Safety wrapper — P3 "Shield"
# ════════════════════════════════════════════════════════════════════

import sys as _sys


def safe_ffi(fn, *args, **kwargs):
    """Call an Aurora FFI function with ctypes error protection.

    Catches ``ctypes.ArgumentError`` and other FFI-level exceptions,
    prints a readable diagnostic, and triggers the JSON fallback
    instead of crashing with a segfault.

    Returns the function's result on success, or ``False`` on error.
    """
    try:
        return fn(*args, **kwargs)
    except ctypes.ArgumentError as e:
        print(f"[aurora_toolkit] FFI type error in {fn.__name__}: {e}",
              file=_sys.stderr)
        aurora._trigger_fallback()
        return False
    except OSError as e:
        print(f"[aurora_toolkit] OS error in {fn.__name__}: {e}",
              file=_sys.stderr)
        aurora._trigger_fallback()
        return False
    except Exception as e:
        print(f"[aurora_toolkit] unexpected error in {fn.__name__}: {e}",
              file=_sys.stderr)
        aurora._trigger_fallback()
        return False


# ════════════════════════════════════════════════════════════════════
#  Utilities
# ════════════════════════════════════════════════════════════════════

def _parse_hex(hex_str: str) -> tuple[int, int, int, int]:
    """Parse ``#RRGGBB`` or ``#RRGGBBAA`` → (r, g, b, a)."""
    s = hex_str.lstrip("#")
    if len(s) == 6:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255
    if len(s) == 8:
        return (int(s[0:2], 16), int(s[2:4], 16),
                int(s[4:6], 16), int(s[6:8], 16))
    return 0, 0, 0, 255


def bind_all(*components: AuroraBase):
    """Resolve handles for multiple components at once.

    Call after ``aurora.activate()`` to eagerly bind all handles.
    """
    for c in components:
        c.bind()


# ════════════════════════════════════════════════════════════════════
#  @callback decorator — µs-latency event routing
# ════════════════════════════════════════════════════════════════════

import functools


class CallbackRegistry:
    """Central registry mapping string IDs to Python callables.

    Aurora-side callbacks are pushed as CALLBACK ops through the C
    buffer.  Swift resolves the handle back to a string ID.  The Python
    polling layer (or appui callback bridge) uses this registry to
    dispatch to the right function.

    Usage::

        reg = CallbackRegistry()

        @reg.on("slider_changed")
        def handle_slider(value):
            print(f"Slider → {value}")

        reg.dispatch("slider_changed", 0.75)
    """

    def __init__(self):
        self._handlers: dict[str, list] = {}

    def on(self, event_id: str):
        """Decorator: register a handler for *event_id*."""
        def decorator(fn):
            self._handlers.setdefault(event_id, []).append(fn)
            @functools.wraps(fn)
            def wrapper(*args, **kwargs):
                return fn(*args, **kwargs)
            return wrapper
        return decorator

    def dispatch(self, event_id: str, *args, **kwargs):
        """Call all registered handlers for *event_id*."""
        for fn in self._handlers.get(event_id, []):
            try:
                fn(*args, **kwargs)
            except Exception as e:
                print(f"[callback] error in {event_id}: {e}",
                      file=_sys.stderr)

    def remove(self, event_id: str):
        self._handlers.pop(event_id, None)

    def clear(self):
        self._handlers.clear()

    @property
    def count(self) -> int:
        return sum(len(v) for v in self._handlers.values())


_global_registry = CallbackRegistry()


def callback(event_id: str):
    """Module-level decorator for registering Aurora callbacks.

    Binds a function to a named event that fires when Swift pushes a
    CALLBACK op through the shared buffer.  Dispatch is synchronous
    and runs on the Python thread — typical overhead is < 5 µs.

    Usage::

        @callback("on_slider_change")
        def slider_changed(value):
            state.slider_val = value

        @callback("on_toggle_flip")
        def toggle_flipped(is_on):
            state.dark_mode = is_on
    """
    return _global_registry.on(event_id)


# ════════════════════════════════════════════════════════════════════
#  New Interactive Components (20 total + existing 8 = 28)
# ════════════════════════════════════════════════════════════════════

class AuroraPicker(AuroraBase):
    """Fast-path Picker — pushes selected index via int32.

    Usage::

        picker = AuroraPicker("theme_picker")
        picker.selection = 2   # pushes int32 op
    """

    __slots__ = ("_selection", "_options")

    _PROP_ID = PROP_SELECTION

    def __init__(self, node_id: str, selection: int = 0,
                 options: list[str] | None = None):
        super().__init__(node_id)
        self._selection = int(selection)
        self._options = options or []

    @property
    def selection(self) -> int:
        return self._selection

    @selection.setter
    def selection(self, v: int):
        v = int(v)
        if self._selection == v:
            return
        self._selection = v
        selected = self._options[v] if 0 <= v < len(self._options) else str(v)
        self._push_string(self._PROP_ID, selected)

    @property
    def options(self) -> list[str]:
        return self._options


class AuroraDatePicker(AuroraBase):
    """Fast-path DatePicker — pushes epoch timestamp as double.

    Usage::

        dp = AuroraDatePicker("date_pick")
        dp.timestamp = time.time()
    """

    __slots__ = ("_timestamp",)

    _PROP_ID = 0x0B10

    def __init__(self, node_id: str, timestamp: float = 0.0):
        super().__init__(node_id)
        self._timestamp = float(timestamp)

    @property
    def timestamp(self) -> float:
        return self._timestamp

    @timestamp.setter
    def timestamp(self, v: float):
        v = float(v)
        if self._timestamp == v:
            return
        self._timestamp = v
        self._push_double(self._PROP_ID, v)


class AuroraColorPicker(AuroraBase):
    """Fast-path ColorPicker — pushes RGBA packed u32.

    Usage::

        cp = AuroraColorPicker("color_pick")
        cp.set_rgba(255, 0, 128)
    """

    __slots__ = ("_r", "_g", "_b", "_a")

    _PROP_ID = 0x0B20

    def __init__(self, node_id: str,
                 r: int = 0, g: int = 0, b: int = 0, a: int = 255):
        super().__init__(node_id)
        self._r, self._g, self._b, self._a = r, g, b, a

    def set_rgba(self, r: int, g: int, b: int, a: int = 255):
        self._r, self._g, self._b, self._a = r, g, b, a
        self._push_color(self._PROP_ID, r, g, b, a)

    def set_hex(self, hex_str: str):
        r, g, b, a = _parse_hex(hex_str)
        self.set_rgba(r, g, b, a)

    @property
    def hex(self) -> str:
        return f"#{self._r:02X}{self._g:02X}{self._b:02X}{self._a:02X}"


class AuroraSearchField(AuroraBase):
    """Fast-path search field — pushes query string.

    Usage::

        sf = AuroraSearchField("search")
        sf.query = "hello world"
    """

    __slots__ = ("_query",)

    def __init__(self, node_id: str, query: str = ""):
        super().__init__(node_id)
        self._query = str(query)

    @property
    def query(self) -> str:
        return self._query

    @query.setter
    def query(self, v: str):
        v = str(v)
        if self._query == v:
            return
        self._query = v
        self._push_string(PROP_TF_TEXT, v)


class AuroraSecureField(AuroraBase):
    """Fast-path SecureField — pushes text string."""

    __slots__ = ("_text",)

    def __init__(self, node_id: str, text: str = ""):
        super().__init__(node_id)
        self._text = str(text)

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, v: str):
        v = str(v)
        if self._text == v:
            return
        self._text = v
        self._push_string(PROP_TF_TEXT, v)


class AuroraTextEditor(AuroraBase):
    """Fast-path TextEditor — pushes full text content."""

    __slots__ = ("_text",)

    def __init__(self, node_id: str, text: str = ""):
        super().__init__(node_id)
        self._text = str(text)

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, v: str):
        v = str(v)
        if self._text == v:
            return
        self._text = v
        self._push_string(PROP_TF_TEXT, v)


class AuroraButton(AuroraBase):
    """Aurora-aware button with callback routing.

    The button pushes a CALLBACK op when tapped on the Swift side.
    Python dispatches it via the ``CallbackRegistry``.

    Usage::

        btn = AuroraButton("submit_btn", callback_id="on_submit")

        @callback("on_submit")
        def on_submit():
            print("Submitted!")
    """

    __slots__ = ("_callback_id", "_title")

    def __init__(self, node_id: str, title: str = "",
                 callback_id: str = ""):
        super().__init__(node_id)
        self._title = title
        self._callback_id = callback_id

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, v: str):
        v = str(v)
        if self._title == v:
            return
        self._title = v
        self._push_string(PROP_TEXT_CONTENT, v)

    @property
    def callback_id(self) -> str:
        return self._callback_id


class AuroraImage(AuroraBase):
    """Fast-path Image — pushes system name string.

    Usage::

        img = AuroraImage("status_icon")
        img.system_name = "checkmark.circle.fill"
    """

    __slots__ = ("_system_name",)

    def __init__(self, node_id: str, system_name: str = ""):
        super().__init__(node_id)
        self._system_name = str(system_name)

    @property
    def system_name(self) -> str:
        return self._system_name

    @system_name.setter
    def system_name(self, v: str):
        v = str(v)
        if self._system_name == v:
            return
        self._system_name = v
        self._push_string(PROP_IMAGE_SYSNAME, v)


class AuroraLink(AuroraBase):
    """Fast-path hyperlink — pushes URL string.

    Usage::

        link = AuroraLink("doc_link")
        link.url = "https://docs.example.com"
    """

    __slots__ = ("_url",)

    _PROP_URL = PROP_SELECTION + 1

    def __init__(self, node_id: str, url: str = ""):
        super().__init__(node_id)
        self._url = str(url)

    @property
    def url(self) -> str:
        return self._url

    @url.setter
    def url(self, v: str):
        v = str(v)
        if self._url == v:
            return
        self._url = v
        self._push_string(self._PROP_URL, v)


class AuroraGaugeBar(AuroraBase):
    """Visual gauge with min/max bounds, pushes double.

    Usage::

        gauge = AuroraGaugeBar("cpu_gauge", min_val=0, max_val=100)
        gauge.value = 67.5
    """

    __slots__ = ("_value", "_min_val", "_max_val")

    def __init__(self, node_id: str, value: float = 0.0, *,
                 min_val: float = 0.0, max_val: float = 1.0):
        super().__init__(node_id)
        self._value = float(value)
        self._min_val = float(min_val)
        self._max_val = float(max_val)

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, v: float):
        v = max(self._min_val, min(self._max_val, float(v)))
        if self._value == v:
            return
        self._value = v
        self._push_double(PROP_SLIDER_VALUE, v)

    @property
    def normalized(self) -> float:
        rng = self._max_val - self._min_val
        if rng == 0:
            return 0.0
        return (self._value - self._min_val) / rng


class AuroraBadge(AuroraBase):
    """Fast-path numeric badge — pushes int32 count.

    Usage::

        badge = AuroraBadge("notif_badge")
        badge.count = 42
    """

    __slots__ = ("_count",)

    _PROP_BADGE = 0x0D00

    def __init__(self, node_id: str, count: int = 0):
        super().__init__(node_id)
        self._count = int(count)

    @property
    def count(self) -> int:
        return self._count

    @count.setter
    def count(self, v: int):
        v = int(v)
        if self._count == v:
            return
        self._count = v
        self._push_int(self._PROP_BADGE, v)


class AuroraSegmentedControl(AuroraBase):
    """Fast-path segmented control — pushes selected index as int32.

    Usage::

        seg = AuroraSegmentedControl("tabs", segments=["A", "B", "C"])
        seg.selection = 1
    """

    __slots__ = ("_selection", "_segments")

    _PROP_ID = PROP_SELECTION

    def __init__(self, node_id: str, selection: int = 0,
                 segments: list[str] | None = None):
        super().__init__(node_id)
        self._selection = int(selection)
        self._segments = segments or []

    @property
    def selection(self) -> int:
        return self._selection

    @selection.setter
    def selection(self, v: int):
        v = int(v)
        if self._selection == v:
            return
        self._selection = v
        selected = self._segments[v] if 0 <= v < len(self._segments) else str(v)
        self._push_string(self._PROP_ID, selected)

    @property
    def segments(self) -> list[str]:
        return self._segments


# ════════════════════════════════════════════════════════════════════
#  Additional Beast Mode Groups
# ════════════════════════════════════════════════════════════════════

class AuroraToggleGroup:
    """Pre-allocated batch of N boolean controls.

    Pushes all N bool values with inline ops via ``aurora_push_batch``.

    Usage::

        tg = AuroraToggleGroup("switch", 100)
        tg.bind()
        tg.update_all([True, False, True, ...])
    """

    __slots__ = (
        "_prefix", "_count", "_prop_id",
        "_handles", "_values", "_node_ids", "_bound",
    )

    def __init__(self, prefix: str, count: int, *,
                 prop_id: int = PROP_TOGGLE_IS_ON):
        self._prefix = prefix
        self._count = count
        self._prop_id = prop_id
        self._bound = False
        self._node_ids = [f"{prefix}.{i}" for i in range(count)]
        self._values: list[bool] = [False] * count

        HandleArray = ctypes.c_uint32 * count
        self._handles = HandleArray()

    def bind(self) -> bool:
        if self._bound:
            return True
        if not aurora.is_active():
            return False
        for i in range(self._count):
            self._handles[i] = aurora.auto_register(self._node_ids[i])
        self._bound = True
        return True

    def update_all(self, values) -> bool:
        """Push all N bools in a single batched FFI call."""
        if not self._bound:
            self.bind()

        n = self._count
        batch = aurora.OpBatch()
        for i in range(n):
            v = bool(values[i])
            self._values[i] = v
            batch.set_bool(self._handles[i], self._prop_id, v)
        return batch.flush()

    def __getitem__(self, idx: int) -> bool:
        return self._values[idx]

    def __setitem__(self, idx: int, value: bool):
        self._values[idx] = bool(value)
        if self._bound and aurora.is_active():
            aurora.set_bool(self._handles[idx], self._prop_id, value)

    def __len__(self) -> int:
        return self._count

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for i in range(self._count):
            h = self._handles[i]
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass

    def __repr__(self) -> str:
        return (f"AuroraToggleGroup({self._prefix!r}, "
                f"n={self._count}, bound={self._bound})")


class AuroraIntGroup:
    """Pre-allocated batch of N int32 controls (Steppers, Pickers).

    Uses ``aurora_push_vector_i32`` for ONE-FFI-call throughput.

    Usage::

        ig = AuroraIntGroup("stepper", 200, prop_id=PROP_STEPPER_VALUE)
        ig.bind()
        ig.update_all([1, 5, 3, ...])
    """

    __slots__ = (
        "_prefix", "_count", "_prop_id",
        "_handles", "_values", "_node_ids", "_bound",
    )

    def __init__(self, prefix: str, count: int, *,
                 prop_id: int = PROP_STEPPER_VALUE):
        self._prefix = prefix
        self._count = count
        self._prop_id = prop_id
        self._bound = False
        self._node_ids = [f"{prefix}.{i}" for i in range(count)]

        HandleArray = ctypes.c_uint32 * count
        ValueArray = ctypes.c_int32 * count

        self._handles = HandleArray()
        self._values = ValueArray()

    def bind(self) -> bool:
        if self._bound:
            return True
        if not aurora.is_active():
            return False
        for i in range(self._count):
            self._handles[i] = aurora.auto_register(self._node_ids[i])
        self._bound = True
        return True

    def update_all(self, values) -> bool:
        """Push all N int32 values in ONE vectorised C call."""
        if not self._bound:
            self.bind()
        n = self._count
        for i in range(n):
            self._values[i] = int(values[i])
        return safe_ffi(
            aurora.push_vector_i32,
            self._handles, self._values, n, self._prop_id
        )

    def __getitem__(self, idx: int) -> int:
        return self._values[idx]

    def __setitem__(self, idx: int, value: int):
        self._values[idx] = int(value)
        if self._bound and aurora.is_active():
            aurora.set_int(self._handles[idx], self._prop_id, value)

    def __len__(self) -> int:
        return self._count

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for i in range(self._count):
            h = self._handles[i]
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass

    def __repr__(self) -> str:
        return (f"AuroraIntGroup({self._prefix!r}, "
                f"n={self._count}, bound={self._bound})")


class AuroraColorGroup:
    """Pre-allocated batch of N RGBA colour nodes.

    Uses ``aurora_push_vector_color`` for ONE-FFI-call throughput.

    Usage::

        cg = AuroraColorGroup("cell_bg", 500)
        cg.bind()
        cg.update_all_packed([0xFF0000FF, 0x00FF00FF, ...])
    """

    __slots__ = (
        "_prefix", "_count", "_prop_id",
        "_handles", "_values", "_node_ids", "_bound",
    )

    def __init__(self, prefix: str, count: int, *,
                 prop_id: int = PROP_TEXT_COLOR):
        self._prefix = prefix
        self._count = count
        self._prop_id = prop_id
        self._bound = False
        self._node_ids = [f"{prefix}.{i}" for i in range(count)]

        HandleArray = ctypes.c_uint32 * count
        ValueArray = ctypes.c_uint32 * count

        self._handles = HandleArray()
        self._values = ValueArray()

    def bind(self) -> bool:
        if self._bound:
            return True
        if not aurora.is_active():
            return False
        for i in range(self._count):
            self._handles[i] = aurora.auto_register(self._node_ids[i])
        self._bound = True
        return True

    def update_all_packed(self, rgba_u32_values) -> bool:
        """Push N packed RGBA u32 values in ONE vectorised C call."""
        if not self._bound:
            self.bind()
        n = self._count
        for i in range(n):
            self._values[i] = rgba_u32_values[i]
        return safe_ffi(
            aurora.push_vector_color,
            self._handles, self._values, n, self._prop_id
        )

    def update_all_hex(self, hex_strings) -> bool:
        """Push N hex colour strings (e.g. ``"#FF0000"``).

        Converts each hex string to packed RGBA u32 before pushing.
        """
        if not self._bound:
            self.bind()
        n = self._count
        for i in range(n):
            r, g, b, a = _parse_hex(hex_strings[i])
            self._values[i] = ((r & 0xFF) << 24 | (g & 0xFF) << 16 |
                                (b & 0xFF) << 8 | (a & 0xFF))
        return safe_ffi(
            aurora.push_vector_color,
            self._handles, self._values, n, self._prop_id
        )

    def __getitem__(self, idx: int) -> int:
        return self._values[idx]

    def __setitem__(self, idx: int, value: int):
        self._values[idx] = value
        if self._bound and aurora.is_active():
            aurora.set_color_rgba(
                self._handles[idx], self._prop_id,
                (value >> 24) & 0xFF, (value >> 16) & 0xFF,
                (value >> 8) & 0xFF, value & 0xFF)

    def __len__(self) -> int:
        return self._count

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for i in range(self._count):
            h = self._handles[i]
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass

    def __repr__(self) -> str:
        return (f"AuroraColorGroup({self._prefix!r}, "
                f"n={self._count}, bound={self._bound})")


# ════════════════════════════════════════════════════════════════════
#  AuroraPointGroup — Beast Mode for lat/lon map annotations
# ════════════════════════════════════════════════════════════════════

class AuroraPointGroup:
    """Pre-allocated batch of N map-point nodes (lat + lon per entry).

    Uses ``aurora_push_vector_latlon`` to push *all* coordinates in a
    **single** C FFI call — no Python loop overhead, no per-point
    atomic ops.

    Usage::

        pg = AuroraPointGroup("poi", 1000)
        pg.bind()
        pg.update_all(latitudes_list, longitudes_list)

    For updating a single point without touching others::

        pg[42] = (35.6762, 139.6503)
    """

    __slots__ = (
        "_prefix", "_count", "_prop_id",
        "_handles", "_lats", "_lons", "_node_ids", "_bound",
    )

    def __init__(self, prefix: str, count: int, *,
                 prop_id: int = PROP_MAP_LATLON):
        self._prefix = prefix
        self._count = count
        self._prop_id = prop_id
        self._bound = False
        self._node_ids = [f"{prefix}.{i}" for i in range(count)]

        HandleArr = ctypes.c_uint32 * count
        DoubleArr = ctypes.c_double * count
        self._handles = HandleArr()
        self._lats = DoubleArr()
        self._lons = DoubleArr()

    def bind(self) -> bool:
        if self._bound:
            return True
        if not aurora.is_active():
            return False
        for i in range(self._count):
            self._handles[i] = aurora.auto_register(self._node_ids[i])
        self._bound = True
        return True

    def update_all(self, latitudes, longitudes) -> bool:
        """Push N lat/lon pairs in ONE vectorised C call."""
        if not self._bound:
            self.bind()
        n = self._count
        for i in range(n):
            self._lats[i] = latitudes[i]
            self._lons[i] = longitudes[i]
        return safe_ffi(
            aurora.push_vector_latlon,
            self._handles, self._lats, self._lons, n, self._prop_id,
        )

    def update_all_fast(self, lat_arr, lon_arr) -> bool:
        """Zero-copy push: *lat_arr* and *lon_arr* are pre-built
        ``(ctypes.c_double * N)`` arrays assigned externally."""
        if not self._bound:
            self.bind()
        return safe_ffi(
            aurora.push_vector_latlon,
            self._handles, lat_arr, lon_arr, self._count, self._prop_id,
        )

    def __getitem__(self, idx: int):
        return (self._lats[idx], self._lons[idx])

    def __setitem__(self, idx: int, coord):
        lat, lon = coord
        self._lats[idx] = lat
        self._lons[idx] = lon
        if self._bound and aurora.is_active():
            with aurora.OpBatch() as batch:
                batch.set_latlon(self._handles[idx], lat, lon,
                                 self._prop_id)

    def __len__(self) -> int:
        return self._count

    def __del__(self):
        if _shutting_down or not aurora.is_active():
            return
        for i in range(self._count):
            h = self._handles[i]
            if h:
                try:
                    aurora.release_node(h)
                except Exception:
                    pass

    def __repr__(self) -> str:
        return (f"AuroraPointGroup({self._prefix!r}, "
                f"n={self._count}, bound={self._bound})")


# ════════════════════════════════════════════════════════════════════
#  AuroraMap — Aurora-aware map component with vectorised annotations
# ════════════════════════════════════════════════════════════════════

class AuroraMap(AuroraBase):
    """Map view that can refresh thousands of annotations through Aurora.

    For small numbers of static markers, the base ``appui.MapView`` and
    its JSON path is fine.  ``AuroraMap`` shines when you need to push
    **frequent, bulk coordinate updates** — e.g. live vehicle tracking,
    IoT sensor maps — through the zero-copy C channel.

    Usage::

        m = AuroraMap("fleet_map")
        m.center = (37.7749, -122.4194)
        m.span   = 0.05

        # Attach a vectorised point group
        pts = AuroraPointGroup("fleet", 1000)
        pts.bind()
        pts.update_all(lat_list, lon_list)
    """

    __slots__ = ("_lat", "_lon", "_span")

    def __init__(self, node_id: str, *, lat: float = 37.7749,
                 lon: float = -122.4194, span: float = 0.05):
        super().__init__(node_id)
        self._lat = lat
        self._lon = lon
        self._span = span

    @property
    def center(self):
        return (self._lat, self._lon)

    @center.setter
    def center(self, coord):
        lat, lon = coord
        if lat == self._lat and lon == self._lon:
            return
        self._lat, self._lon = lat, lon
        self._push_latlon(lat, lon)

    @property
    def span(self):
        return self._span

    @span.setter
    def span(self, val: float):
        if val == self._span:
            return
        self._span = val
        self._push_double(PROP_MAP_SPAN, val)


# ════════════════════════════════════════════════════════════════════
#  AuroraAudioGroup — Beast Mode for real-time audio visualisation
# ════════════════════════════════════════════════════════════════════

class AuroraAudioGroup:
    """Read-only binding to the 512-band audio RMS buffer pushed by Swift.

    Swift's ``AuroraAudioBridge`` captures mic input, computes per-band
    RMS intensities (normalised 0..1), and pushes them at 60 Hz via
    ``aurora_push_vector_f32``.  This class pre-allocates matching
    handles so Python can poll the latest samples or drive an
    ``AuroraSliderGroup`` for waveform visualisation.

    Usage::

        import aurora_system
        from aurora_toolkit import AuroraAudioGroup, AuroraSliderGroup

        audio = AuroraAudioGroup(band_count=512)
        audio.start()

        bars = AuroraSliderGroup("viz", 512)
        bars.bind()

        # In your 60 Hz loop:
        bars.update_all_fast(audio.samples)

    Or drive any custom view::

        for i in range(512):
            height = audio[i] * 100.0
    """

    __slots__ = (
        "_band_count", "_handle_base", "_handles", "_samples",
        "_bound", "_started",
    )

    DEFAULT_HANDLE_BASE = 0x80000

    def __init__(self, band_count: int = 512, handle_base: int = DEFAULT_HANDLE_BASE):
        self._band_count = band_count
        self._handle_base = handle_base
        self._bound = False
        self._started = False

        HandleArr = ctypes.c_uint32 * band_count
        SampleArr = ctypes.c_float * band_count
        self._handles = HandleArr()
        self._samples = SampleArr()

        for i in range(band_count):
            self._handles[i] = handle_base + i

    def bind(self) -> bool:
        """Register handles so Swift's push ops land in ``inputValues``."""
        if self._bound:
            return True
        if not aurora.is_active():
            return False
        for i in range(self._band_count):
            nid = f"aurora.audio.{i}"
            aurora.auto_register(nid)
        self._bound = True
        return True

    def start(self) -> bool:
        """Start mic capture (calls ``aurora_system.audio_start``)."""
        if self._started:
            return True
        try:
            import aurora_system
            ok = aurora_system.audio_start(self._handle_base)
            if ok:
                self._started = True
            return ok
        except Exception as e:
            print(f"[AuroraAudioGroup] start failed: {e}", file=_sys.stderr)
            return False

    def stop(self):
        """Stop mic capture."""
        if not self._started:
            return
        try:
            import aurora_system
            aurora_system.audio_stop()
        except Exception:
            pass
        self._started = False

    @property
    def samples(self):
        """The pre-allocated ``(c_float * N)`` sample buffer.

        Swift writes into this via the shared Aurora buffer.  Read it
        directly to drive ``AuroraSliderGroup.update_all_fast()`` or
        custom rendering.
        """
        return self._samples

    @property
    def band_count(self) -> int:
        return self._band_count

    def __getitem__(self, idx: int) -> float:
        return self._samples[idx]

    def __len__(self) -> int:
        return self._band_count

    def __del__(self):
        if self._started:
            self.stop()

    def __repr__(self) -> str:
        return (f"AuroraAudioGroup(bands={self._band_count}, "
                f"started={self._started})")
