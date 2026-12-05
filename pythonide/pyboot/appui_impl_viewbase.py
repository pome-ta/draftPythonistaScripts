"""View base internals for appui."""

from __future__ import annotations

import threading
import weakref as _weakref
from collections.abc import Mapping, Sequence

import appui_diagnostics as _diagnostics
import appui_events as _events
from appui_dependencies import (
    dynamic as _dynamic,
    evaluate_modifier_slot,
    is_dynamic,
)
import appui_impl_core as _core
from appui_contract_values import (
    Action,
    normalize_alignment,
    normalize_bool,
    normalize_callback,
    normalize_children,
    normalize_color,
    normalize_edge,
    normalize_finite_number,
    normalize_keyboard,
    normalize_presentation_detent,
    normalize_sequence,
    normalize_shape_style,
    normalize_token,
    normalize_view_props,
    normalize_wire_value,
)
from appui_semantics import (
    Gesture,
    Namespace,
    _animation_wire_value,
    _transition_wire_value,
)
from appui_semantic_domains import LazyPresentationContent, normalize_scroll_anchor
from appui_schema import VIEW_SPEC_BY_TYPE as _SCHEMA_VIEW_SPEC_BY_TYPE

# ==================== Color Utility ====================

def _color_str(color):
    """Compatibility alias for the canonical AppUI color codec."""
    return normalize_color(color, owner="AppUI", field="color", default="clear")


def _binding_components(value, on_change=None):
    binding_id = getattr(value, 'binding_id', None)
    binding_field = getattr(value, 'field_name', None)
    dynamic_value = getattr(value, 'dynamic_value', None)
    setter = getattr(value, 'set', None)
    if not (binding_id and binding_field and dynamic_value is not None and callable(setter)):
        return value, on_change, None
    adapter = getattr(value, '_callback_adapter', None)
    callback = adapter(on_change) if callable(adapter) else setter
    metadata = dict(value.native_metadata()) if callable(
        getattr(value, 'native_metadata', None)
    ) else {
        'binding_id': str(binding_id),
        'binding_field': str(binding_field),
    }
    native_setter = getattr(value, 'set_silently', setter)
    try:
        binding_owner = value._state()
    except Exception:
        binding_owner = None
    _core._register_runtime_binding(
        binding_id,
        binding_field,
        native_setter,
        owner=binding_owner,
    )
    return dynamic_value, callback, metadata


def _apply_binding_metadata(values, metadata):
    if metadata:
        values.update(metadata)
    return values


def _first_not_none(*values):
    for value in values:
        if value is not None:
            return value
    return None


def _reject_unknown_kwargs(owner, kwargs):
    if not kwargs:
        return
    names = tuple(sorted(str(name) for name in kwargs))
    _diagnostics.record(
        "compat.ignored_kwargs",
        owner=str(owner),
        kwargs=names,
    )
    strict = _diagnostics.strict_enabled()
    try:
        from miniapp_security import profile as _miniapp_profile
        strict = strict or _miniapp_profile() == "declared"
    except Exception:
        pass
    if strict:
        raise TypeError(
            f"{owner} got unsupported keyword argument(s): "
            + ", ".join(names)
        )


# ==================== Modifier ====================

_MODIFIER_BOOL_FIELDS = frozenset({
    ("glass_effect", "interactive"),
    ("background_extension_effect", "enabled"),
    ("tab_view_bottom_accessory", "enabled"),
    ("navigation_destination", "is_presented"),
    ("alert", "is_presented"),
    ("sheet", "is_presented"),
    ("sheet", "interactive_dismiss_disabled"),
    ("full_screen_cover", "is_presented"),
    ("confirmation_dialog", "is_presented"),
    ("popover", "is_presented"),
    ("inspector", "is_presented"),
    ("scroll_edge_effect_hidden", "hidden"),
    ("matched_geometry_effect", "is_source"),
    ("disabled", "value"),
    ("navigation_bar_back_button_hidden", "value"),
    ("accessibility_hidden", "value"),
    ("accessibility_responds_to_user_interaction", "value"),
    ("fixed_size", "horizontal"),
    ("fixed_size", "vertical"),
    ("scroll_target_layout", "enabled"),
    ("scroll_clip_disabled", "disabled"),
    ("symbol_effect", "is_active"),
    ("keyframe_animator", "repeating"),
})

def _build_typed_action(action, path):
    spec = _SCHEMA_VIEW_SPEC_BY_TYPE.get("button")
    props = {"title": action.title, "disabled": action.disabled}
    if action.action is not None:
        props["callback_id"] = _core._register_callback(
            action.action, key=f"{path}.callback"
        )
    if action.role is not None:
        props["role"] = action.role
    if action.system_image is not None:
        props["system_image"] = action.system_image
    node = {
        "type": "button",
        "type_id": spec.type_id if spec is not None else 0,
        "id": path,
        "props": props,
    }
    if action.id is not None:
        node["key"] = action.id
    return node


_ACTION_COLLECTION_FIELDS = frozenset({
    ("alert", "actions"),
    ("confirmation_dialog", "actions"),
    ("context_menu", "content"),
    ("swipe_actions", "actions"),
    ("swipe_actions", "leading"),
    ("swipe_actions", "trailing"),
})

_INTERACTIVE_ACTION_VIEW_TYPES = frozenset({
    "button",
    "close_button",
    "menu",
    "divider",
    "link",
    "paste_button",
    "rename_button",
    "edit_button",
    "toggle",
    "picker",
})


def _diagnose_legacy_action_view(view, *, owner, path):
    """Make compatibility action collections explicit instead of silently inert.

    Existing ``View`` action items remain source compatible and are lowered as
    complete view nodes.  A non-interactive legacy node is still legal in the
    default profile, but now emits a machine-readable diagnostic; strict mode
    rejects it at the Python boundary.  New code should use ``Action`` or an
    interactive view such as ``Button``/``Menu``.
    """
    view_type = str(getattr(view, "_type", type(view).__name__))
    if view_type in _INTERACTIVE_ACTION_VIEW_TYPES:
        return
    _diagnostics.record_fallback(
        "action.noninteractive_legacy_view",
        owner=str(owner),
        path=str(path),
        view_type=view_type,
    )
    if _diagnostics.strict_enabled():
        raise TypeError(
            f"{owner} action item at {path} must be Action or an interactive "
            f"View, not {view.__class__.__name__}"
        )


def _attach_declared_view_callbacks(view, props):
    """Validate every callback field and recover falsey callable objects.

    Older view implementations guarded callback registration with truthiness.
    A callable is present when it is not ``None``; this centralized pass keeps
    all existing callback IDs while filling only fields a legacy guard omitted.
    """
    for attribute, value in vars(view).items():
        if not attribute.startswith("_on_") or value is None:
            continue
        callback = normalize_callback(
            value,
            owner=view.__class__.__name__,
            field=attribute[1:],
            optional=False,
        )
        prop_name = attribute[1:] + "_id"
        if prop_name not in props:
            props[prop_name] = _core._register_callback(
                callback,
                suffix=attribute[1:].replace("on_", "", 1) or "callback",
            )

    special = {
        "_column_visibility_callback": "on_change_id",
    }
    if getattr(view, "_type", None) == "button":
        special["_action"] = "callback_id"
    elif getattr(view, "_type", None) == "rename_button":
        special["_action"] = "action_id"
    for attribute, prop_name in special.items():
        value = getattr(view, attribute, None)
        if value is None:
            continue
        callback = normalize_callback(
            value,
            owner=view.__class__.__name__,
            field=attribute[1:],
            optional=False,
        )
        if prop_name not in props:
            props[prop_name] = _core._register_callback(
                callback,
                suffix=attribute[1:],
            )
    return props

class _Mod:
    """Internal modifier representation.

    Callable values are registered as callbacks during _to_dict() — deferred
    registration ensures stable path-based IDs and correct generation tracking.
    View values are built recursively with proper path-based IDs.
    """
    __slots__ = ('type', 'kv')

    def __init__(self, t, **kv):
        self.type = t
        self.kv = kv

    def _to_dict(self, path_prefix=""):
        d = {'type': self.type}
        node_id = path_prefix.split(".m", 1)[0] if ".m" in path_prefix else path_prefix
        modifier_index = -1
        if ".m" in path_prefix:
            ordinal = path_prefix.rsplit(".m", 1)[-1]
            if ordinal.isdigit():
                modifier_index = int(ordinal)
        is_presentation = self.type in {
            'sheet', 'full_screen_cover', 'popover', 'inspector',
            'navigation_destination',
        }
        for k, v in self.kv.items():
            if isinstance(v, LazyPresentationContent):
                presented = bool(d.get('is_presented', False))
                d['lazy_content'] = True
                d['presentation_slot_id'] = path_prefix
                d['presentation_generation'] = (
                    _core._presentation_content_generation(
                        path_prefix,
                        presented=presented,
                    )
                )
                if not presented:
                    d['content_materialized'] = False
                    continue
                materialized = v.materialize()
                if not isinstance(materialized, View):
                    _diagnostics.record(
                        'presentation.content_invalid',
                        modifier=self.type,
                        slot_id=path_prefix,
                        value_type=type(materialized).__name__,
                    )
                    raise TypeError(
                        f'{self.type} content builder must return a View, '
                        f'not {type(materialized).__name__}'
                    )
                d['content'] = materialized._build(
                    f"{path_prefix}.content.g{d['presentation_generation']}"
                )
                d['content_materialized'] = True
                continue
            built = self._build_value(
                v,
                f"{path_prefix}.{k}",
                node_id,
                k,
                modifier_index,
            )
            if built is not None:
                d[k] = built
        if is_presentation and bool(d.get('is_presented')) and 'content' not in d:
            d['content_missing'] = True
            _diagnostics.record(
                'presentation.content_missing',
                modifier=self.type,
                slot_id=path_prefix,
            )
        return d

    def _build_value(self, v, path, node_id="", field_name="", modifier_index=-1):
        if v is None:
            return None
        if is_dynamic(v):
            evaluated = evaluate_modifier_slot(
                v,
                node_id=node_id,
                modifier_type=self.type,
                field_name=field_name,
                modifier_index=modifier_index,
            )
            return self._build_value(
                evaluated, path, node_id, field_name, modifier_index
            )
        if field_name in {"callback_id", "action_id"} or (
            field_name.startswith("on_") and field_name.endswith("_id")
        ):
            callback = normalize_callback(
                v,
                owner=f"modifier.{self.type}",
                field=field_name,
                optional=False,
            )
            return _core._register_callback(callback, key=path)
        if (self.type, field_name) in _MODIFIER_BOOL_FIELDS:
            return normalize_bool(
                v,
                owner=f"modifier.{self.type}",
                field=field_name,
            )
        if callable(v):
            return _core._register_callback(v, key=path)
        if isinstance(v, Action):
            return _build_typed_action(v, path)
        if isinstance(v, View):
            if (self.type, field_name) in _ACTION_COLLECTION_FIELDS:
                _diagnose_legacy_action_view(
                    v,
                    owner=f"modifier.{self.type}",
                    path=path,
                )
            return v._build(path)
        if isinstance(v, Sequence) and not isinstance(
            v, (str, bytes, bytearray, memoryview)
        ):
            built = [self._build_value(
                item, f"{path}.{i}", node_id, field_name, modifier_index
            )
                     for i, item in enumerate(v)]
            return [x for x in built if x is not None]
        if isinstance(v, Mapping):
            return {dk: self._build_value(
                dv, f"{path}.{dk}", node_id, str(dk), modifier_index
            )
                    for dk, dv in v.items() if dv is not None}
        to_wire = getattr(v, "to_wire", None)
        if callable(to_wire):
            return self._build_value(
                to_wire(), path, node_id, field_name, modifier_index
            )
        return normalize_wire_value(
            v,
            owner=f"modifier.{self.type}",
            field=field_name or "value",
            max_items=10_000,
        )


