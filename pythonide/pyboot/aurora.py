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
aurora.py — Python producer for the Aurora Engine binary reactive protocol.

This module provides zero-copy property writes from Python into the
shared C command buffer that Swift polls at ~125 Hz.  It is used as an
optional fast-path alongside the existing JSON pipeline in appui.py.

Usage (from appui internals)::

    import aurora

    aurora.activate()                         # start Swift consumer
    h = aurora.register_node("0.1.3")         # get a stable handle
    aurora.set_string(h, PROP_TF_TEXT, "hi")  # zero-JSON property push
    aurora.set_float(h, PROP_SLIDER_VALUE, 0.5)

Threading: all public functions are safe to call from the Python thread
that holds the GIL.  The C buffer uses atomics so the Swift consumer
can read concurrently without locks.
"""

from __future__ import annotations

import ctypes
import functools
import json
import math
import struct as _struct
import sys
import threading
import weakref

import appui_diagnostics as _diagnostics

__all__ = [
    # Lifecycle
    "activate", "shutdown", "is_active", "buffer_remaining",
    # Node management
    "register_node", "handle_for_node", "release_node",
    "auto_register", "auto_handle", "auto_reset",
    # Scalar writers
    "set_float", "set_double", "set_int", "set_bool",
    "set_string", "set_color_rgba", "set_modifier",
    # Vectorised
    "push_vector_f64", "push_vector_f32", "push_vector_i32",
    "push_vector_color", "push_vector_string", "push_vector_latlon",
    "set_json", "set_latlon",
    # Handles & batching
    "AuroraHandle", "OpBatch", "set_transaction_context_provider",
    # Fallback helpers
    "aurora_guard", "aurora_scope",
    # Aurora-Ready components
    "AuroraLabel", "AuroraGauge", "AuroraColor", "AuroraState",
    # Well-known property IDs
    "PROP_TEXT_CONTENT", "PROP_TEXT_FONT_SIZE", "PROP_TEXT_COLOR",
    "PROP_TF_TEXT", "PROP_TF_PLACEHOLDER",
    "PROP_TOGGLE_IS_ON", "PROP_SLIDER_VALUE",
    "PROP_PROGRESS_VALUE", "PROP_IMAGE_SYSNAME",
    "PROP_STEPPER_VALUE",
    "PROP_VIEW_OPACITY", "PROP_VIEW_OFFSET_X", "PROP_VIEW_OFFSET_Y",
    "PROP_VIEW_SCALE", "PROP_VIEW_ROTATION",
    "PROP_LABEL_TITLE", "PROP_CHART_DATA", "PROP_CANVAS_CMDS",
    "PROP_PATH_CMDS", "PROP_MAP_LATLON", "PROP_MAP_SPAN",
    "PROP_AUDIO_SAMPLES", "PROP_SELECTION",
    "PROP_TITLE", "PROP_SYSTEM_IMAGE", "PROP_LABEL", "PROP_URL", "PROP_HTML",
    "PROP_SPACING", "PROP_ALIGNMENT", "PROP_AXES", "PROP_SHOWS_INDICATORS",
    "PROP_PATH_COUNT", "PROP_IS_EXPANDED", "PROP_GENERIC_VALUE",
    "PROP_GENERIC_MIN", "PROP_GENERIC_MAX", "PROP_IS_PRESENTED",
    "PROP_MOD_FONT_NAME", "PROP_MOD_FONT_SIZE", "PROP_MOD_FONT_WEIGHT",
    "PROP_MOD_FONT_DESIGN", "PROP_MOD_LINE_LIMIT", "PROP_MOD_TEXT_ALIGNMENT",
    "PROP_MOD_TRUNCATION_MODE", "PROP_MOD_MIN_SCALE",
    "PROP_MOD_FOREGROUND_COLOR", "PROP_MOD_BACKGROUND_COLOR",
    "PROP_MOD_BACKGROUND_CORNER_RADIUS", "PROP_MOD_BACKGROUND_OPACITY",
    "PROP_MOD_BACKGROUND_GRADIENT", "PROP_MOD_BACKGROUND_GRADIENT_TYPE",
    "PROP_MOD_CORNER_RADIUS", "PROP_MOD_TINT", "PROP_MOD_SHADOW_COLOR",
    "PROP_MOD_SHADOW_RADIUS", "PROP_MOD_SHADOW_X", "PROP_MOD_SHADOW_Y",
    "PROP_MOD_BORDER_COLOR", "PROP_MOD_BORDER_WIDTH", "PROP_MOD_BLUR_RADIUS",
    "PROP_MOD_BRIGHTNESS", "PROP_MOD_CONTRAST", "PROP_MOD_SATURATION",
    "PROP_MOD_GRAYSCALE", "PROP_MOD_PADDING_VALUE", "PROP_MOD_PADDING_EDGES",
    "PROP_MOD_FRAME_WIDTH", "PROP_MOD_FRAME_HEIGHT", "PROP_MOD_FRAME_MIN_WIDTH",
    "PROP_MOD_FRAME_MAX_WIDTH", "PROP_MOD_FRAME_MIN_HEIGHT",
    "PROP_MOD_FRAME_MAX_HEIGHT", "PROP_MOD_FRAME_ALIGNMENT",
    "PROP_MOD_POSITION_X", "PROP_MOD_POSITION_Y", "PROP_MOD_Z_INDEX",
    "PROP_MOD_LAYOUT_PRIORITY", "PROP_MOD_FIXED_HORIZONTAL",
    "PROP_MOD_FIXED_VERTICAL", "PROP_MOD_ASPECT_RATIO",
    "PROP_MOD_CONTENT_MODE", "PROP_MOD_DISABLED", "PROP_MOD_ACCESSIBILITY_LABEL",
    "PROP_MOD_ACCESSIBILITY_HIDDEN", "PROP_MOD_NAVIGATION_TITLE",
    "PROP_MOD_BADGE_VALUE", "PROP_MOD_ANIMATION_TYPE",
    "PROP_MOD_ANIMATION_VALUE", "PROP_MOD_TRANSITION_TYPE",
    "PROP_MOD_CONTENT_TRANSITION", "PROP_MOD_GLASS_TINT",
    "PROP_MOD_GLASS_INTERACTIVE", "PROP_MOD_GLASS_SHAPE",
    "PROP_MOD_GLASS_CORNER_RADIUS", "PROP_MOD_FOCUS_FIELD_ID",
    "PROP_MOD_FOCUS_VALUE", "PROP_MOD_SYMBOL_EFFECT",
    "PROP_MOD_SYMBOL_ACTIVE", "PROP_MOD_SYMBOL_VALUE",
    "PROP_MOD_KEYFRAMES", "PROP_MOD_KEYFRAME_EFFECT",
    "PROP_MOD_KEYFRAME_INITIAL", "PROP_MOD_KEYFRAME_REPEATING",
    "PROP_MOD_KEYFRAME_CURVE", "PROP_MOD_KEYFRAME_SCALE_RANGE",
    "PROP_MOD_KEYFRAME_OPACITY_RANGE", "PROP_MOD_KEYFRAME_ROTATION_RANGE",
    "PROP_MOD_KEYFRAME_OFFSET_RANGE", "PROP_MOD_KEYFRAME_TRIGGER",
    "PROP_GENERIC_JSON",
    # Error codes
    "AURORA_OK", "AURORA_ERR_OUT_OF_BOUNDS",
    # Testing / introspection (stable internal API for benchmarks)
    "get_native_lib", "ensure_state", "next_seq", "wait_for_transaction_ack", "AuroraOp",
]

# ── Well-known property IDs (must match aurora_protocol.h) ──────────

PROP_TEXT_CONTENT    = 0x0100
PROP_TEXT_FONT_SIZE  = 0x0101
PROP_TEXT_COLOR      = 0x0102
PROP_TF_TEXT         = 0x0200
PROP_TF_PLACEHOLDER  = 0x0201
PROP_TOGGLE_IS_ON    = 0x0300
PROP_SLIDER_VALUE    = 0x0400
PROP_PROGRESS_VALUE  = 0x0500
PROP_IMAGE_SYSNAME   = 0x0600
PROP_STEPPER_VALUE   = 0x0700
PROP_VIEW_OPACITY    = 0x0800
PROP_VIEW_OFFSET_X   = 0x0801
PROP_VIEW_OFFSET_Y   = 0x0802
PROP_VIEW_SCALE      = 0x0803
PROP_VIEW_ROTATION   = 0x0804
PROP_LABEL_TITLE     = 0x0900
PROP_CHART_DATA      = 0x0A00
PROP_CANVAS_CMDS     = 0x0B00
PROP_PATH_CMDS       = 0x0C00
PROP_MAP_LATLON      = 0x0E00
PROP_MAP_SPAN        = 0x0E01
PROP_AUDIO_SAMPLES   = 0x0F00
PROP_SELECTION       = 0x1000
PROP_TITLE           = 0x1100
PROP_SYSTEM_IMAGE    = 0x1101
PROP_LABEL           = 0x1102
PROP_URL             = 0x1103
PROP_HTML            = 0x1104
PROP_SPACING         = 0x1200
PROP_ALIGNMENT       = 0x1201
PROP_AXES            = 0x1202
PROP_SHOWS_INDICATORS = 0x1203
PROP_PATH_COUNT      = 0x1300
PROP_IS_EXPANDED     = 0x1301
PROP_GENERIC_VALUE   = 0x1302
PROP_GENERIC_MIN     = 0x1303
PROP_GENERIC_MAX     = 0x1304
PROP_IS_PRESENTED    = 0x1305
PROP_MOD_FONT_NAME = 0x2000
PROP_MOD_FONT_SIZE = 0x2001
PROP_MOD_FONT_WEIGHT = 0x2002
PROP_MOD_FONT_DESIGN = 0x2003
PROP_MOD_LINE_LIMIT = 0x2004
PROP_MOD_TEXT_ALIGNMENT = 0x2005
PROP_MOD_TRUNCATION_MODE = 0x2006
PROP_MOD_MIN_SCALE = 0x2007
PROP_MOD_FOREGROUND_COLOR = 0x2008
PROP_MOD_BACKGROUND_COLOR = 0x2009
PROP_MOD_BACKGROUND_CORNER_RADIUS = 0x200A
PROP_MOD_BACKGROUND_OPACITY = 0x200B
PROP_MOD_BACKGROUND_GRADIENT = 0x200C
PROP_MOD_BACKGROUND_GRADIENT_TYPE = 0x200D
PROP_MOD_CORNER_RADIUS = 0x200E
PROP_MOD_TINT = 0x200F
PROP_MOD_SHADOW_COLOR = 0x2010
PROP_MOD_SHADOW_RADIUS = 0x2011
PROP_MOD_SHADOW_X = 0x2012
PROP_MOD_SHADOW_Y = 0x2013
PROP_MOD_BORDER_COLOR = 0x2014
PROP_MOD_BORDER_WIDTH = 0x2015
PROP_MOD_BLUR_RADIUS = 0x2016
PROP_MOD_BRIGHTNESS = 0x2017
PROP_MOD_CONTRAST = 0x2018
PROP_MOD_SATURATION = 0x2019
PROP_MOD_GRAYSCALE = 0x201A
PROP_MOD_PADDING_VALUE = 0x201B
PROP_MOD_PADDING_EDGES = 0x201C
PROP_MOD_FRAME_WIDTH = 0x201D
PROP_MOD_FRAME_HEIGHT = 0x201E
PROP_MOD_FRAME_MIN_WIDTH = 0x201F
PROP_MOD_FRAME_MAX_WIDTH = 0x2020
PROP_MOD_FRAME_MIN_HEIGHT = 0x2021
PROP_MOD_FRAME_MAX_HEIGHT = 0x2022
PROP_MOD_FRAME_ALIGNMENT = 0x2023
PROP_MOD_POSITION_X = 0x2024
PROP_MOD_POSITION_Y = 0x2025
PROP_MOD_Z_INDEX = 0x2026
PROP_MOD_LAYOUT_PRIORITY = 0x2027
PROP_MOD_FIXED_HORIZONTAL = 0x2028
PROP_MOD_FIXED_VERTICAL = 0x2029
PROP_MOD_ASPECT_RATIO = 0x202A
PROP_MOD_CONTENT_MODE = 0x202B
PROP_MOD_DISABLED = 0x202C
PROP_MOD_ACCESSIBILITY_LABEL = 0x202D
PROP_MOD_ACCESSIBILITY_HIDDEN = 0x202E
PROP_MOD_NAVIGATION_TITLE = 0x202F
PROP_MOD_BADGE_VALUE = 0x2030
PROP_MOD_ANIMATION_TYPE = 0x2031
PROP_MOD_ANIMATION_VALUE = 0x2032
PROP_MOD_TRANSITION_TYPE = 0x2033
PROP_MOD_CONTENT_TRANSITION = 0x2034
PROP_MOD_GLASS_TINT = 0x2035
PROP_MOD_GLASS_INTERACTIVE = 0x2036
PROP_MOD_GLASS_SHAPE = 0x2037
PROP_MOD_GLASS_CORNER_RADIUS = 0x2038
PROP_MOD_FOCUS_FIELD_ID = 0x2039
PROP_MOD_FOCUS_VALUE = 0x203A
PROP_MOD_SYMBOL_EFFECT = 0x203B
PROP_MOD_SYMBOL_ACTIVE = 0x203C
PROP_MOD_SYMBOL_VALUE = 0x203D
PROP_MOD_KEYFRAMES = 0x203E
PROP_MOD_KEYFRAME_EFFECT = 0x203F
PROP_MOD_KEYFRAME_INITIAL = 0x2040
PROP_MOD_KEYFRAME_REPEATING = 0x2041
PROP_MOD_KEYFRAME_CURVE = 0x2042
PROP_MOD_KEYFRAME_SCALE_RANGE = 0x2043
PROP_MOD_KEYFRAME_OPACITY_RANGE = 0x2044
PROP_MOD_KEYFRAME_ROTATION_RANGE = 0x2045
PROP_MOD_KEYFRAME_OFFSET_RANGE = 0x2046
PROP_MOD_KEYFRAME_TRIGGER = 0x2047
PROP_GENERIC_JSON    = 0xFFFE

# ── Error codes (must match aurora_protocol.h) ──────────────────────

AURORA_OK                 = 0
AURORA_ERR_NULL_PTR       = -1
AURORA_ERR_OUT_OF_BOUNDS  = -2
AURORA_ERR_INVALID_BODY   = -3

# ── Operation codes ─────────────────────────────────────────────────

_OP_NOP          = 0x00
_OP_SET_PROP     = 0x01
_OP_ADD_CHILD    = 0x02
_OP_REMOVE_CHILD = 0x03
_OP_SET_MOD      = 0x05
_OP_RELEASE_NODE = 0x07
_OP_CALLBACK     = 0x10
_OP_REPLACE_TREE = 0x0F
_OP_PRESENT      = 0xF0
_OP_DISMISS      = 0xF1

# ── Value type tags ─────────────────────────────────────────────────

_VAL_NONE   = 0
_VAL_BOOL   = 1
_VAL_INT32  = 2
_VAL_FLOAT  = 3
_VAL_DOUBLE = 4
_VAL_STRING = 5
_VAL_COLOR  = 6
_VAL_NODE   = 7
_VAL_JSON   = 8

# ── ctypes mirror of AuroraOp (20 bytes, packed) ───────────────────


class _InlineVal(ctypes.Union):
    """Union overlay for the 4-byte inline value slot."""
    _fields_ = [
        ("i32", ctypes.c_int32),
        ("f32", ctypes.c_float),
        ("u32", ctypes.c_uint32),
    ]


class AuroraOp(ctypes.Structure):
    """Exact mirror of the C ``AuroraOp`` struct (20 bytes, packed).

    Must stay in sync with aurora_protocol.h — any layout change there
    requires an identical change here.
    """
    _pack_ = 1
    _fields_ = [
        ("handle",      ctypes.c_uint32),   # 4B target node
        ("prop_id",     ctypes.c_uint16),   # 2B property key
        ("op",          ctypes.c_uint8),    # 1B AuroraOpCode
        ("val_type",    ctypes.c_uint8),    # 1B AuroraValueType
        ("body_len",    ctypes.c_uint32),   # 4B trailing body size
        ("inline_val",  _InlineVal),        # 4B scalar union
        ("sequence_id", ctypes.c_uint32),   # 4B conflict-resolution seq
    ]


assert ctypes.sizeof(AuroraOp) == 20, (
    f"AuroraOp size mismatch: expected 20, got {ctypes.sizeof(AuroraOp)}"
)

# ── Module state ────────────────────────────────────────────────────

_lib = None          # ctypes.CDLL handle to the main executable
_state_ptr = None    # raw c_void_p to AuroraSharedState
_active = False
_standalone_transaction_lock = threading.RLock()


def _init_lib():
    """Lazily resolve C symbols from the host executable."""
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        # ── C-level buffer functions (return int error codes) ──────
        _lib.aurora_push_op.argtypes = [ctypes.c_void_p,
                                        ctypes.POINTER(AuroraOp)]
        _lib.aurora_push_op.restype = ctypes.c_int

        _lib.aurora_push_op_with_body.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(AuroraOp),
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        _lib.aurora_push_op_with_body.restype = ctypes.c_int

        _lib.aurora_next_seq.argtypes = [ctypes.c_void_p]
        _lib.aurora_next_seq.restype = ctypes.c_uint32

        _lib.aurora_buffer_remaining.argtypes = [ctypes.c_void_p]
        _lib.aurora_buffer_remaining.restype = ctypes.c_uint32

        _lib.aurora_push_batch.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(AuroraOp),
            ctypes.c_uint32,
        ]
        _lib.aurora_push_batch.restype = ctypes.c_int

        _lib.aurora_push_raw_batch.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_uint32,
            ctypes.c_uint32,
        ]
        _lib.aurora_push_raw_batch.restype = ctypes.c_int

        _lib.aurora_push_transaction_v2.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.c_uint16,
            ctypes.c_uint32,
        ]
        _lib.aurora_push_transaction_v2.restype = ctypes.c_int

        try:
            _lib.aurora_push_transaction_v3.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint8),
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint16,
                ctypes.c_uint32,
                ctypes.c_float,
                ctypes.c_float,
                ctypes.c_float,
                ctypes.c_float,
                ctypes.c_float,
            ]
            _lib.aurora_push_transaction_v3.restype = ctypes.c_int
        except AttributeError:
            pass

        _lib.swiftui_wait_ui_transaction_v2.argtypes = [
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.c_int32,
        ]
        _lib.swiftui_wait_ui_transaction_v2.restype = ctypes.c_int32

        _lib.aurora_push_vector_f64.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_uint32,
            ctypes.c_uint16,
        ]
        _lib.aurora_push_vector_f64.restype = ctypes.c_int

        _lib.aurora_push_vector_f32.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_uint32,
            ctypes.c_uint16,
        ]
        _lib.aurora_push_vector_f32.restype = ctypes.c_int

        _lib.aurora_push_vector_i32.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_int32),
            ctypes.c_uint32,
            ctypes.c_uint16,
        ]
        _lib.aurora_push_vector_i32.restype = ctypes.c_int

        _lib.aurora_push_vector_color.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_uint32,
            ctypes.c_uint16,
        ]
        _lib.aurora_push_vector_color.restype = ctypes.c_int

        _lib.aurora_push_vector_string.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_char_p),
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_uint32,
            ctypes.c_uint16,
        ]
        _lib.aurora_push_vector_string.restype = ctypes.c_int

        _lib.aurora_push_vector_latlon.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_uint32,
            ctypes.c_uint16,
        ]
        _lib.aurora_push_vector_latlon.restype = ctypes.c_int

        # ── Swift @_cdecl exports ──────────────────────────────────
        _lib.aurora_get_state_ptr.argtypes = []
        _lib.aurora_get_state_ptr.restype = ctypes.c_void_p

        _lib.aurora_register_node.argtypes = [ctypes.c_char_p]
        _lib.aurora_register_node.restype = ctypes.c_uint32

        _lib.aurora_handle_for_node.argtypes = [ctypes.c_char_p]
        _lib.aurora_handle_for_node.restype = ctypes.c_uint32

        _lib.aurora_activate.argtypes = []
        _lib.aurora_activate.restype = None

        _lib.aurora_shutdown.argtypes = []
        _lib.aurora_shutdown.restype = None

        return _lib
    except Exception as e:
        print(f"[aurora] bridge init failed: {e}", file=sys.stderr)
        _lib = None
        return None


def _ensure_state():
    """Obtain the shared state pointer from Swift (cached)."""
    global _state_ptr
    if _state_ptr is not None:
        return _state_ptr
    lib = _init_lib()
    if not lib:
        return None
    ptr = lib.aurora_get_state_ptr()
    if not ptr:
        print("[aurora] aurora_get_state_ptr() returned NULL",
              file=sys.stderr)
        return None
    _state_ptr = ptr
    return _state_ptr


def _next_seq():
    """Get the next monotonic sequence number from C."""
    sp = _ensure_state()
    if not sp:
        return 0
    return _lib.aurora_next_seq(sp)


def _check(result: int) -> bool:
    """Convert a C error code to bool and trigger fallback on overflow."""
    if result == AURORA_OK:
        return True
    if result == AURORA_ERR_OUT_OF_BOUNDS or result == _ERR_COUNT_EXCEEDED:
        _diagnostics.record(
            "appui.buffer_overflow",
            native_error=result,
            policy="atomic_reject_and_snapshot",
        )
        _trigger_fallback()
    else:
        _diagnostics.record("appui.c_push.rejected", native_error=result)
    return False

_ERR_COUNT_EXCEEDED = -4


# ── Public testing/introspection API ────────────────────────────────
# These were previously private (_init_lib, _ensure_state, _next_seq).
# Promoted to stable public API so benchmark and regression test scripts
# can use them without reaching into private internals.

def get_native_lib():
    """Return the resolved ctypes library handle, or None.

    Use this instead of ``_init_lib()`` in test scripts.
    """
    return _init_lib()


def wait_for_transaction_ack(context, timeout_ms: int = 12_000) -> int:
    """Wait for the Swift main-thread apply result for a V2 transaction.

    ``aurora_push_transaction_v2`` only proves atomic publication into the C
    buffer. A positive result here proves the transaction was validated and
    applied by the SwiftUI consumer. Missing symbols fail closed so production
    code cannot silently regress to publish-only acknowledgement.
    """
    lib = _init_lib()
    if lib is None or context is None:
        return -7
    wait = getattr(lib, "swiftui_wait_ui_transaction_v2", None)
    if wait is None:
        return -7
    return int(wait(
        int(context["session_token"]),
        int(context["generation"]),
        int(context["transaction_id"]),
        max(1, min(int(timeout_ms), 60_000)),
    ))


def ensure_state():
    """Obtain the Aurora shared-state pointer, or None.

    Use this instead of ``_ensure_state()`` in test scripts.
    """
    return _ensure_state()


def next_seq() -> int:
    """Get the next monotonic sequence number from the C buffer.

    Use this instead of ``_next_seq()`` in test scripts.
    """
    return _next_seq()


# ── Public lifecycle API ────────────────────────────────────────────

def activate():
    """Start the Aurora engine (Swift polling consumer).

    Idempotent — safe to call multiple times.
    """
    global _active
    if _active:
        return True
    lib = _init_lib()
    if not lib:
        return False
    sp = _ensure_state()
    if not sp:
        return False
    lib.aurora_activate()
    _active = True
    return True


def shutdown():
    """Stop the Aurora engine and clear registrations.

    **C-3 fix**: ``_active`` and ``_state_ptr`` are poisoned *before*
    the async Swift call so that no concurrent ``set_*`` can write to
    a pointer that ``aurora_destroy`` is about to free.
    """
    global _active, _state_ptr
    if not _active:
        return
    _active = False
    _state_ptr = None
    _auto_handles.clear()
    lib = _init_lib()
    if lib:
        lib.aurora_shutdown()


def is_active():
    """Return True if the Aurora fast-path is currently enabled."""
    return _active


def buffer_remaining() -> int:
    """Return the number of free bytes in the current write buffer.

    Useful for pre-flight checks before pushing large string ops.
    Returns 0 if Aurora is not active.
    """
    sp = _ensure_state()
    if not sp:
        return 0
    return _lib.aurora_buffer_remaining(sp)


# ── Fallback callback (set by appui.py) ────────────────────────────

_fallback_rebuild_func = None
_transaction_context_provider = None
_transaction_lock_provider = None
_REJECTED_TRANSACTION_CONTEXT = object()


def set_fallback_rebuild(func):
    """Register the function called when a push fails (buffer full).

    appui.py sets this to ``_schedule_rebuild_force`` so that a buffer
    overflow transparently falls back to a full JSON update.
    """
    global _fallback_rebuild_func
    _fallback_rebuild_func = func


def set_transaction_context_provider(func):
    """Install the AppUI runtime's session/generation transaction provider."""
    global _transaction_context_provider
    _transaction_context_provider = func if callable(func) else None


