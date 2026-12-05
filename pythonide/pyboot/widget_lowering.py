"""Lower typed Widget V3 builder nodes into the public semantic IR."""

SEMANTIC_IR_MAX_DEPTH = 64
SEMANTIC_IR_MAX_NODES = 500
SEMANTIC_IR_MAX_CHILDREN_PER_NODE = 96
_PARAM_BINDING_ATTR = "_pythonide_widget_param_binding"
_PARAM_BINDINGS_KEY = "_paramBindings"


_STYLE_FIELDS = {
    "size", "weight", "color", "darkColor", "design", "fontWidth",
    "maxLines", "minimumScaleFactor", "background", "darkBg", "gradient",
    "gradientDirection", "cornerRadius", "opacity", "borderColor",
    "darkBorderColor", "borderWidth", "shadowColor", "darkShadowColor",
    "shadowRadius", "shadowX", "shadowY", "overlayColor",
    "darkOverlayColor", "overlayOpacity", "clipShape", "clipCornerRadius",
    "maskShape", "maskCornerRadius", "reverseMaskShape", "reverseMaskCornerRadius",
    "trackColor", "darkTrackColor",
    "strokeColor", "darkStrokeColor", "fillColor", "darkFillColor",
    "lineWidth", "fill", "showPoints", "guideLines", "guideLineColor",
    "darkGuideLineColor", "baselineColor", "darkBaselineColor",
    "thresholdColor", "darkThresholdColor", "labelColor", "darkLabelColor",
    "segmentColors", "darkSegmentColors", "barSpacing", "controlStyle",
    "pressedStyle", "normalStyle",
    "checkedStyle", "checkedColor", "darkCheckedColor", "checkedMarkHeight",
    "checkedMarkWidth", "checkedMarkWidth2", "checkedMarkTilt", "checkedMarkDrift",
    "accentable", "symbolRenderingMode", "symbolScale", "symbolVariant",
    "paletteColors", "lineCap", "lineJoin", "miterLimit", "dash",
    "topLeadingRadius", "topTrailingRadius", "bottomLeadingRadius",
    "bottomTrailingRadius", "progressStyle", "gaugeStyle",
    "svgScaleMode",
}


_LAYOUT_FIELDS = {
    "frame", "padding", "align", "spacing", "rowSpacing", "columnSpacing",
    "columns", "height", "width", "size", "length", "offsetX", "offsetY",
    "positionX", "positionY", "positionUnit", "layoutPriority",
    "fixedSizeHorizontal", "fixedSizeVertical", "coordinateSpace",
    "rows", "equalCells", "drawBorder", "fillCanvas", "fillGrid", "controlLayout",
    "row", "column", "rowSpan", "columnSpan", "cellInset",
    "rotation", "scale", "pixelPerfectCenter",
}


_BEHAVIOR_FIELDS = {
    "url", "action", "actionSpec", "animation", "animationValue", "transition",
    "transitionEdge", "identity", "accessibilityLabel", "accessibilityValue",
    "accessibilityHint", "accessibilityHidden", "timerStyle", "targetDate",
    "importance", "overflowAction", "preserveInOverflow", "contentTransition",
    "animationDuration", "privacySensitive", "redacted",
    "invalidatable", "perspective", "shadowOpacity",
}


_PROP_FIELDS = {
    "content", "runs", "name", "asset", "darkAsset", "renderingMode",
    "contentMode", "values", "value", "minValue", "maxValue", "chartType",
    "startLabel", "endLabel", "baselineValue", "thresholdValue", "shapeKind",
    "pathPoints", "pathClosed", "isOn", "title", "label", "subtitle",
    "unit", "icon", "tone", "style", "diff", "footer", "labels", "metrics",
    "accent", "chartColor", "segmentColors", "stateKey", "stateType",
    "stateDefault", "stateFormat", "stateTotal", "stateItem", "checked",
    "entryKey", "entryType", "entryDefault", "entryFormat", "entryTotal",
    "previousEntryKey", "previousEntryDefault", "previousEntryFormat",
    "systemImage", "currentValueLabel", "previous", "prev", "current",
    "next", "delta", "direction",
}


_CONTAINER_KIND = {
    "vstack": "column",
    "hstack": "row",
    "zstack": "layer",
    "card": "surface",
    "grid": "grid",
}


