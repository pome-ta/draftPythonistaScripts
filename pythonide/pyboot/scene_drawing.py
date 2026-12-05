#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scene_drawing - Drawing functions for the scene module (Classic render loop).

在 Scene.draw() 内使用，与 Pythonista scene_drawing API 兼容。
底层调用 scene_draw_* C 函数，由 Swift SceneBridge 执行。

Performance: ellipse/rect calls are buffered and flushed in a single
FFI batch call (scene_draw_batch_ellipses/rects), reducing ctypes overhead
by ~90%+ for particle-heavy scenes.
"""

import ctypes
from typing import Optional, Tuple, Sequence
from scene import Size

__all__ = [
    'background', 'fill', 'no_fill', 'stroke', 'no_stroke', 'stroke_weight',
    'tint', 'no_tint', 'rect', 'ellipse', 'line', 'image', 'text',
    'translate', 'rotate', 'scale', 'push_matrix', 'pop_matrix',
    'blend_mode',       # NOT IMPLEMENTED — stub (no-op)
    'use_shader',       # NOT IMPLEMENTED — stub (no-op)
    'load_image',       # NOT IMPLEMENTED — stub (no-op)
    'load_image_file', 'load_pil_image',  # load_pil_image: stub (returns None)
    'render_text', 'unload_image',        # unload_image: stub (no-op)
    'image_quad',       # NOT IMPLEMENTED — stub (no-op)
    'triangle_strip',   # NOT IMPLEMENTED — stub (no-op)
]

_cached_lib = None

def _lib():
    global _cached_lib
    if _cached_lib is not None:
        return _cached_lib
    import scene as sc
    _cached_lib = sc._init_lib()
    return _cached_lib


# ==================== Batch buffer ====================

_ellipse_buf = []
_rect_buf = []
_cur_fill = (0.0, 0.0, 0.0, 1.0)
_has_transform = False
_transform_depth = 0


def _flush_ellipses():
    global _ellipse_buf
    buf = _ellipse_buf
    if not buf:
        return
    n = len(buf)
    arr = (ctypes.c_double * (n * 8))(*[v for item in buf for v in item])
    _lib().scene_draw_batch_ellipses(arr, n)
    _ellipse_buf = []


def _flush_rects():
    global _rect_buf
    buf = _rect_buf
    if not buf:
        return
    n = len(buf)
    arr = (ctypes.c_double * (n * 8))(*[v for item in buf for v in item])
    _lib().scene_draw_batch_rects(arr, n)
    _rect_buf = []


def _flush_all():
    _flush_ellipses()
    _flush_rects()


# ==================== 全局状态设置 ====================

def blend_mode(mode: int) -> None:
    raise NotImplementedError("blend_mode is not yet implemented")


def fill(r: float = 0, g: float = 0, b: float = 0, a: float = 1) -> None:
    global _cur_fill
    _cur_fill = (r, g, b, a)
    if _has_transform:
        _flush_all()
        _lib().scene_draw_fill(r, g, b, a)


def no_fill() -> None:
    global _cur_fill
    _cur_fill = (0.0, 0.0, 0.0, 0.0)
    if _has_transform:
        _flush_all()
        _lib().scene_draw_no_fill()


def no_stroke() -> None:
    _flush_all()
    _lib().scene_draw_no_stroke()


def no_tint() -> None:
    _flush_all()
    _lib().scene_draw_no_tint()


def stroke(r: float, g: float, b: float, a: float = 1) -> None:
    _flush_all()
    _lib().scene_draw_stroke(r, g, b, a)


def stroke_weight(line_width: float) -> None:
    _flush_all()
    _lib().scene_draw_stroke_weight(line_width)


def use_shader(shader) -> None:
    raise NotImplementedError("use_shader is not yet implemented")


# ==================== 绘制 ====================

def background(r: float = 0, g: float = 0, b: float = 0) -> None:
    _flush_all()
    _lib().scene_draw_background(r, g, b)


def rect(x: float = 0, y: float = 0, w: float = 0, h: float = 0, corner_radius: float = 0) -> None:
    if _has_transform or corner_radius > 0:
        _flush_all()
        lib = _lib()
        lib.scene_draw_fill(*_cur_fill)
        lib.scene_draw_rect(x, y, w, h, corner_radius)
        return
    _flush_ellipses()
    r, g, b, a = _cur_fill
    _rect_buf.append((r, g, b, a, x, y, w, h))
    if len(_rect_buf) >= 128:
        _flush_rects()


def ellipse(x: float = 0, y: float = 0, w: float = 0, h: float = 0) -> None:
    if _has_transform:
        _flush_all()
        lib = _lib()
        lib.scene_draw_fill(*_cur_fill)
        lib.scene_draw_ellipse(x, y, w, h)
        return
    _flush_rects()
    r, g, b, a = _cur_fill
    _ellipse_buf.append((r, g, b, a, x, y, w, h))
    if len(_ellipse_buf) >= 128:
        _flush_ellipses()


def line(x1: float, y1: float, x2: float, y2: float) -> None:
    _flush_all()
    _lib().scene_draw_line(x1, y1, x2, y2)


def image(
    name: str,
    x: float = 0,
    y: float = 0,
    w: float = 0,
    h: float = 0,
    from_x: Optional[float] = None,
    from_y: Optional[float] = None,
    from_w: Optional[float] = None,
    from_h: Optional[float] = None,
) -> None:
    _flush_all()
    lib = _lib()
    name_b = name.encode('utf-8') if name else b''
    fx = from_x if from_x is not None else -1
    fy = from_y if from_y is not None else -1
    fw = from_w if from_w is not None else -1
    fh = from_h if from_h is not None else -1
    lib.scene_draw_image(name_b, x, y, w, h, fx, fy, fw, fh)


def image_quad(
    name: str,
    x1: float, y1: float, x2: float, y2: float, x3: float, y3: float, x4: float, y4: float,
    from_x1: Optional[float] = None, from_y1: Optional[float] = None,
    from_x2: Optional[float] = None, from_y2: Optional[float] = None,
    from_x3: Optional[float] = None, from_y3: Optional[float] = None,
    from_x4: Optional[float] = None, from_y4: Optional[float] = None,
) -> None:
    raise NotImplementedError("image_quad is not yet implemented")


def text(
    txt: str,
    font_name: str = 'Helvetica',
    font_size: float = 16.0,
    x: float = 0.0,
    y: float = 0.0,
    alignment: int = 5,
) -> None:
    _flush_all()
    lib = _lib()
    txt_b = txt.encode('utf-8') if txt else b''
    fn_b = font_name.encode('utf-8') if font_name else b'Helvetica'
    lib.scene_draw_text(txt_b, fn_b, font_size, x, y, alignment)


def tint(r: float = 1, g: float = 1, b: float = 1, a: float = 1) -> None:
    _flush_all()
    _lib().scene_draw_tint(r, g, b, a)


def triangle_strip(
    points: Sequence[Tuple[float, float]],
    tex_coords: Optional[Sequence[Tuple[float, float]]] = None,
    image_name: Optional[str] = None,
) -> None:
    raise NotImplementedError("triangle_strip is not yet implemented")


# ==================== 坐标变换 ====================

def translate(x: float, y: float) -> None:
    global _has_transform
    _flush_all()
    _has_transform = True
    _lib().scene_draw_translate(x, y)


def rotate(deg: float) -> None:
    global _has_transform
    _flush_all()
    _has_transform = True
    _lib().scene_draw_rotate(deg)


def scale(x: float, y: float) -> None:
    global _has_transform
    _flush_all()
    _has_transform = True
    _lib().scene_draw_scale(x, y)


def push_matrix() -> None:
    global _has_transform, _transform_depth
    _flush_all()
    _has_transform = True
    _transform_depth += 1
    _lib().scene_draw_push_matrix()


def pop_matrix() -> None:
    global _has_transform, _transform_depth
    _flush_all()
    _transform_depth -= 1
    if _transform_depth <= 0:
        _transform_depth = 0
        _has_transform = False
    _lib().scene_draw_pop_matrix()


# ==================== 图像加载 ====================

def load_image(image_name: str) -> None:
    raise NotImplementedError("load_image is not yet implemented")


def load_image_file(image_path: str) -> Optional[str]:
    _flush_all()
    lib = _lib()
    if not hasattr(lib, 'scene_draw_load_image_file') or lib.scene_draw_load_image_file is None:
        return None
    lib.scene_draw_load_image_file.restype = ctypes.c_void_p
    lib.scene_draw_load_image_file.argtypes = [ctypes.c_char_p]
    ptr = lib.scene_draw_load_image_file(image_path.encode('utf-8'))
    if ptr is None:
        return None
    import scene as _scene
    return _scene._decode_and_free_id(ptr)


def load_pil_image(pil_image) -> Optional[str]:
    return None


def render_text(
    txt: str,
    font_name: str = 'Helvetica',
    font_size: float = 16.0,
) -> Tuple[Optional[str], Size]:
    _flush_all()
    lib = _lib()
    if not hasattr(lib, 'scene_draw_render_text') or lib.scene_draw_render_text is None:
        return (None, Size(0, 0))
    lib.scene_draw_render_text.restype = ctypes.c_void_p
    lib.scene_draw_render_text.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double,
        ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
    ]
    w, h = ctypes.c_double(), ctypes.c_double()
    ptr = lib.scene_draw_render_text(
        txt.encode('utf-8'), font_name.encode('utf-8'), font_size,
        ctypes.byref(w), ctypes.byref(h),
    )
    if ptr is None:
        return (None, Size(0, 0))
    import scene as _scene
    name = _scene._decode_and_free_id(ptr)
    return (name, Size(w.value, h.value))


def unload_image(image_name: str) -> None:
    raise NotImplementedError("unload_image is not yet implemented")


# ==================== Frame lifecycle ====================

def _begin_frame():
    """Called at start of draw() to reset per-frame state."""
    global _cur_fill, _has_transform, _transform_depth, _ellipse_buf, _rect_buf
    _cur_fill = (0.0, 0.0, 0.0, 1.0)
    _has_transform = False
    _transform_depth = 0
    _ellipse_buf = []
    _rect_buf = []


def _end_frame():
    """Called at end of draw() to flush remaining buffered commands."""
    _flush_all()