def _diagnose_layout_modifier_stack(view_type, modifiers, path):
    """Record layout contracts that AppUI can render but should not hide.

    iOS 26 bottom chrome APIs are system-managed and can occupy the same
    visual region. AppUI keeps compatibility by serializing all modifiers, but
    development diagnostics must make conflicting root contracts visible.
    """
    if view_type != "tab_view" or not modifiers:
        return

    has_enabled_accessory = any(
        m.get("type") == "tab_view_bottom_accessory"
        and m.get("enabled", True) is not False
        for m in modifiers
    )
    has_bottom_safe_area_bar = any(
        m.get("type") == "safe_area_bar"
        and str(m.get("edge", "bottom")).lower() == "bottom"
        for m in modifiers
    )
    if has_bottom_safe_area_bar:
        _diagnostics.record(
            "layout.bottom_safe_area_bar_on_tab_view",
            path=path,
            view_type=view_type,
            modifier="safe_area_bar",
            reason=(
                "bottom safe_area_bar is attached to TabView; attach it to "
                "the active tab page content to avoid covering the system tab bar"
            ),
        )
    if has_enabled_accessory and has_bottom_safe_area_bar:
        _diagnostics.record(
            "layout.bottom_chrome_conflict",
            path=path,
            view_type=view_type,
            modifiers=("bottom_accessory", "safe_area_bar"),
            reason=(
                "bottom accessory and bottom safe_area_bar are both "
                "attached to the same TabView"
            ),
        )


def _node_has_modifier(node, modifier_type):
    if not isinstance(node, dict):
        return False
    if any(m.get("type") == modifier_type for m in node.get("modifiers", ())):
        return True
    for child in node.get("children", ()) or ():
        if _node_has_modifier(child, modifier_type):
            return True
    return False


def _diagnose_ios26_tab_search_contract(view_type, node, modifiers, path):
    if view_type != "tab_view":
        return
    children = node.get("children", ()) or ()
    search_tabs = [
        child for child in children
        if isinstance(child, dict)
        and child.get("type") == "tab"
        and str(child.get("props", {}).get("role", "")).lower() == "search"
    ]
    if not search_tabs:
        return

    has_tabview_searchable = any(
        m.get("type") == "searchable" for m in modifiers or ()
    )
    has_search_activation = any(
        m.get("type") == "tab_view_search_activation" for m in modifiers or ()
    )
    has_nested_searchable = any(
        _node_has_modifier(tab, "searchable") for tab in search_tabs
    )

    if has_nested_searchable:
        _diagnostics.record(
            "ios26.searchable_inside_search_tab",
            path=path,
            view_type=view_type,
            reason=(
                "Tab(role='search') uses the system search tab contract; attach "
                "searchable() to the TabView, not inside the search tab content"
            ),
        )
    if not has_tabview_searchable:
        _diagnostics.record(
            "ios26.search_tab_without_tabview_searchable",
            path=path,
            view_type=view_type,
            reason=(
                "TabView contains Tab(role='search') but the TabView itself has "
                "no searchable() modifier, so the system search tab cannot turn "
                "the tab bar into the native search field"
            ),
        )
    if has_search_activation and not has_tabview_searchable:
        _diagnostics.record(
            "ios26.tab_search_activation_without_searchable",
            path=path,
            view_type=view_type,
            reason=(
                "tab_view_search_activation requires searchable() on the same "
                "TabView to produce native iOS 26 search tab behavior"
            ),
        )


# ==================== Programmatic Navigation ====================

def _mark_navigation_rebuild_animated():
    with _core._runtime_session.rebuild_lock:
        _core._runtime_session.animate_next = 'default'


class NavigationPath:
    """Manages a programmatic navigation stack with value-based routing.

    Supports both direct View pushing and value-based navigation::

        path = appui.NavigationPath()

        # Direct view push
        path.append(appui.Text("Detail").font("title"))

        # Value-based push (used with NavigationStack destinations)
        path.append({'tag': 'detail', 'data': item_id})
    """

    def __init__(self):
        self._views = []
        # Route identity is intentionally independent from the serialized view
        # index.  SwiftUI keeps these opaque IDs in its NavigationPath so a
        # hot reload can update destination content without turning an
        # existing page into a different route.
        self._route_ids = []
        self._next_route_sequence = 1
        self._revision = 0
        self._lock = threading.Lock()

    def _allocate_route_id_locked(self):
        while True:
            route_id = f"{id(self):x}:{self._next_route_sequence}"
            self._next_route_sequence += 1
            if route_id not in self._route_ids:
                return route_id

    def _snapshot(self):
        """Return one atomic path snapshot for renderer serialization."""
        with self._lock:
            return (
                list(self._views),
                list(self._route_ids),
                self._revision,
            )

    def _emit_change(self, source, action, **fields):
        _mark_navigation_rebuild_animated()
        _events.emit_rebuild_request(
            "navigation_path.change",
            source=source,
            target=f"navigation_path:{id(self)}",
            schedule_rebuild=_core._schedule_rebuild,
            reason="navigation_path_mutation",
            action=action,
            **fields,
        )

    @staticmethod
    def _validated_item(item, *, owner="NavigationPath"):
        if isinstance(item, View):
            return item
        if isinstance(item, bool):
            raise TypeError(
                f"{owner} items must be View, str, int, or a tagged mapping"
            )
        if isinstance(item, (str, int)):
            return item
        if isinstance(item, Mapping):
            tag = item.get("tag")
            if isinstance(tag, bool) or not isinstance(tag, (str, int)):
                raise TypeError(
                    f"{owner} mapping items require a string or integer 'tag'"
                )
            if isinstance(tag, str) and not tag.strip():
                raise ValueError(f"{owner} mapping tag must not be empty")
            return item
        raise TypeError(
            f"{owner} items must be View, str, int, or a tagged mapping"
        )

    def append(self, view_or_value):
        """Push a View or tagged value dict onto the navigation stack."""
        item = self._validated_item(view_or_value)
        with _core._state_mutation_scope():
            with self._lock:
                if len(self._views) >= 512:
                    raise ValueError("NavigationPath cannot contain more than 512 routes")
                self._views.append(item)
                self._route_ids.append(self._allocate_route_id_locked())
                self._revision += 1
                count = len(self._views)
                revision = self._revision
            self._emit_change(
                "NavigationPath.append",
                "append",
                count=count,
                revision=revision,
            )

    def pop(self, count=1):
        """Pop one or more views from the stack."""
        if isinstance(count, bool) or not isinstance(count, int):
            raise TypeError("NavigationPath.pop count must be an integer")
        requested = max(0, count)
        with _core._state_mutation_scope():
            with self._lock:
                removed = min(requested, len(self._views))
                if removed:
                    del self._views[-removed:]
                    del self._route_ids[-removed:]
                    self._revision += 1
                remaining = len(self._views)
                revision = self._revision
            if not removed:
                return
            self._emit_change(
                "NavigationPath.pop",
                "pop",
                count=removed,
                remaining=remaining,
                revision=revision,
            )

    def pop_to_root(self):
        """Pop all views, returning to root."""
        with _core._state_mutation_scope():
            with self._lock:
                removed = len(self._views)
                if removed:
                    self._views.clear()
                    self._route_ids.clear()
                    self._revision += 1
                revision = self._revision
            if not removed:
                return
            self._emit_change(
                "NavigationPath.pop_to_root",
                "pop_to_root",
                count=removed,
                remaining=0,
                revision=revision,
            )

    def replace(self, items):
        """Replace the entire navigation path."""
        replacement = normalize_sequence(
            items,
            owner="NavigationPath",
            field="items",
            optional=False,
            max_items=512,
        )
        replacement = [
            self._validated_item(item, owner=f"NavigationPath.items[{index}]")
            for index, item in enumerate(replacement)
        ]
        with _core._state_mutation_scope():
            with self._lock:
                # Preserve the longest unchanged prefix. This is the same
                # identity rule NavigationStack applies: changing a detail's
                # contents does not pop it, while replacing a route gives the
                # new route a fresh identity.
                prefix = 0
                for old, new in zip(self._views, replacement):
                    same = old is new
                    if not same and not isinstance(old, View) and not isinstance(new, View):
                        try:
                            same = bool(old == new)
                        except Exception:
                            same = False
                    if not same:
                        break
                    prefix += 1
                route_ids = self._route_ids[:prefix]
                route_ids.extend(
                    self._allocate_route_id_locked()
                    for _ in replacement[prefix:]
                )
                self._views = replacement
                self._route_ids = route_ids
                self._revision += 1
                count = len(self._views)
                revision = self._revision
            self._emit_change(
                "NavigationPath.replace",
                "replace",
                count=count,
                revision=revision,
            )

    def snapshot(self, encoder=None):
        """Return a bounded, JSON-safe route snapshot for restoration.

        Direct ``View`` routes need an ``encoder(view)`` callback because a
        live view object cannot safely be persisted. Tagged/scalar routes are
        serialized directly.
        """
        if encoder is not None and not callable(encoder):
            raise TypeError("NavigationPath snapshot encoder must be callable")
        views, route_ids, revision = self._snapshot()
        routes = []
        for index, (route_id, item) in enumerate(zip(route_ids, views)):
            if isinstance(item, View):
                if encoder is None:
                    raise TypeError(
                        "NavigationPath containing direct View routes requires "
                        "snapshot(encoder=...)"
                    )
                item = encoder(item)
            routes.append({
                'id': route_id,
                'value': normalize_wire_value(
                    item,
                    owner="NavigationPath",
                    field=f"routes[{index}]",
                    max_items=2048,
                ),
            })
        return {
            'schema': 'pythonide.appui.navigation-path.v1',
            'revision': revision,
            'routes': routes,
        }

    def restore(self, snapshot, decoder=None):
        """Atomically replace this path from ``snapshot()`` output."""
        if decoder is not None and not callable(decoder):
            raise TypeError("NavigationPath restore decoder must be callable")
        if not isinstance(snapshot, Mapping):
            raise TypeError("NavigationPath snapshot must be a mapping")
        if snapshot.get('schema') != 'pythonide.appui.navigation-path.v1':
            raise ValueError("NavigationPath snapshot schema is unsupported")
        routes = normalize_sequence(
            snapshot.get('routes'),
            owner="NavigationPath",
            field="routes",
            optional=False,
            max_items=512,
        )
        items = []
        route_ids = []
        seen = set()
        for index, route in enumerate(routes):
            if not isinstance(route, Mapping):
                raise TypeError(f"NavigationPath routes[{index}] must be a mapping")
            route_id = str(route.get('id', '')).strip()
            if (not route_id or '\x00' in route_id
                    or len(route_id.encode('utf-8')) > 512):
                raise ValueError(f"NavigationPath routes[{index}].id is invalid")
            if route_id in seen:
                raise ValueError("NavigationPath snapshot contains duplicate route ids")
            seen.add(route_id)
            value = normalize_wire_value(
                route.get('value'),
                owner="NavigationPath",
                field=f"routes[{index}].value",
                max_items=2048,
            )
            items.append(decoder(value) if decoder is not None else value)
            route_ids.append(route_id)
        with _core._state_mutation_scope():
            with self._lock:
                self._views = items
                self._route_ids = route_ids
                self._revision = max(
                    self._revision + 1,
                    int(snapshot.get('revision') or 0) + 1,
                )
                revision = self._revision
            self._emit_change(
                "NavigationPath.restore",
                "restore",
                count=len(items),
                revision=revision,
            )
        return self

    @classmethod
    def from_snapshot(cls, snapshot, decoder=None):
        path = cls()
        return path.restore(snapshot, decoder=decoder)

    def _apply_native_pop(
        self,
        expected_revision,
        remaining_route_ids,
        base_route_ids=None,
    ):
        """Apply an interactive SwiftUI pop iff it targets this exact path.

        Native back gestures are asynchronous. A timer or callback may have
        changed the Python path while the gesture was in flight; applying a
        stale numeric pop to the newer stack would remove the wrong page.
        """
        expected_ids = [str(value) for value in remaining_route_ids]
        base_ids = (
            [str(value) for value in base_route_ids]
            if isinstance(base_route_ids, (list, tuple)) else None
        )
        try:
            expected_revision = int(expected_revision)
        except (TypeError, ValueError):
            expected_revision = -1
        with _core._state_mutation_scope():
            with self._lock:
                current_ids = list(self._route_ids)
                exact_base = base_ids is not None and current_ids == base_ids
                revision_base = (
                    base_ids is None and self._revision == expected_revision
                )
                valid = (
                    (exact_base or revision_base)
                    and len(expected_ids) < len(current_ids)
                    and current_ids[:len(expected_ids)] == expected_ids
                )
                if not valid:
                    current_revision = self._revision
                else:
                    removed = len(current_ids) - len(expected_ids)
                    del self._views[-removed:]
                    del self._route_ids[-removed:]
                    self._revision += 1
                    current_revision = self._revision
            if not valid:
                _diagnostics.record(
                    "navigation.native_pop_rejected",
                    reason="stale_or_non_prefix_path",
                    expected_revision=expected_revision,
                    current_revision=current_revision,
                )
                return False
            self._emit_change(
                "NavigationPath.native_pop",
                "native_pop",
                count=removed,
                remaining=len(expected_ids),
                revision=current_revision,
            )
            return True

    @property
    def count(self):
        with self._lock:
            return len(self._views)

    @property
    def is_empty(self):
        with self._lock:
            return len(self._views) == 0


