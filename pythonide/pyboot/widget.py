"""
widget — Python IDE 小组件模块

推荐使用 Widget 基础控件生成原生 WidgetKit 小组件。
默认写法是手动组合文本、形状、图表、容器、Canvas 和交互控件；
框架只负责把这些基础节点编译成 WidgetKit/SwiftUI 渲染，不提供业务模板。

手写布局示例：
    from widget import Widget

    prices = [8.45, 8.48, 8.51, 8.49, 8.55, 8.62, 8.71]

    w = Widget(style="clean")
    w.text("上海油价", size=18, weight="semibold")
    w.text("92# 汽油", size=12, color="secondary")
    w.value("8.71", unit="元/升").monospaced()
    w.line_chart(prices, color="green", height=60)

    w.render()

常用基础积木：
    text / rich_text / value / image / icon / shape / rect / circle / path
    button / toggle / link / row / column / layer / grid / canvas / spacer / divider
    line_chart / bar_chart / ring_chart / progress

颜色支持：
    Widget 的 color/background 可传单色字符串、(浅色, 深色) 元组，
    或 widget.color.fixed/adaptive/role 结构化颜色

背景色选项：
    w = Widget(style="clean")
    w = Widget(background="system")
    w = Widget(background=("#FFF", "#111"))
    w = Widget(background=widget.color.adaptive("#FFF", "#111"))
    w = Widget(background={"gradient": ["#FF6B6B", "#4ECDC4"]})

尺寸常量：
    SMALL / MEDIUM / LARGE
    CIRCULAR / RECTANGULAR / INLINE

图片支持：
    from widget import save_image
    save_image("/path/to/file.png", "my_pic")
    w.image("my_pic", width=60, height=60, corner_radius=8)
    w.image("https://example.com/photo.jpg", content_mode="fill")
    w.background_image("https://example.com/background.jpg", dim=0.25, scrim="bottom")

公开入口：只主推 Widget() 手写组合写法，交互状态通过 widget.state 的
StateRef 方法生成。封装模板入口不会进入公开 API。

节点预算：Python 只做非阻断诊断和防崩保护；最终适配、截断、缩放和
family adaptive overflow 由 SwiftUI renderer 负责。
"""

import base64 as _b64
import json as _json
import os as _os
import time as _time

from widget_document import WidgetDocument as _WidgetDocument
from widget_document import WidgetNode as _WidgetNode
from widget_document import create_widget_node as _create_widget_node
from widget_lowering import SEMANTIC_IR_MAX_NODES as _SEMANTIC_IR_MAX_NODES
from widget_lowering import WidgetSemanticLowerer as _WidgetSemanticLowerer
from widget_validation import validate_semantic_document as _validate_semantic_document

__all__ = [
    'SMALL', 'MEDIUM', 'LARGE',
    'CIRCULAR', 'RECTANGULAR', 'INLINE',
    'Widget', 'save_image',
    'preview', 'reload_user_widgets', 'reload_test_widgets',
    'family_value', 'context', 'entry', 'history', 'cache_json',
    'state', 'action', 'intent', 'color',
    'schema', 'agent_schema', 'validate_layout',
    'family', 'param', 'storage',
]

_MAX_NODES = 50
_MAX_ASSET_COUNT = 25
_MAX_COMMAND_COUNT = 25
_WIDGET_PRIMARY_ENTRYPOINT = "Widget"
_WIDGET_PARAM_BINDING_ATTR = "_pythonide_widget_param_binding"


def _widget_param_binding(value):
    binding = getattr(value, _WIDGET_PARAM_BINDING_ATTR, None)
    return dict(binding) if isinstance(binding, dict) else None


def _widget_bind_param_value(value, binding):
    if not binding:
        return value
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return _WidgetParamInt(value, binding)
    if isinstance(value, float):
        return _WidgetParamFloat(value, binding)
    return _WidgetParamString(str(value), binding)


def _widget_rebind_param_value(source, value):
    return _widget_bind_param_value(value, _widget_param_binding(source))


def _widget_rebind_param_float(source, value):
    return _widget_rebind_param_value(source, float(value))


def _widget_rebind_param_number(source, value=None):
    value = source if value is None else value
    try:
        return _widget_rebind_param_float(source, value)
    except (TypeError, ValueError):
        return _widget_rebind_param_value(source, value)


def _widget_rebind_param_string(source, value):
    return _widget_rebind_param_value(source, str(value))


def _widget_derived_param_binding(source):
    binding = _widget_param_binding(source)
    if not binding:
        return None
    derived = dict(binding)
    derived["derived"] = True
    return derived


def _widget_rebind_param_clamped_float(source, value, *, minimum=None, maximum=None):
    number = float(value)
    if minimum is not None:
        number = max(float(minimum), number)
    if maximum is not None:
        number = min(float(maximum), number)
    return _widget_rebind_param_float(source, number)


def _widget_param_float(value, default=0.0, *, minimum=None, maximum=None):
    return _widget_rebind_param_clamped_float(
        value,
        _widget_float(value, default),
        minimum=minimum,
        maximum=maximum,
    )


def _widget_param_opacity(value, *, default=None):
    resolved = _widget_opacity(value, default=default)
    if resolved is None:
        return None
    return _widget_rebind_param_float(value, resolved)


def _widget_bound_numeric_result(source, result):
    return _widget_bind_param_value(result, _widget_derived_param_binding(source))


def _widget_binary_numeric_result(source, other, operation):
    try:
        result = operation(float(source), float(other))
    except (TypeError, ValueError):
        return NotImplemented
    return _widget_bound_numeric_result(source, result)


def _widget_unary_numeric_result(source, operation):
    return _widget_bound_numeric_result(source, operation(float(source)))


class _WidgetParamString(str):
    def __new__(cls, value, binding):
        obj = str.__new__(cls, str(value))
        setattr(obj, _WIDGET_PARAM_BINDING_ATTR, dict(binding))
        return obj


class _WidgetParamInt(int):
    def __new__(cls, value, binding):
        obj = int.__new__(cls, int(value))
        setattr(obj, _WIDGET_PARAM_BINDING_ATTR, dict(binding))
        return obj

    def __add__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs + rhs)

    def __radd__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs + lhs)

    def __sub__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs - rhs)

    def __rsub__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs - lhs)

    def __mul__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs * rhs)

    def __rmul__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs * lhs)

    def __truediv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs / rhs)

    def __rtruediv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs / lhs)

    def __floordiv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs // rhs)

    def __rfloordiv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs // lhs)

    def __neg__(self):
        return _widget_unary_numeric_result(self, lambda value: -value)

    def __pos__(self):
        return _widget_unary_numeric_result(self, lambda value: +value)

    def __abs__(self):
        return _widget_unary_numeric_result(self, abs)


class _WidgetParamFloat(float):
    def __new__(cls, value, binding):
        obj = float.__new__(cls, float(value))
        setattr(obj, _WIDGET_PARAM_BINDING_ATTR, dict(binding))
        return obj

    def __add__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs + rhs)

    def __radd__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs + lhs)

    def __sub__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs - rhs)

    def __rsub__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs - lhs)

    def __mul__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs * rhs)

    def __rmul__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs * lhs)

    def __truediv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs / rhs)

    def __rtruediv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs / lhs)

    def __floordiv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: lhs // rhs)

    def __rfloordiv__(self, other):
        return _widget_binary_numeric_result(self, other, lambda lhs, rhs: rhs // lhs)

    def __neg__(self):
        return _widget_unary_numeric_result(self, lambda value: -value)

    def __pos__(self):
        return _widget_unary_numeric_result(self, lambda value: +value)

    def __abs__(self):
        return _widget_unary_numeric_result(self, abs)


def _is_widget_node_mapping(value):
    return isinstance(value, (dict, _WidgetNode))


def _widget_node(node_type, **fields):
    children = fields.pop("children", None)
    overlay_children = fields.pop("overlayChildren", None)
    mask_children = fields.pop("maskChildren", None)
    return _create_widget_node(
        node_type,
        fields=fields,
        children=children,
        overlay_children=overlay_children,
        mask_children=mask_children,
    )

# Older widget scripts often use os.statvfs("/") to show device storage. On
# iOS this can fail under the app sandbox, so fall back to the widget storage
# directory only when the root stat call is rejected.
_ORIGINAL_STATVFS = getattr(_os, "statvfs", None)


def _widget_statvfs_fallback_path():
    for key in ("WIDGET_STORAGE_DIR", "HOME"):
        value = _os.environ.get(key)
        if value:
            return value
    try:
        return _os.getcwd()
    except Exception:
        return None


if callable(_ORIGINAL_STATVFS) and not getattr(_ORIGINAL_STATVFS, "_pythonide_widget_safe", False):
    def _widget_safe_statvfs(path):
        try:
            return _ORIGINAL_STATVFS(path)
        except (OSError, PermissionError):
            try:
                requested = _os.fspath(path)
            except TypeError:
                raise
            if requested in ("/", b"/"):
                fallback = _widget_statvfs_fallback_path()
                if fallback:
                    return _ORIGINAL_STATVFS(fallback)
            raise

    _widget_safe_statvfs._pythonide_widget_safe = True
    _os.statvfs = _widget_safe_statvfs

# Widget family constants (match iOS WidgetFamily)
SMALL = "small"
MEDIUM = "medium"
LARGE = "large"

# Lock screen / StandBy widget families
CIRCULAR = "circular"
RECTANGULAR = "rectangular"
INLINE = "inline"

# Current widget family — read dynamically from env so that the value
# stays correct across multiple runs inside the same interpreter process.
def __getattr__(name):
    if name == "family":
        return _os.environ.get("WIDGET_FAMILY", MEDIUM)
    raise AttributeError(f"module 'widget' has no attribute {name}")


def family_value(default=None, **values):
    """Return the value matching the current widget family.

    Example:
        size = family_value(14, small=12, medium=16, large=20)
    """
    current = _os.environ.get("WIDGET_FAMILY", MEDIUM)
    aliases = {
        SMALL: ("small", "system_small"),
        MEDIUM: ("medium", "system_medium"),
        LARGE: ("large", "system_large"),
        CIRCULAR: ("circular", "accessory_circular"),
        RECTANGULAR: ("rectangular", "accessory_rectangular"),
        INLINE: ("inline", "accessory_inline"),
    }
    for key in aliases.get(current, (current,)):
        if key in values:
            return values[key]
    return default


def _storage_available():
    return bool(_os.environ.get("WIDGET_STORAGE_DIR"))


def _storage_get_safe(key, default=None):
    try:
        return storage.get(key, default)
    except Exception:
        return default


def _storage_set_safe(key, value):
    try:
        storage.set(key, value)
        return True
    except Exception:
        return False


def _history_bucket_id(bucket, now=None):
    if bucket in (None, "", "none", False):
        return None
    ts = _time.time() if now is None else float(now)
    if bucket in ("day", "daily"):
        return _time.strftime("%Y-%m-%d", _time.localtime(ts))
    if bucket in ("hour", "hourly"):
        return _time.strftime("%Y-%m-%dT%H", _time.localtime(ts))
    if bucket in ("minute", "minutely"):
        return _time.strftime("%Y-%m-%dT%H:%M", _time.localtime(ts))
    return str(bucket)


def history(key, value=None, limit=7, *, bucket="day", default=None):
    """Store and return recent values for a widget metric.

    ``bucket="day"`` means repeated refreshes on the same day update the last
    point instead of filling the chart with duplicates.
    """
    storage_key = "__widget_history_" + str(key)
    raw = _storage_get_safe(storage_key, [])
    if not isinstance(raw, list):
        raw = []

    entries = []
    for item in raw:
        if isinstance(item, dict) and "value" in item:
            entries.append({"bucket": item.get("bucket"), "value": item.get("value")})
        else:
            entries.append({"bucket": None, "value": item})

    if value is not None:
        entry = {"bucket": _history_bucket_id(bucket), "value": value}
        if entry["bucket"] is not None and entries and entries[-1].get("bucket") == entry["bucket"]:
            entries[-1] = entry
        else:
            entries.append(entry)
        max_items = max(1, int(limit or 1))
        entries = entries[-max_items:]
        _storage_set_safe(storage_key, entries)

    values = [item.get("value") for item in entries]
    if not values and default is not None:
        return list(default) if isinstance(default, (list, tuple)) else default
    return values


def _cache_key_for_url(url, params=None, key=None):
    if key:
        return "__widget_cache_json_" + str(key)
    try:
        import hashlib as _hashlib
        raw = str(url)
        if params:
            raw += "?" + _json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return "__widget_cache_json_" + _hashlib.sha1(raw.encode("utf-8")).hexdigest()
    except Exception:
        return "__widget_cache_json_" + str(url).replace("/", "_").replace("\\", "_")


def cache_json(url, *, ttl=3600, default=None, params=None, headers=None, key=None, timeout=8):
    """Fetch JSON with local widget storage cache and stale fallback."""
    cache_key = _cache_key_for_url(url, params=params, key=key)
    cached = _storage_get_safe(cache_key, None)
    now = _time.time()
    if isinstance(cached, dict) and "value" in cached:
        fetched_at = float(cached.get("time") or 0)
        if ttl is not None and now - fetched_at <= float(ttl):
            return cached.get("value")

    try:
        import urllib.parse as _urlparse
        import urllib.request as _urlrequest

        request_url = str(url)
        if params:
            query = _urlparse.urlencode(params)
            separator = "&" if "?" in request_url else "?"
            request_url += separator + query
        request = _urlrequest.Request(
            request_url,
            headers=dict(headers or {"User-Agent": "PythonIDE-Widget/1.0"}),
        )
        with _urlrequest.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", errors="ignore")
        value = _json.loads(text)
        _storage_set_safe(cache_key, {"time": now, "value": value})
        return value
    except Exception:
        if isinstance(cached, dict) and "value" in cached:
            return cached.get("value")
        return default


_MAX_IMAGE_BYTES = 512 * 1024  # 512 KB per image
_MAX_REMOTE_IMAGE_BYTES = 8 * 1024 * 1024
_V2_MARKER = "__PYTHONIDE_WIDGET_V2__"
_V3_MARKER = "__PYTHONIDE_WIDGET_V3__"
_WIDGET_ENVELOPE_MARKER = _V3_MARKER

_PENDING_ASSETS = []
_PENDING_COMMANDS = []
_PENDING_TIMELINE = None
_PENDING_PARAMETERS = []
_PREVIEW_FAMILY = None
_FAMILY_CONSTANTS = {SMALL, MEDIUM, LARGE, CIRCULAR, RECTANGULAR, INLINE}
_WIDGET_API_SCHEMA_FILENAME = "widget_api_schema.json"
_WIDGET_API_SCHEMA_CACHE = None


_WIDGET_SCHEMA_VERSION = 1
_WIDGET_MODIFIER_SCHEMA = {
    "shadow": ["color", "radius", "x", "y"],
    "background": ["value"],
    "overlay": ["color", "opacity"],
    "overlay_view": ["align"],
    "clip": ["kind", "corner_radius"],
    "mask": ["kind", "corner_radius"],
    "mask_view": ["align"],
    "link": ["url"],
    "accessibility": ["label", "value", "hint", "hidden"],
    "place": ["x", "y", "unit"],
    "capsule": ["tone", "padding"],
    "soft_background": ["tone", "corner_radius", "padding"],
    "slot": ["value"],
    "frame": ["width", "height", "minWidth", "maxWidth", "minHeight", "maxHeight", "alignment"],
    "font": ["value", "size", "weight", "**sizes"],
    "font_style": ["style"],
    "font_weight": ["weight"],
    "font_width": ["width"],
    "monospaced": ["enabled"],
    "compressed": ["enabled"],
    "color": ["value"],
    "tone": ["value"],
    "height": ["value", "small", "medium", "large", "rectangular", "circular", "inline"],
    "width": ["value", "small", "medium", "large", "rectangular", "circular", "inline"],
    "padding": ["value", "horizontal", "vertical", "top", "leading", "bottom", "trailing"],
    "align": ["value"],
    "corner_radius": ["value"],
    "opacity": ["value"],
    "line_limit": ["value"],
    "min_scale": ["value"],
    "offset": ["x", "y"],
    "layout_priority": ["value"],
    "fixed_size": ["horizontal", "vertical"],
    "guide_lines": ["count", "color"],
    "grid": ["count", "color"],
    "points": ["enabled"],
    "fill": ["enabled"],
    "line_width": ["value"],
    "track_color": ["value"],
    "baseline": ["value", "color"],
    "threshold": ["value", "color"],
    "labels": ["start", "end", "color"],
    "bar_spacing": ["value"],
    "segment_colors": ["colors"],
    "hide": ["*families"],
    "show": ["*families"],
}
_WIDGET_FAMILY_BUDGETS = {
    SMALL: {
        "maxNodes": 20,
        "maxTextNodes": 6,
        "maxDepth": 4,
        "maxTextSize": 34,
        "maxTextLength": 28,
        "maxOffset": 18,
        "maxGridColumns": 2,
        "contentWidth": 158,
        "contentHeight": 158,
        "maxHStackChildren": 4,
        "avoidNodes": [],
    },
    MEDIUM: {
        "maxNodes": 28,
        "maxTextNodes": 10,
        "maxDepth": 5,
        "maxTextSize": 38,
        "maxTextLength": 42,
        "maxOffset": 26,
        "maxGridColumns": 4,
        "contentWidth": 338,
        "contentHeight": 158,
        "maxHStackChildren": 6,
        "avoidNodes": [],
    },
    LARGE: {
        "maxNodes": 40,
        "maxTextNodes": 16,
        "maxDepth": 6,
        "maxTextSize": 42,
        "maxTextLength": 56,
        "maxOffset": 32,
        "maxGridColumns": 4,
        "contentWidth": 338,
        "contentHeight": 354,
        "maxHStackChildren": 7,
        "avoidNodes": [],
    },
    CIRCULAR: {
        "maxNodes": 8,
        "maxTextNodes": 2,
        "maxDepth": 3,
        "maxTextSize": 16,
        "maxTextLength": 10,
        "maxOffset": 6,
        "maxGridColumns": 1,
        "contentWidth": 64,
        "contentHeight": 64,
        "maxHStackChildren": 2,
        "avoidNodes": ["card", "image", "divider", "sparkline", "lineChart", "barChart"],
    },
    RECTANGULAR: {
        "maxNodes": 14,
        "maxTextNodes": 4,
        "maxDepth": 4,
        "maxTextSize": 18,
        "maxTextLength": 18,
        "maxOffset": 8,
        "maxGridColumns": 2,
        "contentWidth": 160,
        "contentHeight": 56,
        "maxHStackChildren": 4,
        "avoidNodes": ["card", "image", "barChart"],
    },
    INLINE: {
        "maxNodes": 4,
        "maxTextNodes": 2,
        "maxDepth": 2,
        "maxTextSize": 14,
        "maxTextLength": 16,
        "maxOffset": 4,
        "maxGridColumns": 1,
        "contentWidth": 220,
        "contentHeight": 22,
        "maxHStackChildren": 2,
        "avoidNodes": ["card", "image", "divider", "progress", "gauge", "ringChart", "sparkline", "lineChart", "barChart", "vstack", "zstack", "grid"],
    },
}
_WIDGET_DEFAULT_CONTENT_PADDING = {
    SMALL: 12,
    MEDIUM: 14,
    LARGE: 16,
    CIRCULAR: 4,
    RECTANGULAR: 6,
    INLINE: 0,
}


def _reset_v2_context():
    """Reset per-build transient state.

    Widget Studio builds multiple families in the same embedded interpreter, so
    module globals must be cleared before and after each native build pass.
    """
    global _PREVIEW_FAMILY, _WIDGET_ASSET_COUNTER, _PENDING_TIMELINE
    _PENDING_ASSETS.clear()
    _PENDING_COMMANDS.clear()
    _PENDING_PARAMETERS.clear()
    _PENDING_TIMELINE = None
    _PREVIEW_FAMILY = None
    _WIDGET_ASSET_COUNTER = 0


def _fallback_widget_api_schema():
    value = {
        "schema": "pythonide.widget.api.v1",
        "version": _WIDGET_SCHEMA_VERSION,
        "module": "widget",
        "status": "public",
        "publicApiMode": "state_ref_first_single_widget",
        "preferredEntrypoint": _WIDGET_PRIMARY_ENTRYPOINT,
        "families": [SMALL, MEDIUM, LARGE, CIRCULAR, RECTANGULAR, INLINE],
        "defaultAgentFamilies": [SMALL, MEDIUM, LARGE],
        "accessoryFamilies": [CIRCULAR, RECTANGULAR, INLINE],
        "modifiers": _WIDGET_MODIFIER_SCHEMA,
        "familyBudgets": _WIDGET_FAMILY_BUDGETS,
    }
    return _json.loads(_json.dumps(value, ensure_ascii=False))


def _augment_widget_api_schema(value):
    """Overlay V3 runtime additions without requiring older schema files to know them."""
    if not isinstance(value, dict):
        return value
    value = dict(value)
    module_api = value.setdefault("moduleApi", {})
    value["publicApiMode"] = "widget_v3_only"
    value["preferredEntrypoint"] = _WIDGET_PRIMARY_ENTRYPOINT
    value.setdefault("defaultAgentFamilies", [SMALL, MEDIUM, LARGE])
    value.setdefault("accessoryFamilies", [CIRCULAR, RECTANGULAR, INLINE])
    runtime_values = module_api.setdefault("runtimeValues", {})
    runtime_values.setdefault("color", {
        "type": "WidgetColorProxy",
        "public": True,
        "agentRecommended": True,
        "description": "Structured V3 colors: color.fixed(value), color.adaptive(light, dark), color.role(name).",
    })
    runtime_values.setdefault("state", {
        "type": "_WidgetStateProxy",
        "public": True,
        "agentRecommended": True,
        "description": "StateRef factory. Use widget.state.int/bool/str/list and pass generated actions to button/toggle.",
    })
    runtime_values.setdefault("action", {
        "type": "WidgetActionProxy",
        "public": True,
        "agentRecommended": True,
        "description": "Native widget AppIntent action helpers for safe state updates, refresh, and app/deep-link actions.",
    })
    runtime_values.setdefault("context", {
        "type": "WidgetContext",
        "public": True,
        "agentRecommended": True,
        "description": "Current WidgetKit family and canvas size context.",
    })
    runtime_values.setdefault("entry", {
        "type": "WidgetTimelineEntryProxy",
        "public": True,
        "agentRecommended": True,
        "description": "Current WidgetKit timeline entry fields, used for native data-update animations.",
    })
    runtime_values.setdefault("param", {
        "type": "object",
        "public": True,
        "agentRecommended": True,
        "description": "Studio-editable widget parameter declarations.",
    })
    functions = module_api.setdefault("functions", {})
    functions.setdefault("intent", {
        "public": True,
        "agentHidden": True,
        "agentRecommended": False,
        "description": "Create a typed Widget V3 AppIntent action descriptor.",
        "returns": "WidgetIntentSpec",
    })
    functions.pop("state", None)
    functions.pop("param", None)
    classes = value.setdefault("classes", {})
    widget_methods = classes.setdefault("Widget", {}).setdefault("methods", {})
    widget_methods["progress"] = {
        "description": "Add a low-level progress bar. Compose labels, icons, and layout manually with text(), row(), column(), and grid().",
        "returns": "_WidgetNodeHandle",
        "parameters": [
            {"name": "value", "type": "float", "required": True},
            {"name": "total", "type": "float", "default": 1.0},
            {"name": "color", "type": "ColorLike|null", "default": None},
            {"name": "height", "type": "float|null", "default": None},
            {"name": "track_color", "type": "ColorLike|null", "default": None},
        ],
    }
    widget_methods.setdefault("countdown", {
        "description": "Add a dynamic countdown/timer block.",
        "parameters": [
            {"name": "title", "default": "Countdown"},
            {"name": "target", "default": None},
            {"name": "subtitle", "default": None},
            {"name": "icon", "default": None},
            {"name": "tone", "default": None},
            {"name": "accent", "default": None},
        ],
    })
    widget_methods.setdefault("timeline", {
        "description": "Set this widget's timeline refresh policy.",
        "parameters": [{"name": "entries"}, {"name": "update", "default": "after"}, {"name": "after"}, {"name": "interval"}],
    })
    for method_name, description in {
        "container_background": "Set native WidgetKit container background content.",
        "content_margins": "Control WidgetKit content margins; pass False for edge-to-edge layouts.",
        "transparent_background": "Request a clear widget background when the host appearance allows it.",
        "context": "Current WidgetKit family and point size for exact layouts.",
        "when": "Create a container visible only for selected WidgetKit families.",
        "unless": "Create a container hidden for selected WidgetKit families.",
        "rect": "Draw a rectangle shape alias.",
    }.items():
        widget_methods.setdefault(method_name, {"description": description})
    agent_policy = value.setdefault("agentPolicy", {})
    if isinstance(agent_policy, dict):
        agent_policy["manualLayoutRule"] = (
            "Generate only APIs listed in this final V3 schema projection. Use semantic "
            "primitives such as title(), caption(), value(), change(), badge(), symbol(), "
            "line(), bar(), ring(), progress(), and list() first. Use row(), column(), "
            "section(), layer(), surface(), grid(), region(), family_value(), when(), "
            "unless(), and hide() only for an intentional custom arrangement."
        )
        agent_policy["containerUsageRule"] = (
            "APIs returning _ContainerContext such as row(), column(), grid(), layer(), "
            "section(), surface(), region(), when(), unless(), and list() are Python "
            "context managers. Add children inside `with w.row(...):`; never pass child "
            "nodes as positional arguments."
        )
        advanced = agent_policy.get("advanced")
        if isinstance(advanced, list):
            agent_policy["advanced"] = [
                name for name in advanced
                if name not in {"hstack", "vstack", "zstack", "card", "part"}
            ]
    return value


def _load_widget_api_schema():
    global _WIDGET_API_SCHEMA_CACHE
    if _WIDGET_API_SCHEMA_CACHE is not None:
        return _augment_widget_api_schema(_json.loads(_json.dumps(_WIDGET_API_SCHEMA_CACHE, ensure_ascii=False)))

    candidates = []
    module_dir = _os.path.dirname(__file__) if "__file__" in globals() else ""
    if module_dir:
        candidates.append(_os.path.join(module_dir, _WIDGET_API_SCHEMA_FILENAME))
    try:
        candidates.append(_os.path.join(_os.getcwd(), "pyboot", _WIDGET_API_SCHEMA_FILENAME))
    except Exception:
        pass

    for path in candidates:
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = _json.load(f)
            if isinstance(loaded, dict) and loaded.get("schema") == "pythonide.widget.api.v1":
                _WIDGET_API_SCHEMA_CACHE = loaded
                return _augment_widget_api_schema(_json.loads(_json.dumps(loaded, ensure_ascii=False)))
        except Exception:
            continue

    _WIDGET_API_SCHEMA_CACHE = _fallback_widget_api_schema()
    return _augment_widget_api_schema(_json.loads(_json.dumps(_WIDGET_API_SCHEMA_CACHE, ensure_ascii=False)))


def schema():
    """Return the canonical machine-readable Widget API schema."""
    return _load_widget_api_schema()


_WIDGET_AGENT_DEFAULT_MODIFIERS = [
    "font", "font_style", "font_weight", "font_width", "monospaced",
    "compressed", "color", "tone", "height", "width", "align",
    "corner_radius", "shadow", "opacity", "line_limit", "min_scale",
    "guide_lines", "points", "fill", "line_width", "track_color",
    "bar_spacing", "segment_colors", "baseline", "threshold", "labels",
    "layout_priority", "importance", "preserve", "overflow", "hide",
]

_WIDGET_AGENT_ADVANCED_MODIFIERS = [
    "padding", "background", "link", "accessibility", "clip", "mask", "overlay",
    "overlay_view", "mask_view", "frame", "place",
]


_WIDGET_AGENT_HIDDEN_PARAMETERS = {"frame"}


def _widget_agent_public_copy(value):
    copied = _json.loads(_json.dumps(value, ensure_ascii=False))
    if isinstance(copied, dict):
        for key in ("node", "agentHidden"):
            copied.pop(key, None)
        parameters = copied.get("parameters")
        if isinstance(parameters, list):
            copied["parameters"] = [
                param
                for param in parameters
                if isinstance(param, dict)
                and not param.get("agentHidden")
                and param.get("status") != "internal"
                and param.get("name") not in _WIDGET_AGENT_HIDDEN_PARAMETERS
            ]
    return copied


def _widget_agent_visible_spec(spec, *, require_recommended=False, recommended_default=True):
    if not isinstance(spec, dict):
        return False
    status = spec.get("status")
    if spec.get("agentHidden") or status in {"internal", "compatibility"}:
        return False
    if require_recommended and not bool(spec.get("agentRecommended", recommended_default)):
        return False
    return True


def _widget_agent_filter_mapping(mapping, *, require_recommended=False, recommended_default=True, agent_public=False):
    if not isinstance(mapping, dict):
        return {}
    result = {}
    for name, spec in mapping.items():
        if not _widget_agent_visible_spec(
            spec,
            require_recommended=require_recommended,
            recommended_default=recommended_default,
        ):
            continue
        result[name] = (
            _widget_agent_public_copy(spec)
            if agent_public
            else _json.loads(_json.dumps(spec, ensure_ascii=False))
        )
    return result


def _widget_agent_filter_modifiers(modifiers, hidden_names):
    if not isinstance(modifiers, dict):
        return {}
    result = {}
    for name, spec in modifiers.items():
        if name in hidden_names:
            continue
        result[name] = _json.loads(_json.dumps(spec, ensure_ascii=False))
    return result


def _build_widget_agent_schema(full_schema):
    module_api = full_schema.get("moduleApi", {}) if isinstance(full_schema, dict) else {}
    classes = full_schema.get("classes", {}) if isinstance(full_schema, dict) else {}
    widget_class = classes.get("Widget", {}) if isinstance(classes, dict) else {}
    agent_policy = full_schema.get("agentPolicy", {}) if isinstance(full_schema, dict) else {}
    hidden_names = set(agent_policy.get("notForAgentGeneration", [])) if isinstance(agent_policy, dict) else set()
    agent_methods = _widget_agent_filter_mapping(
        widget_class.get("methods", {}),
        require_recommended=True,
        recommended_default=True,
        agent_public=True,
    )
    agent_modifiers = _widget_agent_filter_modifiers(
        full_schema.get("modifiers", {}) if isinstance(full_schema, dict) else {},
        hidden_names,
    )
    agent_widget = {
        "public": True,
        "agentRecommended": True,
        "constructor": _widget_agent_public_copy(widget_class.get("constructor", {})),
        "methods": agent_methods,
    }
    resolved_agent_policy = dict(agent_policy) if isinstance(agent_policy, dict) else {}
    resolved_agent_policy.setdefault(
        "chartGuideRule",
        "Line and bar charts default to no dashed guide lines. Add guides only when the request or data interpretation needs them.",
    )
    resolved_agent_policy.setdefault(
        "doNotExpose",
        ["Any module function, Widget method, or modifier absent from this schema projection."],
    )
    resolved_agent_policy.setdefault(
        "finalAnswerRule",
        "Only claim visual effects, family support, appearance behavior, and interactions present in the final code or validation evidence.",
    )
    return {
        "schema": "pythonide.widget.agent_api.v1",
        "version": full_schema.get("version", _WIDGET_SCHEMA_VERSION) if isinstance(full_schema, dict) else _WIDGET_SCHEMA_VERSION,
        "module": "widget",
        "status": "agent_public",
        "description": "Agent-visible Widget API projection. It contains only the V3 Widget() public surface.",
        "publicApiMode": "state_ref_first_single_widget",
        "preferredEntrypoint": _WIDGET_PRIMARY_ENTRYPOINT,
        "families": list(full_schema.get("families", [SMALL, MEDIUM, LARGE, CIRCULAR, RECTANGULAR, INLINE])) if isinstance(full_schema, dict) else [SMALL, MEDIUM, LARGE, CIRCULAR, RECTANGULAR, INLINE],
        "defaultAgentFamilies": list(full_schema.get("defaultAgentFamilies", [SMALL, MEDIUM, LARGE])) if isinstance(full_schema, dict) else [SMALL, MEDIUM, LARGE],
        "accessoryFamilies": [CIRCULAR, RECTANGULAR, INLINE],
        "moduleApi": {
            "constants": _json.loads(_json.dumps(module_api.get("constants", {}), ensure_ascii=False)),
            "runtimeValues": _widget_agent_filter_mapping(module_api.get("runtimeValues", {}), agent_public=True),
            "functions": _widget_agent_filter_mapping(
                module_api.get("functions", {}),
                require_recommended=True,
                recommended_default=False,
                agent_public=True,
            ),
        },
        "classes": {"Widget": agent_widget},
        "modifiers": agent_modifiers,
        "nodeHandleModifiers": list(agent_modifiers),
        "agentPolicy": resolved_agent_policy,
        "modifierPolicy": {
            "defaultModifiers": _WIDGET_AGENT_DEFAULT_MODIFIERS,
            "advancedModifiers": _WIDGET_AGENT_ADVANCED_MODIFIERS,
            "chartModifiers": ["guide_lines", "points", "fill", "line_width", "track_color", "bar_spacing", "segment_colors", "baseline", "threshold", "labels"],
            "advancedRule": "padding(), background(), overlay_view(), mask_view(), frame(), and place() are advanced semantic adjustments. APIs absent from this schema are not part of Agent generation.",
        },
        "qualityRules": {
            "largeContentDensity": "For large Home Screen widgets, validation may report Widget 建议 when content looks sparse. Add explicit text(), value(), charts, grid(), canvas(), row(), or column() content.",
        },
    }


def agent_schema():
    """Return the Agent-visible Widget API projection."""
    return _build_widget_agent_schema(_load_widget_api_schema())


def _widget_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _widget_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _widget_bool(value, default=False):
    if value is None:
        return bool(default)
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off"}
    return bool(value)


_WIDGET_BLOCKING_ISSUE_CODES = {
    "unknown_node",
    "missing_required_field",
    "frame_width_overflow",
    "frame_height_overflow",
    "layout_version",
    "missing_root",
}


def _widget_issue_is_blocking(issue):
    if not isinstance(issue, dict):
        return False
    if issue.get("severity") == "error":
        return True
    return issue.get("code") in _WIDGET_BLOCKING_ISSUE_CODES


def _normalize_widget_family_name(value):
    raw = str(value or MEDIUM).strip().lower()
    aliases = {
        "system_small": SMALL,
        "systemsmall": SMALL,
        "small": SMALL,
        "system_medium": MEDIUM,
        "systemmedium": MEDIUM,
        "medium": MEDIUM,
        "system_large": LARGE,
        "systemlarge": LARGE,
        "large": LARGE,
        "accessory_circular": CIRCULAR,
        "accessorycircular": CIRCULAR,
        "circular": CIRCULAR,
        "accessory_rectangular": RECTANGULAR,
        "accessoryrectangular": RECTANGULAR,
        "rectangular": RECTANGULAR,
        "accessory_inline": INLINE,
        "accessoryinline": INLINE,
        "inline": INLINE,
    }
    return aliases.get(raw, raw)


def validate_semantic_document(document, family=None):
    """Validate the V3 semantic document used by the native SwiftUI renderer."""
    return _validate_semantic_document(
        document,
        family=family,
        family_budgets=_WIDGET_FAMILY_BUDGETS,
        semantic_schema=_WIDGET_SEMANTIC_IR_SCHEMA,
        schema_version=_WIDGET_SCHEMA_VERSION,
    )


def validate_layout(document, family=None):
    """Validate a Widget/V3 semantic document and return a diagnostic report."""
    if "Widget" in globals() and isinstance(document, Widget):
        return document.validate(family=family)
    if not isinstance(document, dict):
        raise TypeError("validate_layout() expects a V3 semantic dict/envelope or Widget")
    if document.get("schema") == _WIDGET_SEMANTIC_IR_SCHEMA:
        return validate_semantic_document(document, family=family)
    if isinstance(document.get("semantic"), dict):
        return validate_semantic_document(document["semantic"], family=family or document.get("family"))
    raise TypeError("validate_layout() expects a V3 semantic dict/envelope or Widget")


def _widget_validation_logs(report, limit=6):
    if not isinstance(report, dict) or report.get("status") == "clean":
        return []
    risk_issues = [
        item for item in report.get("issues", [])
        if isinstance(item, dict) and item.get("severity") != "info"
    ]
    if not risk_issues:
        return []
    blocking_issues = [item for item in risk_issues if _widget_issue_is_blocking(item)]
    if blocking_issues:
        issues = blocking_issues
        lines = [f"Widget 诊断：发现 {len(issues)} 项阻断布局问题。"]
    else:
        issues = risk_issues
        lines = [f"Widget 建议：发现 {len(issues)} 项可优化布局风险。"]
    for issue in issues[:limit]:
        code = issue.get("code", "layout")
        message = issue.get("message", "")
        lines.append(f"- {code}: {message}")
    if len(issues) > limit:
        lines.append(f"- 另有 {len(issues) - limit} 项风险未展开。")
    return lines


class _Params:
    def _data(self):
        raw = _os.environ.get("WIDGET_PARAMS_JSON", "{}")
        try:
            value = _json.loads(raw)
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    def get(self, key, default=None):
        return self._data().get(key, default)

    def __getattr__(self, key):
        data = self._data()
        if key in data:
            return data[key]
        raise AttributeError(key)

    def declare(self, name, default="", *, title=None, kind="text",
                min=None, max=None, step=None, options=None, extensions=None,
                description=None, group=None, unit=None, order=None,
                hidden=False, placeholder=None, role=None, live=None):
        """Declare a Studio-editable widget parameter and return its current value.

        The native app persists values in the Widget project. During a first run,
        this returns the Python default; after the user edits the parameter, the
        persisted value is injected through ``WIDGET_PARAMS_JSON``.
        """
        key = str(name or "").strip()
        if not key:
            raise ValueError("widget.param declaration requires a non-empty name")
        kind_name = str(kind or "text").strip().lower() or "text"
        default_text = self._string_value(default)
        current = self.get(key, default_text)
        current_text = self._string_value(current)
        spec = {
            "id": key,
            "name": key,
            "title": str(title or key),
            "value": current_text,
            "defaultValue": default_text,
            "kind": kind_name,
        }
        if min is not None:
            spec["minValue"] = _widget_float(min, 0.0)
        if max is not None:
            spec["maxValue"] = _widget_float(max, 0.0)
        if step is not None:
            spec["step"] = _widget_float(step, 0.0)
        if options is not None:
            spec["options"] = [str(item) for item in options]
        if extensions is not None:
            spec["extensions"] = [
                str(item).lstrip(".").lower()
                for item in extensions
                if str(item).strip()
            ]
        if description is not None:
            spec["description"] = str(description)
        if group is not None:
            spec["group"] = str(group)
        if unit is not None:
            spec["unit"] = str(unit)
        if order is not None:
            spec["order"] = _widget_float(order, 0.0)
        if hidden:
            spec["hidden"] = True
        if placeholder is not None:
            spec["placeholder"] = str(placeholder)
        if role is not None:
            role_text = str(role).strip()
            if role_text:
                spec["role"] = role_text
        if live is not None:
            spec["live"] = bool(live)
        self._register(spec)
        return current

    def text(self, name, default="", *, title=None, description=None, group=None,
             order=None, hidden=False, placeholder=None, role=None, live=None):
        value = str(self.declare(
            name,
            default,
            title=title,
            kind="text",
            description=description,
            group=group,
            order=order,
            hidden=hidden,
            placeholder=placeholder,
            role=role,
            live=live,
        ))
        self._set_registered_value(name, value)
        return self._bind_value(name, value)

    def file(self, name, default="", *, title=None, extensions=None,
             description=None, group=None, order=None, hidden=False,
             placeholder=None, role=None, live=None):
        value = str(self.declare(
            name,
            default,
            title=title,
            kind="file",
            extensions=extensions,
            description=description,
            group=group,
            order=order,
            hidden=hidden,
            placeholder=placeholder,
            role=role,
            live=live,
        ))
        self._set_registered_value(name, value)
        return self._bind_value(name, value)

    def color(self, name, default="#2563EB", *, title=None, description=None,
              group=None, order=None, hidden=False, role=None, live=True):
        value = self.declare(
            name,
            self._normalize_color_string(default),
            title=title,
            kind="color",
            description=description,
            group=group,
            order=order,
            hidden=hidden,
            role=role,
            live=live,
        )
        normalized = self._normalize_color_string(value)
        self._set_registered_value(name, normalized)
        return self._bind_value(name, normalized)

    def number(self, name, default=0, *, title=None, min=None, max=None, step=None,
               description=None, group=None, unit=None, order=None, hidden=False,
               role=None, live=True):
        value = self.declare(
            name,
            default,
            title=title,
            kind="number",
            min=min,
            max=max,
            step=step,
            description=description,
            group=group,
            unit=unit,
            order=order,
            hidden=hidden,
            role=role,
            live=live,
        )
        number = self._number_value(value, default)
        self._set_registered_value(name, self._string_value(number))
        return self._bind_value(name, number)

    def slider(self, name, default=0, *, title=None, min=0, max=1, step=0.01,
               description=None, group=None, unit=None, order=None, hidden=False,
               role=None, live=True):
        value = self.declare(
            name,
            default,
            title=title,
            kind="slider",
            min=min,
            max=max,
            step=step,
            description=description,
            group=group,
            unit=unit,
            order=order,
            hidden=hidden,
            role=role,
            live=live,
        )
        number = self._number_value(value, default)
        self._set_registered_value(name, self._string_value(number))
        return self._bind_value(name, number)

    def bool(self, name, default=False, *, title=None, description=None,
             group=None, order=None, hidden=False, role=None, live=True):
        value = self.declare(
            name,
            default,
            title=title,
            kind="bool",
            description=description,
            group=group,
            order=order,
            hidden=hidden,
            role=role,
            live=live,
        )
        boolean = self._bool_value(value, default)
        self._set_registered_value(name, self._string_value(boolean))
        return boolean

    def choice(self, name, options, default=None, *, title=None, description=None,
               group=None, order=None, hidden=False, role=None, live=None):
        values = [str(item) for item in options]
        if not values:
            raise ValueError("widget.param.choice() requires at least one option")
        fallback = values[0] if default is None else str(default)
        value = str(self.declare(
            name,
            fallback,
            title=title,
            kind="choice",
            options=values,
            description=description,
            group=group,
            order=order,
            hidden=hidden,
            role=role,
            live=live,
        ))
        resolved = value if value in values else fallback
        self._set_registered_value(name, resolved)
        return self._bind_value(name, resolved)

    def _register(self, spec):
        for index, existing in enumerate(_PENDING_PARAMETERS):
            if existing.get("name") == spec.get("name"):
                _PENDING_PARAMETERS[index] = dict(spec)
                return
        _PENDING_PARAMETERS.append(spec)

    def _set_registered_value(self, name, value):
        key = str(name or "").strip()
        value_text = self._string_value(value)
        for item in _PENDING_PARAMETERS:
            if item.get("name") == key:
                item["value"] = value_text
                return

    def _binding(self, name):
        key = str(name or "").strip()
        for item in _PENDING_PARAMETERS:
            if item.get("name") == key:
                binding = {
                    "id": str(item.get("id") or key),
                    "name": str(item.get("name") or key),
                    "title": str(item.get("title") or key),
                    "kind": str(item.get("kind") or "text"),
                }
                if item.get("role"):
                    binding["role"] = str(item.get("role"))
                if "live" in item:
                    binding["live"] = bool(item.get("live"))
                return binding
        return {
            "id": key,
            "name": key,
            "title": key,
            "kind": "text",
        }

    def _bind_value(self, name, value):
        return _widget_bind_param_value(value, self._binding(name))

    @staticmethod
    def _string_value(value):
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    @staticmethod
    def _bool_value(value, default=False):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "y", "on"}:
            return True
        if text in {"0", "false", "no", "n", "off"}:
            return False
        return bool(default)

    @staticmethod
    def _number_value(value, default):
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = _widget_float(default, 0.0)
        try:
            if float(default).is_integer() and number.is_integer():
                return int(number)
        except (TypeError, ValueError, AttributeError):
            pass
        return number

    @staticmethod
    def _normalize_color_string(value):
        text = str(value or "").strip()
        if not text:
            return "#2563EB"
        if text.startswith("#"):
            return text
        compact = text.strip()
        if len(compact) in {3, 6, 8} and all(ch in "0123456789abcdefABCDEF" for ch in compact):
            return "#" + compact
        return text