def set_transaction_lock_provider(func):
    """Install the runtime lock that serializes revision-bearing commits."""
    global _transaction_lock_provider
    _transaction_lock_provider = func if callable(func) else None


def _transaction_lock():
    if _transaction_lock_provider is None:
        return _standalone_transaction_lock
    try:
        lock = _transaction_lock_provider()
    except Exception:
        lock = None
    return lock if lock is not None else _standalone_transaction_lock


def _transaction_context():
    if _transaction_context_provider is None:
        return None
    try:
        context = _transaction_context_provider()
    except Exception:
        return None
    if isinstance(context, dict) and context.get('_appui_rejected'):
        return _REJECTED_TRANSACTION_CONTEXT
    if not isinstance(context, dict):
        return None
    required = ("transaction_id", "session_token", "generation")
    if any(int(context.get(key, 0) or 0) <= 0 for key in required):
        return None
    return context


def _publish_transaction(sp, raw, frame_length: int, op_count: int, context) -> int:
    """Publish using V3 when available while retaining the V2 binary ABI."""
    push_v3 = getattr(_lib, "aurora_push_transaction_v3", None)
    if push_v3 is not None:
        return int(push_v3(
            sp,
            raw,
            frame_length,
            op_count,
            int(context["transaction_id"]),
            int(context["session_token"]),
            int(context["generation"]),
            int(context.get("origin_event_transaction_id", 0)),
            int(context.get("base_revision", 0)),
            int(context.get("target_revision", 1)),
            int(context.get("flags", 0)),
            int(context.get("animation_kind", 0)),
            float(context.get("animation_duration", 0.0)),
            float(context.get("animation_delay", 0.0)),
            float(context.get("spring_response", 0.45)),
            float(context.get("damping_fraction", 0.82)),
            float(context.get("blend_duration", 0.0)),
        ))
    return int(_lib.aurora_push_transaction_v2(
        sp,
        raw,
        frame_length,
        op_count,
        int(context["transaction_id"]),
        int(context["session_token"]),
        int(context["generation"]),
        int(context.get("flags", 0)),
        int(context.get("animation_kind", 0)),
    ))


