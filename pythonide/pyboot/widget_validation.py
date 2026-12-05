"""V3 semantic Widget validation helpers."""

import os as _os

SMALL = "small"
MEDIUM = "medium"
LARGE = "large"
CIRCULAR = "circular"
RECTANGULAR = "rectangular"
INLINE = "inline"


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

def _widget_layout_padding(layout):
    padding = layout.get("padding") if isinstance(layout, dict) else None
    if isinstance(padding, (int, float)):
        return float(padding)
    return 0.0


def _widget_add_issue(issues, code, message, path="root", severity="warning"):
    issues.append({
        "severity": severity,
        "code": code,
        "path": path,
        "message": message,
    })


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


def _widget_semantic_sections(node):
    if not isinstance(node, dict):
        return {}
    return {
        "props": node.get("props") if isinstance(node.get("props"), dict) else {},
        "style": node.get("style") if isinstance(node.get("style"), dict) else {},
        "layout": node.get("layout") if isinstance(node.get("layout"), dict) else {},
        "behavior": node.get("behavior") if isinstance(node.get("behavior"), dict) else {},
    }


def _widget_semantic_value(node, key, default=None):
    for section in _widget_semantic_sections(node).values():
        if key in section:
            return section.get(key)
    return default


def _widget_semantic_text_content(node):
    props = _widget_semantic_sections(node)["props"]
    for key in ("content", "text", "value", "title", "label"):
        if key in props:
            return props.get(key)
    runs = props.get("runs")
    if isinstance(runs, list):
        return "".join(str(run.get("content") or run.get("text") or "") for run in runs if isinstance(run, dict))
    return ""


def _widget_semantic_frame_size(node):
    layout = _widget_semantic_sections(node)["layout"]
    frame = layout.get("frame")
    width = layout.get("width")
    height = layout.get("height")
    if isinstance(frame, dict):
        width = frame.get("width", width)
        height = frame.get("height", height)
    return _widget_float(width, None), _widget_float(height, None)


def _widget_semantic_offset(node):
    layout = _widget_semantic_sections(node)["layout"]
    return (
        abs(_widget_float(layout.get("offsetX", layout.get("xOffset", layout.get("x"))), 0.0)),
        abs(_widget_float(layout.get("offsetY", layout.get("yOffset", layout.get("y"))), 0.0)),
    )


def _widget_walk_semantic_nodes(node, path="root", depth=1):
    if not isinstance(node, dict):
        return
    yield node, path, depth
    children = node.get("children")
    if isinstance(children, list):
        for index, child in enumerate(children):
            yield from _widget_walk_semantic_nodes(child, f"{path}.children[{index}]", depth + 1)
    slots = node.get("slots")
    if isinstance(slots, dict):
        for slot, slot_children in slots.items():
            if not isinstance(slot_children, list):
                continue
            for index, child in enumerate(slot_children):
                yield from _widget_walk_semantic_nodes(child, f"{path}.slots.{slot}[{index}]", depth + 1)


def _validate_widget_semantic_node(node, path, family, budget, content_width, content_height, issues):
    kind = str(node.get("kind") or "")
    if not kind:
        _widget_add_issue(issues, "missing_kind", f"{family}：semantic 节点缺少 kind。", path)
        return

    offset_x, offset_y = _widget_semantic_offset(node)
    max_offset = float(budget.get("maxOffset", 0))
    if offset_x > max_offset or offset_y > max_offset:
        _widget_add_issue(
            issues,
            "offset_clip_risk",
            f"{family}：offset({offset_x:g}, {offset_y:g}) 偏大，容易把内容推出小组件边缘。",
            path,
        )

    width, height = _widget_semantic_frame_size(node)
    if width is not None and width > content_width + 1:
        _widget_add_issue(
            issues,
            "frame_width_overflow",
            f"{family}：节点宽度 {width:g}pt 超过可用宽度约 {content_width:g}pt。",
            path,
        )
    if height is not None and height > content_height + 1:
        _widget_add_issue(
            issues,
            "frame_height_overflow",
            f"{family}：节点高度 {height:g}pt 超过可用高度约 {content_height:g}pt。",
            path,
        )

    text_like = {
        "text", "richText", "title", "caption", "body", "value", "change",
        "badge", "label", "date", "time", "relativeTime", "timer", "timerText",
        "dynamicDate",
    }
    if kind in text_like:
        text = str(_widget_semantic_text_content(node))
        size = _widget_float(_widget_semantic_value(node, "size"), 14.0)
        max_lines = _widget_int(
            _widget_semantic_value(node, "maxLines", _widget_semantic_value(node, "lineLimit", 0)),
            0,
        )
        if size > float(budget.get("maxTextSize", 999)):
            _widget_add_issue(
                issues,
                "text_size_too_large",
                f"{family}：字号 {size:g}pt 偏大，当前尺寸建议不超过 {budget.get('maxTextSize')}pt。",
                path,
            )
        if len(text) > int(budget.get("maxTextLength", 999)):
            _widget_add_issue(
                issues,
                "text_too_long",
                f"{family}：单段文字偏长（{len(text)} 字），建议缩短或按 family 写不同文案。",
                path,
            )
        if len(text) > 12 and max_lines <= 0:
            _widget_add_issue(
                issues,
                "text_missing_line_limit",
                f"{family}：长文本没有 line_limit，SwiftUI 自动换行后可能挤压其他区域。",
                path,
                severity="info",
            )

    if kind == "grid":
        columns = max(1, _widget_int(_widget_semantic_value(node, "columns"), 1))
        if columns > int(budget.get("maxGridColumns", 1)):
            _widget_add_issue(
                issues,
                "grid_too_many_columns",
                f"{family}：grid columns={columns} 偏多，当前尺寸建议不超过 {budget.get('maxGridColumns')} 列。",
                path,
            )

    if kind == "row":
        children = node.get("children") or []
        if isinstance(children, list) and len(children) > int(budget.get("maxHStackChildren", 99)):
            _widget_add_issue(
                issues,
                "row_too_dense",
                f"{family}：单行元素 {len(children)} 个偏多，容易横向拥挤。",
                path,
            )

    if kind in {"line", "sparkline", "bar"}:
        values = _widget_semantic_value(node, "values", _widget_semantic_value(node, "data", []))
        if isinstance(values, list) and len(values) > 40 and family in {SMALL, CIRCULAR, RECTANGULAR, INLINE}:
            _widget_add_issue(
                issues,
                "chart_too_dense",
                f"{family}：图表点数 {len(values)} 偏多，窄尺寸建议抽样或只展示趋势。",
                path,
                severity="info",
            )
        chart_height = _widget_float(_widget_semantic_value(node, "height"), height or 0)
        if chart_height and chart_height > content_height * 0.65:
            _widget_add_issue(
                issues,
                "chart_height_risk",
                f"{family}：图表高度 {chart_height:g}pt 占比过大，可能挤压标题和数值。",
                path,
            )