class _Storage:
    _encoded_prefix = "__pythonide_key_v2__"
    _maximum_file_stem_bytes = 240

    @property
    def _root(self):
        return _os.environ.get("WIDGET_STORAGE_DIR", "")

    @classmethod
    def _file_stem(cls, key):
        text = str(key)
        if not text:
            raise ValueError("widget.storage keys cannot be empty")
        is_safe = (
            not text.startswith(".")
            and not text.startswith(cls._encoded_prefix)
            and "/" not in text
            and "\\" not in text
            and all(ord(character) >= 32 and ord(character) != 127 for character in text)
        )
        if is_safe:
            file_stem = text
        else:
            file_stem = cls._encoded_prefix + text.encode("utf-8").hex()
        if len(file_stem.encode("utf-8")) > cls._maximum_file_stem_bytes:
            raise ValueError("widget.storage keys are too long")
        return file_stem

    def _path(self, key):
        if not self._root:
            raise RuntimeError("widget.storage is only available inside Widget Studio builds")
        return _os.path.join(self._root, self._file_stem(key) + ".json")

    def _legacy_path(self, key):
        text = str(key)
        safe = text.replace("/", "_").replace("\\", "_")
        return _os.path.join(self._root, safe + ".json")

    def get(self, key, default=None):
        path = self._path(key)
        if not _os.path.exists(path):
            legacy_path = self._legacy_path(key)
            if legacy_path != path and _os.path.exists(legacy_path):
                path = legacy_path
        if not _os.path.exists(path):
            return default
        with open(path, "r", encoding="utf-8") as f:
            return _json.load(f)

    def set(self, key, value):
        if not self._root:
            raise RuntimeError("widget.storage is only available inside Widget Studio builds")
        _os.makedirs(self._root, exist_ok=True)
        path = self._path(key)
        temp_path = path + ".tmp-{}-{}".format(_os.getpid(), _time.time_ns())
        try:
            with open(temp_path, "w", encoding="utf-8") as f:
                _json.dump(value, f, ensure_ascii=False, allow_nan=False)
                f.flush()
                _os.fsync(f.fileno())
            _os.replace(temp_path, path)
            try:
                directory_fd = _os.open(self._root, _os.O_RDONLY)
                try:
                    _os.fsync(directory_fd)
                finally:
                    _os.close(directory_fd)
            except OSError:
                pass
        finally:
            if _os.path.exists(temp_path):
                _os.remove(temp_path)


param = _Params()
params = param
storage = _Storage()


class _WidgetColorProxy:
    """Structured color tokens for Widget V3.

    Plain strings stay supported and mean a fixed author color. These helpers
    are for cases where the script wants an explicit light/dark or semantic
    token instead of relying on renderer defaults.
    """

    def fixed(self, value):
        return {"kind": "fixed", "value": _normalize_color_token(value)}

    def adaptive(self, light, dark):
        return {
            "kind": "adaptive",
            "light": _normalize_color_token(light),
            "dark": _normalize_color_token(dark),
        }

    def role(self, name):
        return {"kind": "role", "name": str(name or "primary").strip()}

    def semantic(self, name):
        return {"kind": "semantic", "name": str(name or "primary").strip()}


color = _WidgetColorProxy()


_CLEAR_BACKGROUND_VALUES = {"clear", "transparent", "none"}


def _is_clear_background_value(value):
    if not isinstance(value, str):
        return False
    return value.strip().lower() in _CLEAR_BACKGROUND_VALUES


def _is_transparent_background_mode():
    mode = params.get("widget_background_mode", "")
    return str(mode or "").strip().lower() == "transparent"


def _is_remote_image_source(source):
    if not isinstance(source, str):
        return False
    lower = source.strip().lower()
    return lower.startswith("http://") or lower.startswith("https://")


def _image_content_type_from_name(name):
    lower = str(name or "").lower()
    if lower.endswith(".svg"):
        return "image/svg+xml"
    if lower.endswith(".jpg") or lower.endswith(".jpeg"):
        return "image/jpeg"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".gif"):
        return "image/gif"
    if lower.endswith(".png"):
        return "image/png"
    return None


def _image_content_type_from_header(value):
    content_type = str(value or "").split(";", 1)[0].strip().lower()
    if content_type in {"image/png", "image/jpeg", "image/webp", "image/gif", "image/svg+xml"}:
        return content_type
    return None


def _header_value_case_insensitive(headers, name):
    if headers is None:
        return None
    try:
        direct = headers.get(name)
        if direct is not None:
            return direct
    except Exception:
        pass
    target = str(name).lower()
    try:
        items = headers.items()
    except Exception:
        return None
    for key, value in items:
        if str(key).lower() == target:
            return value
    return None


def _detect_image_content_type(data):
    head = data[:256].lstrip().lower()
    if head.startswith(b"<svg") or b"<svg" in head[:128]:
        return "image/svg+xml"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _remote_image_asset_name(url):
    import hashlib as _hashlib
    import urllib.parse as _urlparse

    parsed = _urlparse.urlparse(str(url))
    ext = _os.path.splitext(parsed.path.lower())[1]
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}:
        ext = ".img"
    digest = _hashlib.sha1(str(url).encode("utf-8")).hexdigest()[:16]
    return f"remote_{digest}{ext}"


def _local_image_asset_name(path):
    import hashlib as _hashlib

    raw_path = str(path)
    ext = _os.path.splitext(raw_path.lower())[1]
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}:
        ext = ".img"
    try:
        stat = _os.stat(raw_path)
        identity = f"{_os.path.abspath(raw_path)}:{stat.st_mtime_ns}:{stat.st_size}"
    except Exception:
        identity = _os.path.abspath(raw_path)
    digest = _hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
    return f"local_{digest}{ext}"


def _widget_resolve_image_asset(source):
    try:
        source_path = _os.fspath(source)
    except TypeError:
        source_path = source
    if _is_remote_image_source(source_path):
        asset_name = _remote_image_asset_name(source_path)
        save_image(str(source_path), asset_name)
        return asset_name
    if isinstance(source_path, str) and _os.path.isfile(source_path):
        asset_name = _local_image_asset_name(source_path)
        save_image(source_path, asset_name)
        return asset_name
    return str(source_path)


def _widget_resolve_image_pair(source=None, *, light=None, dark=None):
    """Resolve light/dark image arguments to logical asset names."""
    if light is None and dark is None:
        if isinstance(source, dict):
            light = source.get("light") or source.get("asset") or source.get("name")
            dark = source.get("dark") or source.get("darkAsset")
        elif isinstance(source, (tuple, list)) and len(source) >= 2:
            light, dark = source[0], source[1]
        else:
            light = source
    elif light is None:
        light = source
    light_name = _widget_resolve_image_asset(light) if light is not None else None
    dark_name = _widget_resolve_image_asset(dark) if dark is not None else None
    return light_name, dark_name


def _widget_opacity(value, *, default=None):
    if value is None:
        return default
    if value is True:
        return 0.35 if default is None else default
    if value is False:
        return None
    try:
        return max(0.0, min(1.0, float(value)))
    except Exception:
        return default


def _widget_normalize_background_scrim(value):
    if value is None or value is False:
        return None
    if value is True:
        return "bottom"
    token = str(value).strip().replace("_", "-").replace(" ", "-").lower()
    aliases = {
        "bottom": "bottom",
        "to-bottom": "bottom",
        "bottom-up": "bottom",
        "top": "top",
        "to-top": "top",
        "top-down": "top",
        "leading": "leading",
        "left": "leading",
        "trailing": "trailing",
        "right": "trailing",
        "full": "full",
        "all": "full",
    }
    return aliases.get(token, "bottom")


def _widget_normalize_background_focal(value):
    token = str(value or "center").strip().replace("_", "-").replace(" ", "-").lower()
    aliases = {
        "center": "center",
        "middle": "center",
        "top": "top",
        "bottom": "bottom",
        "leading": "leading",
        "left": "leading",
        "trailing": "trailing",
        "right": "trailing",
        "top-leading": "topLeading",
        "topleading": "topLeading",
        "top-left": "topLeading",
        "topleft": "topLeading",
        "top-trailing": "topTrailing",
        "toptrailing": "topTrailing",
        "top-right": "topTrailing",
        "topright": "topTrailing",
        "bottom-leading": "bottomLeading",
        "bottomleading": "bottomLeading",
        "bottom-left": "bottomLeading",
        "bottomleft": "bottomLeading",
        "bottom-trailing": "bottomTrailing",
        "bottomtrailing": "bottomTrailing",
        "bottom-right": "bottomTrailing",
        "bottomright": "bottomTrailing",
    }
    return aliases.get(token, "center")


def _download_remote_image(url, timeout=12):
    import urllib.request as _urlrequest

    request = _urlrequest.Request(
        str(url),
        headers={
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "User-Agent": "PythonIDE-Widget/1.0",
        },
    )
    with _urlrequest.urlopen(request, timeout=timeout) as response:
        headers = getattr(response, "headers", None)
        content_type = _image_content_type_from_header(
            _header_value_case_insensitive(headers, "Content-Type")
        )
        data = response.read(_MAX_REMOTE_IMAGE_BYTES + 1)
    if len(data) > _MAX_REMOTE_IMAGE_BYTES:
        raise ValueError(
            f"remote image is larger than {_MAX_REMOTE_IMAGE_BYTES // (1024 * 1024)} MB"
        )
    if not data:
        raise ValueError("remote image is empty")
    return data, content_type


def save_image(source, name, *, variant=None):
    """Save an image to widget cache for use with ``w.image(name)``.

    Args:
        source: file path (str), http(s) URL, or raw bytes.
        name: reference name (without extension).
        variant: optional asset variant such as ``"dark"``. The returned
            logical name is suffixed so light and dark assets can coexist.

    Raises:
        TypeError: if source is not str or bytes.
        ValueError: if image exceeds 512 KB.
    """
    logical_name = str(name)
    if variant not in (None, "", "light"):
        suffix = str(variant).strip().lower()
        if suffix:
            stem, ext = _os.path.splitext(logical_name)
            logical_name = f"{stem}.{suffix}{ext}" if ext else f"{logical_name}.{suffix}"
    content_type_hint = None
    if isinstance(source, str):
        if _is_remote_image_source(source):
            _data, content_type_hint = _download_remote_image(source)
        else:
            with open(source, 'rb') as _f:
                _data = _f.read()
    elif isinstance(source, bytes):
        _data = source
    else:
        raise TypeError("source must be file path (str), http(s) URL, or bytes")
    if len(_data) > _MAX_IMAGE_BYTES:
        import sys
        print(f"⚠️ 图片 '{logical_name}' 大小 {len(_data)//1024}KB 超出限制 "
              f"({_MAX_IMAGE_BYTES//1024}KB)，已自动压缩", file=sys.stderr)
        _data = _compress_image(_data, _MAX_IMAGE_BYTES)
        content_type = _detect_image_content_type(_data) or "image/jpeg"
    else:
        content_type = (
            content_type_hint
            or _detect_image_content_type(_data)
            or _image_content_type_from_name(logical_name)
            or "image/png"
        )
    asset = {
        "name": logical_name,
        "dataBase64": _b64.b64encode(_data).decode("ascii"),
        "contentType": content_type,
    }
    for index, existing in enumerate(_PENDING_ASSETS):
        if existing.get("name") == logical_name:
            _PENDING_ASSETS[index] = asset
            return logical_name
    if len(_PENDING_ASSETS) >= _MAX_ASSET_COUNT:
        raise RuntimeError(f"小组件图片资源数量不能超过 {_MAX_ASSET_COUNT} 个")
    _PENDING_ASSETS.append(asset)
    return logical_name


def _compress_image(data, max_bytes):
    """Try to compress image via PIL. Never truncate bytes into invalid images."""
    try:
        from PIL import Image as _PILImage
        import io as _io
        img = _PILImage.open(_io.BytesIO(data))
        has_alpha = img.mode in {"RGBA", "LA"} or (
            img.mode == "P" and "transparency" in getattr(img, "info", {})
        )
        if has_alpha:
            working = img.convert("RGBA")
            for scale in (1.0, 0.82, 0.68, 0.54, 0.42):
                candidate = working
                if scale < 1.0:
                    candidate = working.resize(
                        (max(1, int(working.width * scale)), max(1, int(working.height * scale))),
                        _PILImage.LANCZOS,
                    )
                buf = _io.BytesIO()
                candidate.save(buf, format="PNG", optimize=True)
                if buf.tell() <= max_bytes:
                    return buf.getvalue()
            raise ValueError("Image is too large to preserve transparency under widget asset limit")
        if img.mode != 'RGB':
            img = img.convert('RGB')
        for quality in (70, 50, 30, 15):
            buf = _io.BytesIO()
            img.save(buf, format='JPEG', quality=quality, optimize=True)
            if buf.tell() <= max_bytes:
                return buf.getvalue()
        ratio = (max_bytes / len(data)) ** 0.5
        new_size = (int(img.width * ratio), int(img.height * ratio))
        img = img.resize(new_size, _PILImage.LANCZOS)
        buf = _io.BytesIO()
        img.save(buf, format='JPEG', quality=50, optimize=True)
        return buf.getvalue()
    except ImportError as exc:
        raise ValueError("Image is too large and Pillow is not available for compression") from exc