def _mark_transaction_committed(context) -> bool:
    callback = context.get("commit_callback") if isinstance(context, dict) else None
    if callback is None:
        return True
    try:
        return callback(context) is not False
    except Exception:
        return False


def _trigger_fallback():
    """Invoke the registered fallback rebuild, if any."""
    if _fallback_rebuild_func and callable(_fallback_rebuild_func):
        _fallback_rebuild_func()


# ── Node registration & release ────────────────────────────────────

def register_node(node_id: str) -> int:
    """Register a node path and return its uint32 handle.

    Call during ``_build()`` so every node that might receive fast-path
    updates has a handle.  Repeated calls with the same ``node_id``
    return the same handle.
    """
    lib = _init_lib()
    if not lib:
        return 0
    try:
        encoded = node_id.encode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        encoded = node_id.encode("utf-8", errors="replace")
    return lib.aurora_register_node(encoded)


def handle_for_node(node_id: str) -> int:
    """Look up the handle for a previously registered node path.

    Returns 0 if the node was never registered.
    """
    lib = _init_lib()
    if not lib:
        return 0
    try:
        encoded = node_id.encode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        encoded = node_id.encode("utf-8", errors="replace")
    return lib.aurora_handle_for_node(encoded)


def _push_single_op(sp, op: AuroraOp, body: bytes = b"") -> bool:
    """Publish one mutation through the session transaction protocol.

    Standalone/toolkit users without an AppUI session retain the legacy push
    ABI. Inside a MiniApp every mutation receives session/generation identity,
    atomic framing, checksum validation, and a main-thread apply ack.
    """
    payload = bytes(body or b"")
    with _transaction_lock():
        context = _transaction_context()
        if context is _REJECTED_TRANSACTION_CONTEXT:
            _diagnostics.record(
                'appui.c_push.rejected',
                reason='stale_callback_epoch',
            )
            return False
        if context is not None and hasattr(_lib, "aurora_push_transaction_v2"):
            frames = _encode_raw_frames(((op, payload),))
            raw = (ctypes.c_uint8 * len(frames)).from_buffer_copy(frames)
            rc = _publish_transaction(sp, raw, len(frames), 1, context)
            if rc != AURORA_OK:
                _trigger_fallback()
                return False
            if wait_for_transaction_ack(context) != 1:
                _trigger_fallback()
                return False
            if not _mark_transaction_committed(context):
                _trigger_fallback()
                return False
            return True
    if payload:
        return _check(_lib.aurora_push_op_with_body(
            sp,
            ctypes.byref(op),
            payload,
            len(payload),
        ))
    return _check(_lib.aurora_push_op(sp, ctypes.byref(op)))


