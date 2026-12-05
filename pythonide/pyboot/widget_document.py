"""Typed internal document model for PythonIDE Widget V3.

This module intentionally stays private to ``widget.py``.  The public contract
is still the V3 semantic JSON emitted by ``Widget.render()``; these classes are
the builder-side source of truth used before that JSON is produced.
"""

from collections.abc import MutableMapping


def _normalise_fields(fields):
    result = {}
    for key, value in dict(fields or {}).items():
        if value is not None:
            result[str(key)] = value
    return result


class WidgetNode(MutableMapping):
    """Typed builder node with mapping compatibility for existing modifiers.

    ``widget.py`` has a large public surface where modifiers historically wrote
    flat keys such as ``node["size"]`` or ``node["frame"]``.  Rewriting every
    modifier at once would add risk without changing the public V3 IR.  This
    class keeps those writes working while moving children and node identity out
    of raw dictionaries.
    """

    default_type = "node"
    __slots__ = ("node_type", "fields", "children", "overlay_children", "mask_children")

    def __init__(self, node_type=None, fields=None, children=None,
                 overlay_children=None, mask_children=None):
        self.node_type = str(node_type or self.default_type or "node")
        self.fields = _normalise_fields(fields)
        self.children = self._coerce_children(children)
        self.overlay_children = self._coerce_children(overlay_children)
        self.mask_children = self._coerce_children(mask_children)

    @classmethod
    def coerce(cls, value):
        if isinstance(value, cls):
            return value
        if isinstance(value, dict):
            node_type = value.get("type") or "node"
            fields = {}
            children = []
            overlay_children = []
            mask_children = []
            for key, item in value.items():
                if key == "type":
                    continue
                if key == "children":
                    children = item
                    continue
                if key == "overlayChildren":
                    overlay_children = item
                    continue
                if key == "maskChildren":
                    mask_children = item
                    continue
                fields[key] = item
            return create_widget_node(
                node_type,
                fields=fields,
                children=children,
                overlay_children=overlay_children,
                mask_children=mask_children,
            )
        raise TypeError(f"WidgetNode cannot wrap {type(value).__name__}")

    @classmethod
    def _coerce_children(cls, value):
        if value is None:
            return []
        if not isinstance(value, list):
            value = list(value or [])
        return [WidgetNode.coerce(item) for item in value]

    def append_child(self, child):
        node = WidgetNode.coerce(child)
        self.children.append(node)
        return node

    def append_overlay(self, child):
        node = WidgetNode.coerce(child)
        self.overlay_children.append(node)
        return node

    def append_mask(self, child):
        node = WidgetNode.coerce(child)
        self.mask_children.append(node)
        return node

    def set_fields(self, **fields):
        self.fields.update(_normalise_fields(fields))
        return self

    def __getitem__(self, key):
        if key == "type":
            return self.node_type
        if key == "children":
            return self.children
        if key == "overlayChildren":
            return self.overlay_children
        if key == "maskChildren":
            return self.mask_children
        return self.fields[key]

    def __setitem__(self, key, value):
        if key == "type":
            self.node_type = str(value or "node")
        elif key == "children":
            self.children = self._coerce_children(value)
        elif key == "overlayChildren":
            self.overlay_children = self._coerce_children(value)
        elif key == "maskChildren":
            self.mask_children = self._coerce_children(value)
        else:
            self.fields[key] = value

    def __delitem__(self, key):
        if key == "type":
            raise KeyError("type")
        if key == "children":
            self.children = []
            return
        if key == "overlayChildren":
            self.overlay_children = []
            return
        if key == "maskChildren":
            self.mask_children = []
            return
        del self.fields[key]

    def __iter__(self):
        yield "type"
        for key in self.fields:
            yield key
        if self.children:
            yield "children"
        if self.overlay_children:
            yield "overlayChildren"
        if self.mask_children:
            yield "maskChildren"

    def __len__(self):
        count = 1 + len(self.fields)
        if self.children:
            count += 1
        if self.overlay_children:
            count += 1
        if self.mask_children:
            count += 1
        return count

    def __contains__(self, key):
        return (
            key == "type"
            or key in self.fields
            or (key == "children" and bool(self.children))
            or (key == "overlayChildren" and bool(self.overlay_children))
            or (key == "maskChildren" and bool(self.mask_children))
        )

    def get(self, key, default=None):
        if key == "type":
            return self.node_type
        if key == "children":
            return self.children
        if key == "overlayChildren":
            return self.overlay_children
        if key == "maskChildren":
            return self.mask_children
        return self.fields.get(key, default)

    def pop(self, key, default=None):
        if key == "type":
            if default is None:
                raise KeyError("type")
            return default
        if key == "children":
            old = self.children
            self.children = []
            return old
        if key == "overlayChildren":
            old = self.overlay_children
            self.overlay_children = []
            return old
        if key == "maskChildren":
            old = self.mask_children
            self.mask_children = []
            return old
        return self.fields.pop(key, default)

    def setdefault(self, key, default=None):
        if key == "children":
            if not self.children and default:
                self.children = self._coerce_children(default)
            return self.children
        if key == "overlayChildren":
            if not self.overlay_children and default:
                self.overlay_children = self._coerce_children(default)
            return self.overlay_children
        if key == "maskChildren":
            if not self.mask_children and default:
                self.mask_children = self._coerce_children(default)
            return self.mask_children
        return self.fields.setdefault(key, default)

    def to_mapping(self):
        result = {"type": self.node_type}
        for key, value in self.fields.items():
            result[key] = value
        if self.children:
            result["children"] = [
                child.to_mapping() if isinstance(child, WidgetNode) else child
                for child in self.children
            ]
        if self.overlay_children:
            result["overlayChildren"] = [
                child.to_mapping() if isinstance(child, WidgetNode) else child
                for child in self.overlay_children
            ]
        if self.mask_children:
            result["maskChildren"] = [
                child.to_mapping() if isinstance(child, WidgetNode) else child
                for child in self.mask_children
            ]
        return result