_WIDGET_NAMED_COLORS = {
    "black": "#000000",
    "white": "#FFFFFF",
    "cyan": "#06B6D4",
    "blue": "#2563EB",
    "green": "#16A34A",
    "red": "#DC2626",
    "orange": "#EA580C",
    "yellow": "#CA8A04",
    "purple": "#7C3AED",
    "pink": "#DB2777",
    "teal": "#0D9488",
    "gray": "#64748B",
    "grey": "#64748B",
}


def _is_color_spec(value):
    if not isinstance(value, dict):
        return False
    keys = {str(key) for key in value.keys()}
    return bool(keys & {"kind", "value", "light", "dark", "color", "name", "role"})


def _normalize_color_spec(value, fallback=None):
    if not isinstance(value, dict):
        return _normalize_color_token(value, fallback)
    kind = str(value.get("kind") or value.get("type") or "").strip().lower()
    if not kind:
        if "dark" in value or "darkColor" in value:
            kind = "adaptive"
        elif "name" in value or "role" in value:
            kind = "role"
        else:
            kind = "fixed"
    if kind in {"dynamic", "scheme"}:
        kind = "adaptive"
    if kind in {"token", "system"}:
        kind = "semantic"
    result = {"kind": kind}
    if kind == "adaptive":
        light = value.get("light", value.get("color", value.get("value", fallback)))
        dark = value.get("dark", value.get("darkColor", light))
        result["light"] = _normalize_color_token(light, fallback)
        result["dark"] = _normalize_color_token(dark, result["light"])
        return result
    if kind in {"role", "semantic"}:
        result["name"] = str(value.get("name", value.get("role", value.get("value", value.get("color", fallback or "primary"))))).strip()
        return result
    raw = value.get("value", value.get("color", value.get("light", fallback)))
    result["value"] = _normalize_color_token(raw, fallback)
    return result


def _normalize_color_token(value, fallback=None):
    if value is None:
        return fallback
    if isinstance(value, dict):
        return _normalize_color_spec(value, fallback)
    raw = str(value).strip()
    if not raw:
        return fallback
    lowered = raw.lower()
    if lowered in {"system", "clear", "transparent", "none"} or raw == "__SYSTEM__":
        return raw
    return _WIDGET_NAMED_COLORS.get(lowered, raw)


def _resolve_color(value):
    """将颜色参数转为 (light, dark) 或 (light, None)。
    支持: str, (str, str), [str, str], 结构化 color spec。
    命名色统一在 Python 侧转为 hex；结构化 spec 保留给 Swift resolver。
    """
    if value is None:
        return None, None
    if _is_color_spec(value):
        return _normalize_color_spec(value), None
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        return _normalize_color_token(value[0]), _normalize_color_token(value[1])
    return _normalize_color_token(value), None