# ==================== Timer ====================

class Timer:
    """Repeating timer that triggers a callback at a fixed interval.

    The timer runs on a background daemon thread and is safe to use with
    appui.State — just mutate state inside the action and the UI will
    rebuild automatically.

    Usage::

        timer = appui.Timer(interval=1.0, action=lambda: setattr(state, 'seconds', state.seconds + 1))
        timer.start()
        # ... later ...
        timer.stop()
    """

    _all_timers = _weakref.WeakSet()
    _all_timers_lock = threading.Lock()

    def __init__(self, interval=1.0, repeats=True, action=None):
        self._interval = interval
        self._repeats = repeats
        self._action = normalize_callback(
            action,
            owner="Timer",
            field="action",
        )
        self._thread = None
        self._running = False
        self._lock = threading.Lock()
        self._session_lease = None
        with Timer._all_timers_lock:
            Timer._all_timers.add(self)

    def start(self):
        """Start the timer. No-op if already running."""
        with self._lock:
            if self._running:
                return
            self._running = True
        with Timer._all_timers_lock:
            Timer._all_timers.add(self)
        self._bind_session()
        self._schedule_next()

    def _bind_session(self):
        lease = self._session_lease
        if lease is not None and lease.active:
            return
        self._session_lease = _core._register_session_resource(
            'timer', self.stop, label=self.__class__.__name__
        )

    def _schedule_next(self):
        with self._lock:
            if not self._running:
                return
            self._thread = threading.Timer(self._interval, self._tick)
            self._thread.daemon = True
            thread = self._thread
        thread.start()

    def _tick(self):
        with self._lock:
            if not self._running:
                return
            repeats = self._repeats
        self._bind_session()
        lease = self._session_lease
        if lease is not None and not lease.active:
            self.stop()
            return
        if self._action and not _core._dispatch_session_resource_action(
            lease,
            self._action,
            label='timer',
        ):
            if lease is not None and not lease.active:
                self.stop()
                return
        if repeats:
            self._schedule_next()
        else:
            self.stop()

    def stop(self):
        """Stop the timer."""
        with self._lock:
            self._running = False
            thread = self._thread
            self._thread = None
        if thread:
            thread.cancel()
        lease = self._session_lease
        self._session_lease = None
        if lease is not None:
            lease.release()
        with Timer._all_timers_lock:
            Timer._all_timers.discard(self)

    @property
    def is_running(self):
        with self._lock:
            return self._running


# ==================== Container Context Manager ====================

_ctx_local = threading.local()


class _ContainerContext:
    """Enables ``with VStack():`` syntax for declarative child nesting.

    Views created inside the ``with`` block are automatically collected
    as children of the container.  Nesting is supported::

        with VStack() as root:
            Text("Title")
            with HStack():
                Button("OK", action=on_ok)
                Button("Cancel", action=on_cancel)
        return root
    """

    @staticmethod
    def _get_stack():
        if not hasattr(_ctx_local, 'stack'):
            _ctx_local.stack = []
        return _ctx_local.stack

    def __init__(self, container_view):
        self._view = container_view
        self._children = []

    def __enter__(self):
        stack = self._get_stack()
        if stack:
            parent = stack[-1]
            # Use identity (is) not equality (==) to remove the exact
            # view that __init__ auto-registered, not a duplicate.
            for i in range(len(parent._children) - 1, -1, -1):
                if parent._children[i] is self._view:
                    del parent._children[i]
                    break
        stack.append(self)
        return self._view

    def __exit__(self, exc_type, exc_val, exc_tb):
        stack = self._get_stack()
        # Robust pop: find and remove ourselves even if the stack is
        # corrupted by an exception inside a nested __enter__.
        idx = None
        for i in range(len(stack) - 1, -1, -1):
            if stack[i] is self:
                idx = i
                break
        if idx is not None:
            del stack[idx:]
        self._view._set_ctx_children(self._children)
        if stack:
            stack[-1]._children.append(self._view)
        return False

    @staticmethod
    def _auto_register(view):
        """Called from View.__init__ to auto-register into the current context."""
        stack = _ContainerContext._get_stack()
        if stack:
            stack[-1]._children.append(view)


# ==================== View Base ====================

def _tolerant(method):
    """Wrap a modifier method to diagnose unexpected keyword arguments.

    LLMs often generate SwiftUI-style kwargs not in the Python API signature.
    Compatibility mode keeps old scripts running, but every ignored kwarg is
    now observable. Set ``APPUI_STRICT_DIAGNOSTICS=1`` to raise instead.
    """
    import functools, inspect
    sig = inspect.signature(method)
    has_var_kw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )
    if has_var_kw:
        return method

    valid_names = set(sig.parameters.keys())

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        unexpected = [k for k in kwargs if k not in valid_names]
        if unexpected:
            owner = args[0].__class__.__name__ if args else ""
            _diagnostics.record(
                "compat.ignored_kwargs",
                owner=owner,
                method=getattr(method, "__name__", "<callable>"),
                kwargs=tuple(unexpected),
            )
            if _diagnostics.strict_enabled():
                raise TypeError(
                    f"{method.__qualname__} got unsupported keyword argument(s): "
                    + ", ".join(sorted(unexpected))
                )
        cleaned = {k: v for k, v in kwargs.items() if k in valid_names}
        return method(*args, **cleaned)
    return wrapper