def release_node(handle: int) -> bool:
    """Send a RELEASE_NODE op to free a handle in the Swift registry.

    Called automatically by ``AuroraHandle.__del__`` when the Python
    object is garbage-collected, or manually when a node is removed
    from the view tree.
    """
    sp = _ensure_state()
    if not sp or not _active:
        return False
    op = AuroraOp()
    op.handle = handle
    op.prop_id = 0
    op.op = _OP_RELEASE_NODE
    op.val_type = _VAL_NONE
    op.body_len = 0
    op.inline_val.u32 = 0
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op)


# ── Scalar property writers ─────────────────────────────────────────

def set_float(handle: int, prop_id: int, value: float) -> bool:
    """Push a float property update (zero-copy, zero-JSON).

    :param handle:  Node handle from :func:`register_node`.
    :param prop_id: Well-known property ID (e.g. ``PROP_SLIDER_VALUE``).
    :param value:   The float value to set.
    :return: True on success, False on overflow (fallback triggered).
    """
    sp = _ensure_state()
    if not sp:
        return False
    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_FLOAT
    op.body_len = 0
    op.inline_val.f32 = value
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op)


def set_double(handle: int, prop_id: int, value: float) -> bool:
    """Push a double-precision property update.

    The 8-byte double is written into the variable-length body.
    """
    sp = _ensure_state()
    if not sp:
        return False
    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_DOUBLE
    body = _struct.pack("<d", value)
    op.body_len = len(body)
    op.inline_val.u32 = 0
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op, body)