def _widget_json_scalar(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _widget_string_map(values):
    result = {}
    for key, value in (values or {}).items():
        if value is None:
            continue
        scalar = _widget_json_scalar(value)
        result[str(key)] = scalar if isinstance(scalar, str) else _json.dumps(scalar, ensure_ascii=False)
    return result


def _widget_control_visual_style(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        return {"style": str(value)}
    aliases = {
        "scaleEffect": "scale",
        "scale_effect": "scale",
        "color_multiply": "colorMultiply",
        "colorMultiply": "colorMultiply",
        "animationDuration": "animationDuration",
        "animation_duration": "animationDuration",
    }
    result = {}
    for key, item in value.items():
        if item is None:
            continue
        normalized_key = aliases.get(str(key), str(key))
        result[normalized_key] = _semantic_ir_safe_value(item) if "_semantic_ir_safe_value" in globals() else _widget_json_scalar(item)
    return result


def _widget_state_attach(obj, key, value_type, default, state_format=None):
    try:
        obj._widget_state_key = str(key)
        obj._widget_state_type = str(value_type)
        obj._widget_state_default = _widget_json_scalar(default)
        if state_format is not None:
            obj._widget_state_format = str(state_format)
    except Exception:
        pass
    return obj


class _WidgetStateFormatMixin:
    @property
    def key(self):
        return getattr(self, "_widget_state_key", "")

    @property
    def state_type(self):
        return getattr(self, "_widget_state_type", "str")

    @property
    def default(self):
        return getattr(self, "_widget_state_default", None)

    def text(self, template="{}"):
        return _WidgetStateText(self, template)

    def format(self, template="{}"):
        return self.text(template)

    def prefix(self, value):
        return self.text(str(value) + "{}")

    def suffix(self, value):
        return self.text("{}" + str(value))

    def set(self, value):
        return action.set(self.key, value)


class _WidgetStateInt(int, _WidgetStateFormatMixin):
    def __new__(cls, key, value, default=0):
        obj = int.__new__(cls, _widget_int(value, default))
        return _widget_state_attach(obj, key, "int", default)

    def increment(self, by=1):
        return action.increment(self.key, by=by)

    def decrement(self, by=1):
        return action.decrement(self.key, by=by)


class _WidgetStateFloat(float, _WidgetStateFormatMixin):
    def __new__(cls, key, value, default=0.0):
        obj = float.__new__(cls, _widget_float(value, default))
        return _widget_state_attach(obj, key, "float", default)

    def increment(self, by=1):
        return action.increment(self.key, by=by)

    def decrement(self, by=1):
        return action.decrement(self.key, by=by)


class _WidgetStateString(str, _WidgetStateFormatMixin):
    def __new__(cls, key, value, default=""):
        obj = str.__new__(cls, default if value is None else str(value))
        return _widget_state_attach(obj, key, "str", default)


class _WidgetStateText(str, _WidgetStateFormatMixin):
    def __new__(cls, source, template="{}"):
        rendered = _widget_format_state_preview(source, template)
        obj = str.__new__(cls, rendered)
        _widget_state_attach(
            obj,
            getattr(source, "_widget_state_key", ""),
            getattr(source, "_widget_state_type", "str"),
            getattr(source, "_widget_state_default", ""),
            state_format=template,
        )
        return obj


class _WidgetStateBool(_WidgetStateFormatMixin):
    __slots__ = ("_value", "_widget_state_key", "_widget_state_type", "_widget_state_default", "_widget_state_format")

    def __init__(self, key, value, default=False):
        self._value = _widget_bool(value, default)
        self._widget_state_key = str(key)
        self._widget_state_type = "bool"
        self._widget_state_default = bool(default)

    def __bool__(self):
        return bool(self._value)

    def __str__(self):
        return "true" if self._value else "false"

    def __repr__(self):
        return str(self)

    def __eq__(self, other):
        return bool(self) == bool(other)

    def toggle(self):
        return action.toggle(self.key)


class _WidgetStateList(list, _WidgetStateFormatMixin):
    def __init__(self, key, value=None, default=None):
        default_value = [] if default is None else list(default)
        source = value if isinstance(value, (list, tuple, set)) else default_value
        super().__init__(source)
        self._widget_state_key = str(key)
        self._widget_state_type = "list"
        self._widget_state_default = [_widget_json_scalar(item) for item in default_value]

    def contains(self, item):
        return str(item) in {str(value) for value in self}

    def toggle_item(self, item):
        return action.toggle_item(self.key, item)


class _WidgetEntryText(str):
    key: str

    def __new__(cls, source, template="{}"):
        rendered = _widget_format_state_preview(source, template)
        obj = str.__new__(cls, rendered)
        obj._widget_entry_key = getattr(source, "_widget_entry_key", "")
        obj._widget_entry_type = getattr(source, "_widget_entry_type", "str")
        obj._widget_entry_default = getattr(source, "_widget_entry_default", "")
        obj._widget_entry_format = str(template or "{}")
        return obj

    @property
    def key(self):
        return getattr(self, "_widget_entry_key", "")

    def text(self, template="{}"):
        return _WidgetEntryText(self, template)

    def format(self, template="{}"):
        return self.text(template)

    def prefix(self, value):
        return self.text(str(value) + "{}")

    def suffix(self, value):
        return self.text("{}" + str(value))


class _WidgetEntryValue(str):
    """A typed reference to one field in the current WidgetKit TimelineEntry."""

    def __new__(cls, key, default="", value_type="str", state_format=None):
        obj = str.__new__(cls, str(default if default is not None else ""))
        obj._widget_entry_key = str(key)
        obj._widget_entry_type = str(value_type or "str")
        obj._widget_entry_default = _widget_json_scalar(default)
        if state_format is not None:
            obj._widget_entry_format = str(state_format)
        return obj

    @property
    def key(self):
        return getattr(self, "_widget_entry_key", "")

    @property
    def entry_type(self):
        return getattr(self, "_widget_entry_type", "str")

    @property
    def default(self):
        return getattr(self, "_widget_entry_default", "")

    def text(self, template="{}"):
        return _WidgetEntryText(self, template)

    def format(self, template="{}"):
        return self.text(template)

    def prefix(self, value):
        return self.text(str(value) + "{}")

    def suffix(self, value):
        return self.text("{}" + str(value))


class _WidgetEntryProxy:
    """Current timeline entry fields for native WidgetKit data-update animation."""

    def value(self, key, default="", type="str"):
        return _WidgetEntryValue(key, default, type)

    def int(self, key, default=0):
        return self.value(key, default, "int")

    def float(self, key, default=0.0):
        return self.value(key, default, "float")

    def bool(self, key, default=False):
        return self.value(key, default, "bool")

    def str(self, key, default=""):
        return self.value(key, default, "str")

    def __getattr__(self, key):
        if key.startswith("_"):
            raise AttributeError(key)
        return self.value(key)

    def __getitem__(self, key):
        return self.value(key)


def _widget_format_state_preview(value, template="{}"):
    template = "{}" if template is None else str(template)
    raw_value = bool(value) if isinstance(value, _WidgetStateBool) else value
    display = "true" if raw_value is True else ("false" if raw_value is False else str(raw_value))
    try:
        return str(template.format(raw_value, value=raw_value))
    except Exception:
        if "{}" in template:
            return template.replace("{}", display)
        if "{value}" in template:
            return template.replace("{value}", display)
        return display


def _widget_state_binding_props(value):
    key = getattr(value, "_widget_state_key", None)
    if not key:
        return {}
    props = {
        "stateKey": str(key),
        "stateType": str(getattr(value, "_widget_state_type", "str")),
    }
    default = getattr(value, "_widget_state_default", None)
    if default is not None:
        props["stateDefault"] = _widget_json_scalar(default)
    state_format = getattr(value, "_widget_state_format", None)
    if state_format:
        props["stateFormat"] = str(state_format)
    return props


def _widget_entry_binding_props(value):
    key = getattr(value, "_widget_entry_key", None)
    if not key:
        return {}
    props = {
        "entryKey": str(key),
        "entryType": str(getattr(value, "_widget_entry_type", "str")),
    }
    default = getattr(value, "_widget_entry_default", None)
    if default is not None:
        props["entryDefault"] = _widget_json_scalar(default)
    entry_format = getattr(value, "_widget_entry_format", None)
    if entry_format:
        props["entryFormat"] = str(entry_format)
    return props


def _widget_binding_props(value):
    props = _widget_state_binding_props(value)
    props.update(_widget_entry_binding_props(value))
    return props


def _widget_state_identity(props):
    key = props.get("stateKey") if isinstance(props, dict) else None
    if key:
        return f"state:{key}"
    entry_key = props.get("entryKey") if isinstance(props, dict) else None
    return f"entry:{entry_key}" if entry_key else None


entry = _WidgetEntryProxy()



class _WidgetIntentSpec:
    """Serializable action descriptor for WidgetKit AppIntent dispatch."""

    __slots__ = ("id", "kind", "args", "requires_app_launch")

    def __init__(self, action_id, *, kind="custom", requires_app_launch=False, **args):
        self.id = str(action_id or kind or "action")
        self.kind = str(kind or "custom")
        self.args = _widget_string_map(args)
        self.requires_app_launch = bool(requires_app_launch)

    def to_ir(self):
        payload = {
            "id": self.id,
            "kind": self.kind,
            "requiresAppLaunch": self.requires_app_launch,
        }
        if self.args:
            payload["args"] = dict(self.args)
        return payload

    def __str__(self):
        return self.id


def intent(action=None, *, kind=None, requires_app_launch=None, **kwargs):
    """Build a serialized Widget action descriptor.

    New scripts should use StateRef actions:

        count = widget.state.int("count", 0)
        done = widget.state.bool("done", False)
        w.button("加 1", action=count.increment())
        w.toggle("完成", state=done)

    Callable Python handlers remain app-launched because WidgetKit extensions
    cannot run arbitrary Python callbacks in-place.
    """
    if callable(action):
        name = getattr(action, "__name__", "python_action")
        return _WidgetIntentSpec(
            name,
            kind=kind or "python",
            requires_app_launch=True if requires_app_launch is None else requires_app_launch,
            **kwargs,
        )
    action_id = str(action or kind or "action")
    resolved_kind = str(kind or action_id)
    native = resolved_kind in {"state.set", "state.toggle", "state.toggleItem", "state.increment", "state.decrement", "refresh"}
    return _WidgetIntentSpec(
        action_id,
        kind=resolved_kind,
        requires_app_launch=(not native) if requires_app_launch is None else requires_app_launch,
        **kwargs,
    )


class _WidgetStateProxy:
    """Tiny persistent state facade shared with native widget actions."""

    _prefix = "widget.state."

    def _key(self, key):
        return self._prefix + str(key)

    def get(self, key, default=None):
        return _storage_get_safe(self._key(key), default)

    def set(self, key, value):
        _storage_set_safe(self._key(key), value)
        return value

    def int(self, key, default=0):
        return _WidgetStateInt(key, self.get(key, default), default)

    def float(self, key, default=0.0):
        return _WidgetStateFloat(key, self.get(key, default), default)

    def bool(self, key, default=False):
        return _WidgetStateBool(key, self.get(key, default), default)

    def str(self, key, default=""):
        return _WidgetStateString(key, self.get(key, default), default)

    def list(self, key, default=None):
        return _WidgetStateList(key, self.get(key, default or []), default or [])

    def set_intent(self, key, value):
        return action.set(key, value)

    def toggle_intent(self, key):
        return action.toggle(key)

    def toggle_item_intent(self, key, item):
        return action.toggle_item(key, item)

    def increment_intent(self, key, by=1):
        return action.increment(key, by=by)

    def decrement_intent(self, key, by=1):
        return action.decrement(key, by=by)


state = _WidgetStateProxy()


class _WidgetActionProxy:
    """Canonical V3 action factory for interactive WidgetKit controls."""

    def set(self, key, value):
        return intent("state.set", key=key, value=value)

    def toggle(self, key):
        return intent("state.toggle", key=key)

    def toggle_item(self, key, item):
        return intent("state.toggleItem", key=key, item=item)

    def increment(self, key, by=1):
        return intent("state.increment", key=key, by=by)

    def decrement(self, key, by=1):
        return intent("state.decrement", key=key, by=by)

    def refresh(self):
        return intent("refresh")

    def open_app(self, **kwargs):
        return intent("openApp", requires_app_launch=True, **kwargs)

    def open_project(self, project_id=None, **kwargs):
        if project_id is not None:
            kwargs.setdefault("projectId", project_id)
        return intent("openProject", requires_app_launch=True, **kwargs)

    def run_last_script(self, **kwargs):
        return intent("runLastScript", requires_app_launch=True, **kwargs)

    def new_script(self, **kwargs):
        return intent("newScript", requires_app_launch=True, **kwargs)

    def custom(self, action_id, *, kind=None, requires_app_launch=True, **kwargs):
        return intent(action_id, kind=kind, requires_app_launch=requires_app_launch, **kwargs)

    def python(self, handler, **kwargs):
        return intent(handler, **kwargs)


action = _WidgetActionProxy()
for _intent_helper_name in (
    "set", "toggle", "toggle_item", "increment", "decrement",
    "refresh", "open_app", "open_project", "run_last_script",
    "new_script", "custom", "python",
):
    setattr(intent, _intent_helper_name, getattr(action, _intent_helper_name))
del _intent_helper_name


def _normalize_widget_timeline(entries=None, update="after", after=None, interval=None):
    spec = {"update": str(update or "after")}
    if after is not None:
        spec["after"] = _widget_json_scalar(after)
    if interval is not None:
        spec["interval"] = _widget_float(interval, 0.0)
    if entries is not None:
        normalized = []
        for entry in entries:
            if isinstance(entry, dict):
                normalized.append(_widget_string_map(entry))
            else:
                normalized.append({"value": str(_widget_json_scalar(entry))})
        spec["entries"] = normalized
    return spec


def timeline(entries=None, *, update="after", after=None, interval=None):
    """Set the widget timeline refresh policy for the current render."""
    global _PENDING_TIMELINE
    _PENDING_TIMELINE = _normalize_widget_timeline(entries, update=update, after=after, interval=interval)
    return dict(_PENDING_TIMELINE)

def _emit_v2_layout(layout=None, logs=None, timeline=None, semantic=None):
    payload = {
        "schemaVersion": 3,
        "kind": "semantic" if semantic and layout is None else "layout",
        "family": _os.environ.get("WIDGET_FAMILY", MEDIUM),
        "assets": list(_PENDING_ASSETS),
        "commands": list(_PENDING_COMMANDS),
    }
    if layout is not None:
        payload["layout"] = layout
    resolved_timeline = timeline if timeline is not None else _PENDING_TIMELINE
    if resolved_timeline:
        payload["timeline"] = resolved_timeline
    if logs:
        payload["logs"] = [str(item) for item in logs]
    payload["parameters"] = list(_PENDING_PARAMETERS)
    if semantic:
        payload["semantic"] = semantic
    print(_WIDGET_ENVELOPE_MARKER + _json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + _WIDGET_ENVELOPE_MARKER)


def preview(family=None):
    """Declare the intended preview family for Widget Studio.

    The native builder still controls which family is currently being built;
    this helper is intentionally lightweight so scripts can stay portable.
    """
    global _PREVIEW_FAMILY
    if family is not None:
        _PREVIEW_FAMILY = str(family)
    return _os.environ.get("WIDGET_FAMILY", MEDIUM)


def reload_user_widgets():
    """Request installed widgets to reload after the current render completes."""
    if len(_PENDING_COMMANDS) >= _MAX_COMMAND_COUNT:
        return
    _PENDING_COMMANDS.append("reload_user_widgets")


def reload_test_widgets():
    """Request Widget Studio previews to reload after the current render completes."""
    if len(_PENDING_COMMANDS) >= _MAX_COMMAND_COUNT:
        return
    _PENDING_COMMANDS.append("reload_test_widgets")


# ---------------------------------------------------------------------------
# Widget V3 internals
# ---------------------------------------------------------------------------

_WIDGET_ASSET_COUNTER = 0


def _widget_next_asset_name(prefix):
    global _WIDGET_ASSET_COUNTER
    _WIDGET_ASSET_COUNTER += 1
    return f"__widget_{prefix}_{_WIDGET_ASSET_COUNTER}.png"


def _widget_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _widget_numeric_list(values):
    result = []
    if values is None:
        return result
    for item in values:
        try:
            result.append(float(item))
        except (TypeError, ValueError):
            continue
    return result


def _widget_format_value(value, digits=2):
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = f"{value:.{digits}f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value)


def _widget_format_diff(value):
    if value is None:
        return ""
    diff = _widget_float(value)
    sign = "+" if diff > 0 else ""
    return sign + _widget_format_value(diff)


def _widget_color(value, fallback="#2563EB"):
    return _normalize_color_token(value, fallback)


def _widget_color_like(value, fallback="#2563EB"):
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return (
            _widget_color(value[0], fallback),
            _widget_color(value[1], fallback),
        )
    return _widget_color(value, fallback)


def _resolve_segment_color_list(values):
    if values is None:
        return [], None
    if isinstance(values, str):
        values = [values]
    light_values = []
    dark_values = []
    has_dark = False
    for item in values:
        color_value = _widget_color_like(item) if isinstance(item, (list, tuple)) else _semantic_color(item)
        light, dark = _resolve_color(color_value)
        if not light:
            continue
        light_values.append(light)
        if dark:
            has_dark = True
            dark_values.append(dark)
        else:
            dark_values.append(light)
    return light_values, (dark_values if has_dark else None)


def _widget_normalize_shape_kind(kind, default="roundedRectangle"):
    token = str(kind or default).strip().replace("-", "_")
    aliases = {
        "rect": "rectangle",
        "rectangle": "rectangle",
        "rounded": "roundedRectangle",
        "rounded_rect": "roundedRectangle",
        "rounded_rectangle": "roundedRectangle",
        "roundedRectangle": "roundedRectangle",
        "circle": "circle",
        "capsule": "capsule",
        "uneven": "unevenRoundedRectangle",
        "uneven_rounded": "unevenRoundedRectangle",
        "uneven_rounded_rectangle": "unevenRoundedRectangle",
        "unevenRoundedRectangle": "unevenRoundedRectangle",
        "container": "containerRelativeShape",
        "container_relative": "containerRelativeShape",
        "container_relative_shape": "containerRelativeShape",
        "containerRelativeShape": "containerRelativeShape",
    }
    return aliases.get(token, aliases.get(token.lower(), str(kind or default)))


def _widget_normalize_coordinate_space(value, default="relative"):
    token = str(value or default).strip().lower().replace("-", "_")
    if token in {"point", "points", "absolute", "pt"}:
        return "points"
    if token in {"unit", "relative", "normalized", "fraction", "percent", "%"}:
        return "relative"
    return default


def _widget_line_width(value, default=1.0):
    token = str(value).strip().lower() if value is not None else ""
    if token in {"hairline", "pixel", "1px"}:
        return 0.5
    return _widget_float(value, default)


def _widget_normalize_line_cap(value):
    token = str(value or "").strip().lower().replace("-", "_")
    if token in {"butt", "round", "square"}:
        return token
    return None


def _widget_normalize_line_join(value):
    token = str(value or "").strip().lower().replace("-", "_")
    if token in {"miter", "round", "bevel"}:
        return token
    return None


def _widget_normalize_symbol_rendering(value):
    token = str(value or "").strip().lower().replace("-", "_")
    aliases = {
        "mono": "monochrome",
        "monochrome": "monochrome",
        "hierarchical": "hierarchical",
        "palette": "palette",
        "multicolor": "multicolor",
        "multi_color": "multicolor",
        "full_color": "multicolor",
    }
    return aliases.get(token)


def _widget_normalize_path_points(points):
    result = []
    for item in list(points or []):
        x_value = y_value = None
        if isinstance(item, dict):
            x_value = item.get("x")
            y_value = item.get("y")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            x_value = item[0]
            y_value = item[1]
        if x_value is None or y_value is None:
            continue
        result.append([_widget_float(x_value), _widget_float(y_value)])
    return result


def _widget_start_end_labels(labels):
    if labels is None:
        return None, None
    if isinstance(labels, dict):
        return labels.get("start"), labels.get("end")
    values = list(labels or [])
    if not values:
        return None, None
    return values[0], values[-1]


def _widget_rich_text_run(part):
    if isinstance(part, dict):
        content = part.get("text", part.get("content", ""))
        run = {"content": str(content)}
        color = part.get("color")
        if color is not None:
            light, dark = _resolve_color(color)
            if light:
                source = color[0] if isinstance(color, (tuple, list)) and color else color
                run["color"] = _widget_rebind_param_value(source, light)
            if dark:
                source = color[1] if isinstance(color, (tuple, list)) and len(color) >= 2 else color
                run["darkColor"] = _widget_rebind_param_value(source, dark)
        if part.get("weight") is not None:
            run["weight"] = str(part.get("weight"))
        if part.get("size") is not None:
            size = part.get("size")
            run["size"] = _widget_rebind_param_float(size, size)
        if part.get("design") is not None:
            run["design"] = str(part.get("design"))
        return run

    if isinstance(part, (list, tuple)):
        if not part:
            return None
        run = {"content": str(part[0])}
        if len(part) > 1 and part[1] is not None:
            color = part[1]
            light, dark = _resolve_color(color)
            if light:
                source = color[0] if isinstance(color, (tuple, list)) and color else color
                run["color"] = _widget_rebind_param_value(source, light)
            if dark:
                source = color[1] if isinstance(color, (tuple, list)) and len(color) >= 2 else color
                run["darkColor"] = _widget_rebind_param_value(source, dark)
        if len(part) > 2 and part[2] is not None:
            run["weight"] = str(part[2])
        if len(part) > 3 and part[3] is not None:
            size = part[3]
            run["size"] = _widget_rebind_param_float(size, size)
        return run

    return {"content": str(part)}


def _widget_rich_text_runs(parts):
    runs = []
    for part in list(parts or []):
        run = _widget_rich_text_run(part)
        if run and run.get("content") is not None:
            runs.append(run)
    if not runs:
        runs.append({"content": " "})
    return runs


def _widget_rich_text_content(runs):
    if not isinstance(runs, list):
        return ""
    return "".join(str(run.get("content", "")) for run in runs if isinstance(run, dict))


def _widget_trend_color(diff, accent=None):
    if diff is None:
        return _widget_color(accent, "#2563EB")
    value = _widget_float(diff)
    if value > 0:
        return "#DC2626"
    if value < 0:
        return "#16A34A"
    return _widget_color(accent, "#2563EB")


def _widget_resolve_trend_color(
    diff,
    *,
    accent=None,
    chart_color=None,
    color_policy=None,
    positive_color=None,
    negative_color=None,
):
    policy = str(color_policy or ("fixed" if chart_color is not None else "semantic")).lower()
    if policy in {"fixed", "force", "custom"}:
        return _widget_color(chart_color or accent, "#2563EB")
    if policy in {"accent", "theme"}:
        return _widget_color(accent or chart_color, "#2563EB")
    if diff is None:
        return _widget_color(chart_color or accent, "#2563EB")
    value = _widget_float(diff)
    if value > 0:
        return _widget_color(positive_color, "#DC2626")
    if value < 0:
        return _widget_color(negative_color, "#16A34A")
    return _widget_color(chart_color or accent, "#2563EB")


def _widget_accent_surface(color):
    value = _widget_color(color, "#2563EB").upper()
    palettes = {
        "#16A34A": ("#ECFDF5", "#052E2B", "#BBF7D0", "#064E3B"),
        "#DC2626": ("#FEF2F2", "#450A0A", "#FECACA", "#7F1D1D"),
        "#2563EB": ("#EFF6FF", "#172554", "#BFDBFE", "#1E3A8A"),
        "#EA580C": ("#FFF7ED", "#431407", "#FED7AA", "#7C2D12"),
        "#CA8A04": ("#FEFCE8", "#422006", "#FEF08A", "#713F12"),
        "#7C3AED": ("#F5F3FF", "#2E1065", "#DDD6FE", "#4C1D95"),
        "#DB2777": ("#FDF2F8", "#500724", "#FBCFE8", "#831843"),
        "#0D9488": ("#F0FDFA", "#042F2E", "#99F6E4", "#134E4A"),
    }
    return palettes.get(value, ("#EFF6FF", "#172554", "#BFDBFE", "#1E3A8A"))


def _widget_theme(name=None, accent=None):
    accent_color = _widget_color(accent, "#2563EB")
    themes = {
        "system": {
            "background": "system",
            "text": "#111827",
            "darkText": "#F8FAFC",
            "secondary": "#64748B",
            "darkSecondary": "#CBD5E1",
            "card": "#FFFFFF",
            "darkCard": "#1E293B",
            "track": "#E2E8F0",
            "darkTrack": "#334155",
        },
        "clean": {
            "background": "#F8FAFC",
            "darkBackground": "#0F172A",
            "text": "#111827",
            "darkText": "#F8FAFC",
            "secondary": "#64748B",
            "darkSecondary": "#CBD5E1",
            "card": "#FFFFFF",
            "darkCard": "#1E293B",
            "track": "#E2E8F0",
            "darkTrack": "#334155",
        },
        "minimal": {
            "background": "#FFFFFF",
            "darkBackground": "#111827",
            "text": "#111827",
            "darkText": "#F9FAFB",
            "secondary": "#6B7280",
            "darkSecondary": "#D1D5DB",
            "card": "#F3F4F6",
            "darkCard": "#1F2937",
            "track": "#E5E7EB",
            "darkTrack": "#374151",
        },
        "dark": {
            "background": "#111827",
            "darkBackground": "#020617",
            "text": "#F9FAFB",
            "darkText": "#F9FAFB",
            "secondary": "#CBD5E1",
            "darkSecondary": "#CBD5E1",
            "card": "#1F2937",
            "darkCard": "#1E293B",
            "track": "#374151",
            "darkTrack": "#334155",
        },
        "colorful": {
            "background": "#F0F9FF",
            "darkBackground": "#0C1222",
            "text": "#0F172A",
            "darkText": "#F8FAFC",
            "secondary": "#475569",
            "darkSecondary": "#CBD5E1",
            "card": "#FFFFFF",
            "darkCard": "#1E293B",
            "track": "#CFE8FF",
            "darkTrack": "#334155",
        },
        "glass": {
            "background": "#F8FAFC",
            "darkBackground": "#0F172A",
            "text": "#0F172A",
            "darkText": "#F8FAFC",
            "secondary": "#64748B",
            "darkSecondary": "#CBD5E1",
            "card": "#FFFFFF",
            "darkCard": "#1E293B",
            "track": "#E2E8F0",
            "darkTrack": "#334155",
        },
    }
    theme = dict(themes.get(str(name or "clean").lower(), themes["clean"]))
    theme["accent"] = accent_color
    return theme


def _semantic_current_family():
    return _normalize_widget_family_name(_os.environ.get("WIDGET_FAMILY", MEDIUM))


def _widget_padding_edges(value, family_name=None):
    resolved = _semantic_resolve_family_variant(value)
    if resolved is None:
        pad = float(_WIDGET_DEFAULT_CONTENT_PADDING.get(family_name or _semantic_current_family(), 14))
        return (pad, pad, pad, pad)
    if isinstance(resolved, (int, float)):
        pad = float(resolved)
        return (pad, pad, pad, pad)
    if isinstance(resolved, (list, tuple)):
        values = [float(item) for item in resolved if isinstance(item, (int, float))]
        if len(values) == 1:
            return (values[0], values[0], values[0], values[0])
        if len(values) == 2:
            return (values[0], values[1], values[0], values[1])
        if len(values) >= 4:
            return (values[0], values[1], values[2], values[3])
    if isinstance(resolved, dict):
        all_value = float(resolved.get("all", 0) or 0)
        vertical = float(resolved.get("vertical", all_value) or 0)
        horizontal = float(resolved.get("horizontal", all_value) or 0)
        return (
            float(resolved.get("top", vertical) or 0),
            float(resolved.get("leading", resolved.get("left", horizontal)) or 0),
            float(resolved.get("bottom", vertical) or 0),
            float(resolved.get("trailing", resolved.get("right", horizontal)) or 0),
        )
    pad = float(_WIDGET_DEFAULT_CONTENT_PADDING.get(family_name or _semantic_current_family(), 14))
    return (pad, pad, pad, pad)


def _widget_resolved_content_size(padding=None, *, family_name=None, height=None):
    family_name = _normalize_widget_family_name(family_name or _semantic_current_family())
    budget = _WIDGET_FAMILY_BUDGETS.get(family_name, _WIDGET_FAMILY_BUDGETS[MEDIUM])
    top, leading, bottom, trailing = _widget_padding_edges(padding, family_name)
    width = max(0.0, float(budget.get("contentWidth", 338)) - leading - trailing)
    resolved_height = max(0.0, float(budget.get("contentHeight", 158)) - top - bottom)
    if height is not None:
        resolved_height = float(_semantic_resolve_family_variant(height) or height)
    return _CanvasSize(width, resolved_height, family_name)


def _semantic_family_value(default=None, **values):
    family_name = _semantic_current_family()
    if family_name in values:
        return values[family_name]
    return family_value(default, **values)


def _semantic_resolve_family_variant(value=None, values=None):
    variants = dict(values or {})
    if isinstance(value, dict):
        variant_value = dict(value)
        default = variant_value.pop("default", variant_value.pop("value", None))
        variant_value.update(variants)
        return family_value(default, **variant_value)
    if variants:
        return family_value(value, **variants)
    return value


def _semantic_font(role):
    role_name = str(role or "body").lower()
    table = {
        "title": {
            "size": _semantic_family_value(18, small=17, medium=18, large=20, rectangular=13, circular=10, inline=12),
            "weight": "semibold",
            "maxLines": 1,
            "minimumScaleFactor": 0.72,
        },
        "headline": {
            "size": _semantic_family_value(16, small=15, medium=16, large=18, rectangular=12, circular=10, inline=12),
            "weight": "semibold",
            "maxLines": 1,
            "minimumScaleFactor": 0.72,
        },
        "subheadline": {
            "size": _semantic_family_value(13, small=12, medium=13, large=14, rectangular=11, circular=9, inline=11),
            "weight": "medium",
            "maxLines": 1,
            "minimumScaleFactor": 0.72,
        },
        "caption": {
            "size": _semantic_family_value(12, small=12, medium=12, large=13, rectangular=11, circular=9, inline=11),
            "weight": "regular",
            "maxLines": 1,
            "minimumScaleFactor": 0.72,
        },
        "body": {
            "size": _semantic_family_value(14, small=13, medium=14, large=15, rectangular=12, circular=10, inline=12),
            "weight": "regular",
            "maxLines": 2,
            "minimumScaleFactor": 0.72,
        },
        "label": {
            "size": _semantic_family_value(13, small=12, medium=13, large=14, rectangular=11, circular=9, inline=11),
            "weight": "semibold",
            "maxLines": 1,
            "minimumScaleFactor": 0.72,
        },
        "detail": {
            "size": _semantic_family_value(12, small=11, medium=12, large=13, rectangular=10, circular=9, inline=10),
            "weight": "regular",
            "maxLines": 2,
            "minimumScaleFactor": 0.68,
        },
        "footnote": {
            "size": _semantic_family_value(11, small=10, medium=11, large=12, rectangular=9, circular=8, inline=10),
            "weight": "regular",
            "maxLines": 1,
            "minimumScaleFactor": 0.7,
        },
        "note": {
            "size": _semantic_family_value(12, small=11, medium=12, large=13, rectangular=10, circular=9, inline=10),
            "weight": "regular",
            "maxLines": 2,
            "minimumScaleFactor": 0.68,
        },
        "value": {
            "size": _semantic_family_value(36, small=30, medium=36, large=42, rectangular=18, circular=16, inline=12),
            "weight": "bold",
            "maxLines": 1,
            "minimumScaleFactor": 0.55,
            "design": "monospaced",
        },
        "unit": {
            "size": _semantic_family_value(15, small=13, medium=15, large=17, rectangular=11, circular=9, inline=11),
            "weight": "medium",
            "maxLines": 1,
            "minimumScaleFactor": 0.65,
        },
        "change": {
            "size": _semantic_family_value(13, small=12, medium=13, large=14, rectangular=11, circular=9, inline=11),
            "weight": "semibold",
            "maxLines": 2,
            "minimumScaleFactor": 0.7,
        },
        "badge": {
            "size": _semantic_family_value(12, small=11, medium=12, large=12, rectangular=10, circular=9, inline=11),
            "weight": "semibold",
            "maxLines": 1,
            "minimumScaleFactor": 0.75,
        },
    }
    return dict(table.get(role_name, table["body"]))


def _semantic_spacing(role="normal"):
    role_name = str(role or "normal").lower()
    table = {
        "tight": _semantic_family_value(3, small=3, medium=3, large=4, rectangular=2, circular=2, inline=1),
        "compact": _semantic_family_value(5, small=4, medium=5, large=6, rectangular=3, circular=3, inline=2),
        "normal": _semantic_family_value(7, small=6, medium=7, large=8, rectangular=4, circular=3, inline=2),
        "loose": _semantic_family_value(11, small=9, medium=11, large=12, rectangular=5, circular=4, inline=2),
        "root": _semantic_family_value(14, small=12, medium=14, large=16, rectangular=6, circular=4, inline=0),
    }
    return table.get(role_name, table["normal"])


def _semantic_color(role="primary"):
    role_name = str(role or "primary").strip().lower()
    semantic = {
        "primary": ("#111827", "#F8FAFC"),
        "label": ("#111827", "#F8FAFC"),
        "secondary": ("#64748B", "#CBD5E1"),
        "tertiary": ("#94A3B8", "#94A3B8"),
        "accent": "#2563EB",
        "info": "#2563EB",
        "success": "#16A34A",
        "warning": "#CA8A04",
        "danger": "#DC2626",
        "up": "#DC2626",
        "down": "#16A34A",
        "neutral": "#64748B",
    }
    if role_name in semantic:
        return semantic[role_name]
    return _widget_color(role, "#2563EB")


def _semantic_accent_color(value=None):
    resolved = _semantic_color(value or "accent")
    if isinstance(resolved, (list, tuple)):
        return resolved[0]
    return resolved


def _semantic_surface(value=None):
    color = _semantic_accent_color(value or "accent")
    return _semantic_surface_for_color(color)


def _semantic_surface_for_color(value=None):
    color = _semantic_accent_color(value or "accent")
    background, dark_background, border, dark_border = _widget_accent_surface(color)
    return {
        "color": color,
        "background": (background, dark_background),
        "border": (border, dark_border),
    }


def _semantic_node_color(node):
    if not _is_widget_node_mapping(node):
        return None
    color = node.get("color")
    if color:
        return color
    for child in node.get("children") or []:
        color = _semantic_node_color(child)
        if color:
            return color
    return None


def _semantic_style(name=None):
    style = str(name or "system").strip().lower()
    theme = _widget_theme(style)
    return {
        "name": style,
        "background": theme.get("background", "system"),
        "darkBackground": theme.get("darkBackground"),
        "padding": _semantic_spacing("root"),
        "spacing": _semantic_spacing("normal"),
        "text": (theme.get("text", "#111827"), theme.get("darkText", "#F8FAFC")),
        "secondary": (theme.get("secondary", "#64748B"), theme.get("darkSecondary", "#CBD5E1")),
        "card": (theme.get("card", "#FFFFFF"), theme.get("darkCard", "#1E293B")),
        "track": (theme.get("track", "#E2E8F0"), theme.get("darkTrack", "#334155")),
    }


def _semantic_chart_height(kind="line"):
    if kind == "ring":
        return _semantic_family_value(44, small=40, medium=48, large=60, rectangular=26, circular=44, inline=0)
    return _semantic_family_value(54, small=42, medium=60, large=96, rectangular=24, circular=0, inline=0)


def _semantic_format_value(value):
    return _widget_format_value(value)


def _semantic_padding_value(value=None, *, horizontal=None, vertical=None,
                            top=None, leading=None, bottom=None, trailing=None):
    if any(item is not None for item in (top, leading, bottom, trailing)):
        fallback = value if value is not None else 0
        return {
            "top": _widget_param_float(top if top is not None else (vertical if vertical is not None else fallback)),
            "leading": _widget_param_float(leading if leading is not None else (horizontal if horizontal is not None else fallback)),
            "bottom": _widget_param_float(bottom if bottom is not None else (vertical if vertical is not None else fallback)),
            "trailing": _widget_param_float(trailing if trailing is not None else (horizontal if horizontal is not None else fallback)),
        }
    if horizontal is not None or vertical is not None:
        fallback = value if value is not None else 0
        return {
            "vertical": _widget_param_float(vertical if vertical is not None else fallback),
            "horizontal": _widget_param_float(horizontal if horizontal is not None else fallback),
        }
    return value


def _semantic_family_set(values):
    if not values:
        return set()
    result = set()
    for item in values:
        if isinstance(item, (list, tuple, set)):
            result.update(_semantic_family_set(item))
        else:
            result.add(_normalize_widget_family_name(item))
    return result


def _semantic_should_include_node(node, family_name):
    if not _is_widget_node_mapping(node):
        return False
    visible = node.get("_visibleFamilies")
    hidden = node.get("_hiddenFamilies")
    if visible is not None and family_name not in set(visible):
        return False
    if hidden is not None and family_name in set(hidden):
        return False
    return True


def _semantic_show_families(node, *families):
    if not _is_widget_node_mapping(node):
        return node
    visible = set(node.get("_visibleFamilies") or [])
    family_set = _semantic_family_set(families)
    visible.update(family_set)
    hidden = set(node.get("_hiddenFamilies") or [])
    hidden.difference_update(family_set)
    node["_visibleFamilies"] = sorted(visible)
    if hidden:
        node["_hiddenFamilies"] = sorted(hidden)
    else:
        node.pop("_hiddenFamilies", None)
    return node


_WIDGET_SEMANTIC_IR_SCHEMA = "pythonide.widget.semantic.v3"

_SEMANTIC_LOWERER = _WidgetSemanticLowerer(
    is_node_mapping=_is_widget_node_mapping,
    should_include_node=_semantic_should_include_node,
)


def _semantic_ir_safe_value(value):
    return _SEMANTIC_LOWERER.safe_value(value)


def _semantic_ir_node(node, family_name, depth=1, budget=None):
    return _SEMANTIC_LOWERER.lower_node(node, family_name, depth, budget)


def _semantic_ir_background(value):
    if value is None or _is_clear_background_value(value):
        return None
    if value == "system":
        return {"system": True}
    if isinstance(value, dict) and "gradient" in value:
        result = {"gradient": [_normalize_color_token(c) for c in value.get("gradient") or []]}
        if value.get("direction"):
            result["direction"] = str(value.get("direction"))
        return result
    if _is_color_spec(value):
        return {"color": _normalize_color_spec(value)}
    light, dark = _resolve_color(value)
    result = {}
    if light:
        result["light"] = _widget_rebind_param_value(value, light)
    if dark:
        result["dark"] = dark
    if _widget_param_binding(value):
        result["_paramBindings"] = {"light": _widget_param_binding(value)}
    return result or None


def _semantic_ir_background_image(widget_obj):
    light = widget_obj._background_image
    dark = widget_obj._background_dark_image
    if not light and not dark:
        return None
    result = {}
    if light:
        result["light"] = str(light)
    if dark:
        result["dark"] = str(dark)
    result["mode"] = widget_obj._background_image_content_mode or "fill"
    result["focal"] = widget_obj._background_image_focal or "center"
    if widget_obj._background_image_overlay:
        result["overlay"] = widget_obj._background_image_overlay
    if widget_obj._background_image_dark_overlay:
        result["darkOverlay"] = widget_obj._background_image_dark_overlay
    if widget_obj._background_image_overlay_opacity is not None:
        result["overlayOpacity"] = widget_obj._background_image_overlay_opacity
    if widget_obj._background_image_scrim:
        result["scrim"] = widget_obj._background_image_scrim
    if widget_obj._background_image_scrim_opacity is not None:
        result["scrimOpacity"] = widget_obj._background_image_scrim_opacity
    return result


def _semantic_mark(node, role, slot=None):
    if _is_widget_node_mapping(node):
        node["_semanticRole"] = str(role)
        if slot is not None:
            node["_semanticSlot"] = _semantic_normalize_slot(slot)
    return node


def _semantic_role(node):
    if _is_widget_node_mapping(node):
        return node.get("_semanticRole")
    return None


def _semantic_normalize_slot(value):
    raw = str(value or "").strip()
    if not raw:
        return ""
    key = raw.replace("_", "").replace("-", "").replace(" ", "").lower()
    aliases = {
        "header": "header",
        "title": "title",
        "caption": "caption",
        "chart": "chart",
        "value": "value",
        "change": "change",
        "footer": "footer",
        "metric": "metric",
        "metrics": "metric",
        "leading": "leading",
        "trailing": "trailing",
        "top": "top",
        "topcenter": "top",
        "topleading": "topLeading",
        "topleft": "topLeading",
        "toptrailing": "topTrailing",
        "topright": "topTrailing",
        "center": "center",
        "centerleading": "leading",
        "centerleft": "leading",
        "centertrailing": "trailing",
        "centerright": "trailing",
        "bottom": "bottom",
        "bottomcenter": "bottom",
        "bottomleading": "bottomLeading",
        "bottomleft": "bottomLeading",
        "bottomtrailing": "bottomTrailing",
        "bottomright": "bottomTrailing",
    }
    return aliases.get(key, raw)


_SEMANTIC_POSITION_SLOTS = {
    "top", "topLeading", "topTrailing",
    "leading", "center", "trailing",
    "bottom", "bottomLeading", "bottomTrailing",
}

def _semantic_normalize_layout_mode(value):
    raw = str(value or "auto").strip().lower()
    aliases = {
        "": "auto",
        "auto": "auto",
        "automatic": "auto",
        "adaptive": "auto",
        "smart": "auto",
        "semantic": "auto",
        "default": "auto",
        "fixed": "fixed",
        "manual": "fixed",
        "raw": "fixed",
        "none": "fixed",
    }
    return aliases.get(raw, "auto")


def _semantic_position_container_align(slot):
    if slot in {"top", "bottom", "center"}:
        return "center"
    if slot in {"topTrailing", "trailing", "bottomTrailing"}:
        return "trailing"
    return "leading"


def _widget_apply_theme_background(widget, theme):
    background = theme.get("background")
    dark_background = theme.get("darkBackground")
    if background == "system":
        widget._background = "system"
    elif background and dark_background:
        widget._background = (background, dark_background)
    elif background:
        widget._background = background


def _widget_png_bytes(width, height, pixels):
    import struct as _struct
    import zlib as _zlib

    def chunk(kind, data):
        return (
            _struct.pack(">I", len(data)) + kind + data +
            _struct.pack(">I", _zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = bytearray()
    for y in range(height):
        raw.append(0)
        row_start = y * width * 4
        raw.extend(pixels[row_start:row_start + width * 4])
    return (
        b"\x89PNG\r\n\x1a\n" +
        chunk(b"IHDR", _struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
        chunk(b"IDAT", _zlib.compress(bytes(raw), 9)) +
        chunk(b"IEND", b"")
    )


def _widget_rgba(color, alpha=255):
    raw = _widget_color(color).strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    try:
        r = int(raw[0:2], 16)
        g = int(raw[2:4], 16)
        b = int(raw[4:6], 16)
        return r, g, b, alpha
    except (ValueError, IndexError):
        return 37, 99, 235, alpha


def _widget_draw_pixel(pixels, width, height, x, y, rgba):
    if 0 <= x < width and 0 <= y < height:
        idx = (y * width + x) * 4
        pixels[idx:idx + 4] = bytes(rgba)


def _widget_draw_line(pixels, width, height, x0, y0, x1, y1, rgba, thickness=2):
    x0, y0, x1, y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
    dx = abs(x1 - x0)
    sx = 1 if x0 < x1 else -1
    dy = -abs(y1 - y0)
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    while True:
        radius = max(0, int(thickness) - 1)
        for ox in range(-radius, radius + 1):
            for oy in range(-radius, radius + 1):
                _widget_draw_pixel(pixels, width, height, x0 + ox, y0 + oy, rgba)
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def _widget_sparkline_png(data, *, width=220, height=64, color="#2563EB", fill=True, guide_lines=0):
    values = _widget_numeric_list(data)
    width = max(24, int(width))
    height = max(18, int(height))
    pixels = bytearray(width * height * 4)
    if len(values) < 2:
        return _widget_png_bytes(width, height, pixels)

    pad_x = 4
    pad_y = 5
    lo = min(values)
    hi = max(values)
    span = hi - lo
    usable_w = max(1, width - pad_x * 2)
    usable_h = max(1, height - pad_y * 2)
    points = []
    for index, value in enumerate(values):
        x = pad_x + usable_w * index / max(1, len(values) - 1)
        y_ratio = 0.5 if span == 0 else (value - lo) / span
        y = pad_y + usable_h * (1 - y_ratio)
        points.append((x, y))

    line_rgba = _widget_rgba(color, 255)
    fill_rgba = _widget_rgba(color, 34)
    grid_rgba = (148, 163, 184, 34)
    guide_count = max(0, min(6, _widget_int(guide_lines, 0)))
    for guide_index in range(1, guide_count + 1):
        grid_y = height * guide_index / (guide_count + 1)
        for x in range(pad_x, width - pad_x + 1):
            if x % 3 != 1:
                _widget_draw_pixel(pixels, width, height, x, int(round(grid_y)), grid_rgba)

    if fill:
        baseline = height - pad_y
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            left = int(round(min(x0, x1)))
            right = int(round(max(x0, x1)))
            for x in range(left, right + 1):
                ratio = 0 if x1 == x0 else (x - x0) / (x1 - x0)
                y = y0 + (y1 - y0) * ratio
                for yy in range(int(round(y)), baseline + 1):
                    _widget_draw_pixel(pixels, width, height, x, yy, fill_rgba)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        _widget_draw_line(pixels, width, height, x0, y0, x1, y1, line_rgba, thickness=3)
    for x, y in (points[0], points[-1]):
        _widget_draw_line(pixels, width, height, x - 2, y, x + 2, y, (255, 255, 255, 230), thickness=3)
        _widget_draw_line(pixels, width, height, x - 1, y, x + 1, y, line_rgba, thickness=2)
    return _widget_png_bytes(width, height, pixels)


def _widget_add_sparkline(
    widget,
    data,
    *,
    color=None,
    width=None,
    height=44,
    fill=True,
    show_points=False,
    line_width=None,
):
    values = _widget_numeric_list(data)
    if len(values) < 2:
        widget.progress(0, color=color, height=4)
        return
    chart_height = int(height or 44)
    node = _widget_node(
        "sparkline",
        chartType="sparkline",
        values=values,
        height=chart_height,
        color=_widget_color(color, "#2563EB"),
        minValue=min(values),
        maxValue=max(values),
        fill=bool(fill),
        showPoints=bool(show_points),
    )
    if width is not None:
        node["frame"] = {
            "width": _widget_rebind_param_number(width, int(width)),
            "height": _widget_rebind_param_number(height, chart_height),
        }
    if line_width is not None:
        node["lineWidth"] = _widget_rebind_param_float(line_width, _widget_float(line_width, 2.5))
    widget._add(node)



class _ContainerContext:
    """with 语句上下文，进入/退出容器节点。"""
    __slots__ = ("_widget", "_node")

    def __init__(self, widget, node):
        self._widget = widget
        self._node = node

    def __enter__(self):
        self._widget._stack.append(self._node)
        return self

    def __exit__(self, *_):
        self._widget._stack.pop()

    def __getattr__(self, name):
        """Forward drawing calls such as ``c.text(...)`` to the owning widget."""
        attr = getattr(self._widget, name)
        if callable(attr):
            return attr
        raise AttributeError(name)

    def shadow(self, color="#000000", radius=4, x=0, y=2):
        self._widget._set_shadow(self._node, color, radius, x, y)
        return self

    def background(self, value):
        self._widget._set_background(self._node, value)
        return self

    def overlay(self, color="#000000", opacity=0.18):
        self._widget._set_overlay(self._node, color, opacity)
        return self

    def overlay_view(self, align="center"):
        return self._widget._decoration_context(self._node, "overlayChildren", align)

    def clip(self, kind="roundedRectangle", corner_radius=None):
        self._widget._set_clip(self._node, kind, corner_radius)
        return self

    def mask(self, kind="roundedRectangle", corner_radius=None):
        self._widget._set_mask(self._node, kind, corner_radius)
        return self

    def clip_shape(self, kind="roundedRectangle", corner_radius=None):
        return self.clip(kind, corner_radius)

    def reverse_mask(self, kind="roundedRectangle", corner_radius=None):
        self._widget._set_reverse_mask(self._node, kind, corner_radius)
        return self

    def mask_view(self, align="center"):
        return self._widget._decoration_context(self._node, "maskChildren", align)

    def link(self, url):
        self._widget._set_link(self._node, url)
        return self

    def accessibility(self, label=None, value=None, hint=None, hidden=None):
        self._widget._set_accessibility(self._node, label, value, hint, hidden)
        return self

    def animation(self, value="default"):
        self._node["animation"] = str(value)
        return self

    def content_transition(self, value="opacity"):
        self._node["contentTransition"] = str(value)
        return self

    def transition(self, value="opacity", edge=None):
        self._node["transition"] = str(value)
        if edge is not None:
            self._node["transitionEdge"] = str(edge)
        return self

    def id(self, value):
        self._node["identity"] = str(value)
        return self

    def invalidatable(self, enabled=True):
        self._node["invalidatable"] = bool(enabled)
        return self

    def plain(self, enabled=True):
        self._node["controlStyle"] = "plain" if enabled else "automatic"
        return self

    def button_style(self, value="plain"):
        return self.control_style(value)

    def toggle_style(self, value="checkbox"):
        return self.control_style(value)

    def control_style(self, value="plain"):
        self._node["controlStyle"] = str(value or "plain")
        return self

    def control_layout(self, value="overlay"):
        self._node["controlLayout"] = str(value or "overlay")
        return self

    def pressed(self, **style):
        visual = _widget_control_visual_style(style)
        if visual:
            self._node["pressedStyle"] = visual
        return self

    def normal(self, **style):
        visual = _widget_control_visual_style(style)
        if visual:
            self._node["normalStyle"] = visual
        return self

    def checked_marker(self, state=None, item=None, *, checked=None,
                       color="#F59E0B", dark_color=None, width=None,
                       width2=None, height=None, tilt=None, drift=None):
        """Render a hand-drawn completion mark when a button/list item is checked."""
        self._node["checkedStyle"] = "marker"
        if state is not None:
            key = getattr(state, "key", None)
            if key:
                self._node["stateKey"] = str(key)
                self._node["stateType"] = getattr(state, "state_type", "list") or "list"
                default = getattr(state, "default", None)
                if default is not None:
                    self._node["stateDefault"] = default
        if item is not None:
            self._node["stateItem"] = str(_widget_json_scalar(item))
        if checked is not None:
            self._node["checked"] = bool(checked)
        self._widget._set_color(self._node, "checkedColor", color)
        if dark_color is not None:
            _, dark = _resolve_color(dark_color)
            if dark:
                self._node["darkCheckedColor"] = dark
            else:
                self._node["darkCheckedColor"] = _normalize_color_token(dark_color)
        if height is not None:
            self._node["checkedMarkHeight"] = _widget_param_float(height)
        if width is not None:
            self._node["checkedMarkWidth"] = _widget_param_float(width)
        if width2 is not None:
            self._node["checkedMarkWidth2"] = _widget_param_float(width2)
        if tilt is not None:
            self._node["checkedMarkTilt"] = _widget_param_float(tilt)
        if drift is not None:
            self._node["checkedMarkDrift"] = _widget_param_float(drift)
        return self

    def intent(self, action):
        self._widget._set_action(self._node, action)
        return self

    def rotation(self, degrees):
        self._node["rotation"] = float(degrees)
        return self

    def rotate(self, degrees):
        return self.rotation(degrees)

    def scale(self, value):
        self._node["scale"] = float(value)
        return self

    def accentable(self, enabled=True):
        self._node["accentable"] = bool(enabled)
        return self

    def privacy_sensitive(self, enabled=True):
        self._node["privacySensitive"] = bool(enabled)
        return self

    def redacted(self, reason="placeholder"):
        self._node["redacted"] = str(reason or "placeholder")
        return self

    def capsule(self, tone=None, padding=None):
        color = tone if tone is not None else _semantic_node_color(self._node)
        surface = _semantic_surface_for_color(color)
        self._widget._set_background(self._node, surface["background"])
        if padding is None and "padding" not in self._node:
            padding = [_semantic_spacing("tight"), _semantic_spacing("compact")]
        if padding is not None:
            self._node["padding"] = padding
        self._node["cornerRadius"] = 999
        return self

    def soft_background(self, tone=None, corner_radius=None, padding=None):
        color = tone if tone is not None else _semantic_node_color(self._node)
        surface = _semantic_surface_for_color(color)
        self._widget._set_background(self._node, surface["background"])
        if padding is None and "padding" not in self._node:
            padding = _semantic_spacing("compact")
        if padding is not None:
            self._node["padding"] = padding
        if corner_radius is None:
            corner_radius = _semantic_family_value(8, small=7, medium=8, large=10, rectangular=6, circular=999, inline=0)
        if corner_radius is not None:
            self._node["cornerRadius"] = corner_radius
        return self

    def slot(self, value):
        self._node["_semanticSlot"] = _semantic_normalize_slot(value)
        return self

    def alignment(self, value):
        self._node["align"] = str(value)
        frame = dict(self._node.get("frame") or {})
        frame["alignment"] = str(value)
        self._widget._set_frame(self._node, frame)
        return self

    def place(self, x=None, y=None, unit="relative"):
        self._widget._set_place(self._node, x, y, unit)
        return self

    def position(self, x=None, y=None, unit="points"):
        self._widget._set_place(self._node, x, y, unit)
        return self

    def pixel_perfect_center(self, enabled=True):
        self._node["pixelPerfectCenter"] = bool(enabled)
        return self

    def frame(self, **kwargs):
        self._widget._set_frame(self._node, kwargs)
        return self

    def offset(self, x=0, y=0):
        self._widget._set_offset(self._node, x, y)
        return self

    def layout_priority(self, value=1):
        self._widget._set_layout_priority(self._node, value)
        return self

    def fixed_size(self, horizontal=True, vertical=True):
        self._widget._set_fixed_size(self._node, horizontal, vertical)
        return self

    def importance(self, value="primary"):
        self._node["importance"] = str(value)
        return self

    def preserve(self, enabled=True):
        self._node["preserveInOverflow"] = bool(enabled)
        if enabled and "importance" not in self._node:
            self._node["importance"] = "primary"
        return self

    def overflow(self, action=None, *, importance=None, preserve=None):
        if action is not None:
            self._node["overflowAction"] = str(action)
        if importance is not None:
            self._node["importance"] = str(importance)
        if preserve is not None:
            self.preserve(preserve)
        return self

    def hide(self, *families):
        hidden = set(self._node.get("_hiddenFamilies") or [])
        family_set = _semantic_family_set(families)
        hidden.update(family_set)
        visible = set(self._node.get("_visibleFamilies") or [])
        visible.difference_update(family_set)
        self._node["_hiddenFamilies"] = sorted(hidden)
        if visible:
            self._node["_visibleFamilies"] = sorted(visible)
        else:
            self._node.pop("_visibleFamilies", None)
        return self

    def _show_families(self, *families):
        _semantic_show_families(self._node, *families)
        return self


class _CanvasSize:
    """Resolved point size for the current widget canvas."""
    __slots__ = ("width", "height", "family")

    def __init__(self, width, height, family):
        self.width = float(width)
        self.height = float(height)
        self.family = str(family)

    def __iter__(self):
        yield self.width
        yield self.height

    def __repr__(self):
        return f"CanvasSize(width={self.width:g}, height={self.height:g}, family={self.family!r})"


class _WidgetContext:
    """Current WidgetKit family and point size exposed to user scripts."""
    __slots__ = ("family", "width", "height", "content_width", "content_height")

    def __init__(self, family=None, padding=None):
        family_name = _normalize_widget_family_name(family or _semantic_current_family())
        budget = _WIDGET_FAMILY_BUDGETS.get(family_name, _WIDGET_FAMILY_BUDGETS[MEDIUM])
        self.family = family_name
        self.width = float(budget.get("contentWidth", 338))
        self.height = float(budget.get("contentHeight", 158))
        top, leading, bottom, trailing = _widget_padding_edges(padding, family_name)
        self.content_width = max(0.0, self.width - leading - trailing)
        self.content_height = max(0.0, self.height - top - bottom)

    @property
    def size(self):
        return _CanvasSize(self.width, self.height, self.family)

    @property
    def content_size(self):
        return _CanvasSize(self.content_width, self.content_height, self.family)

    def is_family(self, *families):
        return self.family in _semantic_family_set(families)

    def value(self, default=None, **values):
        return family_value(default, **values)

    def __repr__(self):
        return (
            f"WidgetContext(family={self.family!r}, width={self.width:g}, "
            f"height={self.height:g}, content_width={self.content_width:g}, "
            f"content_height={self.content_height:g})"
        )


class _WidgetRuntimeContext:
    """Dynamic module-level context: widget.context.family/width/height."""
    __slots__ = ("_padding",)

    def __init__(self, padding=None):
        self._padding = padding

    def _current(self):
        return _WidgetContext(_semantic_current_family(), padding=self._padding)

    def for_padding(self, padding=None):
        return _WidgetRuntimeContext(padding)

    @property
    def family(self):
        return self._current().family

    @property
    def width(self):
        return self._current().width

    @property
    def height(self):
        return self._current().height

    @property
    def content_width(self):
        return self._current().content_width

    @property
    def content_height(self):
        return self._current().content_height

    @property
    def size(self):
        return self._current().size

    @property
    def content_size(self):
        return self._current().content_size

    def is_family(self, *families):
        return self._current().is_family(*families)

    def value(self, default=None, **values):
        return self._current().value(default, **values)

    def __repr__(self):
        return repr(self._current())


context = _WidgetRuntimeContext()


class _CanvasFrame:
    """A point-based frame usable with node.frame(...).place(...)."""
    __slots__ = ("x", "y", "width", "height")

    def __init__(self, x, y, width, height):
        self.x = float(x)
        self.y = float(y)
        self.width = max(0.0, float(width))
        self.height = max(0.0, float(height))

    @property
    def center_x(self):
        return self.x + self.width / 2.0

    @property
    def center_y(self):
        return self.y + self.height / 2.0

    @property
    def center(self):
        return (self.center_x, self.center_y)

    @property
    def frame(self):
        return {"width": self.width, "height": self.height}

    def inset(self, value=0, *, horizontal=None, vertical=None,
              top=None, leading=None, bottom=None, trailing=None):
        all_value = 0.0 if value is None else float(value)
        horizontal_value = all_value if horizontal is None else float(horizontal)
        vertical_value = all_value if vertical is None else float(vertical)
        top_value = vertical_value if top is None else float(top)
        leading_value = horizontal_value if leading is None else float(leading)
        bottom_value = vertical_value if bottom is None else float(bottom)
        trailing_value = horizontal_value if trailing is None else float(trailing)
        return _CanvasFrame(
            self.x + leading_value,
            self.y + top_value,
            max(0.0, self.width - leading_value - trailing_value),
            max(0.0, self.height - top_value - bottom_value),
        )

    def apply(self, target):
        target.frame(width=self.width, height=self.height)
        target.place(self.center_x, self.center_y, unit="points")
        return target

    def __repr__(self):
        return (
            f"CanvasFrame(x={self.x:g}, y={self.y:g}, "
            f"width={self.width:g}, height={self.height:g})"
        )


class _CanvasGrid:
    """Point-based grid calculator for exact widget layouts."""
    __slots__ = (
        "bounds", "rows", "columns", "gap", "row_gap", "column_gap",
        "line_width", "border", "cell_width", "cell_height",
    )

    def __init__(self, bounds, rows, columns, gap=0, row_gap=None,
                 column_gap=None, line_width=None, border=False):
        self.bounds = bounds
        self.rows = max(1, int(rows))
        self.columns = max(1, int(columns))
        self.gap = max(0.0, float(gap or 0))
        self.row_gap = self.gap if row_gap is None else max(0.0, float(row_gap))
        self.column_gap = self.gap if column_gap is None else max(0.0, float(column_gap))
        self.line_width = max(0.0, float(self.gap if line_width is None else line_width))
        self.border = bool(border)

        horizontal_units = self.columns - 1
        vertical_units = self.rows - 1
        if self.border:
            horizontal_units = self.columns + 1
            vertical_units = self.rows + 1
        self.cell_width = max(
            0.0,
            (self.bounds.width - self.column_gap * horizontal_units) / self.columns,
        )
        self.cell_height = max(
            0.0,
            (self.bounds.height - self.row_gap * vertical_units) / self.rows,
        )

    def cell(self, index=None, column=None, row=None, *,
             col=None, row_span=1, column_span=1, col_span=None, inset=0):
        if index is not None and (row is None and column is None and col is None):
            row = int(index) // self.columns
            column = int(index) % self.columns
        if column is None:
            column = col
        if column is None or row is None:
            raise ValueError("Canvas grid cell requires index or row/column.")
        row = max(0, min(self.rows - 1, int(row)))
        column = max(0, min(self.columns - 1, int(column)))
        if col_span is not None:
            column_span = col_span
        row_span = max(1, min(self.rows - row, int(row_span)))
        column_span = max(1, min(self.columns - column, int(column_span)))

        leading_gap = self.column_gap if self.border else 0.0
        top_gap = self.row_gap if self.border else 0.0
        x = self.bounds.x + leading_gap + column * (self.cell_width + self.column_gap)
        y = self.bounds.y + top_gap + row * (self.cell_height + self.row_gap)
        width = self.cell_width * column_span + self.column_gap * max(0, column_span - 1)
        height = self.cell_height * row_span + self.row_gap * max(0, row_span - 1)
        return _CanvasFrame(x, y, width, height).inset(inset)

    def horizontal_rule(self, index, thickness=None):
        line = self.line_width if thickness is None else float(thickness)
        if not self.border:
            y = self.bounds.y + self.cell_height + (int(index) - 1) * (self.cell_height + self.row_gap)
        else:
            y = self.bounds.y + int(index) * (self.cell_height + self.row_gap)
        return _CanvasFrame(self.bounds.x, y, self.bounds.width, line)

    def vertical_rule(self, index, thickness=None):
        line = self.line_width if thickness is None else float(thickness)
        if not self.border:
            x = self.bounds.x + self.cell_width + (int(index) - 1) * (self.cell_width + self.column_gap)
        else:
            x = self.bounds.x + int(index) * (self.cell_width + self.column_gap)
        return _CanvasFrame(x, self.bounds.y, line, self.bounds.height)

    def horizontal_rules(self, thickness=None):
        if self.border:
            return [self.horizontal_rule(i, thickness) for i in range(self.rows + 1)]
        return [self.horizontal_rule(i, thickness) for i in range(1, self.rows)]

    def vertical_rules(self, thickness=None):
        if self.border:
            return [self.vertical_rule(i, thickness) for i in range(self.columns + 1)]
        return [self.vertical_rule(i, thickness) for i in range(1, self.columns)]


class _CanvasContext(_ContainerContext):
    """Structured exact-layout surface under the canonical Widget() API."""
    __slots__ = ("size",)

    def __init__(self, widget, node, size):
        super().__init__(widget, node)
        self.size = size

    def frame(self, x=0, y=0, width=None, height=None, *, inset=0):
        width = self.size.width if width is None else width
        height = self.size.height if height is None else height
        return _CanvasFrame(x, y, width, height).inset(inset)

    def grid(self, rows, columns, *, padding=0, gap=0, row_gap=None,
             column_gap=None, line_width=None, border=False, x=0, y=0,
             width=None, height=None):
        bounds = self.frame(
            x=x,
            y=y,
            width=self.size.width if width is None else width,
            height=self.size.height if height is None else height,
        ).inset(padding)
        return _CanvasGrid(
            bounds,
            rows=rows,
            columns=columns,
            gap=gap,
            row_gap=row_gap,
            column_gap=column_gap,
            line_width=line_width,
            border=border,
        )

    def place_in(self, target, frame):
        return frame.apply(target)

    def rect_in(self, frame, color=None, *, corner_radius=None, opacity=None):
        return frame.apply(self._widget.rect(
            color=color,
            corner_radius=corner_radius,
            opacity=opacity,
        ))

    def line(self, x1, y1, x2, y2, color=None, *, width=1,
             opacity=None, cap=None, join=None, dash=None,
             miter_limit=None):
        """Draw one explicit canvas line in point coordinates."""
        handle = self._widget.path(
            [(x1, y1), (x2, y2)],
            stroke=color,
            line_width=width,
            height=self.size.height,
            coordinate_space="points",
            opacity=opacity,
            line_cap=cap,
            line_join=join,
            dash=dash,
            miter_limit=miter_limit,
        )
        handle.frame(width=self.size.width, height=self.size.height)
        handle.place(self.size.width / 2.0, self.size.height / 2.0, unit="points")
        return handle


class _TableContext(_ContainerContext):
    """Exact table surface: one native grid stroke plus positioned cell slots."""
    __slots__ = ("rows", "columns")

    def __init__(self, widget, node, rows, columns):
        super().__init__(widget, node)
        self.rows = max(1, int(rows))
        self.columns = max(1, int(columns))

    def cell(self, row, column=None, *, col=None, row_span=1,
             column_span=1, col_span=None, inset=None, align="center"):
        if column is None:
            column = col
        if column is None:
            raise ValueError("table.cell() requires row and column.")
        row = max(0, min(self.rows - 1, int(row)))
        column = max(0, min(self.columns - 1, int(column)))
        if col_span is not None:
            column_span = col_span
        row_span = max(1, min(self.rows - row, int(row_span)))
        column_span = max(1, min(self.columns - column, int(column_span)))
        node = _widget_node(
            "tableCell",
            children=[],
            row=row,
            column=column,
            rowSpan=row_span,
            columnSpan=column_span,
            align=str(align or "center"),
        )
        if inset is not None:
            node["cellInset"] = float(inset)
        typed_node = self._node.append_child(node) if isinstance(self._node, _WidgetNode) else _WidgetNode.coerce(node)
        if not isinstance(self._node, _WidgetNode):
            self._node.setdefault("children", []).append(typed_node)
        return _ContainerContext(self._widget, typed_node)


class _WidgetNodeHandle:
    """Chainable handle returned by Widget primitive methods."""
    __slots__ = ("_widget", "_node")

    def __init__(self, widget, node):
        self._widget = widget
        self._node = node

    def __enter__(self):
        children = self._node.get("children")
        if not isinstance(children, list):
            children = []
            self._node["children"] = children
        self._widget._stack.append(self._node)
        return self

    def __exit__(self, *_):
        self._widget._stack.pop()

    def _set_color(self, value, key="color"):
        self._widget._set_color(self._node, key, value)
        return self

    def _set_background(self, value):
        self._widget._set_background(self._node, value)
        return self

    def _set_frame(self, frame):
        self._widget._set_frame(self._node, frame)
        return self

    def color(self, value):
        color_value = _widget_color_like(value) if isinstance(value, (list, tuple)) else _semantic_color(value)
        self._widget._set_color(self._node, "color", color_value)
        return self

    def tone(self, value):
        self._widget._set_color(self._node, "color", _semantic_color(value))
        return self

    def font(self, value=None, *, size=None, weight=None, **size_values):
        if value is not None:
            resolved_value = _semantic_resolve_family_variant(value)
            if isinstance(resolved_value, (int, float)):
                self._node["size"] = _widget_rebind_param_float(resolved_value, resolved_value)
            else:
                style = _semantic_font(resolved_value)
                for key, style_value in style.items():
                    if key == "maxLines":
                        self._node["maxLines"] = style_value
                    elif key == "minimumScaleFactor":
                        self._node["minimumScaleFactor"] = style_value
                    else:
                        self._node[key] = style_value
        resolved_size = _semantic_resolve_family_variant(size, size_values)
        if resolved_size is not None:
            self._node["size"] = _widget_rebind_param_float(resolved_size, resolved_size)
        if weight is not None:
            self._node["weight"] = str(weight)
        return self

    def font_style(self, style):
        return self.font(style)

    def font_size(self, size):
        return self.font(size=size)

    def font_weight(self, weight):
        self._node["weight"] = str(weight)
        return self

    def font_width(self, width):
        self._node["fontWidth"] = _widget_rebind_param_string(width, width)
        return self

    def monospaced(self, enabled=True):
        if enabled:
            self._node["design"] = "monospaced"
        elif self._node.get("design") == "monospaced":
            self._node.pop("design", None)
        return self

    def monospaced_digit(self, enabled=True):
        self._node["monospacedDigit"] = bool(enabled)
        if enabled:
            self._node["design"] = "monospaced"
        return self

    def compressed(self, enabled=True):
        if enabled:
            current = _widget_float(self._node.get("minimumScaleFactor"), 0.72)
            self._node["minimumScaleFactor"] = min(current, 0.62)
            current_lines = _widget_int(self._node.get("maxLines"), 0)
            if current_lines <= 0 or current_lines > 1:
                self._node["maxLines"] = 1
            self._node["layoutPriority"] = max(_widget_float(self._node.get("layoutPriority"), 0), 1.0)
        return self

    def height(self, value=None, **values):
        resolved = _semantic_resolve_family_variant(value, values)
        if resolved is None:
            return self
        height = _widget_rebind_param_number(resolved, resolved)
        self._node["height"] = height
        frame = dict(self._node.get("frame") or {})
        frame["height"] = height
        self._widget._set_frame(self._node, frame)
        return self

    def width(self, value=None, **values):
        resolved = _semantic_resolve_family_variant(value, values)
        if resolved is None:
            return self
        width = _widget_rebind_param_number(resolved, resolved)
        frame = dict(self._node.get("frame") or {})
        frame["width"] = width
        self._widget._set_frame(self._node, frame)
        return self

    def padding(self, value=None, *, horizontal=None, vertical=None,
                top=None, leading=None, bottom=None, trailing=None):
        resolved = _semantic_padding_value(
            value,
            horizontal=horizontal,
            vertical=vertical,
            top=top,
            leading=leading,
            bottom=bottom,
            trailing=trailing,
        )
        if resolved is not None:
            self._node["padding"] = resolved
        return self

    def align(self, value):
        alignment = str(value)
        self._node["align"] = alignment
        slot = _semantic_normalize_slot(alignment)
        if self._widget._style is not None and slot in {
            "top", "topLeading", "topTrailing",
            "bottom", "bottomLeading", "bottomTrailing",
        }:
            self._node["_semanticSlot"] = slot
        frame = dict(self._node.get("frame") or {})
        if "alignment" not in frame:
            frame["alignment"] = alignment
            self._widget._set_frame(self._node, frame)
        return self

    def corner_radius(self, value):
        self._node["cornerRadius"] = _widget_param_float(value)
        return self

    def opacity(self, value):
        self._node["opacity"] = _widget_param_float(value, 1.0, minimum=0.0, maximum=1.0)
        return self

    def guide_lines(self, count=True, color=None):
        """Show chart guide/grid lines for line and bar charts.

        Guide lines are off by default to keep widgets visually quiet. Pass
        True for two lines, False for none, or an integer count.
        """
        if isinstance(count, bool):
            guide_count = 2 if count else 0
        elif count is None:
            guide_count = 0
        else:
            guide_count = int(count)
        self._node["guideLines"] = max(0, min(6, guide_count))
        if color is not None:
            self.track_color(color)
        return self

    def grid(self, count=True, color=None):
        return self.guide_lines(count=count, color=color)

    def points(self, enabled=True):
        self._node["showPoints"] = bool(enabled)
        return self

    def fill(self, enabled=True):
        self._node["fill"] = bool(enabled)
        return self

    def line_width(self, value):
        self._node["lineWidth"] = _widget_rebind_param_float(value, _widget_line_width(value, 1.0))
        return self

    def stroke(self, color=None, *, width=None, dash=None, cap=None,
               join=None, miter_limit=None):
        if color is not None:
            self._widget._set_color(self._node, "strokeColor", color)
        if width is not None:
            self._node["lineWidth"] = _widget_rebind_param_float(width, _widget_line_width(width, 1.0))
        if dash is not None:
            self._node["dash"] = [float(item) for item in list(dash or [])]
        cap_value = _widget_normalize_line_cap(cap)
        if cap_value is not None:
            self._node["lineCap"] = cap_value
        join_value = _widget_normalize_line_join(join)
        if join_value is not None:
            self._node["lineJoin"] = join_value
        if miter_limit is not None:
            self._node["miterLimit"] = float(miter_limit)
        return self

    def fill_color(self, value):
        self._widget._set_color(self._node, "fillColor", value)
        return self

    def track_color(self, value):
        color_value = _widget_color_like(value) if isinstance(value, (list, tuple)) else _semantic_color(value)
        self._widget._set_color(self._node, "trackColor", color_value)
        return self

    def bar_spacing(self, value):
        self._node["barSpacing"] = _widget_param_float(value)
        return self

    def segment_colors(self, colors):
        light_values, dark_values = _resolve_segment_color_list(colors)
        if light_values:
            self._node["segmentColors"] = light_values
        if dark_values:
            self._node["darkSegmentColors"] = dark_values
        else:
            self._node.pop("darkSegmentColors", None)
        return self

    def baseline(self, value=0, color=None):
        self._widget._set_chart_rule(self._node, "baseline", value, color)
        return self

    def threshold(self, value, color=None):
        self._widget._set_chart_rule(self._node, "threshold", value, color)
        return self

    def labels(self, start=None, end=None, color=None):
        self._widget._set_chart_labels(self._node, start, end, color)
        return self

    def line_limit(self, value):
        self._node["maxLines"] = int(value)
        return self

    def min_scale(self, value):
        self._node["minimumScaleFactor"] = _widget_rebind_param_float(value, max(0.1, min(1.0, float(value))))
        return self

    def animation(self, value="default", *, duration=None, value_by=None):
        self._node["animation"] = str(value)
        if duration is not None:
            self._node["animationDuration"] = float(duration)
        if value_by is not None:
            self._node["animationValue"] = str(value_by)
        return self

    def content_transition(self, value="opacity"):
        self._node["contentTransition"] = str(value)
        return self

    def transition(self, value="opacity", edge=None):
        self._node["transition"] = str(value)
        if edge is not None:
            self._node["transitionEdge"] = str(edge)
        return self

    def id(self, value):
        self._node["identity"] = str(value)
        return self

    def invalidatable(self, enabled=True):
        self._node["invalidatable"] = bool(enabled)
        return self

    def plain(self, enabled=True):
        self._node["controlStyle"] = "plain" if enabled else "automatic"
        return self

    def button_style(self, value="plain"):
        return self.control_style(value)

    def toggle_style(self, value="checkbox"):
        return self.control_style(value)

    def control_style(self, value="plain"):
        self._node["controlStyle"] = str(value or "plain")
        return self

    def control_layout(self, value="overlay"):
        self._node["controlLayout"] = str(value or "overlay")
        return self

    def pressed(self, **style):
        visual = _widget_control_visual_style(style)
        if visual:
            self._node["pressedStyle"] = visual
        return self

    def normal(self, **style):
        visual = _widget_control_visual_style(style)
        if visual:
            self._node["normalStyle"] = visual
        return self

    def checked_marker(self, state=None, item=None, *, checked=None,
                       color="#F59E0B", dark_color=None, width=None,
                       width2=None, height=None, tilt=None, drift=None):
        """Render a hand-drawn completion mark when a button/list item is checked."""
        self._node["checkedStyle"] = "marker"
        if state is not None:
            key = getattr(state, "key", None)
            if key:
                self._node["stateKey"] = str(key)
                self._node["stateType"] = getattr(state, "state_type", "list") or "list"
                default = getattr(state, "default", None)
                if default is not None:
                    self._node["stateDefault"] = default
        if item is not None:
            self._node["stateItem"] = str(_widget_json_scalar(item))
        if checked is not None:
            self._node["checked"] = bool(checked)
        self._widget._set_color(self._node, "checkedColor", color)
        if dark_color is not None:
            _, dark = _resolve_color(dark_color)
            if dark:
                self._node["darkCheckedColor"] = dark
            else:
                self._node["darkCheckedColor"] = _normalize_color_token(dark_color)
        if height is not None:
            self._node["checkedMarkHeight"] = _widget_param_float(height)
        if width is not None:
            self._node["checkedMarkWidth"] = _widget_param_float(width)
        if width2 is not None:
            self._node["checkedMarkWidth2"] = _widget_param_float(width2)
        if tilt is not None:
            self._node["checkedMarkTilt"] = _widget_param_float(tilt)
        if drift is not None:
            self._node["checkedMarkDrift"] = _widget_param_float(drift)
        return self

    def intent(self, action):
        self._widget._set_action(self._node, action)
        return self

    def rotation(self, degrees):
        self._node["rotation"] = float(degrees)
        return self

    def rotate(self, degrees):
        return self.rotation(degrees)

    def scale(self, value):
        if isinstance(value, str) and str(value).strip().lower() in {"small", "medium", "large"}:
            self._node["symbolScale"] = str(value).strip().lower()
        else:
            self._node["scale"] = float(value)
        return self

    def rendering(self, mode, colors=None):
        rendering = _widget_normalize_symbol_rendering(mode)
        if rendering is not None:
            self._node["symbolRenderingMode"] = rendering
            self._node["renderingMode"] = rendering
        if colors is not None:
            self.palette(colors)
        return self

    def palette(self, colors):
        self._node["paletteColors"] = [_normalize_color_token(c) for c in list(colors or [])]
        if self._node.get("paletteColors"):
            self._node["symbolRenderingMode"] = "palette"
        return self

    def variant(self, value):
        self._node["symbolVariant"] = str(value)
        return self

    def accentable(self, enabled=True):
        self._node["accentable"] = bool(enabled)
        return self

    def privacy_sensitive(self, enabled=True):
        self._node["privacySensitive"] = bool(enabled)
        return self

    def redacted(self, reason="placeholder"):
        self._node["redacted"] = str(reason or "placeholder")
        return self

    def shadow(self, color="#000000", radius=4, x=0, y=2):
        self._widget._set_shadow(self._node, color, radius, x, y)
        return self

    def background(self, value):
        self._widget._set_background(self._node, value)
        return self

    def overlay(self, color="#000000", opacity=0.18):
        self._widget._set_overlay(self._node, color, opacity)
        return self

    def overlay_view(self, align="center"):
        return self._widget._decoration_context(self._node, "overlayChildren", align)

    def clip(self, kind="roundedRectangle", corner_radius=None):
        self._widget._set_clip(self._node, kind, corner_radius)
        return self

    def mask(self, kind="roundedRectangle", corner_radius=None):
        self._widget._set_mask(self._node, kind, corner_radius)
        return self

    def clip_shape(self, kind="roundedRectangle", corner_radius=None):
        return self.clip(kind, corner_radius)

    def reverse_mask(self, kind="roundedRectangle", corner_radius=None):
        self._widget._set_reverse_mask(self._node, kind, corner_radius)
        return self

    def mask_view(self, align="center"):
        return self._widget._decoration_context(self._node, "maskChildren", align)

    def link(self, url):
        self._widget._set_link(self._node, url)
        return self

    def accessibility(self, label=None, value=None, hint=None, hidden=None):
        self._widget._set_accessibility(self._node, label, value, hint, hidden)
        return self

    def capsule(self, tone=None, padding=None):
        color = tone if tone is not None else _semantic_node_color(self._node)
        surface = _semantic_surface_for_color(color)
        self._widget._set_background(self._node, surface["background"])
        if padding is None and "padding" not in self._node:
            padding = [_semantic_spacing("tight"), _semantic_spacing("compact")]
        if padding is not None:
            self._node["padding"] = padding
        self._node["cornerRadius"] = 999
        return self

    def soft_background(self, tone=None, corner_radius=None, padding=None):
        color = tone if tone is not None else _semantic_node_color(self._node)
        surface = _semantic_surface_for_color(color)
        self._widget._set_background(self._node, surface["background"])
        if padding is None and "padding" not in self._node:
            padding = _semantic_spacing("compact")
        if padding is not None:
            self._node["padding"] = padding
        if corner_radius is None:
            corner_radius = _semantic_family_value(8, small=7, medium=8, large=10, rectangular=6, circular=999, inline=0)
        if corner_radius is not None:
            self._node["cornerRadius"] = corner_radius
        return self

    def slot(self, value):
        self._node["_semanticSlot"] = _semantic_normalize_slot(value)
        return self

    def alignment(self, value):
        return self.align(value)

    def place(self, x=None, y=None, unit="relative"):
        self._widget._set_place(self._node, x, y, unit)
        return self

    def position(self, x=None, y=None, unit="points"):
        self._widget._set_place(self._node, x, y, unit)
        return self

    def pixel_perfect_center(self, enabled=True):
        self._node["pixelPerfectCenter"] = bool(enabled)
        return self

    def frame(self, **kwargs):
        self._widget._set_frame(self._node, kwargs)
        return self

    def offset(self, x=0, y=0):
        self._widget._set_offset(self._node, x, y)
        return self

    def layout_priority(self, value=1):
        self._widget._set_layout_priority(self._node, value)
        return self

    def fixed_size(self, horizontal=True, vertical=True):
        self._widget._set_fixed_size(self._node, horizontal, vertical)
        return self

    def importance(self, value="primary"):
        self._node["importance"] = str(value)
        return self

    def preserve(self, enabled=True):
        self._node["preserveInOverflow"] = bool(enabled)
        if enabled and "importance" not in self._node:
            self._node["importance"] = "primary"
        return self

    def overflow(self, action=None, *, importance=None, preserve=None):
        if action is not None:
            self._node["overflowAction"] = str(action)
        if importance is not None:
            self._node["importance"] = str(importance)
        if preserve is not None:
            self.preserve(preserve)
        return self

    def hide(self, *families):
        hidden = set(self._node.get("_hiddenFamilies") or [])
        family_set = _semantic_family_set(families)
        hidden.update(family_set)
        visible = set(self._node.get("_visibleFamilies") or [])
        visible.difference_update(family_set)
        self._node["_hiddenFamilies"] = sorted(hidden)
        if visible:
            self._node["_visibleFamilies"] = sorted(visible)
        else:
            self._node.pop("_visibleFamilies", None)
        return self

    def _show_families(self, *families):
        _semantic_show_families(self._node, *families)
        return self


class _WidgetBlockHandle:
    """Handle for a semantic block composed from several primitive nodes.

    Public scripts still see the same rule as node handles: call a semantic
    method, then chain modifiers. The block forwards common modifiers to the
    most relevant child so high-level methods do not need a second object model.
    """
    __slots__ = ("_widget", "_parts", "_primary")

    def __init__(self, widget, parts=None, primary=None):
        self._widget = widget
        self._parts = dict(parts or {})
        self._primary = primary

    def _handle(self, name=None):
        if name is not None:
            handle = self._parts.get(name)
            if handle is not None:
                return handle
        if self._primary is not None:
            return self._primary
        for handle in self._parts.values():
            if handle is not None:
                return handle
        return None

    def _call(self, method, *args, part=None, **kwargs):
        handle = self._handle(part)
        if handle is not None and hasattr(handle, method):
            getattr(handle, method)(*args, **kwargs)
        return self

    def color(self, value):
        color_parts = ("value", "chart", "progress", "change", "icon", "badge")
        touched = False
        for name in color_parts:
            handle = self._parts.get(name)
            if handle is not None and hasattr(handle, "color"):
                handle.color(value)
                touched = True
        if not touched:
            self._call("color", value)
        return self

    def tone(self, value):
        return self.color(value)

    def accent(self, value):
        return self.color(value)

    def height(self, value=None, **values):
        target = "chart" if self._parts.get("chart") is not None else (
            "progress" if self._parts.get("progress") is not None else None
        )
        return self._call("height", value, part=target, **values)

    def width(self, value=None, **values):
        return self._call("width", value, **values)

    def padding(self, value=None, *, horizontal=None, vertical=None,
                top=None, leading=None, bottom=None, trailing=None):
        return self._call(
            "padding",
            value,
            horizontal=horizontal,
            vertical=vertical,
            top=top,
            leading=leading,
            bottom=bottom,
            trailing=trailing,
        )

    def background(self, value):
        return self._call("background", value)

    def corner_radius(self, value):
        return self._call("corner_radius", value)

    def opacity(self, value):
        return self._call("opacity", value)

    def align(self, value):
        return self._call("align", value)

    def slot(self, value):
        return self._call("slot", value)

    def font(self, value=None, *, size=None, weight=None, **sizes):
        return self._call("font", value, size=size, weight=weight, **sizes)

    def monospaced(self, enabled=True):
        return self._call("monospaced", enabled, part="value")

    def compressed(self, enabled=True):
        return self._call("compressed", enabled, part="value")

    def line_limit(self, value):
        return self._call("line_limit", value)

    def min_scale(self, value):
        return self._call("min_scale", value, part="value")

    def shadow(self, color="#000000", radius=4, x=0, y=2):
        target = "chart" if self._parts.get("chart") is not None else None
        return self._call("shadow", color, radius, x, y, part=target)

    def animation(self, value="default"):
        return self._call("animation", value)

    def content_transition(self, value="opacity"):
        return self._call("content_transition", value)

    def transition(self, value="opacity", edge=None):
        return self._call("transition", value, edge=edge)

    def id(self, value):
        return self._call("id", value)

    def importance(self, value="primary"):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "importance"):
                handle.importance(value)
        return self

    def preserve(self, enabled=True):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "preserve"):
                handle.preserve(enabled)
        return self

    def overflow(self, action=None, *, importance=None, preserve=None):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "overflow"):
                handle.overflow(action, importance=importance, preserve=preserve)
        return self

    def accentable(self, enabled=True):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "accentable"):
                handle.accentable(enabled)
        return self

    def privacy_sensitive(self, enabled=True):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "privacy_sensitive"):
                handle.privacy_sensitive(enabled)
        return self

    def redacted(self, reason="placeholder"):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "redacted"):
                handle.redacted(reason)
        return self

    def hide(self, *families):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "hide"):
                handle.hide(*families)
        return self

    def _show_families(self, *families):
        for handle in self._parts.values():
            if handle is not None and hasattr(handle, "_show_families"):
                handle._show_families(*families)
        return self