class View:
    """Base class for all SwiftUI views."""
    _type = 'empty'

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        for name in list(vars(cls)):
            if name.startswith('_') and name != '__init__':
                continue
            val = vars(cls)[name]
            if callable(val) and not isinstance(val, (classmethod, staticmethod, type)):
                setattr(cls, name, _tolerant(val))

    def __init__(self):
        self._modifiers = []
        self._explicit_key = None
        self._implicit_key = None
        self._ctx_children = None
        _ContainerContext._auto_register(self)

    @staticmethod
    def _presented_content(content):
        """Preserve presentation builders until their surface actually opens."""
        if callable(content) and not isinstance(content, View):
            return LazyPresentationContent(content)
        return content

    def id(self, key):
        """Assign an explicit stable key and emit an ``id`` modifier."""
        self._explicit_key = str(key)
        self._modifiers.append(_Mod('id', value=str(key)))
        return self

    def _identity_key(self):
        """Return the stable identity key used for keyed structural diffing."""
        explicit_key = getattr(self, '_explicit_key', None)
        if explicit_key is not None:
            return str(explicit_key)
        implicit_key = getattr(self, '_implicit_key', None)
        if implicit_key is not None:
            return str(implicit_key)
        return None

    def _props(self):
        return {}

    def _children(self):
        return None

    def _set_ctx_children(self, children):
        """Set children collected from a ``with`` context manager block."""
        self._ctx_children = children

    def _build(self, path="0"):
        """Serialize this view tree to a dict with stable path-based IDs.

        Sets the session current path so that _core._register_callback (called from _props
        and _Mod._build_value) can derive stable callback IDs.

        Auto-registration: if Aurora is active, every leaf View that
        exposes bindable properties (Text, Slider, TextField, Toggle,
        ProgressView) gets a handle registered automatically — no
        manual path wiring needed.
        """
        saved_path = _core._get_current_path()
        _core._set_current_path(path)
        try:
            if self._type != 'empty' and self._type not in _SCHEMA_VIEW_SPEC_BY_TYPE:
                _diagnostics.record(
                    "schema.unknown_view_type",
                    owner=self.__class__.__name__,
                    bridge_type=self._type,
                    path=path,
                )
                if _diagnostics.strict_enabled():
                    raise TypeError(
                        f"{self.__class__.__name__} uses unregistered AppUI "
                        f"bridge type {self._type!r}"
                    )
            spec = _SCHEMA_VIEW_SPEC_BY_TYPE.get(self._type)
            raw_props = _attach_declared_view_callbacks(self, self._props())
            d = {
                'type': self._type,
                'type_id': spec.type_id if spec is not None else 0,
                'id': path,
                'props': normalize_view_props(self._type, raw_props),
            }
            identity_key = self._identity_key()
            if identity_key is not None:
                d['key'] = identity_key
            ch = self._children()
            if ch is not None:
                d['children'] = []
                child_path_counts = {}
                normalized_children = normalize_children(
                    ch,
                    owner=self.__class__.__name__,
                )
                for i, c in enumerate(normalized_children):
                    if isinstance(c, View):
                        key = c._identity_key() or str(i)
                        key = str(key)
                        count = child_path_counts.get(key, 0)
                        child_path_counts[key] = count + 1
                        path_key = key if count == 0 else f"{key}#{count}"
                        if count > 0:
                            _diagnostics.record(
                                "identity.duplicate_child_key",
                                parent_path=path,
                                child_key=key,
                                child_type=getattr(c, "_type", type(c).__name__),
                                occurrence=count + 1,
                            )
                        d['children'].append(c._build(f"{path}.{path_key}"))
                    elif isinstance(c, Action):
                        d['children'].append(_build_typed_action(c, f"{path}.{i}"))
                    elif isinstance(c, dict) and 'type' in c and 'id' in c:
                        d['children'].append(c)
                    else:
                        d['children'].append(
                            {'type': 'text', 'id': f"{path}.{i}",
                             'props': {'content': str(c)}}
                        )
            if self._modifiers:
                d['modifiers'] = [
                    m._to_dict(f"{path}.m{j}") for j, m in enumerate(self._modifiers)
                ]
                _diagnose_layout_modifier_stack(self._type, d['modifiers'], path)
            _diagnose_ios26_tab_search_contract(
                self._type,
                d,
                d.get('modifiers', ()),
                path,
            )

            # Auto-bind Aurora handles for leaf components.
            if self._type in _core._AURORA_BINDABLE_TYPES:
                am = _core._get_aurora()
                if am and am.is_active():
                    am.auto_register(path)

            return d
        finally:
            _core._set_current_path(saved_path)

    # ── Layout ──

    def padding(self, value=None, edges=None, **kwargs):
        kv = {}
        if value is not None: kv['value'] = value
        if edges is not None:
            kv['edges'] = normalize_edge(
                edges, owner="View.padding", field="edges"
            )
        edge_shortcuts = {
            'horizontal': 'horizontal', 'vertical': 'vertical',
            'top': 'top', 'bottom': 'bottom',
            'leading': 'leading', 'trailing': 'trailing',
        }
        for kwarg, edge_name in edge_shortcuts.items():
            if kwarg in kwargs:
                kv.setdefault('edges', edge_name)
                kv.setdefault('value', kwargs.pop(kwarg))
        _reject_unknown_kwargs('View.padding()', kwargs)
        self._modifiers.append(_Mod('padding', **kv))
        return self

    def frame(self, width=None, height=None, min_width=None, max_width=None,
              min_height=None, max_height=None, alignment=None, **kwargs):
        min_width = _first_not_none(min_width, kwargs.pop('minWidth', None))
        max_width = _first_not_none(max_width, kwargs.pop('maxWidth', None))
        min_height = _first_not_none(min_height, kwargs.pop('minHeight', None))
        max_height = _first_not_none(max_height, kwargs.pop('maxHeight', None))
        _reject_unknown_kwargs('View.frame()', kwargs)
        kv = {}
        dimensions = (
            ('width', width, False),
            ('height', height, False),
            ('min_width', min_width, False),
            ('max_width', max_width, True),
            ('min_height', min_height, False),
            ('max_height', max_height, True),
        )
        for field, value, allow_infinity in dimensions:
            if value is None:
                continue
            if isinstance(value, str) and value == '.infinity':
                value = 'infinity'
            kv[field] = normalize_finite_number(
                value,
                owner="View.frame",
                field=field,
                minimum=0,
                allow_infinity=allow_infinity,
            )
        for minimum_field, maximum_field in (
            ('min_width', 'max_width'),
            ('min_height', 'max_height'),
        ):
            minimum_value = kv.get(minimum_field)
            maximum_value = kv.get(maximum_field)
            if (
                minimum_value is not None
                and maximum_value is not None
                and maximum_value != 'infinity'
                and minimum_value > maximum_value
            ):
                raise ValueError(
                    f"View.frame {maximum_field} must be >= {minimum_field}"
                )
        if alignment is not None:
            kv['alignment'] = normalize_alignment(
                alignment,
                owner="View.frame",
                field="alignment",
                axis="xy",
                default="center",
            )
        self._modifiers.append(_Mod('frame', **kv))
        return self

    def aspect_ratio(self, ratio=None, content_mode='fit', contentMode=None):
        cm = contentMode or content_mode
        kv = {'content_mode': cm}
        if ratio is not None:
            kv['ratio'] = ratio
        self._modifiers.append(_Mod('aspect_ratio', **kv))
        return self

    aspectRatio = aspect_ratio

    def offset(self, x=0, y=0):
        self._modifiers.append(_Mod('offset', x=x, y=y))
        return self

    def position(self, x=0, y=0):
        self._modifiers.append(_Mod('position', x=x, y=y))
        return self

    def ignore_safe_area(self, edges='all', regions='all'):
        self._modifiers.append(_Mod(
            'ignores_safe_area',
            edges=normalize_edge(
                edges, owner="View.ignore_safe_area", field="edges"
            ),
            regions=regions,
        ))
        return self

    # ── Appearance ──

    def font(self, name=None, size=None, weight=None, design=None):
        d = {}
        if name is not None:
            d['name'] = name
        elif size is not None:
            d['name'] = 'system'
        if size is not None:
            d['size'] = size
        if weight is not None:
            d['weight'] = weight
        if design is not None:
            d['design'] = design
        if d:
            self._modifiers.append(_Mod('font', **d))
        return self

    def bold(self):
        self._modifiers.append(_Mod('bold'))
        return self

    def italic(self):
        self._modifiers.append(_Mod('italic'))
        return self

    def foreground_color(self, color):
        self._modifiers.append(_Mod('foreground_color', color=_color_str(color)))
        return self

    def foreground_style(self, style):
        self._modifiers.append(_Mod(
            'foreground_style',
            style=normalize_shape_style(
                style, owner="View", field="foreground_style"
            ),
        ))
        return self

    def background(self, color=None, corner_radius=0, gradient=None,
                   gradient_type='linear', material=None, cornerRadius=None,
                   gradientType=None, opacity=None, **kwargs):
        """Set view background.

        Args:
            color: Named color string, hex, or tuple.
            corner_radius: Rounded corner radius.
            gradient: List of color values for gradient fill.
            gradient_type: 'linear', 'radial', or 'angular'.
            material: 'regular', 'thin', 'ultra_thin', 'thick', 'ultra_thick'
                      for blur material backgrounds (iOS 15+).
            opacity: 0.0-1.0 alpha value applied to the background color.
        """
        cr = cornerRadius if cornerRadius is not None else corner_radius
        gt = gradientType or gradient_type
        _reject_unknown_kwargs('View.background()', kwargs)
        kv = {'corner_radius': cr}
        if material is not None:
            kv['color'] = material
        elif color is not None:
            style = normalize_shape_style(color, owner="View", field="background")
            kv['style' if isinstance(style, dict) else 'color'] = style
        if opacity is not None:
            kv['opacity'] = opacity
        if gradient is not None:
            kv['gradient'] = [_color_str(c) for c in gradient]
            kv['gradient_type'] = gt
        self._modifiers.append(_Mod('background', **kv))
        return self

    def opacity(self, value):
        if callable(value) and not is_dynamic(value):
            value = _dynamic(value, value_type="double")
        self._modifiers.append(_Mod('opacity', value=value))
        return self

    def corner_radius(self, value):
        self._modifiers.append(_Mod('corner_radius', value=value))
        return self

    def clip_shape(self, shape):
        self._modifiers.append(_Mod('clip_shape', shape=shape))
        return self

    def clipped(self):
        self._modifiers.append(_Mod('clipped'))
        return self

    def drawing_group(self):
        self._modifiers.append(_Mod('drawing_group'))
        return self

    drawingGroup = drawing_group

    def shadow(self, color=None, radius=5, x=0, y=2):
        kv = {'radius': radius, 'x': x, 'y': y}
        if color is not None:
            kv['color'] = _color_str(color)
        self._modifiers.append(_Mod('shadow', **kv))
        return self

    def border(self, color, width=1):
        self._modifiers.append(_Mod('border', color=_color_str(color), width=width))
        return self

    def overlay(self, content):
        if isinstance(content, View):
            self._modifiers.append(_Mod('overlay', content=content))
        return self

    def tint(self, color):
        style = normalize_shape_style(color, owner="View", field="tint")
        self._modifiers.append(_Mod(
            'tint', **{'style' if isinstance(style, dict) else 'color': style}
        ))
        return self

    def glass_effect(self, tint=None, interactive=False, shape='capsule',
                     corner_radius=None, cornerRadius=None):
        """Apply iOS 26 Liquid Glass to this view.

        Args:
            tint: Optional color used to tint the glass.
            interactive: If True, uses SwiftUI's interactive glass variant.
            shape: 'capsule', 'circle', 'rectangle', or 'rounded_rectangle'.
            corner_radius: Radius used by rounded rectangle shapes.
        """
        kv = {'shape': shape, 'interactive': interactive}
        radius = cornerRadius if cornerRadius is not None else corner_radius
        if tint is not None:
            kv['tint'] = _color_str(tint)
        if radius is not None:
            kv['corner_radius'] = radius
        self._modifiers.append(_Mod('glass_effect', **kv))
        return self

    glassEffect = glass_effect

    def background_extension_effect(self, enabled=True, is_enabled=None,
                                    isEnabled=None):
        """Apply iOS 26 background extension effect."""
        value = isEnabled if isEnabled is not None else (
            is_enabled if is_enabled is not None else enabled
        )
        self._modifiers.append(_Mod('background_extension_effect',
                                    enabled=value))
        return self

    backgroundExtensionEffect = background_extension_effect

    # ── Navigation ──

    def navigation_title(self, title):
        self._modifiers.append(_Mod('navigation_title', title=title))
        return self

    def navigation_bar_title_display_mode(self, mode):
        self._modifiers.append(_Mod('navigation_bar_title_display_mode', mode=mode))
        return self

    def toolbar(self, items):
        self._modifiers.append(_Mod('toolbar', items=items))
        return self

    def safe_area_bar(self, edge='bottom', content=None, alignment='center',
                      spacing=None, safeAreaEdge=None):
        """Attach an iOS 26 safe area bar."""
        actual_edge = _first_not_none(safeAreaEdge, edge)
        kv = {
            'edge': normalize_token(
                actual_edge,
                owner="View.safe_area_bar",
                field="edge",
                allowed=("top", "bottom"),
                default="bottom",
            ),
            'alignment': normalize_alignment(
                alignment,
                owner="View.safe_area_bar",
                field="alignment",
                axis="xy",
                default="center",
            ),
        }
        if spacing is not None:
            kv['spacing'] = spacing
        if content is not None:
            kv['content'] = self._presented_content(content)
        self._modifiers.append(_Mod('safe_area_bar', **kv))
        return self

    safeAreaBar = safe_area_bar

    def tab_view_bottom_accessory(self, content=None, enabled=True,
                                  is_enabled=None, isEnabled=None):
        """Attach an iOS 26 bottom accessory to a TabView."""
        value = isEnabled if isEnabled is not None else (
            is_enabled if is_enabled is not None else enabled
        )
        kv = {'enabled': value}
        if content is not None:
            kv['content'] = self._presented_content(content)
        self._modifiers.append(_Mod('tab_view_bottom_accessory', **kv))
        return self

    tabViewBottomAccessory = tab_view_bottom_accessory

    def tab_bar_minimize_behavior(self, behavior='automatic'):
        """Set iOS 26 tab bar minimization behavior."""
        self._modifiers.append(_Mod('tab_bar_minimize_behavior',
                                    behavior=str(behavior)))
        return self

    tabBarMinimizeBehavior = tab_bar_minimize_behavior

    def tab_view_search_activation(self, activation='search_tab_selection'):
        """Configure how an iOS 26 search tab activates search.

        Use with ``Tab(role='search')`` so the system owns the bottom search
        affordance instead of drawing a custom accessory bar.
        """
        self._modifiers.append(_Mod('tab_view_search_activation',
                                    activation=str(activation)))
        return self

    tabViewSearchActivation = tab_view_search_activation

    def navigation_destination(self, is_presented=False, content=None, on_dismiss=None,
                               isPresented=None, onDismiss=None):
        """Programmatic navigation via isPresented binding (iOS 16+)."""
        ip = isPresented if isPresented is not None else is_presented
        od = _first_not_none(onDismiss, on_dismiss)
        kv = {'is_presented': ip}
        self._attach_presented_state_field(kv, ip)
        if content is not None:
            kv['content'] = self._presented_content(content)
        if od is not None:
            kv['on_dismiss_id'] = od
        self._modifiers.append(_Mod('navigation_destination', **kv))
        return self

    # ── Styles ──

    def button_style(self, style):
        if style == 'borderedProminent':
            style = 'bordered_prominent'
        self._modifiers.append(_Mod('button_style', style=style))
        return self

    def list_style(self, style):
        self._modifiers.append(_Mod('list_style', style=style))
        return self

    def text_field_style(self, style):
        self._modifiers.append(_Mod('text_field_style', style=style))
        return self

    def toggle_style(self, style):
        self._modifiers.append(_Mod('toggle_style', style=style))
        return self

    def tab_view_style(self, style):
        self._modifiers.append(_Mod('tab_view_style', style=style))
        return self

    def picker_style(self, style):
        self._modifiers.append(_Mod('picker_style', style=style))
        return self

    def gauge_style(self, style):
        self._modifiers.append(_Mod('gauge_style', style=style))
        return self

    def progress_view_style(self, style):
        self._modifiers.append(_Mod('progress_view_style', style=style))
        return self

    def date_picker_style(self, style):
        self._modifiers.append(_Mod('date_picker_style', style=style))
        return self

    # ── Interaction ──

    def on_tap(self, action, count=1):
        action = normalize_callback(
            action, owner="View.on_tap", field="action", optional=False
        )
        count = int(normalize_finite_number(
            count,
            owner="View.on_tap",
            field="count",
            minimum=1,
            maximum=10,
            integer=True,
        ))
        self._modifiers.append(_Mod(
            'on_tap_gesture',
            callback_id=action,
            count=count,
        ))
        return self

    def on_appear(self, action):
        self._modifiers.append(_Mod('on_appear', callback_id=action))
        return self

    def on_disappear(self, action):
        self._modifiers.append(_Mod('on_disappear', callback_id=action))
        return self

    def on_long_press(self, action=None, min_duration=0.5, minDuration=None,
                      on_pressing=None, onPressing=None, *,
                      maximum_distance=10.0, maximumDistance=None):
        """Handle long press gesture.

        Args:
            action: Called when the long press completes.
            min_duration: Minimum duration in seconds before ``action`` fires.
            on_pressing: Called with ``True`` when the press begins and
                ``False`` when it ends or is cancelled. Enables visual
                feedback during the pressing phase.
        """
        md = minDuration if minDuration is not None else min_duration
        max_distance = (
            maximumDistance if maximumDistance is not None else maximum_distance
        )
        kv = {
            'min_duration': normalize_finite_number(
                md,
                owner="View.on_long_press",
                field="min_duration",
                minimum=0,
                maximum=60,
            ),
            'maximum_distance': normalize_finite_number(
                max_distance,
                owner="View.on_long_press",
                field="maximum_distance",
                minimum=0,
                maximum=100_000,
            ),
        }
        if action is not None:
            kv['callback_id'] = normalize_callback(
                action,
                owner="View.on_long_press",
                field="action",
                optional=False,
            )
        pressing = _first_not_none(onPressing, on_pressing)
        if pressing is not None:
            kv['on_pressing_id'] = normalize_callback(
                pressing,
                owner="View.on_long_press",
                field="on_pressing",
                optional=False,
            )
        self._modifiers.append(_Mod('on_long_press_gesture', **kv))
        return self

    def on_drag(self, on_changed=None, on_ended=None, onChanged=None, onEnded=None, *,
                minimum_distance=10.0, coordinate_space='local'):
        """Handle drag gesture. Callbacks receive 'dx,dy' string."""
        kv = {
            'minimum_distance': normalize_finite_number(
                minimum_distance,
                owner="View.on_drag",
                field="minimum_distance",
                minimum=0,
                maximum=100_000,
            ),
            'coordinate_space': str(coordinate_space).strip() or 'local',
        }
        oc = _first_not_none(onChanged, on_changed)
        oe = _first_not_none(onEnded, on_ended)
        if oc is not None:
            kv['on_changed_id'] = normalize_callback(
                oc, owner="View.on_drag", field="on_changed", optional=False
            )
        if oe is not None:
            kv['on_ended_id'] = normalize_callback(
                oe, owner="View.on_drag", field="on_ended", optional=False
            )
        self._modifiers.append(_Mod('on_drag_gesture', **kv))
        return self

    def on_magnification(self, on_changed=None, on_ended=None, onChanged=None,
                         onEnded=None, *, minimum_scale_delta=0.01):
        """Handle pinch/magnify gesture. Callbacks receive scale factor string."""
        kv = {'minimum_scale_delta': normalize_finite_number(
            minimum_scale_delta,
            owner="View.on_magnification",
            field="minimum_scale_delta",
            minimum=0,
            maximum=100,
        )}
        oc = _first_not_none(onChanged, on_changed)
        oe = _first_not_none(onEnded, on_ended)
        if oc is not None:
            kv['on_changed_id'] = normalize_callback(
                oc,
                owner="View.on_magnification",
                field="on_changed",
                optional=False,
            )
        if oe is not None:
            kv['on_ended_id'] = normalize_callback(
                oe,
                owner="View.on_magnification",
                field="on_ended",
                optional=False,
            )
        self._modifiers.append(_Mod('on_magnification_gesture', **kv))
        return self

    def on_rotation(self, on_changed=None, on_ended=None, onChanged=None,
                    onEnded=None, *, minimum_angle_delta=0.01):
        """Handle two-finger rotation gesture. Callbacks receive angle in degrees."""
        kv = {'minimum_angle_delta': normalize_finite_number(
            minimum_angle_delta,
            owner="View.on_rotation",
            field="minimum_angle_delta",
            minimum=0,
            maximum=360_000,
        )}
        oc = _first_not_none(onChanged, on_changed)
        oe = _first_not_none(onEnded, on_ended)
        if oc is not None:
            kv['on_changed_id'] = normalize_callback(
                oc,
                owner="View.on_rotation",
                field="on_changed",
                optional=False,
            )
        if oe is not None:
            kv['on_ended_id'] = normalize_callback(
                oe,
                owner="View.on_rotation",
                field="on_ended",
                optional=False,
            )
        self._modifiers.append(_Mod('on_rotation_gesture', **kv))
        return self

    def gesture(self, gesture, action=None, *, including='all'):
        """Attach a first-class :class:`appui.Gesture`.

        The complete sequence/exclusive/simultaneous tree is preserved and
        recognized by one native SwiftUI gesture graph.
        """
        return self._attach_gesture_tree(
            gesture,
            action=action,
            priority='normal',
            including=including,
        )

    def _attach_gesture_tree(self, gesture, *, action=None,
                             priority='normal', including='all'):
        if not isinstance(gesture, Gesture):
            raise TypeError('gesture() requires appui.Gesture')
        if action is not None and not callable(action):
            raise TypeError('gesture action must be callable')
        normalized_priority = str(priority).strip().lower().replace('-', '_')
        if normalized_priority not in {'normal', 'simultaneous', 'high'}:
            raise ValueError(
                "gesture priority must be 'normal', 'simultaneous', or 'high'"
            )
        normalized_mask = str(including).strip().lower().replace('-', '_')
        if normalized_mask not in {'all', 'gesture', 'subviews', 'none'}:
            raise ValueError(
                "gesture including must be 'all', 'gesture', 'subviews', or 'none'"
            )
        spec = gesture._runtime_wire()
        if action is not None and 'on_ended_id' not in spec:
            spec['on_ended_id'] = action
        callback_keys = ('on_changed_id', 'on_ended_id', 'on_pressing_id')

        def has_callback(item):
            return any(key in item for key in callback_keys) or any(
                has_callback(child) for child in item.get('gestures', ())
            )

        if not has_callback(spec):
            raise TypeError('gesture requires a callback or action')
        self._modifiers.append(_Mod(
            'gesture_tree',
            gesture_spec=spec,
            priority=normalized_priority,
            including=normalized_mask,
        ))
        return self

    def on_drop(self, action):
        """Handle drop of text/URL onto this view. Callback receives the dropped string."""
        self._modifiers.append(_Mod('on_drop', callback_id=action))
        return self

    def on_geometry(self, action):
        """Report the view's rendered size. Callback receives 'width,height' string."""
        self._modifiers.append(_Mod('on_geometry', callback_id=action))
        return self

    def task(self, action):
        """Run action when view appears (maps to SwiftUI .task)."""
        self._modifiers.append(_Mod('task', callback_id=action))
        return self

    def disabled(self, value=True):
        self._modifiers.append(_Mod('disabled', value=value))
        return self

    def hidden(self):
        self._modifiers.append(_Mod('hidden'))
        return self

    # ── Presentation ──

    def _attach_presented_state_field(self, kv, is_presented_value):
        dynamic_value, _, binding_metadata = _binding_components(
            is_presented_value
        )
        if binding_metadata:
            kv['is_presented'] = dynamic_value
            kv['presented_state_field'] = binding_metadata['binding_field']
            _apply_binding_metadata(kv, binding_metadata)
            return kv
        try:
            import appui_presentation as _presentation
            field = _presentation.take_presentation_binding(
                is_presented_value,
                _core._runtime_session.user_state,
            )
            if field:
                kv['presented_state_field'] = field
        except Exception:
            pass
        return kv

    @staticmethod
    def _normalize_presentation_detent(detent):
        return normalize_presentation_detent(detent)

    @classmethod
    def _normalize_presentation_detents(cls, detents):
        if detents is None:
            return None
        if isinstance(detents, str) and detents.strip().lower() == 'medium_large':
            detents = ['medium', 'large']
        values = normalize_sequence(
            detents,
            owner="View.sheet",
            field="detents",
            optional=False,
            allow_scalar=True,
            allow_set=True,
            max_items=16,
        )
        result = [cls._normalize_presentation_detent(item) for item in values]
        if not result:
            raise ValueError('sheet detents must not be empty')
        return result

    def alert(self, title, message='', is_presented=False, on_dismiss=None, actions=None,
              isPresented=None, onDismiss=None):
        ip = isPresented if isPresented is not None else is_presented
        od = _first_not_none(onDismiss, on_dismiss)
        kv = {'title': title, 'message': message, 'is_presented': ip}
        self._attach_presented_state_field(kv, ip)
        if od is not None:
            kv['on_dismiss_id'] = od
        if actions is not None:
            kv['actions'] = normalize_sequence(
                actions,
                owner="View.alert",
                field="actions",
                optional=False,
                allow_scalar=True,
                max_items=64,
            )
        self._modifiers.append(_Mod('alert', **kv))
        return self

    def sheet(self, is_presented=False, content=None, on_dismiss=None,
              detents=None, drag_indicator=None, interactive_dismiss_disabled=False,
              isPresented=None, onDismiss=None, dragIndicator=None,
              interactiveDismissDisabled=None, *, selected_detent=None,
              on_selected_detent_change=None,
              corner_radius=None, presentation_background=None,
              background_interaction='automatic',
              background_interaction_up_through=None,
              content_interaction='automatic', compact_adaptation='automatic',
              sizing='automatic'):
        """Present a sheet modal.

        Args:
            detents: One or more ``'medium'``, ``'large'``,
                ``{'fraction': 0.4}``, or ``{'height': 320}`` values.
            drag_indicator: 'visible' or 'hidden' (iOS 16+)
            interactive_dismiss_disabled: If True, prevents swipe-to-dismiss
        """
        ip = isPresented if isPresented is not None else is_presented
        od = _first_not_none(onDismiss, on_dismiss)
        di = dragIndicator or drag_indicator
        idd = interactiveDismissDisabled if interactiveDismissDisabled is not None else interactive_dismiss_disabled
        kv = {'is_presented': ip}
        self._attach_presented_state_field(kv, ip)
        if content is not None:
            kv['content'] = self._presented_content(content)
        if od is not None:
            kv['on_dismiss_id'] = od
        normalized_detents = self._normalize_presentation_detents(detents)
        if normalized_detents is not None:
            kv['detents'] = normalized_detents
        if di is not None:
            kv['drag_indicator'] = di
        idd = normalize_bool(
            idd,
            owner="View.sheet",
            field="interactive_dismiss_disabled",
            default=False,
        )
        if idd:
            kv['interactive_dismiss_disabled'] = True
        if selected_detent is not None:
            selected_detent, selected_callback, selected_metadata = _binding_components(
                selected_detent,
                on_selected_detent_change,
            )
            kv['selected_detent'] = selected_detent
            if selected_callback is not None:
                kv['on_selected_detent_change_id'] = selected_callback
            if selected_metadata:
                kv['selected_detent_binding_id'] = selected_metadata['binding_id']
                kv['selected_detent_binding_field'] = selected_metadata['binding_field']
                kv['selected_detent_binding_revision'] = selected_metadata[
                    'binding_revision'
                ]
        if corner_radius is not None:
            radius = normalize_finite_number(
                corner_radius,
                owner="View.sheet",
                field="corner_radius",
                minimum=0,
            )
            kv['corner_radius'] = radius
        if presentation_background is not None:
            kv['presentation_background'] = _color_str(presentation_background)
        background_mode = str(background_interaction).strip().lower()
        if background_mode not in {'automatic', 'enabled', 'disabled'}:
            raise ValueError(
                'background_interaction must be automatic, enabled, or disabled'
            )
        kv['background_interaction'] = background_mode
        if background_interaction_up_through is not None:
            kv['background_interaction_up_through'] = self._normalize_presentation_detent(
                background_interaction_up_through
            )
        content_mode = str(content_interaction).strip().lower()
        if content_mode not in {'automatic', 'resizes', 'scrolls'}:
            raise ValueError(
                'content_interaction must be automatic, resizes, or scrolls'
            )
        kv['content_interaction'] = content_mode
        adaptation = str(compact_adaptation).strip().lower().replace('-', '_')
        if adaptation not in {
            'automatic', 'none', 'popover', 'sheet', 'full_screen_cover'
        }:
            raise ValueError('unsupported compact_adaptation')
        kv['compact_adaptation'] = adaptation
        sizing = str(sizing).strip().lower()
        if sizing not in {'automatic', 'fitted', 'form', 'page'}:
            raise ValueError('sheet sizing must be automatic, fitted, form, or page')
        kv['sizing'] = sizing
        self._modifiers.append(_Mod('sheet', **kv))
        return self

    def full_screen_cover(self, is_presented=False, content=None, on_dismiss=None,
                          isPresented=None, onDismiss=None):
        """Present a full-screen modal cover (iOS 14+)."""
        ip = isPresented if isPresented is not None else is_presented
        od = _first_not_none(onDismiss, on_dismiss)
        kv = {'is_presented': ip}
        self._attach_presented_state_field(kv, ip)
        if content is not None:
            kv['content'] = self._presented_content(content)
        if od is not None:
            kv['on_dismiss_id'] = od
        self._modifiers.append(_Mod('full_screen_cover', **kv))
        return self

    def confirmation_dialog(self, title, is_presented=False, actions=None,
                             message='', on_dismiss=None, isPresented=None, onDismiss=None):
        ip = isPresented if isPresented is not None else is_presented
        od = _first_not_none(onDismiss, on_dismiss)
        kv = {'title': title, 'message': message, 'is_presented': ip}
        self._attach_presented_state_field(kv, ip)
        if actions is not None:
            kv['actions'] = normalize_sequence(
                actions,
                owner="View.confirmation_dialog",
                field="actions",
                optional=False,
                allow_scalar=True,
                max_items=64,
            )
        if od is not None:
            kv['on_dismiss_id'] = od
        self._modifiers.append(_Mod('confirmation_dialog', **kv))
        return self

    def searchable(self, text='', on_change=None, onChange=None,
                   placement='automatic', prompt=None,
                   on_submit=None, onSubmit=None):
        oc = _first_not_none(onChange, on_change)
        osubmit = _first_not_none(onSubmit, on_submit)
        text, oc, binding_metadata = _binding_components(text, oc)
        kv = {'text': text, 'placement': placement}
        if oc is not None:
            kv['on_change_id'] = oc
        if osubmit is not None:
            kv['on_submit_id'] = osubmit
        if prompt is not None:
            kv['prompt'] = str(prompt)
        _apply_binding_metadata(kv, binding_metadata)
        self._modifiers.append(_Mod('searchable', **kv))
        return self

    def search_toolbar_behavior(self, behavior='minimize'):
        """Configure iOS 26 search toolbar behavior."""
        self._modifiers.append(_Mod('search_toolbar_behavior',
                                    behavior=str(behavior)))
        return self

    searchToolbarBehavior = search_toolbar_behavior

    def context_menu(self, content=None):
        """Add a native long-press context menu (iOS 13+).

        Args:
            content: A list of Button views shown in the menu.
        """
        kv = {}
        if content is not None:
            kv['content'] = normalize_sequence(
                content,
                owner="View.context_menu",
                field="content",
                allow_scalar=True,
                max_items=64,
            )
        self._modifiers.append(_Mod('context_menu', **kv))
        return self

    def swipe_actions(self, edge='trailing', content=None, actions=None):
        kv = {'edge': normalize_token(
            edge,
            owner="View.swipe_actions",
            field="edge",
            allowed=("leading", "trailing"),
            default="trailing",
        )}
        items = _first_not_none(content, actions)
        if items is not None:
            kv['content'] = normalize_sequence(
                items,
                owner="View.swipe_actions",
                field="content",
                allow_scalar=True,
                max_items=64,
            )
        self._modifiers.append(_Mod('swipe_actions', **kv))
        return self

    def refreshable(self, action=None):
        kv = {}
        if action is not None:
            kv['callback_id'] = action
        self._modifiers.append(_Mod('refreshable', **kv))
        return self

    def badge(self, count):
        self._modifiers.append(_Mod('badge', value=count))
        return self

    def scroll_edge_effect_style(self, style='automatic', edges='all'):
        """Configure iOS 26 scroll edge effect style."""
        self._modifiers.append(_Mod(
            'scroll_edge_effect_style',
            style=normalize_token(
                style,
                owner="View.scroll_edge_effect_style",
                field="style",
                allowed=("automatic", "soft", "hard", "none", "hidden"),
                default="automatic",
            ),
            edges=normalize_edge(
                edges,
                owner="View.scroll_edge_effect_style",
                field="edges",
            ),
        ))
        return self

    scrollEdgeEffectStyle = scroll_edge_effect_style

    def scroll_edge_effect_hidden(self, hidden=True, edges='all'):
        """Hide iOS 26 scroll edge effects in this hierarchy."""
        self._modifiers.append(_Mod('scroll_edge_effect_hidden',
                                    hidden=hidden,
                                    edges=normalize_edge(
                                        edges,
                                        owner="View.scroll_edge_effect_hidden",
                                        field="edges",
                                    )))
        return self

    scrollEdgeEffectHidden = scroll_edge_effect_hidden

    # ── Animation & Transform ──

    def animation(self, type='default', value=None):
        """Apply animation. If value is given, animation only triggers
        when that specific value changes (not on every rebuild)."""
        kv = {'animation_type': _animation_wire_value(type)}
        if value is not None:
            kv['animation_value'] = value
        self._modifiers.append(_Mod('animation', **kv))
        return self

    def transition(self, type='opacity'):
        self._modifiers.append(_Mod(
            'transition', transition_type=_transition_wire_value(type)
        ))
        return self

    def scale_effect(self, scale):
        self._modifiers.append(_Mod('scale_effect', scale=scale))
        return self

    def rotation_effect(self, degrees):
        self._modifiers.append(_Mod('rotation_effect', degrees=degrees))
        return self

    def rotation_3d_effect(self, degrees, x=0, y=0, z=0):
        self._modifiers.append(_Mod('rotation_3d_effect', degrees=degrees, x=x, y=y, z=z))
        return self

    def matched_geometry_effect(self, ns_id=None, namespace=None, is_source=True,
                                nsId=None, isSource=None):
        """Hero animation between views sharing the same namespace + id."""
        nid = nsId if nsId is not None else ns_id
        src = isSource if isSource is not None else is_source
        self._modifiers.append(_Mod('matched_geometry_effect',
                                    ns_id=str(nid if nid is not None else 'default'),
                                    namespace=str(namespace if namespace is not None else 'default'),
                                    is_source=src))
        return self

    def matched_transition_source(self, id, namespace=None):
        """Mark the source of a native iOS 18 zoom navigation transition."""
        self._modifiers.append(_Mod(
            'matched_transition_source',
            source_id=str(id),
            namespace=str(namespace if namespace is not None else 'default'),
        ))
        return self

    def navigation_transition(self, style='zoom', source_id=None,
                              namespace=None, sourceID=None):
        """Apply a native page transition, including interruptible zoom."""
        resolved_source = sourceID if sourceID is not None else source_id
        self._modifiers.append(_Mod(
            'navigation_transition',
            style=str(style),
            source_id=(str(resolved_source)
                       if resolved_source is not None else None),
            namespace=str(namespace if namespace is not None else 'default'),
        ))
        return self

    def content_transition(self, type='opacity'):
        """Animate content changes (iOS 16+).

        Args:
            type: 'opacity', 'interpolate', 'identity', or 'numeric_text'
        """
        self._modifiers.append(_Mod('content_transition', transition_type=type))
        return self

    def glass_effect_id(self, id):
        """Associate an iOS 26 Liquid Glass effect identity."""
        self._modifiers.append(_Mod('glass_effect_id', value=str(id)))
        return self

    glassEffectID = glass_effect_id

    def glass_effect_transition(self, transition='matched_geometry'):
        """Configure an iOS 26 Liquid Glass transition."""
        self._modifiers.append(_Mod('glass_effect_transition',
                                    transition_type=transition))
        return self

    glassEffectTransition = glass_effect_transition

    def glass_effect_union(self, id):
        """Contribute this view's Liquid Glass effect to an iOS 26 union."""
        self._modifiers.append(_Mod('glass_effect_union', value=str(id)))
        return self

    glassEffectUnion = glass_effect_union

    # ── Visual Effects ──

    def blur(self, radius):
        self._modifiers.append(_Mod('blur', radius=radius))
        return self

    def brightness(self, amount):
        self._modifiers.append(_Mod('brightness', amount=amount))
        return self

    def contrast(self, amount):
        self._modifiers.append(_Mod('contrast', amount=amount))
        return self

    def saturation(self, amount):
        self._modifiers.append(_Mod('saturation', amount=amount))
        return self

    def grayscale(self, amount):
        self._modifiers.append(_Mod('grayscale', amount=amount))
        return self

    def mask(self, content):
        if isinstance(content, View):
            self._modifiers.append(_Mod('mask', content=content))
        return self

    # ── Accessibility ──

    def accessibility_label(self, label):
        self._modifiers.append(_Mod('accessibility_label', label=label))
        return self

    def accessibility_hidden(self, value=True):
        self._modifiers.append(_Mod('accessibility_hidden', value=value))
        return self

    def accessibility_value(self, value):
        self._modifiers.append(_Mod('accessibility_value', value=str(value)))
        return self

    def accessibility_hint(self, hint):
        self._modifiers.append(_Mod('accessibility_hint', hint=str(hint)))
        return self

    def accessibility_identifier(self, identifier):
        self._modifiers.append(_Mod(
            'accessibility_identifier', identifier=str(identifier)
        ))
        return self

    def accessibility_sort_priority(self, priority):
        self._modifiers.append(_Mod(
            'accessibility_sort_priority', priority=float(priority)
        ))
        return self

    def accessibility_heading(self, level='unspecified'):
        normalized = str(level).strip().lower().replace('-', '_')
        allowed = {
            'unspecified', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
        }
        if normalized not in allowed:
            raise ValueError(
                'accessibility_heading level must be unspecified or h1...h6'
            )
        self._modifiers.append(_Mod(
            'accessibility_heading', level=normalized
        ))
        return self

    @staticmethod
    def _accessibility_traits(values):
        if len(values) == 1 and not isinstance(values[0], str):
            values = normalize_sequence(
                values[0],
                owner="View.accessibility_traits",
                field="traits",
                optional=False,
                allow_scalar=True,
                allow_set=True,
                max_items=32,
            )
        normalized = [
            str(value).strip().lower().replace('-', '_')
            for value in values
            if str(value).strip()
        ]
        return list(dict.fromkeys(normalized))

    def accessibility_add_traits(self, *traits):
        self._modifiers.append(_Mod(
            'accessibility_add_traits',
            traits=self._accessibility_traits(traits),
        ))
        return self

    def accessibility_remove_traits(self, *traits):
        self._modifiers.append(_Mod(
            'accessibility_remove_traits',
            traits=self._accessibility_traits(traits),
        ))
        return self

    def accessibility_input_labels(self, labels):
        if isinstance(labels, str):
            labels = [labels]
        self._modifiers.append(_Mod(
            'accessibility_input_labels',
            labels=[str(label) for label in labels],
        ))
        return self

    def accessibility_responds_to_user_interaction(self, value=True):
        self._modifiers.append(_Mod(
            'accessibility_responds_to_user_interaction', value=value
        ))
        return self

    def accessibility_element(self, children='contain'):
        normalized = str(children).strip().lower()
        if normalized not in {'contain', 'combine', 'ignore'}:
            raise ValueError(
                "accessibility_element children must be 'contain', "
                "'combine', or 'ignore'"
            )
        self._modifiers.append(_Mod(
            'accessibility_element', children=normalized
        ))
        return self

    def accessibility_action(self, action, name=None, kind='default'):
        if not callable(action):
            raise TypeError('accessibility_action action must be callable')
        normalized = str(kind).strip().lower().replace('-', '_')
        if normalized not in {'default', 'escape', 'magic_tap'}:
            raise ValueError(
                "accessibility_action kind must be 'default', 'escape', "
                "or 'magic_tap'"
            )
        kv = {'callback_id': action, 'kind': normalized}
        if name is not None:
            kv['name'] = str(name)
        self._modifiers.append(_Mod('accessibility_action', **kv))
        return self

    def accessibility_adjustable_action(self, action):
        if not callable(action):
            raise TypeError(
                'accessibility_adjustable_action action must be callable'
            )
        self._modifiers.append(_Mod(
            'accessibility_adjustable_action', callback_id=action
        ))
        return self

    # ── Text ──

    def line_limit(self, limit):
        self._modifiers.append(_Mod('line_limit', value=limit))
        return self

    def multiline_text_alignment(self, alignment):
        self._modifiers.append(_Mod('multiline_text_alignment', alignment=alignment))
        return self

    def truncation_mode(self, mode):
        self._modifiers.append(_Mod('truncation_mode', mode=mode))
        return self

    def minimum_scale_factor(self, factor):
        self._modifiers.append(_Mod('minimum_scale_factor', factor=factor))
        return self

    def strikethrough(self, active=True, color=None):
        kv = {'active': active}
        if color is not None:
            kv['color'] = _color_str(color)
        self._modifiers.append(_Mod('strikethrough', **kv))
        return self

    def underline(self, active=True, color=None):
        kv = {'active': active}
        if color is not None:
            kv['color'] = _color_str(color)
        self._modifiers.append(_Mod('underline', **kv))
        return self

    # ── Keyboard ──

    def focused(self, field_id=None, equals=None, fieldId=None, key=None):
        """Control keyboard focus for TextField/SecureField/TextEditor (iOS 15+).

        Usage — single field (bool)::

            TextField("Name", text=state.name, on_change=...).focused(state.focused == 'name')

        Usage — enum-style (multiple fields)::

            TextField(...).focused('name', equals=state.focused_field)

        Usage — key-based::

            TextField("Name", text=...).focused(key='name_field')

        Args:
            field_id: If bool, directly controls focus. If str, this field's
                      identifier is matched against ``equals``.
            equals:   The currently focused field ID (typically a State attribute).
            key:      Alias for field_id (string key identifying this focus target).
        """
        fid = fieldId or field_id or key
        bound_fid, bound_callback, fid_metadata = _binding_components(fid)
        bound_equals, equals_callback, equals_metadata = _binding_components(equals)
        if fid_metadata:
            kv = {'is_focused': bound_fid, 'on_change_id': bound_callback}
            _apply_binding_metadata(kv, fid_metadata)
            self._modifiers.append(_Mod('focused', **kv))
            return self
        if isinstance(fid, bool):
            self._modifiers.append(_Mod('focused', is_focused=fid))
        elif fid is not None:
            kv = {'field_id': str(fid)}
            if equals_metadata:
                kv['focused_field'] = bound_equals
                kv['on_change_id'] = equals_callback
                _apply_binding_metadata(kv, equals_metadata)
            elif equals is not None:
                kv['focused_field'] = str(equals)
            else:
                kv['focused_field'] = ''
            self._modifiers.append(_Mod('focused', **kv))
        else:
            self._modifiers.append(_Mod('focused', is_focused=False))
        return self

    def submit_label(self, label):
        """Set the return key label: 'done', 'go', 'send', 'search', 'next', etc."""
        self._modifiers.append(_Mod('submit_label', label=label))
        return self

    def on_submit(self, action):
        """Called when user presses return key."""
        self._modifiers.append(_Mod('on_submit', callback_id=action))
        return self

    def keyboard_dismiss(self, mode='interactive'):
        """Control keyboard dismissal on ScrollView.

        Args:
            mode: 'interactive' (drag) or 'immediately'.
        """
        self._modifiers.append(_Mod(
            'keyboard_dismiss',
            mode=normalize_keyboard(
                mode,
                owner="View.keyboard_dismiss",
                field="mode",
                kind="scroll_dismisses_keyboard",
                default="interactively",
            ),
        ))
        return self

    # ── Misc ──

    def list_row_background(self, color):
        """Set background color for a List row."""
        self._modifiers.append(_Mod('list_row_background', color=_color_str(color)))
        return self

    def list_row_separator(self, visibility='hidden'):
        """Control row separator visibility: 'visible', 'hidden', 'automatic'."""
        self._modifiers.append(_Mod('list_row_separator', visibility=visibility))
        return self

    def list_section_separator(self, visibility='hidden'):
        """Control List section boundary separators."""
        self._modifiers.append(_Mod('list_section_separator', visibility=visibility))
        return self

    def list_row_insets(self, top=0, leading=0, bottom=0, trailing=0):
        """Set custom insets for a List row."""
        self._modifiers.append(_Mod('list_row_insets',
                                    top=top, leading=leading,
                                    bottom=bottom, trailing=trailing))
        return self

    def z_index(self, value):
        self._modifiers.append(_Mod('z_index', value=value))
        return self

    def layout_priority(self, value):
        self._modifiers.append(_Mod('layout_priority', value=value))
        return self

    def fixed_size(self, horizontal=True, vertical=True):
        self._modifiers.append(_Mod('fixed_size', horizontal=horizontal, vertical=vertical))
        return self

    def content_shape(self, shape='rect'):
        self._modifiers.append(_Mod('content_shape', shape=shape))
        return self

    def inspector(self, is_presented=False, content=None, on_dismiss=None):
        """Show an inspector sidebar (iOS 17+, iPad).

        Args:
            is_presented: Boolean controlling visibility.
            content: View to show inside the inspector.
            on_dismiss: Called when the inspector is dismissed.
        """
        kv = {'is_presented': is_presented}
        self._attach_presented_state_field(kv, is_presented)
        if content is not None:
            kv['content'] = self._presented_content(content)
        if on_dismiss is not None:
            kv['on_dismiss_id'] = on_dismiss
        self._modifiers.append(_Mod('inspector', **kv))
        return self

    def alignment_guide(self, alignment='center', compute_value=None):
        """Provide a custom alignment guide value.

        Args:
            alignment: 'leading', 'trailing', 'center', 'top', 'bottom',
                'first_text_baseline', 'last_text_baseline'.
            compute_value: A float offset from the default guide position.
        """
        kv = {'alignment': alignment}
        if compute_value is not None:
            kv['offset'] = float(compute_value)
        self._modifiers.append(_Mod('alignment_guide', **kv))
        return self

    # focused() is defined in the Keyboard section above — single unified method

    def navigation_bar_back_button_hidden(self, value=True):
        self._modifiers.append(_Mod('navigation_bar_back_button_hidden', value=value))
        return self

    def safe_area_inset(self, edge='bottom', content=None, spacing=None):
        """Add a fixed view at the edge of the safe area (iOS 15+).

        Args:
            edge: 'top' or 'bottom'
            content: A View to pin at the edge
            spacing: Optional spacing between content and the edge
        """
        kv = {'edge': normalize_token(
            edge,
            owner="View.safe_area_inset",
            field="edge",
            allowed=("top", "bottom", "leading", "trailing"),
            default="bottom",
        )}
        if content is not None:
            kv['content'] = content
        if spacing is not None:
            kv['spacing'] = spacing
        self._modifiers.append(_Mod('safe_area_inset', **kv))
        return self

    def toolbar_background(self, visibility='visible', bars='navigation_bar'):
        """Control toolbar background visibility (iOS 16+).

        Args:
            visibility: 'visible' or 'hidden'
            bars: 'navigation_bar', 'bottom_bar', or 'tab_bar'
        """
        self._modifiers.append(_Mod('toolbar_background',
                                    visibility=visibility, bars=bars))
        return self

    def preferred_color_scheme(self, scheme):
        """Force light or dark appearance on this view and its children.

        Args:
            scheme: ``'dark'`` or ``'light'``
        """
        self._modifiers.append(_Mod('environment',
                                    key='color_scheme', value=scheme))
        return self

    preferredColorScheme = preferred_color_scheme

    def toolbar_color_scheme(self, scheme='dark', bars='navigation_bar'):
        """Set toolbar color scheme (iOS 16+).

        Args:
            scheme: 'dark' or 'light'
            bars: 'navigation_bar', 'bottom_bar', or 'tab_bar'
        """
        self._modifiers.append(_Mod('toolbar_color_scheme',
                                    scheme=scheme, bars=bars))
        return self

    def popover(self, is_presented=False, content=None, on_dismiss=None,
                isPresented=None, onDismiss=None):
        """Present a popover (iPad) or sheet (iPhone) from this view."""
        ip = isPresented if isPresented is not None else is_presented
        od = _first_not_none(onDismiss, on_dismiss)
        kv = {'is_presented': ip}
        self._attach_presented_state_field(kv, ip)
        if content is not None:
            kv['content'] = self._presented_content(content)
        if od is not None:
            kv['on_dismiss_id'] = od
        self._modifiers.append(_Mod('popover', **kv))
        return self

    def sensory_feedback(self, style='impact', trigger=None):
        """Trigger haptic feedback when *trigger* value changes.

        Args:
            style: 'impact', 'success', 'warning', 'error', 'selection'.
            trigger: A state key (node id) whose value changes fire the
                feedback. If ``None``, an internal counter is used.

        Example::

            Button("Done", action=mark_done)
                .sensory_feedback('success', trigger=state.done)
        """
        kv = {'style': style}
        if trigger is not None:
            kv['trigger'] = str(trigger)
        self._modifiers.append(_Mod('sensory_feedback', **kv))
        return self

    def scroll_content_background(self, visibility='hidden'):
        """Control List/Form background: 'visible' or 'hidden' (iOS 16+)."""
        self._modifiers.append(_Mod('scroll_content_background', visibility=visibility))
        return self

    def scroll_position(self, id=None, *, anchor=None):
        """Bind scroll position to a stable child ID and optional anchor."""
        kv = {}
        if id is not None:
            position, callback, binding_metadata = _binding_components(id)
            kv['id'] = position
            if callback is not None:
                kv['on_change_id'] = callback
            _apply_binding_metadata(kv, binding_metadata)
        if anchor is not None:
            kv['anchor'] = normalize_scroll_anchor(
                anchor,
                owner="View.scroll_position",
                optional=True,
            )
        self._modifiers.append(_Mod('scroll_position', **kv))
        return self

    def on_scroll_geometry_change(self, action, minimum_interval=1 / 30):
        """Observe native ScrollGeometry changes on iOS 18+.

        The callback receives content offset/size, container size, insets,
        bounds and visible rect as a dictionary.  Native delivery is
        coalesced to ``minimum_interval`` to keep Python off the frame loop;
        pass ``0`` only when every native update is genuinely required.
        """
        if not callable(action):
            raise TypeError('on_scroll_geometry_change action must be callable')
        interval = float(minimum_interval)
        if interval < 0:
            raise ValueError('minimum_interval must be >= 0')
        self._modifiers.append(_Mod(
            'on_scroll_geometry_change',
            callback_id=action,
            minimum_interval=interval,
        ))
        return self

    def on_scroll_phase_change(self, action):
        """Observe native scroll phase and velocity changes on iOS 18+."""
        if not callable(action):
            raise TypeError('on_scroll_phase_change action must be callable')
        self._modifiers.append(_Mod(
            'on_scroll_phase_change', callback_id=action
        ))
        return self

    def on_scroll_visibility_change(self, action, threshold=0.5):
        """Report whether this view is visible in a scroll view (iOS 18+)."""
        if not callable(action):
            raise TypeError('on_scroll_visibility_change action must be callable')
        threshold = float(threshold)
        if not 0 <= threshold <= 1:
            raise ValueError('threshold must be between 0 and 1')
        self._modifiers.append(_Mod(
            'on_scroll_visibility_change',
            callback_id=action,
            threshold=threshold,
        ))
        return self

    def container_relative_frame(self, axis='vertical', count=1, span=1,
                                  spacing=8):
        """Size relative to nearest scroll container (iOS 17+).

        Args:
            axis: 'horizontal' or 'vertical'.
            count: Total number of visible items.
            span: How many columns/rows this view spans.
            spacing: Inter-item spacing.
        """
        self._modifiers.append(_Mod('container_relative_frame',
                                     axis=axis, count=count,
                                     span=span, spacing=spacing))
        return self

    def simultaneous_gesture(self, gesture='tap', callback=None,
                              on_changed=None, min_duration=0.5,
                              including='all'):
        """Attach a gesture that fires alongside the view's own gestures.

        Args:
            gesture: 'tap', 'long_press', or 'magnification'.
            callback: Action on completion.
            on_changed: For continuous gestures, called on change.
            min_duration: For long_press gesture.
        """
        owner = "View.simultaneous_gesture"
        callback = normalize_callback(
            callback, owner=owner, field="callback", optional=True
        )
        on_changed = normalize_callback(
            on_changed, owner=owner, field="on_changed", optional=True
        )
        if isinstance(gesture, Gesture):
            value = gesture
            if on_changed is not None:
                value = value.on_changed(on_changed)
            if callback is not None:
                value = value.on_ended(callback)
            return self._attach_gesture_tree(
                value,
                priority='simultaneous',
                including=including,
            )

        kind = normalize_token(
            gesture,
            owner=owner,
            field="gesture",
            allowed=("tap", "long_press", "magnification"),
            default="tap",
        )
        mask = str(including).strip().lower().replace('-', '_')
        if mask not in {'all', 'gesture', 'subviews', 'none'}:
            raise ValueError(
                "View.simultaneous_gesture including must be 'all', "
                "'gesture', 'subviews', or 'none'"
            )
        if callback is None and on_changed is None:
            raise TypeError("View.simultaneous_gesture requires a callback")
        duration = float(normalize_finite_number(
            min_duration,
            owner=owner,
            field="min_duration",
            minimum=0,
        ))
        self._modifiers.append(_Mod(
            'simultaneous_gesture',
            gesture=kind,
            callback_id=callback,
            on_changed_id=on_changed,
            min_duration=duration,
            including=mask,
        ))
        return self

    def high_priority_gesture(self, gesture='tap', callback=None,
                               min_duration=0.5, including='all'):
        """Attach a gesture that takes priority over child gestures.

        Args:
            gesture: 'tap' or 'long_press'.
            callback: Action on completion.
            min_duration: For long_press gesture.
        """
        owner = "View.high_priority_gesture"
        callback = normalize_callback(
            callback, owner=owner, field="callback", optional=True
        )
        if isinstance(gesture, Gesture):
            value = gesture
            if callback is not None:
                value = value.on_ended(callback)
            return self._attach_gesture_tree(
                value,
                priority='high',
                including=including,
            )

        kind = normalize_token(
            gesture,
            owner=owner,
            field="gesture",
            allowed=("tap", "long_press"),
            default="tap",
        )
        mask = str(including).strip().lower().replace('-', '_')
        if mask not in {'all', 'gesture', 'subviews', 'none'}:
            raise ValueError(
                "View.high_priority_gesture including must be 'all', "
                "'gesture', 'subviews', or 'none'"
            )
        if callback is None:
            raise TypeError("View.high_priority_gesture requires a callback")
        duration = float(normalize_finite_number(
            min_duration,
            owner=owner,
            field="min_duration",
            minimum=0,
        ))
        self._modifiers.append(_Mod(
            'high_priority_gesture',
            gesture=kind,
            callback_id=callback,
            min_duration=duration,
            including=mask,
        ))
        return self

    def scroll_target_layout(self, enabled=True):
        """Mark children as scroll-snap targets (iOS 17+).

        Use inside a ``ScrollView`` with ``scroll_target_behavior`` to
        achieve TikTok / Photos-style snap-to-item scrolling.
        """
        self._modifiers.append(_Mod('scroll_target_layout', enabled=enabled))
        return self

    def scroll_target_behavior(self, mode='view_aligned'):
        """Set scroll snapping behavior (iOS 17+).

        Args:
            mode: 'view_aligned' (snap to child) or 'paging' (full page).
        """
        self._modifiers.append(_Mod('scroll_target_behavior', mode=mode))
        return self

    def default_scroll_anchor(self, anchor='top'):
        """Set the default scroll anchor for a ScrollView (iOS 17+).

        Args:
            anchor: 'top', 'center', 'bottom', 'leading', 'trailing'.
        """
        self._modifiers.append(_Mod('default_scroll_anchor', anchor=anchor))
        return self

    def scroll_clip_disabled(self, disabled=True):
        """Allow scroll content to extend beyond the scroll view bounds (iOS 17+)."""
        self._modifiers.append(_Mod('scroll_clip_disabled', disabled=disabled))
        return self

    def content_margins(self, edges='all', length=None, **kwargs):
        """Set content margins for scrollable containers (iOS 17+).

        Args:
            edges: 'all', 'horizontal', 'vertical', 'top', 'bottom',
                   'leading', 'trailing'.
            length: Margin size in points.
        """
        kv = {'edges': normalize_edge(
            edges, owner="View.content_margins", field="edges"
        )}
        if length is not None:
            kv['length'] = length
        _reject_unknown_kwargs('View.content_margins()', kwargs)
        self._modifiers.append(_Mod('content_margins', **kv))
        return self

    def symbol_effect(self, effect='bounce', is_active=True, value=None):
        """Apply a symbol animation effect to SF Symbols (iOS 17+).

        Args:
            effect: 'bounce', 'pulse', 'variable_color', 'scale',
                    'appear', 'disappear', 'replace'.
            is_active: Whether the effect is active (default True).
            value: Optional trigger value — effect replays when this changes.
        """
        kv = {'effect': effect, 'is_active': is_active}
        if value is not None:
            kv['value'] = value
        self._modifiers.append(_Mod('symbol_effect', **kv))
        return self

    def scroll_transition(self, axis='vertical', transition='identity'):
        """Apply a visual transition as content scrolls in/out of view (iOS 17+).

        Args:
            axis: 'vertical' or 'horizontal'.
            transition: 'identity', 'opacity', 'scale', 'slide'.
        """
        self._modifiers.append(_Mod('scroll_transition',
                                    axis=axis, transition=transition))
        return self

    def phase_animator(self, phases=None, effect='scale_opacity', scale_range=0.1,
                       opacity_range=0.2, duration=0.6, animation='easeInOut'):
        """Apply a looping phase animation (iOS 17+).

        Args:
            phases: List of float phase values, e.g. [0, 0.5, 1, 0.5, 0].
            effect: Effect type applied per phase. ``'scale_opacity'`` (default),
                ``'scale'``, ``'opacity'``, ``'rotation'``, ``'offset_y'``.
            scale_range: How much to scale per unit phase (default 0.1).
            opacity_range: How much opacity to subtract per unit phase (default 0.2).
            duration: Animation duration per phase transition in seconds (default 0.6).
            animation: Timing curve — ``'easeInOut'``, ``'linear'``, ``'spring'``, ``'easeIn'``, ``'easeOut'``.
        """
        if phases is None:
            phases = [0, 0.5, 1, 0.5, 0]
        phases = normalize_sequence(
            phases,
            owner="View.phase_animator",
            field="phases",
            optional=False,
            max_items=128,
        )
        if not phases:
            raise ValueError("phases must contain 1...128 entries")
        normalized_phases = [float(normalize_finite_number(
            value,
            owner="View.phase_animator",
            field=f"phases[{index}]",
        )) for index, value in enumerate(phases)]
        scale_range = float(normalize_finite_number(
            scale_range, owner="View.phase_animator", field="scale_range"
        ))
        opacity_range = float(normalize_finite_number(
            opacity_range, owner="View.phase_animator", field="opacity_range"
        ))
        duration = float(normalize_finite_number(
            duration,
            owner="View.phase_animator",
            field="duration",
            minimum=0,
            maximum=60,
        ))
        if duration <= 0 or duration > 60:
            raise ValueError("duration must be in (0, 60]")
        self._modifiers.append(_Mod(
            'phase_animator',
            phases=normalized_phases,
            effect=normalize_token(
                effect,
                owner="View.phase_animator",
                field="effect",
                allowed=(
                    "scale_opacity", "scale", "opacity", "rotation", "offset_y"
                ),
                default="scale_opacity",
            ),
            scale_range=scale_range,
            opacity_range=opacity_range,
            duration=duration,
            animation=normalize_token(
                animation,
                owner="View.phase_animator",
                field="animation",
                allowed=("ease_in_out", "linear", "ease_in", "ease_out", "spring"),
                default="ease_in_out",
                aliases={
                    "easeInOut": "ease_in_out",
                    "easeIn": "ease_in",
                    "easeOut": "ease_out",
                },
            ),
        ))
        return self

    def keyframe_animator(self, keyframes=None, effect='scale_opacity',
                          initial_value=0.0, repeating=True, curve='easeInOut',
                          scale_range=0.1, opacity_range=0.2,
                          rotation_range=360.0, offset_range=40.0,
                          trigger=None):
        """Apply a native SwiftUI keyframe animation (iOS 17+).

        ``keyframes`` accepts numbers or dictionaries. A number uses the
        default 0.3-second duration; a dictionary uses
        ``{'value': number, 'duration': seconds}``. At most 128 finite frames
        are accepted so malformed scripts cannot create an unbounded native
        animation graph.
        """
        if keyframes is None:
            keyframes = [
                {'value': 0.0, 'duration': 0.01},
                {'value': 1.0, 'duration': 0.35},
                {'value': 0.0, 'duration': 0.35},
            ]
        keyframes = normalize_sequence(
            keyframes,
            owner="View.keyframe_animator",
            field="keyframes",
            optional=False,
            max_items=128,
        )
        if not keyframes:
            raise ValueError("keyframes must contain 1...128 entries")

        normalized = []
        for index, frame in enumerate(keyframes):
            if isinstance(frame, Mapping):
                raw_value = frame.get('value')
                raw_duration = frame.get('duration', 0.3)
            else:
                raw_value = frame
                raw_duration = 0.3
            value = float(normalize_finite_number(
                raw_value,
                owner="View.keyframe_animator",
                field=f"keyframes[{index}].value",
            ))
            duration = float(normalize_finite_number(
                raw_duration,
                owner="View.keyframe_animator",
                field=f"keyframes[{index}].duration",
                minimum=0,
                maximum=60,
            ))
            if duration <= 0 or duration > 60:
                raise ValueError(f"keyframe {index} duration must be in (0, 60]")
            normalized.append({'value': value, 'duration': duration})

        values = {
            'keyframes': normalized,
            'effect': normalize_token(
                effect,
                owner="View.keyframe_animator",
                field="effect",
                allowed=(
                    "scale_opacity", "scale", "opacity", "rotation", "offset_y"
                ),
                default="scale_opacity",
            ),
            'repeating': normalize_bool(
                repeating,
                owner="View.keyframe_animator",
                field="repeating",
                default=True,
            ),
            'curve': normalize_token(
                curve,
                owner="View.keyframe_animator",
                field="curve",
                allowed=("ease_in_out", "linear", "ease_in", "ease_out"),
                default="ease_in_out",
                aliases={
                    "easeInOut": "ease_in_out",
                    "easeIn": "ease_in",
                    "easeOut": "ease_out",
                },
            ),
        }
        numeric_values = {
            'initial_value': initial_value,
            'scale_range': scale_range,
            'opacity_range': opacity_range,
            'rotation_range': rotation_range,
            'offset_range': offset_range,
        }
        for name, raw_value in numeric_values.items():
            values[name] = float(normalize_finite_number(
                raw_value,
                owner="View.keyframe_animator",
                field=name,
            ))
        if trigger is not None:
            values['trigger'] = trigger
        self._modifiers.append(_Mod('keyframe_animator', **values))
        return self

    def environment_value(self, key, value):
        self._modifiers.append(_Mod('environment', key=key, value=value))
        return self

    # camelCase aliases — LLMs frequently use SwiftUI naming conventions
    foregroundColor = foreground_color
    foregroundStyle = foreground_style
    backgroundColor = background
    cornerRadius = corner_radius
    clipShape = clip_shape
    lineLimit = line_limit
    navigationTitle = navigation_title
    buttonStyle = button_style
    listStyle = list_style
    textFieldStyle = text_field_style
    toggleStyle = toggle_style
    tabViewStyle = tab_view_style
    pickerStyle = picker_style
    gaugeStyle = gauge_style
    progressViewStyle = progress_view_style
    datePickerStyle = date_picker_style
    onTap = on_tap
    onAppear = on_appear
    onDisappear = on_disappear
    onLongPress = on_long_press
    ignoreSafeArea = ignore_safe_area
    scaleEffect = scale_effect
    rotationEffect = rotation_effect
    minimumScaleFactor = minimum_scale_factor
    multilineTextAlignment = multiline_text_alignment
    navigationBarTitleDisplayMode = navigation_bar_title_display_mode
    listRowBackground = list_row_background
    listRowSeparator = list_row_separator
    listSectionSeparator = list_section_separator
    scrollContentBackground = scroll_content_background
    scrollPosition = scroll_position
    onScrollGeometryChange = on_scroll_geometry_change
    onScrollPhaseChange = on_scroll_phase_change
    onScrollVisibilityChange = on_scroll_visibility_change
    scrollTargetLayout = scroll_target_layout
    scrollTargetBehavior = scroll_target_behavior
    defaultScrollAnchor = default_scroll_anchor
    scrollClipDisabled = scroll_clip_disabled
    contentMargins = content_margins
    symbolEffect = symbol_effect
    scrollTransition = scroll_transition
    phaseAnimator = phase_animator
    keyframeAnimator = keyframe_animator
    containerRelativeFrame = container_relative_frame
    simultaneousGesture = simultaneous_gesture
    highPriorityGesture = high_priority_gesture
    navigationDestination = navigation_destination
    fullScreenCover = full_screen_cover
    confirmationDialog = confirmation_dialog
    swipeActions = swipe_actions
    contextMenu = context_menu
    contentShape = content_shape
    accessibilityLabel = accessibility_label
    sensoryFeedback = sensory_feedback
    accessibilityHidden = accessibility_hidden
    accessibilityValue = accessibility_value
    accessibilityHint = accessibility_hint
    accessibilityIdentifier = accessibility_identifier
    accessibilitySortPriority = accessibility_sort_priority
    accessibilityHeading = accessibility_heading
    accessibilityAddTraits = accessibility_add_traits
    accessibilityRemoveTraits = accessibility_remove_traits
    accessibilityInputLabels = accessibility_input_labels
    accessibilityRespondsToUserInteraction = accessibility_responds_to_user_interaction
    accessibilityElement = accessibility_element
    accessibilityAction = accessibility_action
    accessibilityAdjustableAction = accessibility_adjustable_action
    contentTransition = content_transition
    environmentValue = environment_value
    keyboardDismiss = keyboard_dismiss
    listRowInsets = list_row_insets
    matchedGeometryEffect = matched_geometry_effect
    matchedTransitionSource = matched_transition_source
    navigationTransition = navigation_transition
    navigationBarBackButtonHidden = navigation_bar_back_button_hidden
    onDrag = on_drag
    onGeometry = on_geometry
    onMagnification = on_magnification
    onRotation = on_rotation
    onDrop = on_drop
    onSubmit = on_submit
    rotation3dEffect = rotation_3d_effect
    safeAreaInset = safe_area_inset
    submitLabel = submit_label
    toolbarBackground = toolbar_background
    toolbarColorScheme = toolbar_color_scheme
    truncationMode = truncation_mode
    zIndex = z_index
    layoutPriority = layout_priority
    fixedSize = fixed_size

# Apply _tolerant to View's own methods (not just subclasses)
for _name in list(vars(View)):
    if _name.startswith('_'):
        continue
    _val = vars(View)[_name]
    if callable(_val) and not isinstance(_val, (classmethod, staticmethod, type)):
        setattr(View, _name, _tolerant(_val))