def set_int(handle: int, prop_id: int, value: int) -> bool:
    """Push a signed 32-bit integer property update.

    Raises :class:`OverflowError` if *value* is outside int32 range.
    """
    if value < -0x8000_0000 or value > 0x7FFF_FFFF:
        raise OverflowError(
            f"set_int value {value} outside int32 range "
            f"[-2147483648, 2147483647]"
        )
    sp = _ensure_state()
    if not sp:
        return False
    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_INT32
    op.body_len = 0
    op.inline_val.i32 = value
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op)


def set_bool(handle: int, prop_id: int, value: bool) -> bool:
    """Push a boolean property update."""
    sp = _ensure_state()
    if not sp:
        return False
    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_BOOL
    op.body_len = 0
    op.inline_val.u32 = 1 if value else 0
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op)


def set_modifier(handle: int, modifier_id: int, modifier_index: int,
                 prop_id: int, value_type: str, value) -> bool:
    """Push one schema-validated modifier field through ``SET_MOD``.

    This is a Kernel V2 transport primitive, not a new author-facing API.
    Public code keeps using ordinary AppUI modifiers.
    """
    if not 0 < int(modifier_id) <= 0xFFFF:
        raise ValueError("modifier_id must be in 1...65535")
    if not 0 <= int(modifier_index) <= 0xFFFF:
        raise ValueError("modifier_index must be in 0...65535")
    if not 0 <= int(prop_id) <= 0xFFFF:
        raise ValueError("prop_id must be in 0...65535")
    sp = _ensure_state()
    if not sp:
        return False

    op = AuroraOp()
    op.handle = int(handle)
    op.prop_id = int(prop_id)
    op.op = _OP_SET_MOD
    op.inline_val.u32 = 0
    op.sequence_id = _next_seq()
    body = _struct.pack("<HH", int(modifier_id), int(modifier_index))

    if value_type == "bool":
        op.val_type = _VAL_BOOL
        op.inline_val.u32 = 1 if bool(value) else 0
    elif value_type == "int":
        number = int(value)
        if number < -0x8000_0000 or number > 0x7FFF_FFFF:
            raise OverflowError("modifier int value outside int32 range")
        op.val_type = _VAL_INT32
        op.inline_val.i32 = number
    elif value_type in {"double", "float"}:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("modifier double value must be finite")
        op.val_type = _VAL_DOUBLE
        body += _struct.pack("<d", number)
    elif value_type == "string":
        op.val_type = _VAL_STRING
        body += str(value).encode("utf-8")
    elif value_type in {"json", "auto"}:
        op.val_type = _VAL_JSON
        body += json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    else:
        raise ValueError(f"unsupported modifier value type: {value_type}")

    op.body_len = len(body)
    return _push_single_op(sp, op, body)


def set_string(handle: int, prop_id: int, value: str) -> bool:
    """Push a string property update (UTF-8, NUL-terminated body).

    If the buffer cannot fit the payload (header + body), this function
    returns False and triggers a fallback full-tree rebuild so the UI
    stays consistent.

    :param handle:  Node handle.
    :param prop_id: Property ID (e.g. ``PROP_TF_TEXT``).
    :param value:   Python string.
    :return: True on success, False on overflow (fallback triggered).
    """
    sp = _ensure_state()
    if not sp:
        return False
    encoded = value.encode("utf-8") + b"\x00"

    # Pre-flight capacity check (aligned entry size).
    total_needed = _align8(ctypes.sizeof(AuroraOp) + len(encoded))
    remaining = _lib.aurora_buffer_remaining(sp)
    if remaining < total_needed:
        _trigger_fallback()
        return False

    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_STRING
    op.body_len = len(encoded)
    op.inline_val.u32 = 0
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op, encoded)


def set_json(handle: int, prop_id: int, value) -> bool:
    """Push a JSON property body through SET_PROP.

    Used by high-frequency structured props such as Chart.data,
    Canvas.commands and Path.commands.  The Swift side branches on
    ``prop_id`` and stores the decoded JSON in the matching render path.
    """
    sp = _ensure_state()
    if not sp:
        return False
    encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
    total_needed = _align8(ctypes.sizeof(AuroraOp) + len(encoded))
    remaining = _lib.aurora_buffer_remaining(sp)
    if remaining < total_needed:
        _trigger_fallback()
        return False

    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_JSON
    op.body_len = len(encoded)
    op.inline_val.u32 = 0
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op, encoded)


def set_latlon(handle: int, latitude: float, longitude: float,
               prop_id: int = PROP_MAP_LATLON) -> bool:
    """Push a map latitude/longitude pair as a single 16-byte body."""
    sp = _ensure_state()
    if not sp:
        return False
    body = _struct.pack("<dd", float(latitude), float(longitude))
    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_DOUBLE
    op.body_len = len(body)
    op.inline_val.u32 = 0
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op, body)


def set_color_rgba(handle: int, prop_id: int,
                   r: int, g: int, b: int, a: int = 255) -> bool:
    """Push an RGBA colour property update (packed into inline u32)."""
    sp = _ensure_state()
    if not sp:
        return False
    op = AuroraOp()
    op.handle = handle
    op.prop_id = prop_id
    op.op = _OP_SET_PROP
    op.val_type = _VAL_COLOR
    op.body_len = 0
    op.inline_val.u32 = ((r & 0xFF) << 24 | (g & 0xFF) << 16 |
                          (b & 0xFF) << 8  | (a & 0xFF))
    op.sequence_id = _next_seq()
    return _push_single_op(sp, op)


# ── Vectorised push (beast mode) ───────────────────────────────────

def _push_transactional_entries(sp, entries_factory):
    """Return None outside AppUI, otherwise publish/ack the complete vector."""
    with _transaction_lock():
        context = _transaction_context()
        if context is _REJECTED_TRANSACTION_CONTEXT:
            _diagnostics.record(
                'appui.c_push.rejected',
                reason='stale_callback_epoch',
            )
            return False
        if context is None:
            return None
        entries = list(entries_factory())
        if not entries:
            return True
        frames = _encode_raw_frames(entries)
        raw = (ctypes.c_uint8 * len(frames)).from_buffer_copy(frames)
        rc = _publish_transaction(sp, raw, len(frames), len(entries), context)
        if rc != AURORA_OK or wait_for_transaction_ack(context) != 1:
            _trigger_fallback()
            return False
        if not _mark_transaction_committed(context):
            _trigger_fallback()
            return False
        return True