class Widget:
    """语义小组件构建器。

    用法::

        w = Widget(style="clean")
        w.text("上海油价", size=18, weight="semibold")
        w.text("92# 汽油", size=12, color="secondary")
        w.value("8.71", unit="元/升").monospaced()
        w.line_chart([8.45, 8.48, 8.51, 8.49, 8.55, 8.62, 8.71], color="green", height=60)
        w.text("-0.01", size=12, color="green").align("trailing")
        w.render()

    颜色支持深色/浅色模式适配::

        w = Widget(background=("#FFF", "#1A1A2E"))
        w.text("Hello").color(("#000", "#FFF"))

    常用基础积木: text, rich_text, value, line_chart, bar_chart, ring_chart, progress, symbol, image, shape, path
    组合积木: row, column, layer, grid, canvas, spacer, divider, button, toggle, link
    """

    def __init__(self, background=None, padding=None, *, style=None, layout="auto"):
        if isinstance(background, str) and background in _FAMILY_CONSTANTS and padding is None:
            background = None
        style_tokens = _semantic_style(style) if style is not None else None
        root_spacing = style_tokens["spacing"] if style_tokens is not None else 0
        root = _widget_node("vstack", spacing=root_spacing)
        if style_tokens is not None and background is None:
            if style_tokens.get("darkBackground"):
                background = (style_tokens["background"], style_tokens["darkBackground"])
            else:
                background = style_tokens["background"]
        if style_tokens is not None and padding is None:
            padding = style_tokens["padding"]
        self._document = _WidgetDocument(
            root=root,
            style_name=str(style) if style is not None else None,
            style=style_tokens,
            background=background,
            padding=padding,
            layout_mode=_semantic_normalize_layout_mode(layout),
        )

    @property
    def _root(self):
        return self._document.root

    @property
    def _stack(self):
        return self._document.stack

    @property
    def _style_name(self):
        return self._document.style_name

    @_style_name.setter
    def _style_name(self, value):
        self._document.style_name = value

    @property
    def _background(self):
        return self._document.background

    @_background.setter
    def _background(self, value):
        self._document.background = value

    @property
    def _background_image(self):
        return self._document.background_image

    @_background_image.setter
    def _background_image(self, value):
        self._document.background_image = value

    @property
    def _background_dark_image(self):
        return self._document.background_dark_image

    @_background_dark_image.setter
    def _background_dark_image(self, value):
        self._document.background_dark_image = value

    @property
    def _background_image_content_mode(self):
        return self._document.background_image_content_mode

    @_background_image_content_mode.setter
    def _background_image_content_mode(self, value):
        self._document.background_image_content_mode = value

    @property
    def _background_image_focal(self):
        return self._document.background_image_focal

    @_background_image_focal.setter
    def _background_image_focal(self, value):
        self._document.background_image_focal = value

    @property
    def _background_image_overlay(self):
        return self._document.background_image_overlay

    @_background_image_overlay.setter
    def _background_image_overlay(self, value):
        self._document.background_image_overlay = value

    @property
    def _background_image_dark_overlay(self):
        return self._document.background_image_dark_overlay

    @_background_image_dark_overlay.setter
    def _background_image_dark_overlay(self, value):
        self._document.background_image_dark_overlay = value

    @property
    def _background_image_overlay_opacity(self):
        return self._document.background_image_overlay_opacity

    @_background_image_overlay_opacity.setter
    def _background_image_overlay_opacity(self, value):
        self._document.background_image_overlay_opacity = value

    @property
    def _background_image_scrim(self):
        return self._document.background_image_scrim

    @_background_image_scrim.setter
    def _background_image_scrim(self, value):
        self._document.background_image_scrim = value

    @property
    def _background_image_scrim_opacity(self):
        return self._document.background_image_scrim_opacity

    @_background_image_scrim_opacity.setter
    def _background_image_scrim_opacity(self, value):
        self._document.background_image_scrim_opacity = value

    @property
    def _padding(self):
        return self._document.padding

    @_padding.setter
    def _padding(self, value):
        self._document.padding = value

    @property
    def _style(self):
        return self._document.style

    @_style.setter
    def _style(self, value):
        self._document.style = value

    @property
    def _layout_mode(self):
        return self._document.layout_mode

    @_layout_mode.setter
    def _layout_mode(self, value):
        self._document.layout_mode = value

    @property
    def _timeline(self):
        return self._document.timeline

    @_timeline.setter
    def _timeline(self, value):
        self._document.timeline = value

    @property
    def _node_count(self):
        return self._document.node_count

    @_node_count.setter
    def _node_count(self, value):
        self._document.node_count = int(value)

    @property
    def _rendered(self):
        return self._document.rendered

    @_rendered.setter
    def _rendered(self, value):
        self._document.rendered = bool(value)

    @property
    def _last_block(self):
        return self._document.last_block

    @_last_block.setter
    def _last_block(self, value):
        self._document.last_block = value

    @property
    def _content_margins_disabled(self):
        return self._document.content_margins_disabled

    @_content_margins_disabled.setter
    def _content_margins_disabled(self, value):
        self._document.content_margins_disabled = bool(value)

    @property
    def _container_background_removable(self):
        return self._document.container_background_removable

    @_container_background_removable.setter
    def _container_background_removable(self, value):
        self._document.container_background_removable = value

    @property
    def _transparent_background(self):
        return self._document.transparent_background

    @_transparent_background.setter
    def _transparent_background(self, value):
        self._document.transparent_background = bool(value)

    @property
    def _current(self):
        return self._document.current

    @property
    def context(self):
        """Current WidgetKit family and point size for exact layouts."""
        return context.for_padding(self._padding)

    def _add(self, node):
        self._node_count += 1
        if self._node_count > _MAX_NODES:
            if self._node_count == _MAX_NODES + 1:
                import sys
                print(
                    f"⚠️ 小组件节点超过建议值: {self._node_count}/{_MAX_NODES}。"
                    "V3 会交给 Swift 渲染器自适应处理，必要时请在 Studio 中检查密度。",
                    file=sys.stderr,
                )
        if self._node_count == _MAX_NODES - 5:
            import sys
            print(f"⚠️ 小组件节点接近上限: {self._node_count}/{_MAX_NODES}", file=sys.stderr)
        typed_node = _WidgetNode.coerce(node)
        self._document.add_node(typed_node)
        return _WidgetNodeHandle(self, typed_node)

    @staticmethod
    def _set_color(node, key, value):
        """设置颜色字段，支持 str 或 (light, dark) 元组。"""
        light, dark = _resolve_color(value)
        if light:
            source = value[0] if isinstance(value, (tuple, list)) and value else value
            node[key] = _widget_rebind_param_value(source, light)
        if dark:
            source = value[1] if isinstance(value, (tuple, list)) and len(value) >= 2 else value
            node[f"dark{key[0].upper()}{key[1:]}"] = _widget_rebind_param_value(source, dark)

    @staticmethod
    def _set_frame(node, frame):
        if frame is None:
            return
        if isinstance(frame, dict):
            frame = dict(frame)
            x = frame.pop("x", None)
            y = frame.pop("y", None)
            unit = (
                frame.pop("unit", None)
                or frame.pop("positionUnit", None)
                or frame.pop("coordinateSpace", None)
                or "relative"
            )
            if x is not None or y is not None:
                Widget._set_place(node, x, y, unit)
            if frame:
                node["frame"] = frame

    @staticmethod
    def _set_background(node, background):
        """Parse background: solid color, (light, dark) tuple, or gradient dict."""
        if background is None:
            return
        if _is_clear_background_value(background):
            return
        if isinstance(background, dict) and "gradient" in background:
            colors = background["gradient"]
            if isinstance(colors, (list, tuple)) and len(colors) >= 2:
                node["gradient"] = [_normalize_color_token(c) for c in colors]
            if "direction" in background:
                node["gradientDirection"] = str(background["direction"])
        else:
            bg_light, bg_dark = _resolve_color(background)
            if bg_light:
                node["background"] = bg_light
            if bg_dark:
                node["darkBg"] = bg_dark

    @staticmethod
    def _set_action(node, action):
        if action is None:
            return
        if hasattr(action, "to_ir"):
            spec = action.to_ir()
            node["actionSpec"] = spec
            node["action"] = str(spec.get("id") or spec.get("kind") or "action")
        else:
            node["action"] = str(action)

    def background(self, value):
        """Set the root widget background color/gradient."""
        self._require_semantic_primitives()
        self._background = value
        return self

    def container_background(self, value=None, *, removable=None):
        """Set native WidgetKit container background content."""
        self._require_semantic_primitives()
        if value is not None:
            self._background = value
        if removable is not None:
            self._container_background_removable = bool(removable)
        return self

    def content_margins(self, enabled=True, padding=None):
        """Control WidgetKit content margins. Pass False for edge-to-edge layouts."""
        self._require_semantic_primitives()
        self._content_margins_disabled = not bool(enabled)
        if padding is not None:
            self._padding = padding
        elif not enabled:
            self._padding = 0
        return self

    def transparent_background(self, enabled=True):
        """Request a clear widget background when the host appearance allows it."""
        self._require_semantic_primitives()
        self._transparent_background = bool(enabled)
        if enabled:
            self._background = "clear"
        return self

    def _remember_block(self, block):
        if isinstance(block, _WidgetBlockHandle):
            self._last_block = block
        return block

    @staticmethod
    def _set_border(node, border_color, border_width):
        if border_color is not None:
            light, dark = _resolve_color(border_color)
            if light:
                node["borderColor"] = light
            if dark:
                node["darkBorderColor"] = dark
        if border_width is not None:
            node["borderWidth"] = _widget_param_float(border_width)

    @staticmethod
    def _set_shadow(node, color="#000000", radius=4, x=0, y=2):
        light, dark = _resolve_color(color)
        if light:
            node["shadowColor"] = light
        if dark:
            node["darkShadowColor"] = dark
        if radius is not None:
            node["shadowRadius"] = _widget_param_float(radius, 0.0, minimum=0.0)
        if x is not None:
            node["shadowX"] = _widget_param_float(x)
        if y is not None:
            node["shadowY"] = _widget_param_float(y)

    @staticmethod
    def _set_offset(node, x=0, y=0):
        if x is not None:
            node["offsetX"] = float(x)
        if y is not None:
            node["offsetY"] = float(y)

    @staticmethod
    def _set_layout_priority(node, value=1):
        node["layoutPriority"] = float(value)

    @staticmethod
    def _set_fixed_size(node, horizontal=True, vertical=True):
        node["fixedSizeHorizontal"] = bool(horizontal)
        node["fixedSizeVertical"] = bool(vertical)

    @staticmethod
    def _set_link(node, url):
        if url is not None:
            node["url"] = str(url)

    @staticmethod
    def _set_accessibility(node, label=None, value=None, hint=None, hidden=None):
        if label is not None:
            node["accessibilityLabel"] = str(label)
        if value is not None:
            node["accessibilityValue"] = str(value)
        if hint is not None:
            node["accessibilityHint"] = str(hint)
        if hidden is not None:
            node["accessibilityHidden"] = bool(hidden)

    @staticmethod
    def _set_clip(node, kind="roundedRectangle", corner_radius=None):
        node["clipShape"] = _widget_normalize_shape_kind(kind)
        if corner_radius is not None:
            node["clipCornerRadius"] = _widget_param_float(corner_radius)

    @staticmethod
    def _set_mask(node, kind="roundedRectangle", corner_radius=None):
        node["maskShape"] = _widget_normalize_shape_kind(kind)
        if corner_radius is not None:
            node["maskCornerRadius"] = _widget_param_float(corner_radius)

    @staticmethod
    def _set_reverse_mask(node, kind="roundedRectangle", corner_radius=None):
        node["reverseMaskShape"] = _widget_normalize_shape_kind(kind)
        if corner_radius is not None:
            node["reverseMaskCornerRadius"] = _widget_param_float(corner_radius)

    @staticmethod
    def _set_overlay(node, color="#000000", opacity=0.18):
        light, dark = _resolve_color(color)
        if light:
            node["overlayColor"] = light
        if dark:
            node["darkOverlayColor"] = dark
        if opacity is not None:
            resolved_opacity = _widget_param_opacity(opacity, default=0.18)
            if resolved_opacity is not None:
                node["overlayOpacity"] = resolved_opacity

    def _decoration_context(self, node, field, align="center"):
        container = _widget_node("zstack", children=[], align=str(align or "center"))
        if isinstance(node, _WidgetNode):
            if field == "overlayChildren":
                typed_container = node.append_overlay(container)
            elif field == "maskChildren":
                typed_container = node.append_mask(container)
            else:
                typed_container = node.append_child(container)
        else:
            children = node.get(field)
            if not isinstance(children, list):
                children = []
                node[field] = children
            typed_container = _WidgetNode.coerce(container)
            children.append(typed_container)
        return _ContainerContext(self, typed_container)

    @staticmethod
    def _set_place(node, x=None, y=None, unit="relative"):
        if x is not None:
            node["positionX"] = float(x)
        if y is not None:
            node["positionY"] = float(y)
        node["positionUnit"] = _widget_normalize_coordinate_space(unit)

    @staticmethod
    def _set_chart_rule(node, kind, value, color=None):
        prefix = "baseline" if kind == "baseline" else "threshold"
        node[f"{prefix}Value"] = _widget_float(value)
        if color is not None:
            resolved = _semantic_color(color) if isinstance(color, str) else color
            light, dark = _resolve_color(resolved)
            if light:
                node[f"{prefix}Color"] = light
            if dark:
                node[f"dark{prefix[:1].upper()}{prefix[1:]}Color"] = dark

    @staticmethod
    def _set_chart_labels(node, start=None, end=None, color=None):
        if start is not None:
            node["startLabel"] = str(start)
        if end is not None:
            node["endLabel"] = str(end)
        if color is not None:
            resolved = _semantic_color(color) if isinstance(color, str) else color
            light, dark = _resolve_color(resolved)
            if light:
                node["labelColor"] = light
            if dark:
                node["darkLabelColor"] = dark

    def _semantic_text_color(self, secondary=False):
        if self._style is None:
            return _semantic_color("secondary" if secondary else "primary")
        return self._style["secondary" if secondary else "text"]

    def _require_semantic_primitives(self):
        return None

    # -- 语义原语 --

    def _semantic_primitive(self, kind, role=None, **props):
        self._require_semantic_primitives()
        node = _widget_node("semantic", _semanticPrimitive=str(kind), _semanticProps=props)
        _semantic_mark(node, role or kind)
        return self._add(node)

    def _semantic_text_primitive(self, content, font_role, layout_role,
                                 *, secondary=False, color=None, max_lines=None):
        self._require_semantic_primitives()
        style = _semantic_font(font_role)
        handle = self.text(
            content,
            size=style["size"],
            weight=style["weight"],
            color=color if color is not None else self._semantic_text_color(secondary),
            max_lines=style["maxLines"] if max_lines is None else max_lines,
            design=style.get("design"),
            minimum_scale_factor=style["minimumScaleFactor"],
        )
        _semantic_mark(handle._node, layout_role)
        return handle

    def title(self, content):
        return self._semantic_text_primitive(content, "title", "title")

    def headline(self, content):
        return self._semantic_text_primitive(content, "headline", "title")

    def subheadline(self, content):
        return self._semantic_text_primitive(content, "subheadline", "caption", secondary=True)

    def caption(self, content):
        return self._semantic_text_primitive(content, "caption", "caption", secondary=True)

    def body(self, content):
        return self._semantic_text_primitive(content, "body", "body")

    def label(self, content, icon=None, color=None, size=None, weight=None,
              spacing=None):
        self._require_semantic_primitives()
        if icon is None:
            return self._semantic_text_primitive(content, "label", "caption", color=color)
        style = _semantic_font("label")
        node = _widget_node(
            "label",
            content=_widget_rebind_param_value(content, str(content)),
            icon=str(icon),
            spacing=_semantic_spacing("tight") if spacing is None else spacing,
        )
        if size is None:
            size = style["size"]
        if weight is None:
            weight = style["weight"]
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if weight is not None:
            node["weight"] = str(weight)
        if color is None:
            color = self._semantic_text_color(False)
        self._set_color(node, "color", color)
        node["maxLines"] = style["maxLines"]
        node["minimumScaleFactor"] = style["minimumScaleFactor"]
        handle = self._add(node)
        _semantic_mark(handle._node, "label")
        return handle

    def detail(self, content):
        return self._semantic_text_primitive(content, "detail", "caption", secondary=True)

    def footnote(self, content):
        return self._semantic_text_primitive(content, "footnote", "caption", secondary=True)

    def note(self, content):
        return self._semantic_text_primitive(content, "note", "body", secondary=True)

    def value(self, value, unit=None, subtitle=None, format=None):
        self._require_semantic_primitives()
        if format is not None and getattr(value, "_widget_state_key", None):
            value = value.text(format)
        state_props = _widget_binding_props(value)
        handle = self._semantic_primitive(
            "value",
            role="value",
            content=_widget_rebind_param_value(value, _semantic_format_value(value)),
            unit=None if unit is None else _widget_rebind_param_value(unit, str(unit)),
            subtitle=None if subtitle is None else _widget_rebind_param_value(subtitle, str(subtitle)),
            color=self._semantic_text_color(False),
            unitColor=self._semantic_text_color(True),
            subtitleColor=self._semantic_text_color(True),
            **state_props,
        )
        identity = _widget_state_identity(state_props)
        if identity:
            handle.id(identity)
        return handle

    def number(self, value, unit=None, subtitle=None):
        return self.value(value, unit=unit, subtitle=subtitle)

    def currency(self, value, symbol="¥", unit=None, digits=2):
        source = value
        if isinstance(value, (int, float)):
            text = _widget_format_value(value, int(digits))
        else:
            text = str(value)
        if symbol:
            text = f"{symbol}{text}"
        text = _widget_rebind_param_value(source, text)
        return self.value(text, unit=unit)

    def percent(self, value, total=1.0, digits=0, unit="%"):
        source = value
        total_value = _widget_float(total, 1.0)
        ratio = 0.0 if total_value == 0 else _widget_float(value) / total_value
        text = _widget_format_value(ratio * 100.0, int(digits))
        text = _widget_rebind_param_value(source, text)
        return self.value(text, unit=unit)

    def change(self, primary, secondary=None, direction=None):
        self._require_semantic_primitives()
        state_props = _widget_binding_props(primary)
        tone = direction
        if tone is None:
            raw = str(primary).strip()
            if raw.startswith("+"):
                tone = "up"
            elif raw.startswith("-"):
                tone = "down"
        return self._semantic_primitive(
            "change",
            role="change",
            primary=_widget_rebind_param_value(primary, str(primary)),
            secondary=None if secondary is None else _widget_rebind_param_value(secondary, str(secondary)),
            color=_semantic_color(tone or "secondary"),
            **state_props,
        )

    def symbol(self, name, rendering=None, palette=None, variant=None,
               scale=None):
        self._require_semantic_primitives()
        size = _semantic_family_value(18, small=17, medium=20, large=24, rectangular=15, circular=18, inline=12)
        handle = self.icon(
            name,
            size=size,
            color=_semantic_color("accent"),
            rendering=rendering,
            palette=palette,
            variant=variant,
            symbol_scale=scale,
        )
        _semantic_mark(handle._node, "symbol")
        return handle

    def sf_symbol(self, name):
        return self.symbol(name)

    def svg(self, name=None, width=None, height=None, color=None, opacity=None,
            padding=None, content_mode="fit", *, light=None, dark=None):
        """显示 SVG 图标资源。

        支持 save_image/save_svg 注册名、本地 .svg 路径、远程 .svg URL，
        以及 light/dark 变体。当前 renderer 支持图标级 SVG：viewBox
        加 path d/fill/stroke。
        """
        asset_name, dark_asset = _widget_resolve_image_pair(name, light=light, dark=dark)
        if asset_name is None:
            raise TypeError("svg() requires name, light, or a light/dark SVG asset pair")
        node = _widget_node("svg", name=str(asset_name), asset=str(asset_name))
        if dark_asset is not None:
            node["darkAsset"] = str(dark_asset)
        if width is not None or height is not None:
            frame = {}
            if width is not None:
                resolved_width = _widget_rebind_param_number(width, width)
                frame["width"] = resolved_width
                node["width"] = resolved_width
            if height is not None:
                resolved_height = _widget_rebind_param_number(height, height)
                frame["height"] = resolved_height
                node["height"] = resolved_height
            node["frame"] = frame
        if color is not None:
            self._set_color(node, "color", color)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        if content_mode is not None:
            node["contentMode"] = "fill" if str(content_mode).strip().lower() == "fill" else "fit"
        handle = self._add(node)
        if self._style is not None:
            _semantic_mark(handle._node, "svg")
            handle.hide(INLINE, CIRCULAR)
        return handle

    def badge(self, text, icon=None, tone="accent", style="plain"):
        self._require_semantic_primitives()
        state_props = _widget_binding_props(text)
        handle = self._semantic_primitive(
            "badge",
            role="badge",
            text=_widget_rebind_param_value(text, str(text)),
            icon=None if icon is None else str(icon),
            tone=tone,
            style=style,
            **state_props,
        )
        self._set_color(handle._node, "color", _semantic_surface(tone)["color"])
        return handle

    def status(self, text, tone="neutral", icon=None, style="plain"):
        return self.badge(text, icon=icon, tone=tone, style=style)

    def tag(self, text, tone="neutral", icon=None, style="plain"):
        return self.badge(text, icon=icon, tone=tone, style=style)

    def pill(self, text, tone="accent", icon=None):
        return self.badge(text, icon=icon, tone=tone, style="soft")

    def line(self, data=None, labels=None, colors=None, *args,
             x1=None, y1=None, x2=None, y2=None, color=None, width=1,
             cap=None, join=None, dash=None, miter_limit=None,
             coordinate_space="points"):
        self._require_semantic_primitives()
        if len(args) >= 3:
            x1 = data
            y1, x2, y2 = args[:3]
        if x1 is not None or y1 is not None or x2 is not None or y2 is not None:
            if None in (x1, y1, x2, y2):
                raise ValueError("line() point form requires x1, y1, x2, and y2.")
            return self.path(
                [(x1, y1), (x2, y2)],
                stroke=color,
                line_width=width,
                coordinate_space=coordinate_space,
                line_cap=cap,
                line_join=join,
                dash=dash,
                miter_limit=miter_limit,
            )
        handle = self.line_chart(
            data,
            height=_semantic_chart_height("line"),
            fill=True,
            show_points=False,
            color=_semantic_color("accent"),
            track_color=self._style["track"] if self._style is not None else None,
        )
        if colors is not None:
            handle.segment_colors(colors)
        start_label, end_label = _widget_start_end_labels(labels)
        if start_label is not None or end_label is not None:
            handle.labels(start_label, end_label)
        _semantic_mark(handle._node, "line")
        handle.hide(INLINE, CIRCULAR)
        return handle

    def area(self, data, labels=None, colors=None):
        self._require_semantic_primitives()
        handle = self.line_chart(
            data,
            height=_semantic_chart_height("line"),
            fill=True,
            show_points=False,
            color=_semantic_color("accent"),
            track_color=self._style["track"] if self._style is not None else None,
        )
        if colors is not None:
            handle.segment_colors(colors)
        start_label, end_label = _widget_start_end_labels(labels)
        if start_label is not None or end_label is not None:
            handle.labels(start_label, end_label)
        _semantic_mark(handle._node, "line")
        handle.hide(INLINE, CIRCULAR)
        return handle

    def spark(self, data, labels=None, colors=None):
        self._require_semantic_primitives()
        handle = self.line_chart(
            data,
            height=_semantic_family_value(34, small=28, medium=34, large=44, rectangular=18, circular=0, inline=0),
            fill=False,
            show_points=False,
            color=_semantic_color("accent"),
            track_color=self._style["track"] if self._style is not None else None,
        )
        if colors is not None:
            handle.segment_colors(colors)
        start_label, end_label = _widget_start_end_labels(labels)
        if start_label is not None or end_label is not None:
            handle.labels(start_label, end_label)
        _semantic_mark(handle._node, "line")
        handle.hide(INLINE, CIRCULAR)
        return handle

    def bar(self, data, labels=None, colors=None):
        self._require_semantic_primitives()
        handle = self.bar_chart(
            data,
            height=_semantic_chart_height("bar"),
            color=_semantic_color("accent"),
            track_color=self._style["track"] if self._style is not None else None,
            spacing=2,
            corner_radius=3,
        )
        if colors is not None:
            handle.segment_colors(colors)
        start_label, end_label = _widget_start_end_labels(labels)
        if start_label is not None or end_label is not None:
            handle.labels(start_label, end_label)
        _semantic_mark(handle._node, "bar")
        handle.hide(INLINE, CIRCULAR)
        return handle

    def bars(self, data, labels=None, colors=None):
        return self.bar(data, labels=labels, colors=colors)

    def ring(self, value, total=1.0, label=None):
        self._require_semantic_primitives()
        handle = self.ring_chart(
            value,
            total=total,
            label=label,
            color=_semantic_color("accent"),
            track_color=self._style["track"] if self._style is not None else None,
            size=_semantic_chart_height("ring"),
        )
        _semantic_mark(handle._node, "ring")
        handle.hide(INLINE)
        return handle

    def donut(self, value, total=1.0, label=None):
        return self.ring(value, total=total, label=label)

    def radial(self, value, total=1.0, label=None):
        return self.ring(value, total=total, label=label)

    def meter(self, value, total=1.0, label=None):
        return self.ring(value, total=total, label=label)

    def row(self, spacing=None, align=None):
        self._require_semantic_primitives()
        context = self._hstack(
            spacing=_semantic_spacing("normal") if spacing is None else spacing,
            align=align or "center",
        )
        _semantic_mark(context._node, "row")
        return context

    def column(self, spacing=None, align=None):
        self._require_semantic_primitives()
        context = self._vstack(
            spacing=_semantic_spacing("normal") if spacing is None else spacing,
            align=align or "leading",
        )
        _semantic_mark(context._node, "column")
        return context

    def layer(self, align="center", padding=None, background=None,
              corner_radius=None):
        """Semantic layered container backed by the existing zstack IR."""
        self._require_semantic_primitives()
        context = self._zstack(
            align=align or "center",
            padding=padding,
            background=background,
            corner_radius=corner_radius,
        )
        _semantic_mark(context._node, "layer")
        return context

    def when(self, *families, layout="layer"):
        """Create a container that is only rendered for the given WidgetKit families."""
        self._require_semantic_primitives()
        kind = str(layout or "layer").strip().lower()
        if kind in {"row", "hstack"}:
            context = self.row(spacing=0)
        elif kind in {"column", "vstack"}:
            context = self.column(spacing=0)
        else:
            context = self.layer()
        context._show_families(*families)
        return context

    def unless(self, *families, layout="layer"):
        """Create a container hidden for the given WidgetKit families."""
        self._require_semantic_primitives()
        context = self.when(SMALL, MEDIUM, LARGE, CIRCULAR, RECTANGULAR, INLINE, layout=layout)
        context.hide(*families)
        return context

    def canvas(self, height=None, coordinate_space="relative", align="center",
               background=None, padding=None, corner_radius=None,
               border_color=None, border_width=None, opacity=None, frame=None,
               fill=False):
        """Advanced semantic drawing surface for paths and placed content."""
        self._require_semantic_primitives()
        node = _widget_node(
            "canvas",
            children=[],
            coordinateSpace=_widget_normalize_coordinate_space(coordinate_space),
            align=str(align or "center"),
        )
        if height is not None:
            node["height"] = _widget_rebind_param_number(height, height)
        if fill:
            node["fillCanvas"] = True
        if padding is not None:
            node["padding"] = padding
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        if opacity is not None:
            node["opacity"] = opacity
        self._set_background(node, background)
        self._set_border(node, border_color, border_width)
        resolved_frame = dict(frame or {})
        if height is not None:
            resolved_frame.setdefault("height", height)
        self._set_frame(node, resolved_frame)
        handle = self._add(node)
        node = handle._node
        _semantic_mark(node, "canvas")
        canvas_height = height
        if canvas_height is None and isinstance(resolved_frame, dict):
            canvas_height = resolved_frame.get("height")
        size = _widget_resolved_content_size(
            self._padding,
            family_name=_semantic_current_family(),
            height=None if fill else canvas_height,
        )
        return _CanvasContext(self, node, size)

    def surface(self, role="panel", spacing=None, align=None, padding=None,
                background=None, corner_radius=None, border_color=None,
                border_width=None, shadow_color=None, shadow_radius=None):
        """Semantic visual surface backed by the existing card IR."""
        self._require_semantic_primitives()
        role_name = str(role or "panel").strip().lower()
        if role_name in {"plain", "clear", "none"}:
            default_background = None
            default_padding = 0
            default_radius = 0
        else:
            default_background = (self._style or _semantic_style("clean"))["card"]
            default_padding = _semantic_spacing("compact")
            default_radius = _semantic_family_value(
                10,
                small=9,
                medium=10,
                large=12,
                rectangular=8,
                circular=999,
                inline=0,
            )
        context = self._card(
            background=default_background if background is None else background,
            corner_radius=default_radius if corner_radius is None else corner_radius,
            padding=default_padding if padding is None else padding,
            spacing=_semantic_spacing("compact") if spacing is None else spacing,
            align=align,
            border_color=border_color,
            border_width=border_width,
            shadow_color=shadow_color,
            shadow_radius=shadow_radius,
        )
        _semantic_mark(context._node, "surface")
        context._node["_semanticSurfaceRole"] = role_name
        return context

    def section(self, title=None, spacing=None, subtitle=None, style=None):
        self._require_semantic_primitives()
        section_style = str(style or "").strip().lower()
        background = None
        padding = None
        corner_radius = None
        if section_style in {"card", "soft", "group"}:
            background = (self._style or _semantic_style("clean"))["card"]
            padding = _semantic_spacing("compact")
            corner_radius = _semantic_family_value(10, small=9, medium=10, large=12, rectangular=8, circular=999, inline=0)
        context = self._vstack(
            spacing=_semantic_spacing("compact") if spacing is None else spacing,
            align="leading",
            padding=padding,
            background=background,
            corner_radius=corner_radius,
        )
        _semantic_mark(context._node, "section")
        if title is not None or subtitle is not None:
            self._stack.append(context._node)
            try:
                if title is not None:
                    title_style = _semantic_font("body")
                    handle = self.text(
                        title,
                        size=title_style["size"],
                        weight="semibold",
                        color=self._semantic_text_color(False),
                        max_lines=1,
                        minimum_scale_factor=0.68,
                    )
                    _semantic_mark(handle._node, "sectionTitle")
                if subtitle is not None:
                    subtitle_style = _semantic_font("caption")
                    handle = self.text(
                        subtitle,
                        size=subtitle_style["size"],
                        weight=subtitle_style["weight"],
                        color=self._semantic_text_color(True),
                        max_lines=1,
                        minimum_scale_factor=0.68,
                    )
                    _semantic_mark(handle._node, "sectionSubtitle")
            finally:
                self._stack.pop()
        return context

    def list(self, items, title=None, limit=None, empty_text=None, dividers=False):
        self._require_semantic_primitives()
        context = self._vstack(
            spacing=_semantic_spacing("compact"),
            align="leading",
        )
        _semantic_mark(context._node, "list")
        family_limit = _semantic_family_value(3, small=2, medium=3, large=5, rectangular=2, circular=1, inline=1)
        max_items = int(limit) if limit is not None else int(family_limit)
        max_items = max(0, max_items)
        self._stack.append(context._node)
        try:
            if title is not None:
                handle = self.caption(title)
                _semantic_mark(handle._node, "listTitle")
            visible_items = list(items or [])[:max_items]
            if not visible_items and empty_text is not None:
                empty_style = _semantic_font("caption")
                handle = self.text(
                    empty_text,
                    size=empty_style["size"],
                    weight=empty_style["weight"],
                    color=self._semantic_text_color(True),
                    max_lines=1,
                    minimum_scale_factor=0.68,
                )
                _semantic_mark(handle._node, "listEmpty")
            for index, item in enumerate(visible_items):
                self._add_list_item(item)
                if dividers and index < len(visible_items) - 1:
                    self.divider()
        finally:
            self._stack.pop()
        context.hide(INLINE)
        return context

    def countdown(self, title="Countdown", target=None, subtitle=None,
                  icon=None, tone=None, accent=None):
        """Add a dynamic countdown/date block using WidgetKit timer text."""
        self._require_semantic_primitives()
        parts = {}
        resolved_tone = accent if accent is not None else tone
        if icon:
            parts["icon"] = self.symbol(icon).color(resolved_tone or "accent")
            parts["icon"].align("topTrailing")
        if title is not None:
            parts["title"] = self.title(title)
        parts["value"] = self.timer_text(target)
        if resolved_tone is not None:
            parts["value"].color(resolved_tone)
        if subtitle is not None:
            parts["subtitle"] = self.caption(subtitle)
        return self._remember_block(_WidgetBlockHandle(self, parts, primary=parts.get("value")))

    def overlay(self, slot="center", spacing=None, align=None):
        self._require_semantic_primitives()
        normalized = _semantic_normalize_slot(slot)
        resolved_align = align
        if resolved_align is None and normalized in _SEMANTIC_POSITION_SLOTS:
            resolved_align = _semantic_position_container_align(normalized)
        context = self._vstack(
            spacing=_semantic_spacing("tight") if spacing is None else spacing,
            align=resolved_align or "leading",
        )
        context.slot(normalized)
        _semantic_mark(context._node, "region", normalized)
        return context

    def region(self, slot="center", spacing=None, align=None):
        return self.overlay(slot=slot, spacing=spacing, align=align)

    def top(self, spacing=None, align=None):
        return self.overlay("top", spacing=spacing, align=align)

    def top_leading(self, spacing=None, align=None):
        return self.overlay("topLeading", spacing=spacing, align=align)

    def top_trailing(self, spacing=None, align=None):
        return self.overlay("topTrailing", spacing=spacing, align=align)

    def leading(self, spacing=None, align=None):
        return self.overlay("leading", spacing=spacing, align=align)

    def center(self, spacing=None, align=None):
        return self.overlay("center", spacing=spacing, align=align)

    def trailing(self, spacing=None, align=None):
        return self.overlay("trailing", spacing=spacing, align=align)

    def bottom(self, spacing=None, align=None):
        return self.overlay("bottom", spacing=spacing, align=align)

    def bottom_leading(self, spacing=None, align=None):
        return self.overlay("bottomLeading", spacing=spacing, align=align)

    def bottom_trailing(self, spacing=None, align=None):
        return self.overlay("bottomTrailing", spacing=spacing, align=align)

    def _add_list_item(self, item):
        label = item
        subtitle = None
        value = None
        icon = None
        color = None
        tone = None
        if isinstance(item, dict):
            label = (
                item.get("title")
                if item.get("title") is not None
                else item.get("label", item.get("name", ""))
            )
            subtitle = item.get("subtitle", item.get("caption"))
            value = item.get("value")
            icon = item.get("icon")
            color = item.get("color")
            tone = item.get("tone", item.get("direction"))
        elif isinstance(item, (tuple, list)):
            if len(item) > 0:
                label = item[0]
            if len(item) > 1:
                value = item[1]
            if len(item) > 2:
                subtitle = item[2]
            if len(item) > 3:
                icon = item[3]

        accent = color or (_semantic_accent_color(tone) if tone is not None else None)

        label_style = _semantic_font("body")
        subtitle_style = _semantic_font("caption")
        value_style = _semantic_font("body")
        row = self._hstack(spacing=_semantic_spacing("compact"), align="center")
        _semantic_mark(row._node, "listRow")
        with row:
            if icon is not None:
                self.icon(icon, size=13, color=accent or _semantic_color("accent"))
            with self._vstack(spacing=_semantic_spacing("tight"), align="leading"):
                self.text(
                    label,
                    size=label_style["size"],
                    weight="semibold",
                    color=self._semantic_text_color(False),
                    max_lines=1,
                    minimum_scale_factor=0.68,
                )
                if subtitle is not None:
                    self.text(
                        subtitle,
                        size=subtitle_style["size"],
                        weight=subtitle_style["weight"],
                        color=self._semantic_text_color(True),
                        max_lines=1,
                        minimum_scale_factor=0.68,
                    )
            if value is not None:
                self.spacer()
                self.text(
                    value,
                    size=value_style["size"],
                    weight="semibold",
                    color=accent or self._semantic_text_color(False),
                    max_lines=1,
                    minimum_scale_factor=0.65,
                )
        return row

    # -- 基础元素 --

    def text(self, content, size=None, weight=None, color=None,
             align=None, max_lines=None, design=None, opacity=None,
             padding=None, frame=None, minimum_scale_factor=None,
             font_width=None):
        node = _widget_node("text", content=_widget_rebind_param_value(content, str(content)))
        node.update(_widget_binding_props(content))
        if self._style is not None:
            style = _semantic_font("body")
            if size is None:
                size = style["size"]
            if weight is None:
                weight = style["weight"]
            if color is None:
                color = self._semantic_text_color(False)
            if max_lines is None:
                max_lines = style["maxLines"]
            if minimum_scale_factor is None:
                minimum_scale_factor = style["minimumScaleFactor"]
            _semantic_mark(node, "text")
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if weight:
            node["weight"] = weight
        self._set_color(node, "color", color)
        if align:
            node["align"] = align
        if max_lines is not None:
            node["maxLines"] = max_lines
        if design:
            node["design"] = design
        if font_width:
            node["fontWidth"] = _widget_rebind_param_string(font_width, font_width)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        if minimum_scale_factor is not None:
            node["minimumScaleFactor"] = _widget_rebind_param_float(
                minimum_scale_factor,
                max(0.1, min(1.0, float(minimum_scale_factor))),
            )
        self._set_frame(node, frame)
        return self._add(node)

    def rich_text(self, parts, size=None, weight=None, color=None,
                  align=None, max_lines=None, design=None, opacity=None,
                  padding=None, frame=None, minimum_scale_factor=None,
                  font_width=None):
        """显示一段带多个局部样式的文本。

        ``parts`` 可包含字符串、``(text, color)``、``(text, color, weight)``
        或 ``{"text": ..., "color": ..., "weight": ..., "size": ...}``。
        """
        self._require_semantic_primitives()
        runs = _widget_rich_text_runs(parts)
        node = _widget_node("richText", runs=runs, content=_widget_rich_text_content(runs))
        if self._style is not None:
            style = _semantic_font("body")
            if size is None:
                size = style["size"]
            if weight is None:
                weight = style["weight"]
            if color is None:
                color = self._semantic_text_color(False)
            if max_lines is None:
                max_lines = style["maxLines"]
            if minimum_scale_factor is None:
                minimum_scale_factor = style["minimumScaleFactor"]
            _semantic_mark(node, "text")
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if weight:
            node["weight"] = weight
        self._set_color(node, "color", color)
        if align:
            node["align"] = align
        if max_lines is not None:
            node["maxLines"] = max_lines
        if design:
            node["design"] = design
        if font_width:
            node["fontWidth"] = _widget_rebind_param_string(font_width, font_width)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        if minimum_scale_factor is not None:
            node["minimumScaleFactor"] = _widget_rebind_param_float(
                minimum_scale_factor,
                max(0.1, min(1.0, float(minimum_scale_factor))),
            )
        self._set_frame(node, frame)
        return self._add(node)

    def icon(self, name, size=None, color=None, weight=None, opacity=None,
             padding=None, frame=None, rendering=None, palette=None,
             variant=None, symbol_scale=None):
        node = _widget_node("icon", name=str(name))
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        self._set_color(node, "color", color)
        if weight:
            node["weight"] = weight
        rendering_mode = _widget_normalize_symbol_rendering(rendering)
        if rendering_mode is not None:
            node["symbolRenderingMode"] = rendering_mode
            node["renderingMode"] = rendering_mode
        if palette is not None:
            node["paletteColors"] = [_normalize_color_token(c) for c in list(palette or [])]
            node["symbolRenderingMode"] = "palette"
        if variant is not None:
            node["symbolVariant"] = str(variant)
        if symbol_scale is not None:
            node["symbolScale"] = str(symbol_scale)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        self._set_frame(node, frame)
        return self._add(node)

    def spacer(self, length=None):
        node = _widget_node("spacer")
        if length is not None:
            node["length"] = length
        handle = self._add(node)
        if self._style is not None:
            _semantic_mark(handle._node, "spacer")
        return handle

    def divider(self, color=None, opacity=None):
        node = _widget_node("divider")
        if self._style is not None and color is None:
            color = self._style["track"]
        self._set_color(node, "color", color)
        if opacity is not None:
            node["opacity"] = opacity
        handle = self._add(node)
        if self._style is not None:
            _semantic_mark(handle._node, "divider")
            handle.hide(INLINE, CIRCULAR)
        return handle

    def shape(self, kind="rectangle", color=None, width=None, height=None,
              size=None, corner_radius=None, opacity=None, padding=None,
              frame=None, border_color=None, border_width=None,
              shadow_color=None, shadow_radius=None, shadow_x=0, shadow_y=2,
              stroke_color=None, stroke_width=None, dash=None, line_cap=None,
              line_join=None, miter_limit=None, top_leading_radius=None,
              top_trailing_radius=None, bottom_leading_radius=None,
              bottom_trailing_radius=None):
        """Draw a native SwiftUI shape: rectangle, rounded, circle, or capsule."""
        node = _widget_node("shape", shapeKind=_widget_normalize_shape_kind(kind, "rectangle"))
        self._set_color(node, "color", _widget_color_like(color, "#2563EB") if color is not None else "#2563EB")
        resolved_frame = dict(frame or {})
        if size is not None:
            resolved_size = _widget_rebind_param_number(size, size)
            node["size"] = resolved_size
            resolved_frame.setdefault("width", resolved_size)
            resolved_frame.setdefault("height", resolved_size)
        if width is not None:
            resolved_frame["width"] = _widget_rebind_param_number(width, width)
        if height is not None:
            resolved_height = _widget_rebind_param_number(height, height)
            resolved_frame["height"] = resolved_height
            node["height"] = resolved_height
        if resolved_frame:
            self._set_frame(node, resolved_frame)
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        self._set_border(node, border_color, border_width)
        if stroke_color is not None:
            self._set_color(node, "strokeColor", stroke_color)
        if stroke_width is not None:
            node["lineWidth"] = _widget_rebind_param_float(stroke_width, _widget_line_width(stroke_width, 1.0))
        if dash is not None:
            node["dash"] = [float(item) for item in list(dash or [])]
        cap_value = _widget_normalize_line_cap(line_cap)
        if cap_value is not None:
            node["lineCap"] = cap_value
        join_value = _widget_normalize_line_join(line_join)
        if join_value is not None:
            node["lineJoin"] = join_value
        if miter_limit is not None:
            node["miterLimit"] = float(miter_limit)
        for key, raw in (
            ("topLeadingRadius", top_leading_radius),
            ("topTrailingRadius", top_trailing_radius),
            ("bottomLeadingRadius", bottom_leading_radius),
            ("bottomTrailingRadius", bottom_trailing_radius),
        ):
            if raw is not None:
                node[key] = _widget_param_float(raw)
        if shadow_radius is not None or shadow_color is not None:
            self._set_shadow(node, shadow_color or "#000000", shadow_radius or 4, shadow_x, shadow_y)
        return self._add(node)

    def path(self, points, stroke=None, fill=None, line_width=None,
             closed=False, height=None, coordinate_space="relative",
             opacity=None, padding=None, frame=None, line_cap=None,
             line_join=None, dash=None, miter_limit=None):
        """Draw a custom path with relative (0..1) or point coordinates."""
        self._require_semantic_primitives()
        node = _widget_node(
            "path",
            pathPoints=_widget_normalize_path_points(points),
            pathClosed=bool(closed or fill is not None),
            coordinateSpace=_widget_normalize_coordinate_space(coordinate_space),
        )
        stroke_value = stroke if stroke is not None else _semantic_color("accent")
        stroke_light, stroke_dark = _resolve_color(stroke_value)
        if stroke_light:
            node["strokeColor"] = stroke_light
        if stroke_dark:
            node["darkStrokeColor"] = stroke_dark
        if fill is not None:
            fill_light, fill_dark = _resolve_color(fill)
            if fill_light:
                node["fillColor"] = fill_light
            if fill_dark:
                node["darkFillColor"] = fill_dark
        if line_width is not None:
            node["lineWidth"] = _widget_rebind_param_float(line_width, _widget_line_width(line_width, 2.0))
        cap_value = _widget_normalize_line_cap(line_cap)
        if cap_value is not None:
            node["lineCap"] = cap_value
        join_value = _widget_normalize_line_join(line_join)
        if join_value is not None:
            node["lineJoin"] = join_value
        if dash is not None:
            node["dash"] = [float(item) for item in list(dash or [])]
        if miter_limit is not None:
            node["miterLimit"] = float(miter_limit)
        if height is not None:
            node["height"] = _widget_rebind_param_number(height, height)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        resolved_frame = dict(frame or {})
        if height is not None:
            resolved_frame.setdefault("height", height)
        self._set_frame(node, resolved_frame)
        handle = self._add(node)
        _semantic_mark(handle._node, "path")
        handle.hide(INLINE, CIRCULAR)
        return handle

    def rectangle(self, color=None, width=None, height=None,
                  corner_radius=None, opacity=None, padding=None, frame=None,
                  border_color=None, border_width=None):
        return self.shape(
            "roundedRectangle" if corner_radius else "rectangle",
            color=color,
            width=width,
            height=height,
            corner_radius=corner_radius,
            opacity=opacity,
            padding=padding,
            frame=frame,
            border_color=border_color,
            border_width=border_width,
        )

    def rect(self, color=None, width=None, height=None,
             corner_radius=None, opacity=None, padding=None, frame=None,
             border_color=None, border_width=None):
        return self.rectangle(
            color=color,
            width=width,
            height=height,
            corner_radius=corner_radius,
            opacity=opacity,
            padding=padding,
            frame=frame,
            border_color=border_color,
            border_width=border_width,
        )

    def circle(self, color=None, size=None, opacity=None, padding=None,
               frame=None, border_color=None, border_width=None):
        return self.shape(
            "circle",
            color=color,
            size=size,
            opacity=opacity,
            padding=padding,
            frame=frame,
            border_color=border_color,
            border_width=border_width,
        )

    def capsule(self, color=None, width=None, height=None, opacity=None,
                padding=None, frame=None, border_color=None,
                border_width=None):
        return self.shape(
            "capsule",
            color=color,
            width=width,
            height=height,
            opacity=opacity,
            padding=padding,
            frame=frame,
            border_color=border_color,
            border_width=border_width,
        )

    def emoji(self, content, size=None, opacity=None, padding=None):
        """显示 Emoji 字符（如 🔥🐍📊 等）。"""
        node = _widget_node("emoji", content=_widget_rebind_param_value(content, str(content)))
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        return self._add(node)

    def progress(self, value, total=1.0, color=None, height=None,
                 track_color=None, *, title=None, subtitle=None, unit=None,
                 icon=None, tone=None, accent=None, style=None):
        total_value = _widget_float(total, 1.0) or 1.0
        resolved_tone = accent if accent is not None else tone
        resolved_color = color if color is not None else (resolved_tone if resolved_tone is not None else None)
        node = _widget_node(
            "progress",
            value=max(0.0, min(1.0, _widget_float(value) / total_value)),
        )
        state_props = _widget_binding_props(value)
        if state_props:
            node.update(state_props)
            node["stateTotal"] = total_value
        if self._style is not None:
            resolved_color = resolved_color if resolved_color is not None else _semantic_color("accent")
            track_color = track_color if track_color is not None else self._style["track"]
            height = height if height is not None else _semantic_family_value(6, small=6, medium=7, large=8, rectangular=5, circular=0, inline=0)
        if title is not None:
            node["title"] = str(title)
        if subtitle is not None:
            node["subtitle"] = str(subtitle)
        if unit is not None:
            node["unit"] = str(unit)
        if icon is not None:
            node["icon"] = str(icon)
        if resolved_tone is not None:
            node["tone"] = str(resolved_tone)
        if style is not None:
            node["progressStyle"] = str(style)
            node["style"] = str(style)
        self._set_color(node, "color", resolved_color)
        if height is not None:
            node["height"] = _widget_rebind_param_number(height, height)
        self._set_color(node, "trackColor", track_color)
        handle = self._add(node)
        if self._style is not None:
            _semantic_mark(handle._node, "progress")
            handle.hide(INLINE, CIRCULAR)
        return handle

    def sparkline(self, values, color=None, height=None, min_value=None,
                  max_value=None, fill=True, show_points=False,
                  line_width=None, track_color=None, opacity=None,
                  padding=None, frame=None, segment_colors=None,
                  baseline=None, threshold=None, labels=None,
                  label_color=None):
        """Native compact line chart for widget-sized trends."""
        data = _widget_numeric_list(values)
        node = _widget_node(
            "sparkline",
            chartType="sparkline",
            values=data,
            fill=bool(fill),
            showPoints=bool(show_points),
        )
        self._set_color(node, "color", _widget_color_like(color) if color is not None else "#2563EB")
        self._set_color(node, "trackColor", _widget_color_like(track_color) if track_color is not None else None)
        if segment_colors is not None:
            light_values, dark_values = _resolve_segment_color_list(segment_colors)
            if light_values:
                node["segmentColors"] = light_values
            if dark_values:
                node["darkSegmentColors"] = dark_values
        if baseline is not None:
            self._set_chart_rule(node, "baseline", baseline, None)
        if threshold is not None:
            self._set_chart_rule(node, "threshold", threshold, None)
        start_label, end_label = _widget_start_end_labels(labels)
        if start_label is not None or end_label is not None or label_color is not None:
            self._set_chart_labels(node, start_label, end_label, label_color)
        if height is not None:
            node["height"] = _widget_rebind_param_number(height, height)
        if min_value is not None:
            node["minValue"] = _widget_float(min_value)
        elif data:
            node["minValue"] = min(data)
        if max_value is not None:
            node["maxValue"] = _widget_float(max_value)
        elif data:
            node["maxValue"] = max(data)
        if line_width is not None:
            node["lineWidth"] = _widget_rebind_param_float(line_width, _widget_float(line_width, 2.5))
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        self._set_frame(node, frame)
        return self._add(node)

    def line_chart(self, values, color=None, height=None, min_value=None,
                   max_value=None, fill=True, show_points=True,
                   line_width=None, track_color=None, opacity=None,
                   padding=None, frame=None, segment_colors=None,
                   baseline=None, threshold=None, labels=None,
                   label_color=None):
        """Native line chart. Currently renders through the same engine as sparkline."""
        handle = self.sparkline(
            values,
            color=color,
            height=height,
            min_value=min_value,
            max_value=max_value,
            fill=fill,
            show_points=show_points,
            line_width=line_width,
            track_color=track_color,
            opacity=opacity,
            padding=padding,
            frame=frame,
            segment_colors=segment_colors,
            baseline=baseline,
            threshold=threshold,
            labels=labels,
            label_color=label_color,
        )
        handle._node["type"] = "lineChart"
        handle._node["chartType"] = "line"
        return handle

    def bar_chart(self, values, color=None, height=None, min_value=None,
                  max_value=None, spacing=None, corner_radius=None,
                  track_color=None, opacity=None, padding=None, frame=None,
                  segment_colors=None, baseline=None, threshold=None,
                  labels=None, label_color=None):
        """Native bar chart for compact comparisons."""
        data = _widget_numeric_list(values)
        node = _widget_node("barChart", chartType="bar", values=data)
        self._set_color(node, "color", _widget_color_like(color) if color is not None else "#2563EB")
        self._set_color(node, "trackColor", _widget_color_like(track_color) if track_color is not None else None)
        if segment_colors is not None:
            light_values, dark_values = _resolve_segment_color_list(segment_colors)
            if light_values:
                node["segmentColors"] = light_values
            if dark_values:
                node["darkSegmentColors"] = dark_values
        if baseline is not None:
            self._set_chart_rule(node, "baseline", baseline, None)
        if threshold is not None:
            self._set_chart_rule(node, "threshold", threshold, None)
        start_label, end_label = _widget_start_end_labels(labels)
        if start_label is not None or end_label is not None or label_color is not None:
            self._set_chart_labels(node, start_label, end_label, label_color)
        if height is not None:
            node["height"] = _widget_rebind_param_number(height, height)
        if data:
            data_min = min(data)
            data_max = max(data)
            node["minValue"] = _widget_float(min_value) if min_value is not None else (0.0 if data_min >= 0 else data_min)
            node["maxValue"] = _widget_float(max_value) if max_value is not None else (0.0 if data_max <= 0 else data_max)
        else:
            if min_value is not None:
                node["minValue"] = _widget_float(min_value)
            if max_value is not None:
                node["maxValue"] = _widget_float(max_value)
        if spacing is not None:
            node["barSpacing"] = _widget_param_float(spacing, 3)
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        self._set_frame(node, frame)
        return self._add(node)

    def ring_chart(self, value, total=1.0, label=None, color=None,
                   track_color=None, size=None, line_width=None,
                   opacity=None, padding=None, frame=None):
        """Native ring chart for one percentage or progress metric."""
        total_value = _widget_float(total, 1.0)
        raw_value = _widget_float(value)
        ratio = 0.0 if total_value == 0 else raw_value / total_value
        node = _widget_node("ringChart", chartType="ring", value=max(0.0, min(1.0, ratio)))
        state_props = _widget_binding_props(value)
        if state_props:
            node.update(state_props)
            node["stateTotal"] = total_value
        if label is not None:
            node["content"] = str(label)
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if line_width is not None:
            node["lineWidth"] = _widget_rebind_param_float(line_width, _widget_float(line_width, 5))
        self._set_color(node, "color", _widget_color_like(color) if color is not None else "#2563EB")
        self._set_color(node, "trackColor", _widget_color_like(track_color) if track_color is not None else None)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        self._set_frame(node, frame)
        return self._add(node)

    def gauge(self, value, total=1.0, label=None, size=None,
              color=None, track_color=None, line_width=None, style=None,
              current_value_label=None):
        """圆形进度指示器。"""
        total_value = _widget_float(total, 1.0) or 1.0
        node = _widget_node("gauge", value=max(0.0, min(1.0, _widget_float(value) / total_value)))
        state_props = _widget_binding_props(value)
        if state_props:
            node.update(state_props)
            node["stateTotal"] = total_value
        if label is not None:
            node["content"] = str(label)
            node["label"] = str(label)
        if current_value_label is not None:
            node["currentValueLabel"] = str(current_value_label)
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        self._set_color(node, "color", color)
        self._set_color(node, "trackColor", track_color)
        if line_width is not None:
            node["lineWidth"] = _widget_rebind_param_float(line_width, _widget_line_width(line_width, 5))
        if style is not None:
            node["gaugeStyle"] = str(style)
            node["style"] = str(style)
        return self._add(node)

    def timer(self, target=None, style="timer", size=None, weight=None,
              color=None, design=None, opacity=None, padding=None,
              frame=None, font_width=None):
        """实时更新的日期/计时器（利用 WidgetKit 原生能力，无需刷新 timeline）。

        Args:
            target: datetime 对象或 ISO 8601 字符串。
                    如果不传，style="date"/"time" 显示当前日期/时间，
                    style="timer" 显示从现在开始的计时。
            style: "timer"(倒计时) / "relative"(相对时间) / "date" / "time" / "offset"
        """
        import datetime as _dt
        node = _widget_node("timer")
        if target is not None:
            if isinstance(target, _dt.datetime):
                node["targetDate"] = target.isoformat()
            else:
                node["targetDate"] = str(target)
        else:
            node["targetDate"] = _dt.datetime.now().isoformat()
        if style:
            node["timerStyle"] = style
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if weight:
            node["weight"] = weight
        self._set_color(node, "color", color)
        if design:
            node["design"] = design
        if font_width:
            node["fontWidth"] = _widget_rebind_param_string(font_width, font_width)
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        self._set_frame(node, frame)
        return self._add(node)

    def date(self, target=None, style="date"):
        self._require_semantic_primitives()
        font_style = _semantic_font("caption")
        handle = self.timer(
            target=target,
            style=style,
            size=font_style["size"],
            weight=font_style["weight"],
            color=self._semantic_text_color(True),
        )
        _semantic_mark(handle._node, "caption")
        return handle

    def dynamic_date(self, target=None, style="date"):
        return self.timer(target=target, style=style)

    def time(self, target=None):
        return self.date(target=target, style="time")

    def relative_time(self, target=None):
        return self.date(target=target, style="relative")

    def timer_text(self, target=None):
        self._require_semantic_primitives()
        font_style = _semantic_font("body")
        handle = self.timer(
            target=target,
            style="timer",
            size=font_style["size"],
            weight=font_style["weight"],
            color=self._semantic_text_color(False),
            design=font_style.get("design"),
        )
        _semantic_mark(handle._node, "body")
        return handle

    def background_image(self, asset=None, content_mode="fill", dim=None,
                         scrim=None, scrim_opacity=None, focal="center",
                         overlay_color="#000000", *, light=None, dark=None):
        """设置小组件背景图片，不占用布局空间。

        Args:
            asset: save_image 注册名、本地文件路径，http(s) 图片 URL，或
                (浅色图, 深色图) 元组 / {"light": ..., "dark": ...}。
            content_mode: "fill"(默认，填满裁剪) 或 "fit"。
            dim: 可选全图压暗透明度；True 等价于 0.35。
            scrim: 可选渐变遮罩，支持 "bottom"、"top"、"leading"、"trailing"。
            scrim_opacity: 渐变遮罩强度，默认 0.55。
            focal: fill 裁剪焦点，例如 "center"、"top"、"bottomTrailing"。
            overlay_color: 遮罩颜色，可传单色或 (浅色, 深色)。
        """
        self._require_semantic_primitives()
        light_asset, dark_asset = _widget_resolve_image_pair(asset, light=light, dark=dark)
        self._background_image = light_asset
        self._background_dark_image = dark_asset
        self._background_image_content_mode = "fit" if str(content_mode).strip().lower() == "fit" else "fill"
        self._background_image_focal = _widget_normalize_background_focal(focal)
        scrim_value = _widget_normalize_background_scrim(scrim)
        overlay_opacity = _widget_param_opacity(dim)
        if scrim_value == "full":
            if overlay_opacity is None:
                overlay_opacity = _widget_param_opacity(scrim_opacity, default=0.35)
            scrim_value = None
        if overlay_opacity is not None or scrim_value is not None:
            overlay_light, overlay_dark = _resolve_color(overlay_color)
            self._background_image_overlay = overlay_light or "#000000"
            self._background_image_dark_overlay = overlay_dark
        else:
            self._background_image_overlay = None
            self._background_image_dark_overlay = None
        self._background_image_overlay_opacity = overlay_opacity
        self._background_image_scrim = scrim_value
        self._background_image_scrim_opacity = (
            _widget_param_opacity(scrim_opacity, default=0.55)
            if scrim_value is not None
            else None
        )
        return self

    def image(self, name=None, width=None, height=None, corner_radius=None,
              opacity=None, padding=None, content_mode=None, *,
              light=None, dark=None, rendering_mode=None):
        """显示缓存图片或远程图片 URL。

        Args:
            name: 缓存名称（与 save_image 的 name 一致）、http(s) 图片 URL，
                或 (浅色图, 深色图) / {"light": ..., "dark": ...}。
            content_mode: "fit"(默认) 或 "fill"。
            rendering_mode: "fullColor"(默认), "accented", "template"。
        """
        asset_name, dark_asset = _widget_resolve_image_pair(name, light=light, dark=dark)
        if asset_name is None:
            raise TypeError("image() requires name, light, or a light/dark asset pair")
        node = _widget_node("image", name=str(asset_name), asset=str(asset_name))
        if dark_asset is not None:
            node["darkAsset"] = str(dark_asset)
        if width is not None or height is not None:
            f = {}
            if width is not None:
                f["width"] = _widget_rebind_param_number(width, width)
            if height is not None:
                f["height"] = _widget_rebind_param_number(height, height)
            node["frame"] = f
        if self._style is not None:
            if corner_radius is None:
                corner_radius = _semantic_family_value(8, small=7, medium=8, large=10, rectangular=6, circular=999, inline=0)
            if content_mode is None:
                content_mode = "fill"
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        if opacity is not None:
            node["opacity"] = opacity
        if padding is not None:
            node["padding"] = padding
        if content_mode:
            node["contentMode"] = content_mode
        if rendering_mode is not None:
            node["renderingMode"] = str(rendering_mode)
        handle = self._add(node)
        if self._style is not None:
            _semantic_mark(handle._node, "image")
            handle.hide(INLINE, CIRCULAR)
        return handle

    def photo(self, name, width=None, height=None, corner_radius=None,
              opacity=None, padding=None, content_mode=None):
        self._require_semantic_primitives()
        handle = self.image(
            name,
            width=width,
            height=height,
            corner_radius=corner_radius,
            opacity=opacity,
            padding=padding,
            content_mode=content_mode,
        )
        _semantic_mark(handle._node, "image")
        handle.hide(INLINE, CIRCULAR)
        return handle

    def avatar(self, name, size=None, opacity=None, padding=None):
        self._require_semantic_primitives()
        resolved_size = size if size is not None else _semantic_family_value(
            28,
            small=24,
            medium=28,
            large=34,
            rectangular=20,
            circular=34,
            inline=0,
        )
        handle = self.image(
            name,
            width=resolved_size,
            height=resolved_size,
            corner_radius=999,
            opacity=opacity,
            padding=padding,
            content_mode="fill",
        )
        _semantic_mark(handle._node, "image")
        handle.hide(INLINE)
        return handle

    def thumbnail(self, name, width=None, height=None, corner_radius=None,
                  opacity=None, padding=None):
        self._require_semantic_primitives()
        resolved_width = width if width is not None else _semantic_family_value(
            52,
            small=44,
            medium=52,
            large=68,
            rectangular=34,
            circular=0,
            inline=0,
        )
        resolved_height = height if height is not None else resolved_width
        handle = self.image(
            name,
            width=resolved_width,
            height=resolved_height,
            corner_radius=corner_radius,
            opacity=opacity,
            padding=padding,
            content_mode="fill",
        )
        _semantic_mark(handle._node, "image")
        handle.hide(INLINE, CIRCULAR)
        return handle

    def flip(self, value, previous=None, *, direction="up", width=None, height=None,
             size=None, weight="bold", color=None, background=None,
             corner_radius=None, duration=0.55, delta=None, perspective=0.62,
             shadow_opacity=0.18, padding=None, frame=None,
             design="monospaced"):
        """Render a native WidgetKit split-flap value for timeline/state updates."""
        self._require_semantic_primitives()
        normalized_direction = str(direction or "up").lower()
        if normalized_direction not in ("up", "down", "left", "right"):
            normalized_direction = "up"
        resolved_delta = delta
        if resolved_delta is None:
            resolved_delta = -1 if normalized_direction in ("down", "right") else 1
        node = _widget_node(
            "vflip",
            content=_widget_rebind_param_value(value, str(value)),
            animation="flip",
            animationDuration=float(duration),
            delta=float(resolved_delta),
            direction=normalized_direction,
        )
        state_props = _widget_binding_props(value)
        node.update(state_props)
        if previous is not None:
            node["previous"] = str(previous)
            previous_entry_props = _widget_entry_binding_props(previous)
            if previous_entry_props:
                node["previousEntryKey"] = previous_entry_props["entryKey"]
                if "entryDefault" in previous_entry_props:
                    node["previousEntryDefault"] = previous_entry_props["entryDefault"]
                if "entryFormat" in previous_entry_props:
                    node["previousEntryFormat"] = previous_entry_props["entryFormat"]
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if weight is not None:
            node["weight"] = str(weight)
        if design is not None:
            node["design"] = str(design)
        self._set_color(node, "color", color if color is not None else "#F8FAFC")
        self._set_background(node, background if background is not None else "#111827")
        if corner_radius is not None:
            node["cornerRadius"] = _widget_param_float(corner_radius)
        if perspective is not None:
            node["perspective"] = float(perspective)
        if shadow_opacity is not None:
            node["shadowOpacity"] = float(shadow_opacity)
        if padding is not None:
            node["padding"] = padding
        resolved_frame = dict(frame or {})
        if width is not None:
            resolved_width = _widget_rebind_param_number(width, width)
            resolved_frame["width"] = resolved_width
            node["width"] = resolved_width
        if height is not None:
            resolved_height = _widget_rebind_param_number(height, height)
            resolved_frame["height"] = resolved_height
            node["height"] = resolved_height
        if resolved_frame:
            self._set_frame(node, resolved_frame)
        handle = self._add(node)
        identity = _widget_state_identity(state_props)
        if identity:
            handle.id(identity)
        _semantic_mark(handle._node, "vflip")
        return handle

    def vflip(self, value, previous=None, *, width=None, height=None,
              size=None, weight="bold", color=None, background=None,
              corner_radius=None, duration=0.55, delta=1, direction="up",
              padding=None, frame=None, design="monospaced",
              perspective=0.62, shadow_opacity=0.18):
        """Alias for flip(direction='up'|'down')."""
        return self.flip(
            value,
            previous,
            direction=direction,
            width=width,
            height=height,
            size=size,
            weight=weight,
            color=color,
            background=background,
            corner_radius=corner_radius,
            duration=duration,
            delta=delta,
            perspective=perspective,
            shadow_opacity=shadow_opacity,
            padding=padding,
            frame=frame,
            design=design,
        )

    def button(self, title=None, action=None, url=None, color=None,
               background=None, size=None, padding=None, *, style=None,
               layout=None, press=None, normal=None):
        """显示一个 Widget 操作按钮。

        iOS 17+ 会把 action 映射为原生/深链动作；iOS 16 会降级为打开 App。
        """
        node = _widget_node("button", children=[])
        normalized_style = str(style or "").strip().lower()
        if title is not None:
            node["content"] = str(title)
            node.update(_widget_binding_props(title))
        self._set_action(node, action)
        if url is not None:
            node["url"] = str(url)
        if color is not None:
            self._set_color(node, "color", color)
        elif title is not None and normalized_style not in {"plain", "clear", "transparent", "unstyled"}:
            self._set_color(node, "color", "#FFFFFF")
        if background is not None:
            self._set_background(node, background)
        elif title is not None and normalized_style not in {"plain", "clear", "transparent", "unstyled"}:
            self._set_background(node, "#2563EB")
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if padding is not None:
            node["padding"] = padding
        if style is not None:
            node["controlStyle"] = str(style)
        if layout is not None:
            node["controlLayout"] = str(layout)
        pressed_style = _widget_control_visual_style(press)
        normal_style = _widget_control_visual_style(normal)
        if pressed_style:
            node["pressedStyle"] = pressed_style
        if normal_style:
            node["normalStyle"] = normal_style
        return self._add(node)

    def link(self, title, url, icon=None, color=None):
        """显示语义链接；可用在打开网页、脚本或 App 深链。"""
        self._require_semantic_primitives()
        style = _semantic_font("body")
        resolved_color = color if color is not None else _semantic_color("accent")
        if icon is None:
            handle = self.text(
                title,
                size=style["size"],
                weight="semibold",
                color=resolved_color,
                max_lines=style["maxLines"],
                minimum_scale_factor=style["minimumScaleFactor"],
            )
            handle.link(url)
            _semantic_mark(handle._node, "link")
            return handle

        context = self._hstack(spacing=_semantic_spacing("tight"), align="center", url=str(url))
        _semantic_mark(context._node, "link")
        with context:
            self.icon(icon, size=style["size"], color=resolved_color)
            self.text(
                title,
                size=style["size"],
                weight="semibold",
                color=resolved_color,
                max_lines=style["maxLines"],
                minimum_scale_factor=style["minimumScaleFactor"],
            )
        return context

    def toggle(self, title=None, is_on=False, action=None, url=None, color=None,
               background=None, size=None, padding=None, *, value=None, state=None,
               style=None, layout=None, press=None, normal=None):
        """显示带当前状态的语义开关。

        小组件内的状态由脚本传入；点击时可触发 action 或打开 url。
        """
        self._require_semantic_primitives()
        if state is not None:
            is_on = state
        elif value is not None:
            is_on = value
        state_props = _widget_binding_props(is_on)
        if action is None and hasattr(is_on, "toggle"):
            action = is_on.toggle()
        if isinstance(is_on, str):
            is_on_value = is_on.strip().lower() not in {"0", "false", "no", "off", ""}
        else:
            is_on_value = bool(is_on)
        if self._style is not None:
            if color is None:
                color = _semantic_color("success" if is_on_value else "secondary")
            if size is None:
                size = _semantic_font("body")["size"]
        node = _widget_node("toggle", children=[], isOn=is_on_value)
        if title is not None:
            node["content"] = str(title)
        node.update(state_props)
        self._set_action(node, action)
        if url is not None:
            node["url"] = str(url)
        self._set_color(node, "color", color)
        self._set_background(node, background)
        if size is not None:
            node["size"] = _widget_rebind_param_number(size, size)
        if padding is not None:
            node["padding"] = padding
        if style is not None:
            node["controlStyle"] = str(style)
        if layout is not None:
            node["controlLayout"] = str(layout)
        pressed_style = _widget_control_visual_style(press)
        normal_style = _widget_control_visual_style(normal)
        if pressed_style:
            node["pressedStyle"] = pressed_style
        if normal_style:
            node["normalStyle"] = normal_style
        handle = self._add(node)
        identity = _widget_state_identity(state_props)
        if identity:
            handle.id(identity)
        _semantic_mark(handle._node, "toggle")
        return handle

    # -- 容器 --

    def table(self, rows, columns, *, line_color=None, line_width="hairline",
              line_cap="butt", line_join="miter", dash=None, miter_limit=None,
              padding=None, frame=None, width=None, height=None, background=None,
              opacity=None, corner_radius=None, border=True, fill=True,
              align="center"):
        """Create an exact table/grid primitive rendered by Swift as one stroke.

        This is the replacement for old table-like layouts that drew a border
        on every cell. A single native path avoids doubled line widths and
        pixel drift across preview and the real desktop widget.
        """
        row_count = max(1, int(rows))
        column_count = max(1, int(columns))
        node = _widget_node(
            "table",
            children=[],
            rows=row_count,
            columns=column_count,
            lineWidth=_widget_rebind_param_float(line_width, _widget_line_width(line_width, 0.5)),
            lineCap=_widget_normalize_line_cap(line_cap) or "butt",
            lineJoin=_widget_normalize_line_join(line_join) or "miter",
            drawBorder=bool(border),
            fillGrid=bool(fill),
            align=str(align or "center"),
        )
        self._set_color(node, "strokeColor", line_color if line_color is not None else "#D1D5DB")
        if dash is not None:
            node["dash"] = [float(item) for item in list(dash or [])]
        if miter_limit is not None:
            node["miterLimit"] = float(miter_limit)
        if padding is not None:
            node["padding"] = padding
        resolved_frame = dict(frame or {})
        if width is not None:
            resolved_frame["width"] = _widget_rebind_param_number(width, width)
        if height is not None:
            resolved_height = _widget_rebind_param_number(height, height)
            resolved_frame["height"] = resolved_height
            node["height"] = resolved_height
        if resolved_frame:
            self._set_frame(node, resolved_frame)
        self._set_background(node, background)
        if opacity is not None:
            node["opacity"] = opacity
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        handle = self._add(node)
        return _TableContext(self, handle._node, row_count, column_count)

    def _hstack(self, spacing=None, align=None, padding=None,
                background=None, opacity=None, corner_radius=None,
                border_color=None, border_width=None, url=None,
                shadow_color=None, shadow_radius=None, shadow_x=0, shadow_y=2):
        return self._container("hstack", spacing, align, padding,
                               background, opacity, corner_radius,
                               border_color, border_width, url,
                               shadow_color, shadow_radius, shadow_x, shadow_y)

    def _vstack(self, spacing=None, align=None, padding=None,
                background=None, opacity=None, corner_radius=None,
                border_color=None, border_width=None, url=None,
                shadow_color=None, shadow_radius=None, shadow_x=0, shadow_y=2):
        return self._container("vstack", spacing, align, padding,
                               background, opacity, corner_radius,
                               border_color, border_width, url,
                               shadow_color, shadow_radius, shadow_x, shadow_y)

    def _zstack(self, align=None, padding=None,
                background=None, opacity=None, corner_radius=None,
                border_color=None, border_width=None, url=None,
                shadow_color=None, shadow_radius=None, shadow_x=0, shadow_y=2):
        return self._container("zstack", None, align, padding,
                               background, opacity, corner_radius,
                               border_color, border_width, url,
                               shadow_color, shadow_radius, shadow_x, shadow_y)

    def grid(self, columns=2, spacing=None, row_spacing=None, column_spacing=None,
             align=None, padding=None, background=None, opacity=None,
             corner_radius=None, border_color=None, border_width=None, url=None,
             shadow_color=None, shadow_radius=None, shadow_x=0, shadow_y=2,
             rows=None, equal=False, fill=False):
        node = _widget_node("grid", children=[], columns=max(1, int(columns)))
        if rows is not None:
            node["rows"] = max(1, int(rows))
        if equal:
            node["equalCells"] = True
        if fill:
            node["fillGrid"] = True
        if spacing is not None:
            node["spacing"] = spacing
        if row_spacing is not None:
            node["rowSpacing"] = row_spacing
        if column_spacing is not None:
            node["columnSpacing"] = column_spacing
        if align:
            node["align"] = align
        if padding is not None:
            node["padding"] = padding
        self._set_background(node, background)
        if opacity is not None:
            node["opacity"] = opacity
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        self._set_border(node, border_color, border_width)
        if shadow_radius is not None or shadow_color is not None:
            self._set_shadow(node, shadow_color or "#000000", shadow_radius or 4, shadow_x, shadow_y)
        if url is not None:
            node["url"] = str(url)
        handle = self._add(node)
        return _ContainerContext(self, handle._node)

    def _card(self, background=None, corner_radius=None, padding=None,
              spacing=None, opacity=None, align=None,
              border_color=None, border_width=None, url=None,
              shadow_color=None, shadow_radius=None, shadow_x=0, shadow_y=2,
              style=None):
        """圆角卡片容器，可作为分组背景。支持纯色或渐变背景。"""
        if style is not None:
            self._require_semantic_primitives()
        if self._style is not None or style is not None:
            if background is None:
                background = (self._style or _semantic_style("clean"))["card"]
            if corner_radius is None:
                corner_radius = _semantic_family_value(10, small=9, medium=10, large=12, rectangular=8, circular=999, inline=0)
            if padding is None:
                padding = _semantic_spacing("compact")
            if spacing is None:
                spacing = _semantic_spacing("compact")
        node = _widget_node("card", children=[])
        if spacing is not None:
            node["spacing"] = spacing
        if padding is not None:
            node["padding"] = padding
        if opacity is not None:
            node["opacity"] = opacity
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        if align:
            node["align"] = align
        self._set_background(node, background)
        self._set_border(node, border_color, border_width)
        if shadow_radius is not None or shadow_color is not None:
            self._set_shadow(node, shadow_color or "#000000", shadow_radius or 4, shadow_x, shadow_y)
        if url is not None:
            node["url"] = str(url)
        handle = self._add(node)
        if self._style is not None or style is not None:
            _semantic_mark(handle._node, "card")
        return _ContainerContext(self, handle._node)

    def _container(self, type_name, spacing, align, padding,
                   background=None, opacity=None, corner_radius=None,
                   border_color=None, border_width=None, url=None,
                   shadow_color=None, shadow_radius=None, shadow_x=0, shadow_y=2):
        node = _widget_node(type_name, children=[])
        if spacing is not None:
            node["spacing"] = spacing
        if align:
            node["align"] = align
        if padding is not None:
            node["padding"] = padding
        self._set_background(node, background)
        if opacity is not None:
            node["opacity"] = opacity
        if corner_radius is not None:
            node["cornerRadius"] = corner_radius
        self._set_border(node, border_color, border_width)
        if shadow_radius is not None or shadow_color is not None:
            self._set_shadow(node, shadow_color or "#000000", shadow_radius or 4, shadow_x, shadow_y)
        if url is not None:
            node["url"] = str(url)
        handle = self._add(node)
        return _ContainerContext(self, handle._node)

    @staticmethod
    def _empty_state_root():
        family = _os.environ.get("WIDGET_FAMILY", MEDIUM)
        family_titles = {
            SMALL: "小组件",
            MEDIUM: "中组件",
            LARGE: "大组件",
            CIRCULAR: "圆形",
            RECTANGULAR: "条形",
            INLINE: "行内",
        }
        family_title = family_titles.get(family, family)

        warning_icon = _widget_node(
            "icon",
            name="exclamationmark.triangle.fill",
            size=14,
            color="#F59E0B",
            darkColor="#FBBF24",
        )
        primary_text = _widget_node(
            "text",
            content="当前尺寸未适配",
            size=12,
            weight="semibold",
            color="#334155",
            darkColor="#E2E8F0",
            maxLines=1,
        )
        secondary_text = _widget_node(
            "text",
            content=f"请补充 {family_title} 的 family 分支",
            size=12,
            color="#64748B",
            darkColor="#94A3B8",
            maxLines=2,
        )

        if family == CIRCULAR:
            return _widget_node(
                "vstack",
                spacing=4,
                children=[
                    _widget_node(
                        "icon",
                        name="exclamationmark.triangle.fill",
                        size=16,
                        color="#F59E0B",
                        darkColor="#FBBF24",
                    ),
                    _widget_node(
                        "text",
                        content="未适配",
                        size=10,
                        weight="semibold",
                        color="#334155",
                        darkColor="#E2E8F0",
                        maxLines=1,
                    ),
                ],
            )

        if family == INLINE:
            return _widget_node(
                "hstack",
                spacing=4,
                children=[
                    _widget_node(
                        "icon",
                        name="exclamationmark.triangle.fill",
                        size=11,
                        color="#F59E0B",
                        darkColor="#FBBF24",
                    ),
                    _widget_node(
                        "text",
                        content="当前尺寸未适配",
                        size=12,
                        weight="semibold",
                        color="#334155",
                        darkColor="#E2E8F0",
                        maxLines=1,
                    ),
                ],
            )

        if family == RECTANGULAR:
            return _widget_node(
                "hstack",
                spacing=6,
                children=[warning_icon, primary_text, _widget_node("spacer")],
            )

        return _widget_node(
            "vstack",
            spacing=8,
            children=[
                _widget_node(
                    "hstack",
                    spacing=6,
                    children=[warning_icon, primary_text, _widget_node("spacer")],
                ),
                secondary_text,
            ],
        )

    # -- 输出 --

    def _build_semantic_ir(self, family=None, url=None):
        family_name = _normalize_widget_family_name(family or _os.environ.get("WIDGET_FAMILY", MEDIUM))
        background = None if _is_transparent_background_mode() else self._background
        background_image = None if _is_transparent_background_mode() else _semantic_ir_background_image(self)
        return self._document.build_semantic_ir(
            schema=_WIDGET_SEMANTIC_IR_SCHEMA,
            family_name=family_name,
            lower_root=lambda root: _semantic_ir_node(
                root,
                family_name,
                budget={"remaining": _SEMANTIC_IR_MAX_NODES, "warnings": set()},
            ),
            safe_value=_semantic_ir_safe_value,
            background_value=background,
            background_image=background_image,
            serialize_background=_semantic_ir_background,
            url=url,
        )

    def validate(self, family=None):
        """Return V3 semantic diagnostics for the current widget tree."""
        return validate_semantic_document(self._build_semantic_ir(family=family), family=family)

    def timeline(self, entries=None, *, update="after", after=None, interval=None):
        """Set this widget's timeline refresh policy."""
        self._timeline = _normalize_widget_timeline(
            entries,
            update=update,
            after=after,
            interval=interval,
        )
        return self

    def render(self, url=None):
        """将布局树序列化为 JSON 并输出，被主 App 捕获后写入 Widget。

        Args:
            url: 可选 deep link URL，点击小组件时跳转（如 "pythonide://open?file=xxx"）
        """
        semantic = self._build_semantic_ir(family=_os.environ.get("WIDGET_FAMILY", MEDIUM), url=url)
        _emit_v2_layout(None, timeline=self._timeline, semantic=semantic)
        self._rendered = True