def validate_semantic_document(
    document,
    *,
    family=None,
    family_budgets=None,
    semantic_schema="pythonide.widget.semantic.v3",
    schema_version=1,
):
    """Validate the V3 semantic document used by the native SwiftUI renderer."""
    if not isinstance(document, dict):
        raise TypeError("validate_semantic_document() expects a semantic document dict")
    family_name = _normalize_widget_family_name(family or document.get("family") or _os.environ.get("WIDGET_FAMILY", MEDIUM))
    family_budgets = family_budgets or {}
    medium_budget = family_budgets.get(MEDIUM, {})
    budget = dict(family_budgets.get(family_name, medium_budget))
    layout = document.get("layout") if isinstance(document.get("layout"), dict) else {}
    padding = _widget_layout_padding(layout)
    content_width = max(1.0, float(budget.get("contentWidth", 338)) - padding * 2)
    content_height = max(1.0, float(budget.get("contentHeight", 158)) - padding * 2)
    root = document.get("root")
    issues = []
    metrics = {
        "nodeCount": 0,
        "textCount": 0,
        "maxDepth": 0,
        "maxTextSize": 0.0,
        "maxTextLength": 0,
        "estimatedHeight": None,
        "densityHeight": None,
        "kinds": {},
    }
    if document.get("schema") != semantic_schema:
        _widget_add_issue(issues, "semantic_schema", "semantic schema 不是当前 V3 版本。")
    if not isinstance(root, dict):
        _widget_add_issue(issues, "missing_root", "semantic 文档缺少 root 节点。")
        root = {"kind": "empty"}

    for node, path, depth in _widget_walk_semantic_nodes(root):
        kind = str(node.get("kind") or "")
        metrics["nodeCount"] += 1
        metrics["maxDepth"] = max(metrics["maxDepth"], depth)
        metrics["kinds"][kind] = metrics["kinds"].get(kind, 0) + 1
        if kind in {"text", "richText", "title", "caption", "body", "value", "change", "badge", "label"}:
            metrics["textCount"] += 1
            metrics["maxTextSize"] = max(metrics["maxTextSize"], _widget_float(_widget_semantic_value(node, "size"), 0.0))
            metrics["maxTextLength"] = max(metrics["maxTextLength"], len(str(_widget_semantic_text_content(node))))
        _validate_widget_semantic_node(node, path, family_name, budget, content_width, content_height, issues)

    if metrics["nodeCount"] > int(budget.get("maxNodes", 999)):
        _widget_add_issue(
            issues,
            "too_many_nodes",
            f"{family_name}：元素偏多（{metrics['nodeCount']} 个），建议压到 {budget.get('maxNodes')} 个以内。",
            severity="info",
        )
    if metrics["textCount"] > int(budget.get("maxTextNodes", 999)):
        _widget_add_issue(
            issues,
            "too_many_text_nodes",
            f"{family_name}：文本节点偏多（{metrics['textCount']} 个），建议压到 {budget.get('maxTextNodes')} 个以内。",
            severity="info",
        )
    if metrics["maxDepth"] > int(budget.get("maxDepth", 999)):
        _widget_add_issue(
            issues,
            "too_deep",
            f"{family_name}：容器嵌套偏深（{metrics['maxDepth']} 层），建议不超过 {budget.get('maxDepth')} 层。",
            severity="info",
        )
    warning_count = sum(1 for issue in issues if issue.get("severity") != "info")
    status = "clean" if warning_count == 0 else "warning"
    return {
        "schemaVersion": schema_version,
        "family": family_name,
        "status": status,
        "summary": "V3 语义检查通过。" if status == "clean" else f"发现 {warning_count} 项 V3 语义布局风险。",
        "metrics": metrics,
        "issues": issues,
    }