def _vector_inline_entries(handles, values, count, prop_id, value_type, field):
    entries = []
    for index in range(int(count)):
        op = AuroraOp()
        op.handle = int(handles[index])
        op.prop_id = int(prop_id)
        op.op = _OP_SET_PROP
        op.val_type = value_type
        op.body_len = 0
        setattr(op.inline_val, field, values[index])
        op.sequence_id = _next_seq()
        entries.append((op, b""))
    return entries


def _make_body_op(handle, prop_id, value_type, body):
    op = AuroraOp()
    op.handle = int(handle)
    op.prop_id = int(prop_id)
    op.op = _OP_SET_PROP
    op.val_type = int(value_type)
    op.body_len = len(body)
    op.inline_val.u32 = 0
    op.sequence_id = _next_seq()
    return op


def _vector_body_entries(handles, count, prop_id, value_type, body_at):
    entries = []
    for index in range(int(count)):
        body = body_at(index)
        entries.append((
            _make_body_op(handles[index], prop_id, value_type, body),
            body,
        ))
    return entries

def push_vector_f64(handles, values, count: int,
                    prop_id: int = PROP_SLIDER_VALUE) -> bool:
    """Push *count* double SET_PROP ops in ONE C call.

    *handles*: ``(c_uint32 * N)``, *values*: ``(c_double * N)``.
    """
    sp = _ensure_state()
    if not sp:
        return False
    transactional = _push_transactional_entries(
        sp,
        lambda: _vector_body_entries(
            handles,
            count,
            prop_id,
            _VAL_DOUBLE,
            lambda index: _struct.pack("<d", float(values[index])),
        ),
    )
    if transactional is not None:
        return transactional
    rc = _lib.aurora_push_vector_f64(sp, handles, values,
                                     count, prop_id)
    return _check(rc)


def push_vector_f32(handles, values, count: int,
                    prop_id: int = PROP_SLIDER_VALUE) -> bool:
    """Push *count* inline float SET_PROP ops in ONE C call."""
    sp = _ensure_state()
    if not sp:
        return False
    transactional = _push_transactional_entries(
        sp,
        lambda: _vector_inline_entries(
            handles, values, count, prop_id, _VAL_FLOAT, "f32"
        ),
    )
    if transactional is not None:
        return transactional
    rc = _lib.aurora_push_vector_f32(sp, handles, values,
                                     count, prop_id)
    return _check(rc)


def push_vector_i32(handles, values, count: int,
                    prop_id: int = PROP_STEPPER_VALUE) -> bool:
    """Push *count* inline int32 SET_PROP ops in ONE C call."""
    sp = _ensure_state()
    if not sp:
        return False
    transactional = _push_transactional_entries(
        sp,
        lambda: _vector_inline_entries(
            handles, values, count, prop_id, _VAL_INT32, "i32"
        ),
    )
    if transactional is not None:
        return transactional
    rc = _lib.aurora_push_vector_i32(sp, handles, values,
                                     count, prop_id)
    return _check(rc)


def push_vector_color(handles, rgba_values, count: int,
                      prop_id: int = PROP_TEXT_COLOR) -> bool:
    """Push *count* inline RGBA colour ops in ONE C call."""
    sp = _ensure_state()
    if not sp:
        return False
    transactional = _push_transactional_entries(
        sp,
        lambda: _vector_inline_entries(
            handles, rgba_values, count, prop_id, _VAL_COLOR, "u32"
        ),
    )
    if transactional is not None:
        return transactional
    rc = _lib.aurora_push_vector_color(sp, handles, rgba_values,
                                       count, prop_id)
    return _check(rc)


def push_vector_string(handles, strings_arr, lengths_arr,
                       count: int,
                       prop_id: int = PROP_TEXT_CONTENT) -> bool:
    """Push *count* variable-length string ops in ONE C call.

    *strings_arr*: ``(c_char_p * N)`` — pointers to UTF-8 bytes.
    *lengths_arr*: ``(c_uint32 * N)`` — byte lengths incl. NUL.
    """
    sp = _ensure_state()
    if not sp:
        return False
    transactional = _push_transactional_entries(
        sp,
        lambda: _vector_body_entries(
            handles,
            count,
            prop_id,
            _VAL_STRING,
            lambda index: ctypes.string_at(
                strings_arr[index], int(lengths_arr[index])
            ),
        ),
    )
    if transactional is not None:
        return transactional
    rc = _lib.aurora_push_vector_string(sp, handles, strings_arr,
                                        lengths_arr, count, prop_id)
    return _check(rc)

def push_vector_latlon(handles, latitudes, longitudes,
                       count: int,
                       prop_id: int = PROP_MAP_LATLON) -> bool:
    """Push *count* lat/lon coordinate pairs in ONE C call.

    Each entry carries two doubles (16 B body).  Ideal for refreshing
    thousands of map annotations without touching the Python event loop.

    *handles*:    ``(c_uint32 * N)``
    *latitudes*:  ``(c_double * N)``
    *longitudes*: ``(c_double * N)``
    """
    sp = _ensure_state()
    if not sp:
        return False
    transactional = _push_transactional_entries(
        sp,
        lambda: _vector_body_entries(
            handles,
            count,
            prop_id,
            _VAL_DOUBLE,
            lambda index: _struct.pack(
                "<dd", float(latitudes[index]), float(longitudes[index])
            ),
        ),
    )
    if transactional is not None:
        return transactional
    rc = _lib.aurora_push_vector_latlon(sp, handles, latitudes,
                                        longitudes, count, prop_id)
    return _check(rc)


# ── Error code for count exceeded ──────────────────────────────────

AURORA_ERR_COUNT_EXCEEDED = -4


# ── Alignment helper ───────────────────────────────────────────────

def _align8(x: int) -> int:
    """Round x up to the next multiple of 8."""
    return (x + 7) & ~7


# ── Fallback decorator & context manager ───────────────────────────