class SemanticNode(WidgetNode):
    default_type = "semantic"


class TextNode(WidgetNode):
    default_type = "text"


class RichTextNode(WidgetNode):
    default_type = "richText"


class LabelNode(WidgetNode):
    default_type = "label"


class IconNode(WidgetNode):
    default_type = "icon"


class SVGNode(WidgetNode):
    default_type = "svg"


class SpacerNode(WidgetNode):
    default_type = "spacer"


class DividerNode(WidgetNode):
    default_type = "divider"


class ShapeNode(WidgetNode):
    default_type = "shape"


class PathNode(WidgetNode):
    default_type = "path"


class ProgressNode(WidgetNode):
    default_type = "progress"


class LineChartNode(WidgetNode):
    default_type = "lineChart"


class BarChartNode(WidgetNode):
    default_type = "barChart"


class RingChartNode(WidgetNode):
    default_type = "ringChart"


class GaugeNode(WidgetNode):
    default_type = "gauge"


class TimerNode(WidgetNode):
    default_type = "timer"


class ImageNode(WidgetNode):
    default_type = "image"


class ButtonNode(WidgetNode):
    default_type = "button"


class ToggleNode(WidgetNode):
    default_type = "toggle"


class StackNode(WidgetNode):
    default_type = "vstack"


class GridNode(WidgetNode):
    default_type = "grid"


class CardNode(WidgetNode):
    default_type = "card"


class CanvasNode(WidgetNode):
    default_type = "canvas"


class TableNode(WidgetNode):
    default_type = "table"


class TableCellNode(WidgetNode):
    default_type = "tableCell"


class FlipNode(WidgetNode):
    default_type = "vflip"


class EmojiNode(WidgetNode):
    default_type = "emoji"


