"""Tk-free turtle graphics for PythonIDE on iOS.

This module implements the public turtle API on top of PythonIDE's native
SpriteKit/CoreGraphics bridge instead of tkinter. It is intentionally compatible
with common teaching scripts while avoiding any dependency on `_tkinter`.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import tempfile
import threading
import time
import uuid
import weakref
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

__all__ = [
    "Screen", "Turtle", "RawTurtle", "TurtleScreen", "Pen", "Vec2D",
    "Shape", "TurtleGraphicsError",
    "forward", "fd", "backward", "back", "bk", "right", "rt", "left", "lt",
    "goto", "setpos", "setposition", "setx", "sety", "setheading", "seth",
    "home", "circle", "dot", "stamp", "clearstamp", "clearstamps",
    "undo", "speed", "position", "pos", "towards", "xcor", "ycor",
    "heading", "distance", "degrees", "radians", "pendown", "pd", "down",
    "penup", "pu", "up", "pensize", "width", "pencolor", "fillcolor",
    "color", "begin_fill", "end_fill", "filling", "reset", "clear",
    "write", "hideturtle", "ht", "showturtle", "st", "isvisible",
    "shape", "shapesize", "resizemode", "tilt", "tiltangle", "settiltangle",
    "bgcolor", "bgpic", "title", "setup", "screensize", "setworldcoordinates",
    "window_width", "window_height", "tracer", "update", "delay",
    "listen", "onkey", "onkeypress", "onkeyrelease", "onclick",
    "ondrag", "onrelease", "onscreenclick", "ontimer", "textinput", "numinput", "done",
    "mainloop", "exitonclick", "bye", "getcanvas", "colormode",
    "register_shape", "addshape", "mode", "save",
]


ColorValue = Any
PointValue = tuple[float, float]


_COLOR_NAMES: dict[str, tuple[float, float, float, float]] = {
    "black": (0, 0, 0, 1),
    "white": (1, 1, 1, 1),
    "red": (1, 0, 0, 1),
    "green": (0, 0.5, 0, 1),
    "blue": (0, 0, 1, 1),
    "yellow": (1, 1, 0, 1),
    "orange": (1, 0.647, 0, 1),
    "purple": (0.502, 0, 0.502, 1),
    "violet": (0.561, 0, 1, 1),
    "pink": (1, 0.753, 0.796, 1),
    "brown": (0.647, 0.165, 0.165, 1),
    "gray": (0.5, 0.5, 0.5, 1),
    "grey": (0.5, 0.5, 0.5, 1),
    "cyan": (0, 1, 1, 1),
    "magenta": (1, 0, 1, 1),
    "turquoise": (0.251, 0.878, 0.816, 1),
    "gold": (1, 0.843, 0, 1),
    "navy": (0, 0, 0.502, 1),
    "transparent": (0, 0, 0, 0),
}

_DEFAULT_CANVAS_WIDTH = 1000.0
_DEFAULT_CANVAS_HEIGHT = 1000.0
_MAX_ANIMATION_STEPS = 240
# Movement animation is scheduled by the native Turtle surface as a single
# command. Keeping this disabled expands one move into many synchronous Python
# flushes (and sleeps), which can block first paint for seconds on real devices.
_ENABLE_NATIVE_ANIMATION_QUEUE = True
_AUTO_BATCH_MIN_COMMANDS = 700
_AUTO_BATCH_MIN_PENDING = 80
_AUTO_BATCH_FORCE_PENDING = 220
_AUTO_BATCH_MIN_INTERVAL = 1.0 / 30.0
_BUILTIN_SHAPES = {"arrow", "blank", "circle", "classic", "square", "triangle", "turtle"}


class Vec2D(tuple):
    def __new__(cls, x: float, y: float):
        return tuple.__new__(cls, (float(x), float(y)))

    @property
    def x(self) -> float:
        return self[0]

    @property
    def y(self) -> float:
        return self[1]

    def __add__(self, other: Iterable[float]):
        ox, oy = other
        return Vec2D(self.x + ox, self.y + oy)

    def __sub__(self, other: Iterable[float]):
        ox, oy = other
        return Vec2D(self.x - ox, self.y - oy)

    def __mul__(self, value: float):
        return Vec2D(self.x * value, self.y * value)

    __rmul__ = __mul__

    def rotate(self, angle: float):
        rad = math.radians(angle)
        c, s = math.cos(rad), math.sin(rad)
        return Vec2D(self.x * c - self.y * s, self.x * s + self.y * c)


def _clean_float(value: float) -> float:
    value = float(value)
    if abs(value) < 1e-10:
        return 0.0
    return value


def _point(x: float, y: float) -> list[float]:
    return [_clean_float(x), _clean_float(y)]


def _shape_points(points: Any) -> list[list[float]]:
    result = []
    for point in points or []:
        x, y = point
        result.append(_point(float(x), float(y)))
    if len(result) < 2:
        raise ValueError("shape polygon must contain at least two points")
    return result


def _normalize_key(key: Optional[str]) -> str:
    if key is None:
        return ""
    aliases = {
        " ": "space",
        "Space": "space",
        "spacebar": "space",
        "Return": "Return",
        "Enter": "Return",
        "Esc": "Escape",
    }
    return aliases.get(key, key)


class _NativeBackend:
    _CLOSED = 0
    _CANCELLED = 1

    def __init__(self):
        self.available = False
        self.lib = None
        self._paced_flush = None
        try:
            lib = ctypes.CDLL(None)
            lib.turtle_run.restype = None
            lib.turtle_run.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
            lib.turtle_flush.restype = None
            lib.turtle_flush.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            paced_flush = getattr(lib, "turtle_flush_paced", None)
            if paced_flush is not None:
                paced_flush.restype = ctypes.c_int32
                paced_flush.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int64]
            lib.turtle_set_config.restype = None
            lib.turtle_set_config.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.turtle_set_cursors.restype = None
            lib.turtle_set_cursors.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.turtle_schedule_timer.restype = None
            lib.turtle_schedule_timer.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int32]
            lib.turtle_close.restype = None
            lib.turtle_close.argtypes = [ctypes.c_char_p]
            lib.turtle_wait_for_close.restype = ctypes.c_int32
            lib.turtle_wait_for_close.argtypes = [ctypes.c_char_p, ctypes.c_int64]
            lib.turtle_get_size.restype = None
            lib.turtle_get_size.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
            lib.turtle_save_png.restype = ctypes.c_void_p
            lib.turtle_save_png.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.turtle_free_string.restype = None
            lib.turtle_free_string.argtypes = [ctypes.c_void_p]
            self.lib = lib
            self._paced_flush = paced_flush
            self.available = True
        except (AttributeError, OSError):
            self.available = False

    def _b(self, value: str) -> bytes:
        return value.encode("utf-8")

    def run(self, session_id: str, title: str, width: float, height: float) -> None:
        if self.available:
            self.lib.turtle_run(self._b(session_id), self._b(title), float(width), float(height))

    def flush(self, session_id: str, payload: dict[str, Any]) -> Optional[int]:
        if self.available:
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if self._paced_flush is not None:
                return self._paced_flush(self._b(session_id), data, self._run_generation())
            self.lib.turtle_flush(self._b(session_id), data)
        return None

    def set_config(self, session_id: str, payload: dict[str, Any]) -> None:
        if self.available:
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.lib.turtle_set_config(self._b(session_id), data)

    def set_cursors(self, session_id: str, cursors: list[dict[str, Any]]) -> None:
        if self.available:
            data = json.dumps(cursors, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.lib.turtle_set_cursors(self._b(session_id), data)

    def schedule_timer(self, session_id: str, callback_id: str, milliseconds: int) -> None:
        if self.available:
            self.lib.turtle_schedule_timer(self._b(session_id), self._b(callback_id), int(milliseconds))
        else:
            timer = threading.Timer(max(milliseconds, 0) / 1000.0, lambda: _handle_callback(session_id, "timer", json.dumps({"callback_id": callback_id})))
            timer.daemon = True
            timer.start()

    def close(self, session_id: str) -> None:
        if self.available:
            self.lib.turtle_close(self._b(session_id))

    @staticmethod
    def _run_generation() -> int:
        return getattr(threading.current_thread(), "_pythonide_run_generation", None) or 0

    def wait_for_close(self, session_id: str) -> bool:
        return self.lib.turtle_wait_for_close(self._b(session_id), self._run_generation()) == self._CLOSED

    def get_size(self, session_id: str, default: tuple[float, float]) -> tuple[float, float]:
        if not self.available:
            return default
        w, h = ctypes.c_double(default[0]), ctypes.c_double(default[1])
        self.lib.turtle_get_size(self._b(session_id), ctypes.byref(w), ctypes.byref(h))
        return (w.value or default[0], h.value or default[1])

    def save_png(self, session_id: str, path: Optional[str]) -> Optional[str]:
        if not self.available:
            return None
        path_b = path.encode("utf-8") if path else None
        ptr = self.lib.turtle_save_png(self._b(session_id), path_b)
        if not ptr:
            return None
        try:
            return ctypes.cast(ptr, ctypes.c_char_p).value.decode("utf-8")
        finally:
            self.lib.turtle_free_string(ptr)


_backend: Any = _NativeBackend()
_screens: dict[str, "_NativeTurtleScreen"] = {}
_screen_singleton: Optional["_NativeTurtleScreen"] = None
_default_turtle: Optional["Turtle"] = None


def _set_backend(backend: Any) -> None:
    global _backend
    _backend = backend


def _reset_runtime_state(close_native: bool = True) -> None:
    global _screen_singleton, _default_turtle
    for screen in list(_screens.values()):
        try:
            if close_native and screen._opened:
                _backend.close(screen._id)
        except Exception:
            pass
        screen._opened = False
        screen._closed = True
        screen._display.clear()
        screen._pending.clear()
        screen._turtles.clear()
        screen._click_callbacks.clear()
        screen._drag_turtle_ids.clear()
        screen._key_callbacks.clear()
        screen._timer_callbacks.clear()
    _screens.clear()
    _screen_singleton = None
    _default_turtle = None


def _rgba_from_args(args: tuple[Any, ...], colormode_value: float) -> tuple[float, float, float, float]:
    if len(args) == 1:
        value = args[0]
    else:
        value = args
    if isinstance(value, str):
        s = value.strip()
        lower = s.lower()
        if lower in _COLOR_NAMES:
            return _COLOR_NAMES[lower]
        if s.startswith("#") and len(s) in (4, 5, 7, 9):
            if len(s) in (4, 5):
                r = int(s[1] * 2, 16)
                g = int(s[2] * 2, 16)
                b = int(s[3] * 2, 16)
                a = int(s[4] * 2, 16) if len(s) == 5 else 255
            else:
                r = int(s[1:3], 16)
                g = int(s[3:5], 16)
                b = int(s[5:7], 16)
                a = int(s[7:9], 16) if len(s) == 9 else 255
            return (r / 255, g / 255, b / 255, a / 255)
        return _COLOR_NAMES.get(lower, (0, 0, 0, 1))
    if isinstance(value, (tuple, list)):
        vals = list(value)
    else:
        vals = [value]
    if len(vals) == 1:
        v = float(vals[0])
        if colormode_value != 1:
            v /= colormode_value
        return (v, v, v, 1)
    if len(vals) >= 3:
        nums = [float(vals[0]), float(vals[1]), float(vals[2])]
        alpha = float(vals[3]) if len(vals) >= 4 else colormode_value
        if colormode_value != 1:
            nums = [v / colormode_value for v in nums]
            alpha = alpha / colormode_value
        return (
            min(max(nums[0], 0), 1),
            min(max(nums[1], 0), 1),
            min(max(nums[2], 0), 1),
            min(max(alpha, 0), 1),
        )
    return (0, 0, 0, 1)


def _rgba_list(color: tuple[float, float, float, float]) -> list[float]:
    return [float(color[0]), float(color[1]), float(color[2]), float(color[3])]


class TurtleGraphicsError(Exception):
    pass


class Shape:
    def __init__(self, type_: str, data: Any = None):
        type_ = str(type_).lower()
        if type_ not in ("polygon", "compound", "image"):
            raise TurtleGraphicsError("shape type must be 'polygon', 'compound', or 'image'")
        self._type = type_
        if type_ == "polygon":
            self._data = _shape_points(data or ((0, 0), (10, 0), (0, 10)))
        elif type_ == "compound":
            self._data: list[dict[str, Any]] = []
        else:
            self._data = os.path.abspath(os.fspath(data)) if isinstance(data, (str, os.PathLike)) else data

    def addcomponent(self, poly: Any, fill: Any, outline: Any = None) -> None:
        if self._type != "compound":
            raise TurtleGraphicsError("addcomponent() is only valid for compound shapes")
        fill_color = _rgba_from_args((fill,), 1.0)
        outline_color = fill_color if outline is None else _rgba_from_args((outline,), 1.0)
        self._data.append({
            "points": _shape_points(poly),
            "fill": _rgba_list(fill_color),
            "outline": _rgba_list(outline_color),
        })

    def _payload(self) -> Optional[dict[str, Any]]:
        if self._type == "polygon":
            return {"type": "polygon", "points": list(self._data)}
        if self._type == "compound":
            return {"type": "compound", "components": list(self._data)}
        return {"type": "image", "path": str(self._data)}


@dataclass
class _TurtleState:
    x: float
    y: float
    heading: float
    pendown: bool
    pencolor: tuple[float, float, float, float]
    fillcolor: tuple[float, float, float, float]
    pensize: float
    visible: bool


class _CanvasProxy:
    def __init__(self, screen: "_NativeTurtleScreen"):
        self._screen = screen
        self._items: dict[int, dict[str, Any]] = {}
        self._next_item_id = 1

    def winfo_width(self) -> int:
        return int(self._screen.window_width())

    def winfo_height(self) -> int:
        return int(self._screen.window_height())

    def winfo_reqwidth(self) -> int:
        return self.winfo_width()

    def winfo_reqheight(self) -> int:
        return self.winfo_height()

    def cget(self, key: str) -> Any:
        if key in ("width", "-width"):
            return self.winfo_width()
        if key in ("height", "-height"):
            return self.winfo_height()
        if key in ("background", "bg", "-background", "-bg"):
            return self._screen.bgcolor()
        return None

    def config(self, **_: Any) -> None:
        return None

    configure = config

    def _new_item(self, kind: str, data: Any, options: dict[str, Any]) -> int:
        item_id = self._next_item_id
        self._next_item_id += 1
        self._items[item_id] = {"kind": kind, "data": data, "options": dict(options)}
        return item_id

    def create_line(self, *coords: Any, **options: Any) -> int:
        return self._new_item("line", coords, options)

    def create_polygon(self, *coords: Any, **options: Any) -> int:
        return self._new_item("polygon", coords, options)

    def create_oval(self, *coords: Any, **options: Any) -> int:
        return self._new_item("oval", coords, options)

    def create_text(self, *coords: Any, **options: Any) -> int:
        return self._new_item("text", coords, options)

    def coords(self, item_id: int, *coords: Any) -> Any:
        item = self._items.get(int(item_id))
        if item is None:
            return []
        if coords:
            item["data"] = coords
        return item["data"]

    def itemconfig(self, item_id: int, **options: Any) -> None:
        item = self._items.get(int(item_id))
        if item is not None:
            item["options"].update(options)

    itemconfigure = itemconfig

    def delete(self, *item_ids: Any) -> None:
        if not item_ids or item_ids == ("all",):
            self._items.clear()
            return
        for item_id in item_ids:
            try:
                self._items.pop(int(item_id), None)
            except (TypeError, ValueError):
                if item_id == "all":
                    self._items.clear()

    def postscript(self, file: Optional[str] = None, **_: Any) -> str:
        path = file or tempfile.mktemp(prefix="turtle-", suffix=".png")
        self._screen.save(path)
        return path

    def bind(self, *_: Any, **__: Any) -> None:
        return None

    def tag_bind(self, *_: Any, **__: Any) -> None:
        return None

    def unbind(self, *_: Any, **__: Any) -> None:
        return None

    def focus_force(self) -> None:
        return None

    def focus_set(self) -> None:
        return None

    def update(self) -> None:
        self._screen.update()

    def after(self, ms: int, func: Optional[Callable[..., Any]] = None, *args: Any):
        if func is None:
            time.sleep(max(int(ms), 0) / 1000.0)
            return None
        self._screen.ontimer(lambda: func(*args), int(ms))
        return None


class _NativeTurtleScreen:
    def __init__(self):
        self._id = str(uuid.uuid4())
        self._title = "Turtle"
        self._width = _DEFAULT_CANVAS_WIDTH
        self._height = _DEFAULT_CANVAS_HEIGHT
        self._world = [-self._width / 2, -self._height / 2, self._width / 2, self._height / 2]
        self._custom_world = False
        self._bgcolor = _COLOR_NAMES["white"]
        self._colormode = 1.0
        self._opened = False
        self._closed = False
        self._display: list[dict[str, Any]] = []
        self._pending: list[dict[str, Any]] = []
        self._turtles: weakref.WeakSet[Turtle] = weakref.WeakSet()
        self._tracer = 1
        self._delay = 10
        self._update_counter = 0
        self._last_update_time = 0.0
        self._mode = "standard"
        self._metrics = {
            "flushes": 0,
            "commands_sent": 0,
            "commands_coalesced": 0,
            "updates_skipped": 0,
        }
        self._click_callbacks: list[Callable[[float, float], Any]] = []
        self._drag_turtle_ids: set[str] = set()
        self._key_callbacks: dict[str, Callable[[], Any]] = {}
        self._timer_callbacks: dict[str, Callable[[], Any]] = {}
        self._canvas = _CanvasProxy(self)
        self._shapes: dict[str, Any] = {}
        _screens[self._id] = self

    def _reset_default_world(self) -> None:
        world_w = max(float(self._width), _DEFAULT_CANVAS_WIDTH)
        world_h = max(float(self._height), _DEFAULT_CANVAS_HEIGHT)
        self._world = [-world_w / 2, -world_h / 2, world_w / 2, world_h / 2]

    def _ensure_open(self) -> None:
        if self._closed:
            return
        if self._opened:
            return
        self._opened = True
        _backend.run(self._id, self._title, self._width, self._height)
        self._send_config(replace=False)

    def _send_config(self, replace: bool = False) -> None:
        if self._closed:
            return
        payload = {
            "replace": replace,
            "title": self._title,
            "world": self._world,
            "custom_world": self._custom_world,
            "bgcolor": _rgba_list(self._bgcolor),
            "cursors": self._live_cursor_payloads(),
            "metrics": self._metrics_payload(),
        }
        if replace:
            payload["commands"] = self._payload_commands(list(self._display))
            self._flush(payload)
        else:
            _backend.set_config(self._id, payload)

    def _flush(self, payload: dict[str, Any]) -> None:
        outcome = _backend.flush(self._id, payload)
        if outcome == _NativeBackend._CANCELLED:
            self.bye()
            raise KeyboardInterrupt
        if outcome == _NativeBackend._CLOSED:
            self._mark_closed()

    def _cursor_payloads(self) -> list[dict[str, Any]]:
        return [t._cursor_payload() for t in self._turtles if t._visible]

    def _live_cursor_payloads(self) -> list[dict[str, Any]]:
        return [] if self._tracer == 0 else self._cursor_payloads()

    def _send_cursors(self) -> None:
        if self._opened and not self._closed and self._tracer != 0:
            _backend.set_cursors(self._id, self._cursor_payloads())

    def _step_cursor(self) -> None:
        if self._closed or self._tracer == 0:
            return
        self.update()

    def _persisted_command(self, command: dict[str, Any]) -> Optional[dict[str, Any]]:
        if command.get("op") == "cursor_animation" or command.get("transient"):
            return None
        persisted = dict(command)
        persisted.pop("animation", None)
        return persisted

    @staticmethod
    def _same_line_style(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (
            a.get("turtle") == b.get("turtle")
            and a.get("color") == b.get("color")
            and float(a.get("width", 1)) == float(b.get("width", 1))
            and not a.get("animation")
            and not b.get("animation")
            and not a.get("transient")
            and not b.get("transient")
        )

    @staticmethod
    def _command_points(command: dict[str, Any]) -> Optional[list[list[float]]]:
        op = command.get("op")
        if op == "line":
            return [command.get("from"), command.get("to")]  # type: ignore[list-item]
        if op == "polyline":
            raw = command.get("points")
            return list(raw) if isinstance(raw, list) else None
        return None

    def _coalesced_commands(self, commands: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(commands) < 2:
            return list(commands)
        result: list[dict[str, Any]] = []
        merged = 0
        for command in commands:
            pts = self._command_points(command)
            if pts and len(pts) >= 2 and result:
                last = result[-1]
                last_pts = self._command_points(last)
                if (
                    last_pts
                    and len(last_pts) >= 2
                    and self._same_line_style(last, command)
                    and last_pts[-1] == pts[0]
                ):
                    if last.get("op") != "polyline":
                        last = dict(last)
                        last["op"] = "polyline"
                        last["points"] = last_pts
                        last.pop("from", None)
                        last.pop("to", None)
                        result[-1] = last
                    else:
                        last = dict(last)
                        last["points"] = last_pts
                        result[-1] = last
                    last["points"].extend(pts[1:])
                    merged += 1
                    continue
            result.append(command)
        if merged:
            self._metrics["commands_coalesced"] += merged
        return result

    def _payload_commands(self, commands: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._coalesced_commands(commands)

    def _metrics_payload(self) -> dict[str, Any]:
        return {
            **self._metrics,
            "display_count": len(self._display),
            "pending_count": len(self._pending),
            "tracer": self._tracer,
        }

    def _emit(self, commands: list[dict[str, Any]], *, auto: bool = True) -> list[dict[str, Any]]:
        if self._closed:
            return []
        if not commands:
            if auto and self._should_update():
                self._send_cursors()
            return []
        persisted = [
            command for command in (self._persisted_command(command) for command in commands)
            if command is not None
        ]
        self._display.extend(persisted)
        self._pending.extend(commands)
        if self._tracer == 0 and not self._opened:
            return persisted
        self._ensure_open()
        if auto and self._should_update():
            self.update()
        return persisted

    def _should_update(self) -> bool:
        if self._tracer == 0:
            return False
        self._update_counter += 1
        if self._tracer <= 1:
            due = True
        else:
            due = self._update_counter % self._tracer == 0
        if not due:
            return False
        if self._should_throttle_update():
            self._metrics["updates_skipped"] += 1
            return False
        return True

    def _should_throttle_update(self) -> bool:
        if self._tracer <= 1:
            return False
        if len(self._display) < _AUTO_BATCH_MIN_COMMANDS and len(self._pending) < _AUTO_BATCH_MIN_PENDING:
            return False
        if len(self._pending) >= _AUTO_BATCH_FORCE_PENDING:
            return False
        return (time.monotonic() - self._last_update_time) < _AUTO_BATCH_MIN_INTERVAL

    def _replay(self) -> None:
        if self._closed:
            return
        self._pending.clear()
        if not self._opened:
            self._pending.extend(self._display)
            return
        self._ensure_open()
        payload = {
            "replace": True,
            "commands": self._payload_commands(list(self._display)),
            "title": self._title,
            "world": self._world,
            "custom_world": self._custom_world,
            "bgcolor": _rgba_list(self._bgcolor),
            "cursors": self._live_cursor_payloads(),
            "metrics": self._metrics_payload(),
        }
        self._flush(payload)

    def update(self) -> None:
        if self._closed:
            return
        opening = not self._opened
        if opening:
            self._opened = True
            _backend.run(self._id, self._title, self._width, self._height)
        commands = self._payload_commands(list(self._display if opening else self._pending))
        self._metrics["flushes"] += 1
        self._metrics["commands_sent"] += len(commands)
        payload = {
            "replace": opening,
            "commands": commands,
            "title": self._title,
            "world": self._world,
            "custom_world": self._custom_world,
            "bgcolor": _rgba_list(self._bgcolor),
            "cursors": self._cursor_payloads(),
            "metrics": self._metrics_payload(),
        }
        self._pending.clear()
        self._flush(payload)
        self._last_update_time = time.monotonic()
        if self._delay > 0 and not self._closed:
            time.sleep(self._delay / 1000.0)

    def tracer(self, n: Optional[int] = None, delay: Optional[int] = None):
        if n is None:
            return self._tracer
        self._tracer = int(n)
        self._update_counter = 0
        if delay is not None:
            self._delay = int(delay)
        if self._tracer:
            self.update()
        return None

    def delay(self, delay: Optional[int] = None):
        if delay is None:
            return self._delay
        self._delay = int(delay)

    def bgcolor(self, *args: Any):
        if not args:
            return self._bgcolor
        self._bgcolor = _rgba_from_args(args, self._colormode)
        if self._opened:
            self._send_config(replace=True)

    def title(self, titlestring: Optional[str] = None):
        if titlestring is None:
            return self._title
        self._title = str(titlestring)
        if self._opened:
            self._send_config()

    def setup(self, width: Any = 0.5, height: Any = 0.75, startx: Any = None, starty: Any = None):
        screen_w, screen_h = _backend.get_size(self._id, (self._width, self._height))
        if isinstance(width, float) and 0 < width <= 1:
            width = screen_w * width
        if isinstance(height, float) and 0 < height <= 1:
            height = screen_h * height
        self._width = float(width or self._width)
        self._height = float(height or self._height)
        if not self._custom_world:
            self._reset_default_world()
        if self._opened:
            self._send_config(replace=True)

    def screensize(self, canvwidth: Optional[float] = None, canvheight: Optional[float] = None, bg: Any = None):
        if canvwidth is None and canvheight is None and bg is None:
            return (self._width, self._height)
        if canvwidth is not None:
            self._width = float(canvwidth)
        if canvheight is not None:
            self._height = float(canvheight)
        if bg is not None:
            self._bgcolor = _rgba_from_args((bg,), self._colormode)
        if not self._custom_world:
            self._reset_default_world()
        if self._opened:
            self._send_config(replace=True)
        return (self._width, self._height)

    def setworldcoordinates(self, llx: float, lly: float, urx: float, ury: float):
        self._world = [float(llx), float(lly), float(urx), float(ury)]
        self._custom_world = True
        if self._opened:
            self._send_config(replace=True)

    def window_width(self) -> float:
        self._width, self._height = _backend.get_size(self._id, (self._width, self._height))
        return self._width

    def window_height(self) -> float:
        self._width, self._height = _backend.get_size(self._id, (self._width, self._height))
        return self._height

    def colormode(self, cmode: Optional[float] = None):
        if cmode is None:
            return self._colormode
        self._colormode = float(cmode)

    def mode(self, mode: Optional[str] = None):
        if mode is None:
            return self._mode
        value = str(mode).lower()
        if value not in ("standard", "logo", "world"):
            raise TurtleGraphicsError("mode must be 'standard', 'logo', or 'world'")
        self._mode = value
        self._send_cursors()
        return None

    def clear(self) -> None:
        self._display.clear()
        self._pending.clear()
        for t in self._turtles:
            t._clear_undo()
        self._replay()

    def reset(self) -> None:
        self._display.clear()
        self._pending.clear()
        for t in list(self._turtles):
            t.reset()
        self._replay()

    clearscreen = clear
    resetscreen = reset

    def getcanvas(self) -> _CanvasProxy:
        return self._canvas

    def save(self, path: Optional[str] = None) -> Optional[str]:
        self.update()
        return _backend.save_png(self._id, path)

    def _mark_closed(self) -> None:
        self._closed = True
        self._timer_callbacks.clear()
        self._click_callbacks.clear()
        self._drag_turtle_ids.clear()
        self._key_callbacks.clear()
        self._opened = False

    def bye(self) -> None:
        self._mark_closed()
        _backend.close(self._id)

    def done(self) -> None:
        self.update()
        if not _backend.available or self._closed:
            return
        if _backend.wait_for_close(self._id):
            self._mark_closed()
            return
        self.bye()
        raise KeyboardInterrupt

    mainloop = done

    def exitonclick(self) -> None:
        self.onclick(lambda _x, _y: self.bye())
        self.done()

    def onclick(self, fun: Optional[Callable[[float, float], Any]], btn: int = 1, add: Optional[bool] = None) -> None:
        if fun is None:
            self._click_callbacks.clear()
        elif add:
            self._click_callbacks.append(fun)
        else:
            self._click_callbacks = [fun]

    onscreenclick = onclick

    def onkey(self, fun: Optional[Callable[[], Any]], key: str) -> None:
        key = _normalize_key(key)
        if fun is None:
            self._key_callbacks.pop(key, None)
        else:
            self._key_callbacks[key] = fun

    onkeypress = onkey
    onkeyrelease = onkey

    def listen(self, xdummy: Any = None, ydummy: Any = None) -> None:
        if self._closed:
            return
        self._ensure_open()

    def ontimer(self, fun: Callable[[], Any], t: int = 0) -> None:
        if self._closed:
            return
        cb_id = str(uuid.uuid4())
        self._timer_callbacks[cb_id] = fun
        _backend.schedule_timer(self._id, cb_id, int(t))

    def textinput(self, title: str, prompt: str) -> Optional[str]:
        try:
            import dialogs
            return dialogs.input_alert(title, prompt)
        except KeyboardInterrupt:
            return None

    def numinput(self, title: str, prompt: str, default: Optional[float] = None,
                 minval: Optional[float] = None, maxval: Optional[float] = None) -> Optional[float]:
        default_text = "" if default is None else str(default)
        try:
            import dialogs
            value = dialogs.input_alert(title, prompt, default_text=default_text)
        except KeyboardInterrupt:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if minval is not None and number < minval:
            return None
        if maxval is not None and number > maxval:
            return None
        return number

    def register_shape(self, name: str, shape: Any = None) -> None:
        name = str(name)
        if shape is None:
            lower = name.lower()
            if lower.endswith((".gif", ".png", ".jpg", ".jpeg", ".heic", ".webp")):
                self._shapes[name] = Shape("image", name)
            else:
                self._shapes[name] = None
        elif isinstance(shape, Shape):
            self._shapes[name] = shape
        else:
            self._shapes[name] = Shape("polygon", shape)

    addshape = register_shape

    def _shape_payload(self, name: str) -> Optional[dict[str, Any]]:
        shape = self._shapes.get(str(name))
        if isinstance(shape, Shape):
            return shape._payload()
        return None

    def _handle_click(self, x: float, y: float) -> None:
        for fun in list(self._click_callbacks):
            fun(x, y)
        for t in list(self._turtles):
            if t._click_callbacks and t._hit_test(x, y):
                for fun in list(t._click_callbacks):
                    fun(x, y)

    def _handle_drag(self, x: float, y: float) -> None:
        for t in list(self._turtles):
            if not t._drag_callbacks:
                continue
            if t._id in self._drag_turtle_ids or t._hit_test(x, y):
                self._drag_turtle_ids.add(t._id)
                for fun in list(t._drag_callbacks):
                    fun(x, y)

    def _handle_release(self, x: float, y: float) -> None:
        active = set(self._drag_turtle_ids)
        self._drag_turtle_ids.clear()
        for t in list(self._turtles):
            if not t._release_callbacks:
                continue
            if t._id in active or t._hit_test(x, y):
                for fun in list(t._release_callbacks):
                    fun(x, y)

    def _handle_key(self, key: str) -> None:
        fun = self._key_callbacks.get(_normalize_key(key))
        if fun:
            fun()

    def _handle_timer(self, callback_id: str) -> None:
        fun = self._timer_callbacks.pop(callback_id, None)
        if fun and not self._closed:
            fun()


class Turtle:
    def __init__(self, shape: str = "classic", undobuffersize: int = 1000, visible: bool = True):
        self.screen = Screen()
        self._id = str(uuid.uuid4())
        self._x = 0.0
        self._y = 0.0
        self._heading = 90.0 if self.screen._mode == "logo" else 0.0
        self._fullcircle = 360.0
        self._pendown = True
        self._pensize = 1.0
        self._pencolor = _COLOR_NAMES["black"]
        self._fillcolor = _COLOR_NAMES["black"]
        self._visible = bool(visible)
        self._shape = shape
        self._resizemode = "noresize"
        self._stretch_wid = 1.0
        self._stretch_len = 1.0
        self._outline = 1.0
        self._tilt = 0.0
        self._speed = 3
        self._fill_path: Optional[list[list[float]]] = None
        self._is_filling = False
        self._undo: list[tuple[_TurtleState, list[dict[str, Any]]]] = []
        self._undobuffersize = int(undobuffersize)
        self._stamp_ids: dict[int, dict[str, Any]] = {}
        self._next_stamp_id = 1
        self._click_callbacks: list[Callable[[float, float], Any]] = []
        self._drag_callbacks: list[Callable[[float, float], Any]] = []
        self._release_callbacks: list[Callable[[float, float], Any]] = []
        self.screen._turtles.add(self)
        self.screen._send_cursors()

    def _state(self) -> _TurtleState:
        return _TurtleState(self._x, self._y, self._heading, self._pendown,
                            self._pencolor, self._fillcolor, self._pensize, self._visible)

    def _restore_state(self, state: _TurtleState) -> None:
        self._x = state.x
        self._y = state.y
        self._heading = state.heading
        self._pendown = state.pendown
        self._pencolor = state.pencolor
        self._fillcolor = state.fillcolor
        self._pensize = state.pensize
        self._visible = state.visible

    def _own_command(self, command: dict[str, Any]) -> dict[str, Any]:
        command["turtle"] = self._id
        return command

    def _push_undo(self, state: _TurtleState, commands: list[dict[str, Any]]) -> None:
        if self._undobuffersize == 0:
            return
        self._undo.append((state, list(commands)))
        if self._undobuffersize > 0 and len(self._undo) > self._undobuffersize:
            del self._undo[0]

    def _clear_undo(self) -> None:
        self._undo.clear()

    def _cursor_scale(self) -> float:
        return max(float(self._stretch_len + self._stretch_wid) / 2.0, 0.1)

    def _cursor_payload(self) -> dict[str, Any]:
        payload = {
            "id": self._id,
            "position": _point(self._x, self._y),
            "heading": self._heading + self._tilt,
            "color": _rgba_list(self._pencolor),
            "visible": self._visible,
            "shape": self._shape,
            "scale": self._cursor_scale(),
        }
        shape_data = self.screen._shape_payload(self._shape)
        if shape_data is not None:
            payload["shape_data"] = shape_data
        return payload

    def _hit_test(self, x: float, y: float) -> bool:
        scale = max(self._stretch_len, self._stretch_wid, 1.0)
        return self.distance(x, y) <= 18 * scale

    def _angle_to_degrees(self, angle: float) -> float:
        return float(angle) * 360.0 / self._fullcircle

    def _degrees_to_angle(self, degrees: float) -> float:
        return float(degrees) * self._fullcircle / 360.0

    def _user_heading_to_internal(self, heading: float) -> float:
        degrees = self._angle_to_degrees(heading)
        if self.screen._mode == "logo":
            return (90.0 - degrees) % 360.0
        return degrees % 360.0

    def _internal_heading_to_user(self, heading: float) -> float:
        degrees = float(heading) % 360.0
        if self.screen._mode == "logo":
            degrees = (90.0 - degrees) % 360.0
        return self._degrees_to_angle(degrees) % self._fullcircle

    def _emit(self, commands: list[dict[str, Any]], state: Optional[_TurtleState] = None) -> None:
        persisted = self.screen._emit(commands)
        if state is not None:
            self._push_undo(state, persisted)

    def _line_command(self, x1: float, y1: float, x2: float, y2: float) -> dict[str, Any]:
        return self._own_command({
            "op": "line",
            "from": _point(x1, y1),
            "to": _point(x2, y2),
            "color": _rgba_list(self._pencolor),
            "width": self._pensize,
        })

    def _animation_duration(self, steps: int) -> float:
        if steps <= 0:
            return 0.0
        delay = max(int(self.screen._delay), 0)
        per_step = delay / 1000.0 if delay > 0 else 1.0 / 120.0
        return max(1.0 / 60.0, steps * per_step)

    def _animation_payload(self, path: list[list[float]], headings: list[float], steps: int,
                           rotation: Optional[float] = None) -> dict[str, Any]:
        payload = {
            "cursor_id": self._id,
            "path": path,
            "headings": [(float(heading) + self._tilt) % 360 for heading in headings],
            "duration": self._animation_duration(steps),
            "cursor": self._cursor_payload(),
        }
        if rotation is not None:
            payload["rotation"] = rotation
        return payload

    def _cursor_animation_command(self, path: list[list[float]], headings: list[float], steps: int,
                                  rotation: Optional[float] = None) -> dict[str, Any]:
        return self._own_command({
            "op": "cursor_animation",
            "animation": self._animation_payload(path, headings, steps, rotation),
        })

    def _should_animate(self) -> bool:
        return self._speed > 0 and self.screen._tracer == 1

    def _should_use_native_animation_queue(self) -> bool:
        return _ENABLE_NATIVE_ANIMATION_QUEUE and self._should_animate()

    def _movement_steps(self, distance: float) -> int:
        if not self._should_animate() or distance <= 0:
            return 1
        speed = max(self._speed, 1)
        steps = 1 + int(float(distance) / (3 * (1.1 ** speed) * speed))
        return max(1, min(steps, _MAX_ANIMATION_STEPS))

    def _rotation_steps(self, angle: float) -> int:
        if not self._should_animate() or angle == 0:
            return 1
        steps = 1 + int(abs(float(angle)) / (3.0 * max(self._speed, 1)))
        return max(1, min(steps, _MAX_ANIMATION_STEPS))

    def forward(self, distance: float) -> None:
        rad = math.radians(self._heading)
        nx = self._x + float(distance) * math.cos(rad)
        ny = self._y + float(distance) * math.sin(rad)
        self._goto_xy(nx, ny)

    fd = forward

    def backward(self, distance: float) -> None:
        self.forward(-float(distance))

    back = backward
    bk = backward

    def right(self, angle: float) -> None:
        self._rotate(-self._angle_to_degrees(angle))

    rt = right

    def left(self, angle: float) -> None:
        self._rotate(self._angle_to_degrees(angle))

    lt = left

    def goto(self, x: Any, y: Optional[float] = None) -> None:
        if y is None:
            x, y = x
        self._goto_xy(float(x), float(y))

    def _goto_xy(self, nx: float, ny: float) -> None:
        state = self._state()
        sx, sy = self._x, self._y
        distance = math.hypot(nx - sx, ny - sy)
        steps = self._movement_steps(distance)
        if steps > 1:
            if self._should_use_native_animation_queue():
                self.screen._ensure_open()
                path = [_point(sx, sy), _point(nx, ny)]
                headings = [self._heading, self._heading]
                command = self._line_command(sx, sy, nx, ny) if self._pendown else self._cursor_animation_command(path, headings, steps)
                if self._is_filling and self._fill_path is not None:
                    self._fill_path.append(_point(nx, ny))
                self._x, self._y = nx, ny
                if self._pendown:
                    command["animation"] = self._animation_payload(path, headings, steps)
                self._emit([command], state)
                return

            commands: list[dict[str, Any]] = []
            px, py = sx, sy
            for step in range(1, steps + 1):
                ix = sx + (nx - sx) * step / steps
                iy = sy + (ny - sy) * step / steps
                segment: list[dict[str, Any]] = []
                if self._pendown:
                    command = self._line_command(px, py, ix, iy)
                    segment.append(command)
                    commands.append(command)
                self._x, self._y = ix, iy
                if segment:
                    self.screen._emit(segment)
                else:
                    self.screen._step_cursor()
                px, py = ix, iy
            if self._is_filling and self._fill_path is not None:
                self._fill_path.append(_point(nx, ny))
            self._push_undo(state, commands)
            return

        commands = []
        if self._pendown:
            commands.append(self._line_command(self._x, self._y, nx, ny))
        self._x, self._y = nx, ny
        if self._is_filling and self._fill_path is not None:
            self._fill_path.append(_point(nx, ny))
        self._emit(commands, state)

    setpos = goto
    setposition = goto

    def setx(self, x: float) -> None:
        self.goto(x, self._y)

    def sety(self, y: float) -> None:
        self.goto(self._x, y)

    def setheading(self, to_angle: float) -> None:
        target = self._user_heading_to_internal(to_angle)
        delta = (target - self._heading + 180) % 360 - 180
        self._rotate(delta)

    seth = setheading

    def home(self) -> None:
        self.goto(0, 0)
        self.setheading(0)

    def _rotate(self, angle: float) -> None:
        state = self._state()
        start = self._heading
        steps = self._rotation_steps(angle)
        if steps > 1:
            if not self._should_use_native_animation_queue():
                for step in range(1, steps + 1):
                    self._heading = (start + angle * step / steps) % 360
                    self.screen._step_cursor()
                self._push_undo(state, [])
                return

            self.screen._ensure_open()
            self._heading = (start + angle) % 360
            command = self._cursor_animation_command(
                [_point(self._x, self._y)],
                [start, self._heading],
                steps,
                rotation=angle,
            )
            self._emit([command], state)
            return
        self._heading = (start + angle) % 360
        self._emit([], state)

    def circle(self, radius: float, extent: Optional[float] = None, steps: Optional[int] = None) -> None:
        radius = float(radius)
        if radius == 0:
            return
        extent = 360.0 if extent is None else self._angle_to_degrees(extent)
        if steps is None:
            frac = abs(extent) / 360.0
            steps = 1 + int(min(11 + abs(radius) / 6.0, 59.0) * frac)
        steps = max(1, int(steps))
        state = self._state()
        start_x, start_y, start_heading = self._x, self._y, self._heading
        heading_rad = math.radians(self._heading)
        cx = self._x - math.sin(heading_rad) * radius
        cy = self._y + math.cos(heading_rad) * radius
        vx, vy = self._x - cx, self._y - cy
        sign = 1 if radius > 0 else -1
        points: list[list[float]] = []
        raw_points: list[tuple[float, float]] = []
        for i in range(1, steps + 1):
            angle = math.radians(sign * extent * i / steps)
            c, s = math.cos(angle), math.sin(angle)
            nx = cx + vx * c - vy * s
            ny = cy + vx * s + vy * c
            points.append(_point(nx, ny))
            raw_points.append((nx, ny))

        if self._should_animate():
            path = [_point(start_x, start_y)] + points
            headings = [
                (start_heading + sign * extent * i / steps) % 360
                for i in range(0, steps + 1)
            ]
            arc_distance = abs(math.radians(extent) * radius)
            animation_steps = max(steps, self._movement_steps(arc_distance))

            if self._should_use_native_animation_queue():
                self.screen._ensure_open()
                if raw_points:
                    self._x, self._y = raw_points[-1]
                self._heading = (start_heading + sign * extent) % 360
                if self._pendown and raw_points:
                    command = self._own_command({
                        "op": "polyline",
                        "points": path,
                        "color": _rgba_list(self._pencolor),
                        "width": self._pensize,
                        "animation": self._animation_payload(path, headings, animation_steps, rotation=sign * extent),
                    })
                else:
                    command = self._cursor_animation_command(path, headings, animation_steps, rotation=sign * extent)
                self._emit([command], state)
            else:
                commands: list[dict[str, Any]] = []
                px, py = start_x, start_y
                for i, (nx, ny) in enumerate(raw_points, start=1):
                    segment: list[dict[str, Any]] = []
                    if self._pendown:
                        command = self._line_command(px, py, nx, ny)
                        segment.append(command)
                        commands.append(command)
                    self._x, self._y = nx, ny
                    self._heading = (start_heading + sign * extent * i / steps) % 360
                    if segment:
                        self.screen._emit(segment)
                    else:
                        self.screen._step_cursor()
                    px, py = nx, ny
                self._push_undo(state, commands)
        else:
            commands = []
            if self._pendown and raw_points:
                commands.append(self._own_command({
                    "op": "polyline",
                    "points": [_point(start_x, start_y)] + points,
                    "color": _rgba_list(self._pencolor),
                    "width": self._pensize,
                }))
            if raw_points:
                self._x, self._y = raw_points[-1]
            self._heading = (start_heading + sign * extent) % 360
            self._emit(commands, state)

        if self._is_filling and self._fill_path is not None:
            self._fill_path.extend(points)

    def dot(self, size: Optional[float] = None, *color: Any) -> None:
        state = self._state()
        radius = (float(size) if size is not None else max(self._pensize + 4, self._pensize * 2)) / 2
        rgba = _rgba_from_args(color, self.screen._colormode) if color else self._pencolor
        cmd = self._own_command({"op": "dot", "center": _point(self._x, self._y), "radius": radius, "color": _rgba_list(rgba)})
        self._emit([cmd], state)

    def stamp(self) -> int:
        state = self._state()
        stamp_id = self._next_stamp_id
        self._next_stamp_id += 1
        cmd = self._own_command({
            "op": "stamp",
            "stamp_id": stamp_id,
            "position": _point(self._x, self._y),
            "heading": self._heading + self._tilt,
            "color": _rgba_list(self._pencolor),
            "shape": self._shape,
            "scale": self._cursor_scale(),
        })
        shape_data = self.screen._shape_payload(self._shape)
        if shape_data is not None:
            cmd["shape_data"] = shape_data
        self._stamp_ids[stamp_id] = cmd
        self._emit([cmd], state)
        return stamp_id

    def clearstamp(self, stampid: int) -> None:
        cmd = self._stamp_ids.pop(int(stampid), None)
        if not cmd:
            return
        try:
            self.screen._display.remove(cmd)
        except ValueError:
            pass
        self.screen._replay()

    def clearstamps(self, n: Optional[int] = None) -> None:
        ids = list(self._stamp_ids)
        if n is not None:
            ids = ids[:n] if n >= 0 else ids[n:]
        for sid in ids:
            self.clearstamp(sid)

    def undo(self) -> None:
        if not self._undo:
            return
        state, commands = self._undo.pop()
        for command in reversed(commands):
            try:
                self.screen._display.remove(command)
            except ValueError:
                pass
        self._restore_state(state)
        self.screen._replay()

    def speed(self, speed: Optional[Any] = None):
        if speed is None:
            return self._speed
        names = {"fastest": 0, "fast": 10, "normal": 6, "slow": 3, "slowest": 1}
        if isinstance(speed, str):
            key = speed.lower()
            if key not in names:
                raise ValueError("speed must be 0..10 or one of fastest/fast/normal/slow/slowest")
            value = names[key]
        elif isinstance(speed, (int, float)) and 0.5 < float(speed) < 10.5:
            value = int(round(float(speed)))
        else:
            value = 0
        self._speed = value

    def position(self) -> Vec2D:
        return Vec2D(self._x, self._y)

    pos = position

    def towards(self, x: Any, y: Optional[float] = None) -> float:
        if y is None:
            x, y = x
        degrees = math.degrees(math.atan2(float(y) - self._y, float(x) - self._x)) % 360
        return self._internal_heading_to_user(degrees)

    def xcor(self) -> float:
        return self._x

    def ycor(self) -> float:
        return self._y

    def heading(self) -> float:
        return self._internal_heading_to_user(self._heading)

    def distance(self, x: Any, y: Optional[float] = None) -> float:
        if isinstance(x, Turtle):
            x, y = x._x, x._y
        elif y is None:
            x, y = x
        return math.hypot(float(x) - self._x, float(y) - self._y)

    def degrees(self, fullcircle: float = 360.0) -> None:
        if float(fullcircle) == 0:
            raise TurtleGraphicsError("fullcircle must not be zero")
        self._fullcircle = float(fullcircle)

    def radians(self) -> None:
        self._fullcircle = 2.0 * math.pi

    def pendown(self) -> None:
        state = self._state()
        self._pendown = True
        self._emit([], state)

    pd = pendown
    down = pendown

    def penup(self) -> None:
        state = self._state()
        self._pendown = False
        self._emit([], state)

    pu = penup
    up = penup

    def isdown(self) -> bool:
        return self._pendown

    def pensize(self, width: Optional[float] = None):
        if width is None:
            return self._pensize
        state = self._state()
        self._pensize = float(width)
        self._emit([], state)

    width = pensize

    def pencolor(self, *args: Any):
        if not args:
            return self._pencolor
        state = self._state()
        self._pencolor = _rgba_from_args(args, self.screen._colormode)
        self._emit([], state)

    def fillcolor(self, *args: Any):
        if not args:
            return self._fillcolor
        state = self._state()
        self._fillcolor = _rgba_from_args(args, self.screen._colormode)
        self._emit([], state)

    def color(self, *args: Any):
        if not args:
            return (self._pencolor, self._fillcolor)
        state = self._state()
        if len(args) == 1:
            rgba = _rgba_from_args(args, self.screen._colormode)
            self._pencolor = rgba
            self._fillcolor = rgba
        elif len(args) == 2 and not all(isinstance(a, (int, float)) for a in args):
            self._pencolor = _rgba_from_args((args[0],), self.screen._colormode)
            self._fillcolor = _rgba_from_args((args[1],), self.screen._colormode)
        else:
            rgba = _rgba_from_args(args, self.screen._colormode)
            self._pencolor = rgba
            self._fillcolor = rgba
        self._emit([], state)

    def begin_fill(self) -> None:
        self._is_filling = True
        self._fill_path = [_point(self._x, self._y)]

    def end_fill(self) -> None:
        if not self._is_filling or not self._fill_path:
            return
        points = list(self._fill_path)
        self._is_filling = False
        self._fill_path = None
        if len(points) >= 3:
            cmd = self._own_command({
                "op": "polygon_fill",
                "points": points,
                "fill": _rgba_list(self._fillcolor),
                "outline": _rgba_list(self._pencolor),
                "width": self._pensize,
            })
            self._emit([cmd], self._state())

    def filling(self) -> bool:
        return self._is_filling

    def reset(self) -> None:
        self._x = 0.0
        self._y = 0.0
        self._heading = 90.0 if self.screen._mode == "logo" else 0.0
        self._pendown = True
        self._pensize = 1.0
        self._pencolor = _COLOR_NAMES["black"]
        self._fillcolor = _COLOR_NAMES["black"]
        self._visible = True
        self._clear_undo()
        self.screen._send_cursors()

    def clear(self) -> None:
        self.screen._display = [
            command for command in self.screen._display
            if command.get("turtle") != self._id
        ]
        self.screen._pending = [
            command for command in self.screen._pending
            if command.get("turtle") != self._id
        ]
        self._stamp_ids.clear()
        self._clear_undo()
        self.screen._replay()

    def write(self, arg: Any, move: bool = False, align: str = "left", font: Any = ("Arial", 8, "normal")) -> None:
        state = self._state()
        font_size = 8
        if isinstance(font, (tuple, list)) and len(font) >= 2:
            font_size = int(font[1])
        cmd = self._own_command({
            "op": "text",
            "text": str(arg),
            "position": _point(self._x, self._y),
            "color": _rgba_list(self._pencolor),
            "font_size": font_size,
            "align": align,
        })
        self._emit([cmd], state)
        if move:
            self.penup()
            self.forward(len(str(arg)) * font_size * 0.6)
            if state.pendown:
                self.pendown()

    def hideturtle(self) -> None:
        state = self._state()
        self._visible = False
        self._emit([], state)

    ht = hideturtle

    def showturtle(self) -> None:
        state = self._state()
        self._visible = True
        self._emit([], state)

    st = showturtle

    def isvisible(self) -> bool:
        return self._visible

    def shape(self, name: Optional[str] = None):
        if name is None:
            return self._shape
        if str(name) not in _BUILTIN_SHAPES and str(name) not in self.screen._shapes:
            raise TurtleGraphicsError(f"unknown shape name: {name}")
        self._shape = str(name)
        self.screen._send_cursors()

    def shapesize(self, stretch_wid: Optional[float] = None, stretch_len: Optional[float] = None,
                  outline: Optional[float] = None):
        if stretch_wid is None and stretch_len is None and outline is None:
            return (self._stretch_wid, self._stretch_len, self._outline)
        if stretch_wid is not None:
            self._stretch_wid = float(stretch_wid)
        if stretch_len is not None:
            self._stretch_len = float(stretch_len)
        if outline is not None:
            self._outline = float(outline)
        self.screen._send_cursors()

    turtlesize = shapesize

    def resizemode(self, rmode: Optional[str] = None):
        if rmode is None:
            return self._resizemode
        self._resizemode = str(rmode)

    def tilt(self, angle: float) -> None:
        self._tilt += self._angle_to_degrees(angle)
        self.screen._send_cursors()

    def tiltangle(self, angle: Optional[float] = None):
        if angle is None:
            return self._degrees_to_angle(self._tilt)
        self._tilt = self._angle_to_degrees(angle)
        self.screen._send_cursors()

    settiltangle = tiltangle

    def onclick(self, fun: Optional[Callable[[float, float], Any]], btn: int = 1, add: Optional[bool] = None) -> None:
        if fun is None:
            self._click_callbacks.clear()
        elif add:
            self._click_callbacks.append(fun)
        else:
            self._click_callbacks = [fun]

    def ondrag(self, fun: Optional[Callable[[float, float], Any]], btn: int = 1, add: Optional[bool] = None) -> None:
        if fun is None:
            self._drag_callbacks.clear()
            self.screen._drag_turtle_ids.discard(self._id)
        elif add:
            self._drag_callbacks.append(fun)
        else:
            self._drag_callbacks = [fun]

    def onrelease(self, fun: Optional[Callable[[float, float], Any]], btn: int = 1, add: Optional[bool] = None) -> None:
        if fun is None:
            self._release_callbacks.clear()
        elif add:
            self._release_callbacks.append(fun)
        else:
            self._release_callbacks = [fun]

    def ontimer(self, fun: Callable[[], Any], t: int = 0) -> None:
        self.screen.ontimer(fun, t)

    def getpen(self):
        return self

    getturtle = getpen


RawTurtle = Turtle
Pen = Turtle
TurtleScreen = _NativeTurtleScreen


def Screen() -> _NativeTurtleScreen:
    global _screen_singleton
    if _screen_singleton is None:
        _screen_singleton = _NativeTurtleScreen()
    return _screen_singleton


def _get_default_turtle() -> Turtle:
    global _default_turtle
    if _default_turtle is None:
        _default_turtle = Turtle()
    return _default_turtle


def _screen() -> _NativeTurtleScreen:
    return Screen()


def _handle_callback(session_id: str, event: str, payload_json: str = "{}") -> None:
    screen = _screens.get(session_id)
    if screen is None:
        return
    try:
        payload = json.loads(payload_json or "{}")
    except Exception:
        payload = {}
    if event == "close":
        screen._mark_closed()
    elif event == "size":
        w = float(payload.get("width") or screen._width)
        h = float(payload.get("height") or screen._height)
        screen._width, screen._height = w, h
        if not screen._custom_world:
            screen._reset_default_world()
    elif event == "click":
        screen._handle_click(float(payload.get("x", 0)), float(payload.get("y", 0)))
    elif event == "drag":
        screen._handle_drag(float(payload.get("x", 0)), float(payload.get("y", 0)))
    elif event == "release":
        screen._handle_release(float(payload.get("x", 0)), float(payload.get("y", 0)))
    elif event == "key":
        screen._handle_key(str(payload.get("key", "")))
    elif event == "timer":
        screen._handle_timer(str(payload.get("callback_id", "")))


def forward(distance: float) -> None: return _get_default_turtle().forward(distance)
def fd(distance: float) -> None: return forward(distance)
def backward(distance: float) -> None: return _get_default_turtle().backward(distance)
def back(distance: float) -> None: return backward(distance)
def bk(distance: float) -> None: return backward(distance)
def right(angle: float) -> None: return _get_default_turtle().right(angle)
def rt(angle: float) -> None: return right(angle)
def left(angle: float) -> None: return _get_default_turtle().left(angle)
def lt(angle: float) -> None: return left(angle)
def goto(x: Any, y: Optional[float] = None) -> None: return _get_default_turtle().goto(x, y)
setpos = goto
setposition = goto
def setx(x: float) -> None: return _get_default_turtle().setx(x)
def sety(y: float) -> None: return _get_default_turtle().sety(y)
def setheading(to_angle: float) -> None: return _get_default_turtle().setheading(to_angle)
seth = setheading
def home() -> None: return _get_default_turtle().home()
def circle(radius: float, extent: Optional[float] = None, steps: Optional[int] = None) -> None: return _get_default_turtle().circle(radius, extent, steps)
def dot(size: Optional[float] = None, *color: Any) -> None: return _get_default_turtle().dot(size, *color)
def stamp() -> int: return _get_default_turtle().stamp()
def clearstamp(stampid: int) -> None: return _get_default_turtle().clearstamp(stampid)
def clearstamps(n: Optional[int] = None) -> None: return _get_default_turtle().clearstamps(n)
def undo() -> None: return _get_default_turtle().undo()
def speed(speed: Optional[Any] = None): return _get_default_turtle().speed(speed)
def position() -> Vec2D: return _get_default_turtle().position()
pos = position
def towards(x: Any, y: Optional[float] = None) -> float: return _get_default_turtle().towards(x, y)
def xcor() -> float: return _get_default_turtle().xcor()
def ycor() -> float: return _get_default_turtle().ycor()
def heading() -> float: return _get_default_turtle().heading()
def distance(x: Any, y: Optional[float] = None) -> float: return _get_default_turtle().distance(x, y)
def degrees(fullcircle: float = 360.0) -> None: return _get_default_turtle().degrees(fullcircle)
def radians() -> None: return _get_default_turtle().radians()
def pendown() -> None: return _get_default_turtle().pendown()
pd = pendown
down = pendown
def penup() -> None: return _get_default_turtle().penup()
pu = penup
up = penup
def isdown() -> bool: return _get_default_turtle().isdown()
def pensize(width: Optional[float] = None): return _get_default_turtle().pensize(width)
width = pensize
def pencolor(*args: Any): return _get_default_turtle().pencolor(*args)
def fillcolor(*args: Any): return _get_default_turtle().fillcolor(*args)
def color(*args: Any): return _get_default_turtle().color(*args)
def begin_fill() -> None: return _get_default_turtle().begin_fill()
def end_fill() -> None: return _get_default_turtle().end_fill()
def filling() -> bool: return _get_default_turtle().filling()
def reset() -> None: return _get_default_turtle().reset()
def clear() -> None: return _get_default_turtle().clear()
def write(arg: Any, move: bool = False, align: str = "left", font: Any = ("Arial", 8, "normal")) -> None: return _get_default_turtle().write(arg, move, align, font)
def hideturtle() -> None: return _get_default_turtle().hideturtle()
ht = hideturtle
def showturtle() -> None: return _get_default_turtle().showturtle()
st = showturtle
def isvisible() -> bool: return _get_default_turtle().isvisible()
def shape(name: Optional[str] = None): return _get_default_turtle().shape(name)
def shapesize(stretch_wid: Optional[float] = None, stretch_len: Optional[float] = None, outline: Optional[float] = None): return _get_default_turtle().shapesize(stretch_wid, stretch_len, outline)
turtlesize = shapesize
def resizemode(rmode: Optional[str] = None): return _get_default_turtle().resizemode(rmode)
def tilt(angle: float) -> None: return _get_default_turtle().tilt(angle)
def tiltangle(angle: Optional[float] = None): return _get_default_turtle().tiltangle(angle)
settiltangle = tiltangle
def ondrag(fun: Optional[Callable[[float, float], Any]], btn: int = 1, add: Optional[bool] = None) -> None: return _get_default_turtle().ondrag(fun, btn, add)
def onrelease(fun: Optional[Callable[[float, float], Any]], btn: int = 1, add: Optional[bool] = None) -> None: return _get_default_turtle().onrelease(fun, btn, add)

def bgcolor(*args: Any): return _screen().bgcolor(*args)
def bgpic(picname: Optional[str] = None): return None
def title(titlestring: Optional[str] = None): return _screen().title(titlestring)
def setup(width: Any = 0.5, height: Any = 0.75, startx: Any = None, starty: Any = None): return _screen().setup(width, height, startx, starty)
def screensize(canvwidth: Optional[float] = None, canvheight: Optional[float] = None, bg: Any = None): return _screen().screensize(canvwidth, canvheight, bg)
def setworldcoordinates(llx: float, lly: float, urx: float, ury: float): return _screen().setworldcoordinates(llx, lly, urx, ury)
def window_width() -> float: return _screen().window_width()
def window_height() -> float: return _screen().window_height()
def tracer(n: Optional[int] = None, delay: Optional[int] = None): return _screen().tracer(n, delay)
def update() -> None: return _screen().update()
def delay(delay: Optional[int] = None): return _screen().delay(delay)
def listen(xdummy: Any = None, ydummy: Any = None) -> None: return _screen().listen(xdummy, ydummy)
def onkey(fun: Optional[Callable[[], Any]], key: str) -> None: return _screen().onkey(fun, key)
def onkeypress(fun: Optional[Callable[[], Any]], key: str) -> None: return _screen().onkeypress(fun, key)
def onkeyrelease(fun: Optional[Callable[[], Any]], key: str) -> None: return _screen().onkeyrelease(fun, key)
def onclick(fun: Optional[Callable[[float, float], Any]], btn: int = 1, add: Optional[bool] = None) -> None: return _screen().onclick(fun, btn, add)
onscreenclick = onclick
def ontimer(fun: Callable[[], Any], t: int = 0) -> None: return _screen().ontimer(fun, t)
def textinput(title: str, prompt: str) -> Optional[str]: return _screen().textinput(title, prompt)
def numinput(title: str, prompt: str, default: Optional[float] = None, minval: Optional[float] = None, maxval: Optional[float] = None) -> Optional[float]: return _screen().numinput(title, prompt, default, minval, maxval)
def done() -> None: return _screen().done()
mainloop = done
def exitonclick() -> None: return _screen().exitonclick()
def bye() -> None: return _screen().bye()
def getcanvas() -> _CanvasProxy: return _screen().getcanvas()
def colormode(cmode: Optional[float] = None): return _screen().colormode(cmode)
def register_shape(name: str, shape: Any = None) -> None: return _screen().register_shape(name, shape)
addshape = register_shape
def mode(mode: Optional[str] = None): return _screen().mode(mode)
def save(path: Optional[str] = None) -> Optional[str]: return _screen().save(path)