def aurora_guard(func):
    """Decorator: catch Aurora push failures and fall back to JSON.

    Any exception or ``False`` return from the wrapped function triggers
    a full-tree JSON rebuild via the registered fallback callback.

    Example::

        @aurora_guard
        def update_slider(handle, value):
            aurora.set_double(handle, PROP_SLIDER_VALUE, value)
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)
            if result is False:
                _trigger_fallback()
            return result
        except Exception:
            _trigger_fallback()
            return False
    return wrapper


class aurora_scope:
    """Context manager for batched Aurora operations with auto-fallback.

    If *any* operation within the scope fails (buffer full), all
    subsequent ops are skipped and a single JSON rebuild is triggered
    on exit.

    Example::

        with aurora.aurora_scope() as scope:
            scope.set_float(h, PROP_SLIDER_VALUE, 0.5)
            scope.set_string(h, PROP_TF_TEXT, "hello")
        # auto-fallback if either push failed
    """

    __slots__ = ("_failed", "_handle", "_batch")

    def __init__(self, handle: int = 0):
        self._failed = False
        self._handle = handle
        self._batch = OpBatch()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None and not self._failed:
            self._failed = not self._batch.flush()
        if self._failed or exc_type is not None:
            _trigger_fallback()
        return False  # never suppress exceptions

    def _push(self, method_name, *args) -> bool:
        if self._failed:
            return False
        try:
            getattr(self._batch, method_name)(*args)
        except Exception:
            self._failed = True
            return False
        return True

    def set_float(self, handle_or_prop, prop_or_val, val=None):
        h, p, v = self._resolve(handle_or_prop, prop_or_val, val)
        return self._push("set_float", h, p, v)

    def set_double(self, handle_or_prop, prop_or_val, val=None):
        h, p, v = self._resolve(handle_or_prop, prop_or_val, val)
        return self._push("set_double", h, p, v)

    def set_int(self, handle_or_prop, prop_or_val, val=None):
        h, p, v = self._resolve(handle_or_prop, prop_or_val, val)
        return self._push("set_int", h, p, v)

    def set_bool(self, handle_or_prop, prop_or_val, val=None):
        h, p, v = self._resolve(handle_or_prop, prop_or_val, val)
        return self._push("set_bool", h, p, v)

    def set_string(self, handle_or_prop, prop_or_val, val=None):
        h, p, v = self._resolve(handle_or_prop, prop_or_val, val)
        return self._push("set_string", h, p, v)

    def _resolve(self, a, b, c):
        """Support both (handle, prop, val) and (prop, val) with default handle."""
        if c is not None:
            return a, b, c
        return self._handle, a, b


# ── High-level handle wrapper with GC-driven release ───────────────

# weak-ref clean-up set: prevent release_node() calls during
# interpreter shutdown when ctypes may already be torn down.
_handle_pointers: weakref.WeakSet = weakref.WeakSet()
_shutting_down = False


def _mark_shutdown():
    global _shutting_down
    _shutting_down = True


import atexit as _atexit
_atexit.register(_mark_shutdown)


class AuroraHandle:
    """Convenience wrapper around a registered node handle.

    Provides fluent property-setter methods that map directly to the
    low-level ``set_*`` functions.

    **Lifecycle**: When this object is garbage-collected, a
    ``RELEASE_NODE`` op is automatically pushed into the C buffer so
    Swift can clean up the handle registry entry.

    Example::

        h = AuroraHandle.for_node("0.1.3")
        h.set_string(PROP_TF_TEXT, "hello")
        h.set_float(PROP_SLIDER_VALUE, 0.75)
        del h  # sends RELEASE_NODE
    """
    __slots__ = ("_h", "__weakref__")

    def __init__(self, handle: int):
        self._h = handle
        _handle_pointers.add(self)

    def __del__(self):
        if _shutting_down or not _active:
            return
        if self._h and self._h != 0:
            try:
                release_node(self._h)
            except Exception:
                pass

    @classmethod
    def for_node(cls, node_id: str) -> "AuroraHandle":
        """Register (or look up) a node and return a handle wrapper."""
        return cls(register_node(node_id))

    @property
    def raw(self) -> int:
        """The underlying uint32 handle value."""
        return self._h

    def set_float(self, prop_id: int, value: float) -> bool:
        return set_float(self._h, prop_id, value)

    def set_double(self, prop_id: int, value: float) -> bool:
        return set_double(self._h, prop_id, value)

    def set_int(self, prop_id: int, value: int) -> bool:
        return set_int(self._h, prop_id, value)

    def set_bool(self, prop_id: int, value: bool) -> bool:
        return set_bool(self._h, prop_id, value)

    def set_string(self, prop_id: int, value: str) -> bool:
        return set_string(self._h, prop_id, value)

    def set_color(self, prop_id: int,
                  r: int, g: int, b: int, a: int = 255) -> bool:
        return set_color_rgba(self._h, prop_id, r, g, b, a)

    def __repr__(self) -> str:
        return f"AuroraHandle({self._h})"


# ════════════════════════════════════════════════════════════════════
#  AuroraOp object pool — avoids ~10 µs ctypes.__init__ per op
# ════════════════════════════════════════════════════════════════════

_OP_POOL: list[AuroraOp] = []
_OP_POOL_HIGHWATER = 128


def _op_pool_take() -> AuroraOp:
    """Take a pre-allocated AuroraOp, or create one if pool is empty."""
    if _OP_POOL:
        return _OP_POOL.pop()
    return AuroraOp()


def _op_pool_return(op: AuroraOp) -> None:
    """Return an op to the pool for reuse (up to highwater mark)."""
    if len(_OP_POOL) < _OP_POOL_HIGHWATER:
        _OP_POOL.append(op)


# ════════════════════════════════════════════════════════════════════
#  Op Batching — collect per-frame mutations, submit with ONE FFI call
# ════════════════════════════════════════════════════════════════════

class OpBatch:
    """Accumulates AuroraOps in a local Python array, then flushes them
    to the C buffer in a single ``aurora_push_batch`` call.

    This eliminates (N-1) * ~50 µs of Python→C FFI overhead when
    updating many properties in one frame.

    Example::

        with OpBatch() as batch:
            batch.set_double(h1, PROP_SLIDER_VALUE, 0.5)
            batch.set_double(h2, PROP_SLIDER_VALUE, 0.7)
            batch.set_string(h3, PROP_TF_TEXT, "hello")
        # one C call writes all ops

    Inline and body-bearing operations are framed locally and committed by one
    ``aurora_push_raw_batch`` call. The shared buffer therefore observes the
    entire frame transaction or none of it.
    """

    __slots__ = ("_inline_ops", "_body_ops", "_flushed", "_inline_sent")

    def __init__(self):
        self._inline_ops: list[AuroraOp] = []
        self._body_ops: list[tuple[AuroraOp, bytes]] = []
        self._flushed = False
        self._inline_sent = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None:
            self.flush()
        else:
            _trigger_fallback()
        return False

    # ── Typed setters (mirror the module-level API) ────────────
    # M-5: reuse a module-level scratch op to avoid ctypes.__init__
    # overhead.  Fields are overwritten completely before each append.

    def set_double(self, handle: int, prop_id: int, value: float):
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_DOUBLE
        body = _struct.pack("<d", value)
        op.body_len = len(body)
        op.inline_val.u32 = 0
        op.sequence_id = _next_seq()
        self._body_ops.append((op, body))

    def set_float(self, handle: int, prop_id: int, value: float):
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_FLOAT
        op.body_len = 0
        op.inline_val.f32 = value
        op.sequence_id = _next_seq()
        self._inline_ops.append(op)

    def set_int(self, handle: int, prop_id: int, value: int):
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_INT32
        op.body_len = 0
        op.inline_val.i32 = value
        op.sequence_id = _next_seq()
        self._inline_ops.append(op)

    def set_bool(self, handle: int, prop_id: int, value: bool):
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_BOOL
        op.body_len = 0
        op.inline_val.u32 = 1 if value else 0
        op.sequence_id = _next_seq()
        self._inline_ops.append(op)

    def set_string(self, handle: int, prop_id: int, value: str):
        encoded = value.encode("utf-8") + b"\x00"
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_STRING
        op.body_len = len(encoded)
        op.inline_val.u32 = 0
        op.sequence_id = _next_seq()
        self._body_ops.append((op, encoded))

    def set_json(self, handle: int, prop_id: int, value):
        encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_JSON
        op.body_len = len(encoded)
        op.inline_val.u32 = 0
        op.sequence_id = _next_seq()
        self._body_ops.append((op, encoded))

    def set_latlon(self, handle: int, latitude: float, longitude: float,
                   prop_id: int = PROP_MAP_LATLON):
        body = _struct.pack("<dd", float(latitude), float(longitude))
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_DOUBLE
        op.body_len = len(body)
        op.inline_val.u32 = 0
        op.sequence_id = _next_seq()
        self._body_ops.append((op, body))

    def set_color(self, handle: int, prop_id: int,
                  r: int, g: int, b: int, a: int = 255):
        op = _op_pool_take()
        op.handle = handle
        op.prop_id = prop_id
        op.op = _OP_SET_PROP
        op.val_type = _VAL_COLOR
        op.body_len = 0
        op.inline_val.u32 = ((r & 0xFF) << 24 | (g & 0xFF) << 16 |
                              (b & 0xFF) << 8  | (a & 0xFF))
        op.sequence_id = _next_seq()
        self._inline_ops.append(op)

    # ── Flush ──────────────────────────────────────────────────

    def flush(self) -> bool:
        """Write all accumulated ops to the C buffer.

        ``_flushed`` is set only after the one atomic native commit succeeds.
        A capacity or validation failure leaves every operation uncommitted so
        the JSON recovery path cannot race a half-applied binary batch.

        Returns True if ALL ops were written successfully.
        """
        if self._flushed:
            return True

        sp = _ensure_state()
        if not sp:
            _trigger_fallback()
            return False

        entries = [(op, b"") for op in self._inline_ops]
        entries.extend(self._body_ops)
        if entries:
            frames = _encode_raw_frames(entries)
            raw = (ctypes.c_uint8 * len(frames)).from_buffer_copy(frames)
            with _transaction_lock():
                context = _transaction_context()
                if context is _REJECTED_TRANSACTION_CONTEXT:
                    _diagnostics.record(
                        'appui.c_push.rejected',
                        reason='stale_callback_epoch',
                    )
                    return False
                if context is not None and hasattr(_lib, "aurora_push_transaction_v2"):
                    rc = _publish_transaction(
                        sp, raw, len(frames), len(entries), context
                    )
                else:
                    rc = _lib.aurora_push_raw_batch(
                        sp, raw, len(frames), len(entries)
                    )
                if rc != AURORA_OK:
                    _trigger_fallback()
                    return False
                if context is not None:
                    ack = wait_for_transaction_ack(context)
                    if ack != 1 or not _mark_transaction_committed(context):
                        _trigger_fallback()
                        return False

        self._inline_sent = True
        self._flushed = True
        return True

    @property
    def count(self) -> int:
        return len(self._inline_ops) + len(self._body_ops)


def _encode_raw_frames(entries) -> bytes:
    """Encode ``(AuroraOp, body)`` pairs using the canonical wire layout."""
    framed = bytearray()
    for op, body in entries:
        payload = bytes(body or b"")
        op.body_len = len(payload)
        framed.extend(ctypes.string_at(ctypes.byref(op), ctypes.sizeof(AuroraOp)))
        framed.extend(payload)
        padding = (-len(framed)) & 7
        if padding:
            framed.extend(b"\x00" * padding)
    return bytes(framed)


# ════════════════════════════════════════════════════════════════════
#  Auto-Bind Registry — path→handle resolved during _build()
# ════════════════════════════════════════════════════════════════════

_auto_handles: dict[str, int] = {}


def auto_register(path: str) -> int:
    """Register a path and cache the handle. Called from View._build()."""
    h = _auto_handles.get(path)
    if h:
        return h
    h = register_node(path)
    if h:
        _auto_handles[path] = h
    return h


def auto_handle(path: str) -> int:
    """Look up a cached handle, or 0 if not yet registered."""
    return _auto_handles.get(path, 0)


def auto_reset():
    """Clear the auto-bind cache (called on app dismiss)."""
    _auto_handles.clear()


# ════════════════════════════════════════════════════════════════════
#  Aurora-Ready Component Wrappers
# ════════════════════════════════════════════════════════════════════

class AuroraLabel:
    """High-performance text label with automatic Aurora handle binding.

    On creation, the label is assigned a stable ID. When the value
    changes, a binary op is pushed — no JSON rebuild.

    Example::

        price = AuroraLabel("price_1", "0.00")
        price.value = "142.85"   # pushes via Aurora
    """

    __slots__ = ("_id", "_handle", "_value")

    def __init__(self, node_id: str, initial: str = ""):
        self._id = node_id
        self._value = initial
        self._handle = 0

    def bind(self):
        """Resolve the handle (call after Aurora is activated)."""
        if not self._handle and _active:
            self._handle = auto_register(self._id)

    @property
    def value(self) -> str:
        return self._value

    @value.setter
    def value(self, v: str):
        self._value = v
        if self._handle and _active:
            set_string(self._handle, PROP_TEXT_CONTENT, v)

    def __repr__(self):
        return f"AuroraLabel({self._id!r}, {self._value!r})"


class AuroraGauge:
    """High-performance numeric gauge (Slider/Progress) with auto-binding.

    Example::

        gauge = AuroraGauge("slider_0", prop=PROP_SLIDER_VALUE)
        gauge.value = 0.75   # pushes via Aurora
    """

    __slots__ = ("_id", "_handle", "_value", "_prop")

    def __init__(self, node_id: str, initial: float = 0.0,
                 prop: int = PROP_SLIDER_VALUE):
        self._id = node_id
        self._value = initial
        self._prop = prop
        self._handle = 0

    def bind(self):
        if not self._handle and _active:
            self._handle = auto_register(self._id)

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, v: float):
        self._value = v
        if self._handle and _active:
            set_double(self._handle, self._prop, v)

    def __repr__(self):
        return f"AuroraGauge({self._id!r}, {self._value})"


class AuroraColor:
    """High-performance colour property with auto-binding.

    Example::

        bg = AuroraColor("card_0", prop=0x0700)
        bg.set(r=255, g=0, b=0)   # pushes via Aurora
    """

    __slots__ = ("_id", "_handle", "_prop", "_r", "_g", "_b", "_a")

    def __init__(self, node_id: str, prop: int,
                 r: int = 0, g: int = 0, b: int = 0, a: int = 255):
        self._id = node_id
        self._prop = prop
        self._r, self._g, self._b, self._a = r, g, b, a
        self._handle = 0

    def bind(self):
        if not self._handle and _active:
            self._handle = auto_register(self._id)

    def set(self, r: int, g: int, b: int, a: int = 255):
        self._r, self._g, self._b, self._a = r, g, b, a
        if self._handle and _active:
            set_color_rgba(self._handle, self._prop, r, g, b, a)


# ════════════════════════════════════════════════════════════════════
#  AuroraState — reactive state with automatic Aurora channel routing
# ════════════════════════════════════════════════════════════════════

class AuroraState:
    """Reactive state that automatically routes updates to Aurora
    or JSON depending on what changed.

    Fields bound to Aurora handles bypass json.dumps entirely.
    Unbound fields fall back to the normal JSON rebuild.

    Example::

        state = AuroraState(
            price=AuroraGauge("slider_0", prop=PROP_SLIDER_VALUE),
            label=AuroraLabel("text_0"),
            mode="chart",   # plain field → JSON path
        )
        state.price.value = 0.5   # Aurora binary path
        state.mode = "table"      # JSON rebuild path
    """

    def __init__(self, **kwargs):
        bindings = {}
        plain = {}
        for k, v in kwargs.items():
            if isinstance(v, (AuroraLabel, AuroraGauge, AuroraColor)):
                bindings[k] = v
            else:
                plain[k] = v
        object.__setattr__(self, '_bindings', bindings)
        object.__setattr__(self, '_plain', plain)
        object.__setattr__(self, '_rebuild_func', None)

    def set_rebuild(self, func):
        """Register the JSON rebuild callback for plain-field changes."""
        object.__setattr__(self, '_rebuild_func', func)

    def bind_all(self):
        """Resolve all Aurora handles (call after activate)."""
        for v in object.__getattribute__(self, '_bindings').values():
            v.bind()

    def __getattr__(self, key):
        bindings = object.__getattribute__(self, '_bindings')
        if key in bindings:
            return bindings[key]
        plain = object.__getattribute__(self, '_plain')
        if key in plain:
            return plain[key]
        raise AttributeError(f"AuroraState has no attribute '{key}'")

    def __setattr__(self, key, value):
        bindings = object.__getattribute__(self, '_bindings')
        if key in bindings:
            bindings[key] = value
            return
        plain = object.__getattribute__(self, '_plain')
        old = plain.get(key)
        plain[key] = value
        if old != value:
            fn = object.__getattribute__(self, '_rebuild_func')
            if fn:
                fn()