_NODE_CLASSES = {
    "semantic": SemanticNode,
    "text": TextNode,
    "richText": RichTextNode,
    "label": LabelNode,
    "icon": IconNode,
    "svg": SVGNode,
    "spacer": SpacerNode,
    "divider": DividerNode,
    "shape": ShapeNode,
    "path": PathNode,
    "progress": ProgressNode,
    "sparkline": LineChartNode,
    "lineChart": LineChartNode,
    "barChart": BarChartNode,
    "ringChart": RingChartNode,
    "gauge": GaugeNode,
    "timer": TimerNode,
    "image": ImageNode,
    "button": ButtonNode,
    "toggle": ToggleNode,
    "hstack": StackNode,
    "vstack": StackNode,
    "zstack": StackNode,
    "grid": GridNode,
    "card": CardNode,
    "canvas": CanvasNode,
    "table": TableNode,
    "tableCell": TableCellNode,
    "vflip": FlipNode,
    "emoji": EmojiNode,
}


def create_widget_node(node_type, fields=None, children=None,
                       overlay_children=None, mask_children=None, **extra_fields):
    """Create the typed builder node for a canonical Widget node type."""
    merged_fields = _normalise_fields(fields)
    merged_fields.update(_normalise_fields(extra_fields))
    node_type = str(node_type or "node")
    node_class = _NODE_CLASSES.get(node_type, WidgetNode)
    return node_class(
        node_type,
        fields=merged_fields,
        children=children,
        overlay_children=overlay_children,
        mask_children=mask_children,
    )


class WidgetDocument:
    """Typed builder document behind the public ``Widget`` API."""

    __slots__ = (
        "root", "stack", "style_name", "style", "background",
        "background_image", "background_dark_image",
        "background_image_content_mode", "background_image_focal",
        "background_image_overlay", "background_image_dark_overlay",
        "background_image_overlay_opacity", "background_image_scrim",
        "background_image_scrim_opacity", "padding", "layout_mode",
        "timeline", "node_count", "rendered", "last_block",
        "content_margins_disabled", "container_background_removable",
        "transparent_background",
    )

    def __init__(self, *, root, style_name=None, style=None, background=None,
                 padding=None, layout_mode="auto"):
        self.root = WidgetNode.coerce(root)
        self.stack = [self.root]
        self.style_name = style_name
        self.style = style
        self.background = background
        self.background_image = None
        self.background_dark_image = None
        self.background_image_content_mode = "fill"
        self.background_image_focal = "center"
        self.background_image_overlay = None
        self.background_image_dark_overlay = None
        self.background_image_overlay_opacity = None
        self.background_image_scrim = None
        self.background_image_scrim_opacity = None
        self.padding = padding
        self.layout_mode = layout_mode
        self.timeline = None
        self.node_count = 0
        self.rendered = False
        self.last_block = None
        self.content_margins_disabled = False
        self.container_background_removable = None
        self.transparent_background = False

    @property
    def current(self):
        return self.stack[-1]

    def add_node(self, node):
        return self.current.append_child(node)

    def build_semantic_ir(
        self,
        *,
        schema,
        family_name,
        lower_root,
        safe_value,
        background_value,
        background_image,
        serialize_background,
        url=None,
    ):
        """Build the public V3 semantic document envelope from this document."""
        document = {
            "schema": schema,
            "version": 3,
            "kind": "widget",
            "family": family_name,
            "layoutMode": self.layout_mode,
            "overflow": {"policy": "adaptive"},
        }
        if self.style_name:
            document["theme"] = self.style_name
        resolved_background = serialize_background(background_value)
        if resolved_background:
            document["background"] = resolved_background
        if background_image:
            document["backgroundImage"] = background_image
        layout = {}
        if self.padding is not None:
            layout["padding"] = safe_value(self.padding)
        if self.content_margins_disabled:
            layout["contentMarginsDisabled"] = True
        if layout:
            document["layout"] = layout
        behavior = {}
        if url is not None:
            behavior["url"] = str(url)
        if self.transparent_background:
            behavior["transparentBackground"] = True
        if self.container_background_removable is not None:
            behavior["containerBackgroundRemovable"] = bool(self.container_background_removable)
        if behavior:
            document["behavior"] = behavior
        root = lower_root(self.root)
        document["root"] = root if root is not None else {"kind": "empty"}
        return document