class WidgetSemanticLowerer:
    """Pure V3 lowerer from builder nodes to renderer semantic nodes."""

    def __init__(self, *, is_node_mapping, should_include_node):
        self.is_node_mapping = is_node_mapping
        self.should_include_node = should_include_node

    def initial_budget(self):
        return {"remaining": SEMANTIC_IR_MAX_NODES, "warnings": set()}

    def safe_value(self, value):
        if isinstance(value, dict):
            result = {}
            bindings = {}
            for key, item in value.items():
                string_key = str(key)
                result[string_key] = self.safe_value(item)
                item_binding = self._param_binding(item)
                if item_binding:
                    bindings[string_key] = self.safe_value(item_binding)
            if bindings:
                result[_PARAM_BINDINGS_KEY] = bindings
            return result
        if isinstance(value, (list, tuple)):
            return [self.safe_value(item) for item in value]
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    def _param_binding(self, value):
        binding = getattr(value, _PARAM_BINDING_ATTR, None)
        return dict(binding) if isinstance(binding, dict) else None

    def _copy_fields(self, source, fields):
        result = {}
        bindings = {}
        for key in fields:
            if key in source:
                raw = source[key]
                result[key] = self.safe_value(raw)
                binding = self._param_binding(raw)
                if binding:
                    bindings[key] = self.safe_value(binding)
        if bindings:
            result[_PARAM_BINDINGS_KEY] = bindings
        return result

    def _node_kind(self, node):
        node_type = str(node.get("type") or "node")
        if node_type == "semantic":
            primitive = node.get("_semanticPrimitive")
            if primitive:
                return str(primitive)
        role = node.get("_semanticRole")
        if role and node_type not in {"vstack", "hstack", "zstack", "card", "grid"}:
            return str(role)
        if node_type in _CONTAINER_KIND:
            return _CONTAINER_KIND[node_type]
        if node_type == "lineChart":
            return "line"
        if node_type == "barChart":
            return "bar"
        if node_type == "ringChart":
            return "ring"
        if node_type == "sparkline":
            return "sparkline"
        if node_type == "icon":
            return "symbol"
        if node_type == "timer":
            return "timer"
        return node_type

    def _node_props(self, node):
        if node.get("type") == "semantic":
            return self.safe_value(dict(node.get("_semanticProps") or {}))
        props = self._copy_fields(node, _PROP_FIELDS)
        if node.get("type") == "image":
            asset_name = props.pop("asset", None) or node.get("asset") or node.get("name")
            dark_asset = props.pop("darkAsset", None) or node.get("darkAsset")
            if asset_name is not None or dark_asset is not None:
                asset = {}
                if asset_name is not None:
                    asset["light"] = self.safe_value(asset_name)
                if dark_asset is not None:
                    asset["dark"] = self.safe_value(dark_asset)
                props["asset"] = asset
        return props

    def _error_node(self, message):
        return {
            "kind": "text",
            "props": {"content": str(message)},
            "style": {
                "size": 12,
                "weight": "semibold",
                "color": "#DC2626",
                "darkColor": "#FCA5A5",
                "maxLines": 3,
                "minimumScaleFactor": 0.72,
            },
        }

    def _once(self, budget, key, message):
        if budget is None:
            return self._error_node(message)
        warnings = budget.setdefault("warnings", set())
        if key in warnings:
            return None
        warnings.add(key)
        return self._error_node(message)

    def lower_node(self, node, family_name, depth=1, budget=None):
        if not self.is_node_mapping(node):
            return None
        if not self.should_include_node(node, family_name):
            return None
        if depth > SEMANTIC_IR_MAX_DEPTH:
            return self._once(budget, "max_depth", "小组件布局嵌套过深，后续内容已省略。")
        if budget is None:
            budget = self.initial_budget()
        if budget.get("remaining", 0) <= 0:
            return self._once(budget, "max_nodes", "小组件元素过多，后续内容已省略。")
        budget["remaining"] = int(budget.get("remaining", 0)) - 1

        result = {"kind": self._node_kind(node)}
        node_type = node.get("type")
        if node_type and node_type != "semantic":
            result["sourceType"] = str(node_type)
        role = node.get("_semanticRole")
        if role is not None:
            result["role"] = str(role)
        slot = node.get("_semanticSlot")
        if slot is not None:
            result["slot"] = str(slot)

        props = self._node_props(node)
        if props:
            result["props"] = props
        style = self._copy_fields(node, _STYLE_FIELDS)
        if style:
            result["style"] = style
        layout = self._copy_fields(node, _LAYOUT_FIELDS)
        if layout:
            result["layout"] = layout
        behavior = self._copy_fields(node, _BEHAVIOR_FIELDS)
        if node.get("_hiddenFamilies"):
            behavior["hiddenFamilies"] = self.safe_value(node.get("_hiddenFamilies"))
        if node.get("_visibleFamilies"):
            behavior["visibleFamilies"] = self.safe_value(node.get("_visibleFamilies"))
        if behavior:
            result["behavior"] = behavior

        children = self._lower_children(node.get("children") or [], family_name, depth, budget, "children")
        if children:
            result["children"] = children

        slots = {}
        for field, slot_name in (("overlayChildren", "overlay"), ("maskChildren", "mask")):
            slot_children = self._lower_children(node.get(field) or [], family_name, depth, budget, slot_name)
            if slot_children:
                slots[slot_name] = slot_children
        if slots:
            result["slots"] = slots
        return result

    def _lower_children(self, raw_children, family_name, depth, budget, slot_name):
        if not isinstance(raw_children, (list, tuple)):
            return []
        children = []
        for child in raw_children[:SEMANTIC_IR_MAX_CHILDREN_PER_NODE]:
            child_ir = self.lower_node(child, family_name, depth + 1, budget)
            if child_ir is not None:
                children.append(child_ir)
        if len(raw_children) > SEMANTIC_IR_MAX_CHILDREN_PER_NODE:
            key = "max_children" if slot_name == "children" else f"max_{slot_name}_children"
            message = "小组件单层元素过多，后续内容已省略。" if slot_name == "children" else "小组件插槽元素过多，后续内容已省略。"
            warning = self._once(budget, key, message)
            if warning is not None:
                children.append(warning)
        return children
