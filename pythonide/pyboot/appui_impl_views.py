"""View and component internals for appui."""

from __future__ import annotations

import math as _math
import typing as _typing
import warnings as _warnings
from datetime import date as _date, datetime as _datetime, timezone as _timezone

import appui_diagnostics as _diagnostics
import appui_events as _events
import appui_impl_core as _core
from appui_contract_values import (
    Action,
    GridItem,
    normalize_attributed_spans,
    normalize_bool,
    normalize_callback,
    normalize_children,
    normalize_finite_number,
    normalize_grid_items,
    normalize_keyboard,
    normalize_numeric_range,
    normalize_options,
    normalize_sequence,
    normalize_shape_style,
    normalize_table_columns,
)
from appui_operations import (
    AppUIError,
    CachePolicy,
    OperationResult,
    ResourceBudget,
)
from appui_resources import (
    FileResource,
    MediaSource,
    ShareItem,
    media_source_legacy_value as _resource_legacy_media_value,
    media_source_wire_values as _resource_media_wire_values,
    share_item_payload as _resource_share_item_payload,
)
from appui_dependencies import dynamic as _dynamic
from appui_dependencies import evaluate_view_slot, is_dynamic
from appui_impl_core import (
    _aurora_active,
    _aurora_fallback_rebuild,
    _call_navigation_destination_builder,
    _get_aurora,
    _register_callback,
    _schedule_rebuild,
    _takes_two_args,
    set_custom_prop,
)
from appui_impl_state import Prop, TextSelection
from appui_impl_viewbase import (
    NavigationPath,
    View,
    _ContainerContext,
    _Mod,
    _apply_binding_metadata as _attach_binding_metadata,
    _binding_components as _controlled_value,
    _build_typed_action,
    _color_str,
    _diagnose_legacy_action_view,
    _first_not_none,
    _reject_unknown_kwargs,
)
from appui_semantic_domains import (
    LazyPresentationContent,
    normalize_canvas_commands,
    normalize_chart_rows,
    normalize_edit_actions,
    normalize_edit_mode,
    normalize_path_commands,
    normalize_scroll_anchor,
    normalize_scroll_axes,
    normalize_table_rows,
    resolve_collection_identity,
    snapshot_iterable,
    validate_identity,
)


def _build_action_nodes(actions, *, owner, path, segment="action"):
    values = normalize_sequence(
        actions,
        owner=owner,
        field="actions",
        optional=False,
        max_items=64,
    ) or []
    result = []
    for index, action in enumerate(values):
        action_path = f"{path}.{segment}{index}"
        if isinstance(action, Action):
            result.append(_build_typed_action(action, action_path))
        elif isinstance(action, View):
            _diagnose_legacy_action_view(
                action,
                owner=owner,
                path=action_path,
            )
            result.append(action._build(action_path))
        else:
            _diagnostics.record_fallback(
                "validation.scalar_action_to_text",
                owner=owner,
                value_type=type(action).__name__,
            )
            if _diagnostics.strict_enabled():
                raise TypeError(
                    f"{owner}.actions items must be Action or View values"
                )
            result.append(Text(str(action))._build(action_path))
    return result


def _require_miniapp_capability(capability, operation):
    from miniapp_security import require
    return require(capability, operation=operation)


def _require_miniapp_network_url(url, operation):
    from miniapp_security import require_network_url
    return require_network_url(url, operation=operation)


def _require_miniapp_file_url(value, operation, *, allow_directory=False):
    from urllib.parse import unquote, urlparse
    from miniapp_security import require_file_path

    raw = str(value)
    parsed = urlparse(raw)
    if parsed.scheme.lower() == 'file':
        if parsed.hostname not in (None, '', 'localhost'):
            raise ValueError("WebView file URLs cannot name a remote host")
        path = unquote(parsed.path)
        if not path.startswith('/'):
            raise ValueError("WebView file URLs must contain an absolute path")
    else:
        path = raw
    return require_file_path(
        path,
        operation=operation,
        write=False,
        allow_root_directory=allow_directory,
    )


def _validated_numeric_range(owner, minimum, maximum, step=None, *, integer=False):
    """Compatibility wrapper around the canonical AppUI range validator."""
    return normalize_numeric_range(
        minimum,
        maximum,
        step,
        owner=owner,
        integer=integer,
    )


def _normalize_miniapp_webview_url(value, operation, *, allow_directory=False):
    """Validate one WebView URL and canonicalize local files for WebKit."""
    import os
    from pathlib import Path
    from urllib.parse import urlparse

    raw = str(value)
    parsed = urlparse(raw)
    if parsed.scheme.lower() == 'file' or raw.startswith('/'):
        authorized_path = _require_miniapp_file_url(
            raw,
            operation,
            allow_directory=allow_directory,
        )
        if allow_directory:
            if not (os.path.isfile(authorized_path) or os.path.isdir(authorized_path)):
                raise ValueError("WebView local base URL must exist")
        elif not os.path.isfile(authorized_path):
            raise ValueError("WebView local URL must name an existing file")
        normalized = Path(authorized_path).as_uri()
        if os.path.isdir(authorized_path) and not normalized.endswith('/'):
            normalized += '/'
        return normalized
    _require_miniapp_network_url(raw, operation)
    return raw


def _normalize_miniapp_media_source(
    value,
    operation,
    *,
    relative_is_file=False,
    asset_names_allowed=False,
):
    """Normalize an AppUI media source at the Python/native trust boundary."""
    if value in (None, ''):
        return ''
    return _resource_legacy_media_value(
        value,
        operation=operation,
        relative_is_file=relative_is_file,
        asset_names_allowed=asset_names_allowed,
    )


def _media_source_wire_values(
    value,
    operation,
    *,
    relative_is_file=False,
    asset_names_allowed=False,
    require_media=False,
):
    if value in (None, ''):
        return '', None
    return _resource_media_wire_values(
        value,
        operation=operation,
        relative_is_file=relative_is_file,
        asset_names_allowed=asset_names_allowed,
        require_media=require_media,
    )


def _is_local_webview_url(value):
    from urllib.parse import urlparse

    raw = str(value)
    return raw.startswith('/') or urlparse(raw).scheme.lower() == 'file'


def _normalize_network_host_rule(value):
    rule = str(value).strip().lower().rstrip('.')
    if not rule or '://' in rule or '/' in rule or ':' in rule:
        raise ValueError(
            "Network host rules must be hostnames such as example.com or *.example.com"
        )
    body = rule[2:] if rule.startswith('*.') else rule
    if not body or body.startswith('.') or '..' in body:
        raise ValueError("Invalid network host rule: %s" % value)
    return rule


def _network_host_rule_contains(parent, child):
    parent = _normalize_network_host_rule(parent)
    child = _normalize_network_host_rule(child)
    if parent == child:
        return True
    if not parent.startswith('*.'):
        return False
    parent_suffix = parent[1:]
    child_body = child[2:] if child.startswith('*.') else child
    return child_body.endswith(parent_suffix) and child_body != parent_suffix[1:]


def _schedule_view_rebuild(view, source, reason="no_aurora_fast_path"):
    return _events.emit_rebuild_request(
        "view.rebuild_request",
        source=source,
        target=f"view:{id(view)}",
        schedule_rebuild=_schedule_rebuild,
        reason=reason,
        view_type=getattr(view, "_type", type(view).__name__),
    )


def _deprecate_camel(cls_name: str, camel_kwargs: dict, mapping: dict):
    """Warn on camelCase constructor kwargs; return resolved snake_case values.

    *mapping* maps ``camelCase`` keyword -> ``snake_case`` keyword.
    Returns a dict of {snake_case: value} for any camelCase param that was set.
    """
    resolved: dict = {}
    for camel, snake in mapping.items():
        val = camel_kwargs.get(camel)
        if val is not None:
            _warnings.warn(
                f"{cls_name}(): parameter '{camel}' is deprecated, "
                f"use '{snake}' instead",
                DeprecationWarning,
                stacklevel=3,
            )
            resolved[snake] = val
    return resolved


# ==================== Text Views ====================

class Text(View):
    _type = 'text'
    content = Prop(0x0100, val_type='string', attr='_content')

    def __init__(self, content=''):
        super().__init__()
        if is_dynamic(content):
            self._content = content
        elif callable(content):
            self._content = _dynamic(content, value_type="string")
        else:
            self._content = str(content)
        self._aurora_handle = 0

    def _props(self):
        content = evaluate_view_slot(
            self._content,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="content",
        )
        return {'content': str(content)}

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_content(self, content):
        """Update text content via Aurora binary fast-path."""
        self._content = str(content)
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            ok = am.set_string(self._aurora_handle,
                               am.PROP_TEXT_CONTENT, str(content))
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "Text.aurora_set_content")


class Label(View):
    _type = 'label'
    title = Prop(0x0900, val_type='string', attr='_title')

    def __init__(self, title='', system_image=None, image=None, systemImage=None):
        dep = _deprecate_camel('Label', dict(systemImage=systemImage),
                               {'systemImage': 'system_image'})
        super().__init__()
        self._title = title
        self._system_image = system_image or dep.get('system_image')
        self._image = image
        self._aurora_handle = 0

    def _props(self):
        p = {'title': self._title}
        if self._system_image:
            p['system_image'] = self._system_image
        if self._image:
            p['image'] = self._image
        return p

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_title(self, title):
        """Update label title text via Aurora binary fast-path."""
        self._title = str(title)
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            ok = am.set_string(self._aurora_handle,
                               am.PROP_LABEL_TITLE, str(title))
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "Label.aurora_set_title")


# ==================== Image ====================

class Image(View):
    _type = 'image'
    system_name = Prop(0x0600, val_type='string', attr='_system_name')

    def __init__(self, name=None, system_name=None, systemName=None):
        dep = _deprecate_camel('Image', dict(systemName=systemName),
                               {'systemName': 'system_name'})
        super().__init__()
        self._name = name
        self._system_name = system_name or dep.get('system_name')
        self._aurora_handle = 0

    def _props(self):
        p = {}
        if self._system_name:
            p['system_name'] = self._system_name
        if self._name:
            p['name'] = _normalize_miniapp_media_source(
                self._name,
                'load Image media',
                asset_names_allowed=True,
            )
        return p

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_system_name(self, system_name):
        """Update a system-symbol image via Aurora binary fast-path."""
        self._system_name = str(system_name) if system_name is not None else None
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle and system_name is not None:
            ok = am.set_string(self._aurora_handle,
                               am.PROP_IMAGE_SYSNAME, str(system_name))
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "Image.aurora_set_system_name")

    def resizable(self):
        self._modifiers.append(_Mod('resizable'))
        return self

    def aspect_ratio(self, ratio=None, content_mode='fit', contentMode=None):
        cm = contentMode or content_mode
        kv = {'content_mode': cm}
        if ratio is not None:
            kv['ratio'] = ratio
        self._modifiers.append(_Mod('aspect_ratio', **kv))
        return self

    def symbol_rendering_mode(self, mode):
        self._modifiers.append(_Mod('symbol_rendering_mode', mode=mode))
        return self

    def image_scale(self, scale):
        self._modifiers.append(_Mod('image_scale', scale=scale))
        return self

    # camelCase aliases
    aspectRatio = aspect_ratio
    imageScale = image_scale
    symbolRenderingMode = symbol_rendering_mode


# ==================== Input Controls ====================

class Button(View):
    _type = 'button'

    def __init__(self, title=None, action=None, role=None, content=None,
                 system_image=None, image=None, systemImage=None):
        dep = _deprecate_camel('Button', dict(systemImage=systemImage),
                               {'systemImage': 'system_image'})
        super().__init__()
        if content is None and isinstance(title, View):
            content = title
            title = None
        self._title = title
        self._action = action
        self._role = role
        self._content = content
        self._system_image = system_image or dep.get('system_image')
        self._image = image

    def _props(self):
        p = {}
        if self._title:
            p['title'] = self._title
        if self._action:
            p['callback_id'] = _register_callback(self._action, suffix='act')
        if self._role:
            p['role'] = self._role
        if self._system_image:
            p['system_image'] = self._system_image
        if self._image:
            p['image'] = self._image
        return p

    def _children(self):
        if self._content:
            return [self._content] if isinstance(self._content, View) else self._content
        return None


class CloseButton(View):
    _type = 'close_button'

    def __init__(self, title='', system_image='xmark', systemImage=None):
        dep = _deprecate_camel('CloseButton', dict(systemImage=systemImage),
                               {'systemImage': 'system_image'})
        super().__init__()
        self._title = title
        self._system_image = dep.get('system_image') or system_image

    def _props(self):
        p = {'role': 'close'}
        if self._title:
            p['title'] = self._title
        if self._system_image:
            p['system_image'] = self._system_image
        return p


class TextField(View):
    _type = 'text_field'
    text = Prop(0x0200, val_type='string', attr='_text')

    def __init__(self, placeholder='', text='', on_change=None, on_submit=None,
                 keyboard_type=None, autocapitalization=None,
                 autocorrection_disabled=False, submit_label=None,
                 onChange=None, onSubmit=None, keyboardType=None,
                 autoCapitalization=None, autocorrectionDisabled=None,
                 submitLabel=None, **kwargs):
        dep = _deprecate_camel('TextField', dict(
            onChange=onChange, onSubmit=onSubmit, keyboardType=keyboardType,
            autoCapitalization=autoCapitalization,
            autocorrectionDisabled=autocorrectionDisabled,
            submitLabel=submitLabel,
        ), {
            'onChange': 'on_change', 'onSubmit': 'on_submit',
            'keyboardType': 'keyboard_type',
            'autoCapitalization': 'autocapitalization',
            'autocorrectionDisabled': 'autocorrection_disabled',
            'submitLabel': 'submit_label',
        })
        super().__init__()
        self._placeholder = placeholder
        value = kwargs.pop('value', None)
        if text == '' and value is not None:
            text = value
        resolved_on_change = _first_not_none(on_change, dep.get('on_change'))
        text, resolved_on_change, binding = _controlled_value(text, resolved_on_change)
        self._text = '' if text is None else text
        self._on_change = resolved_on_change
        self._binding = binding
        self._on_submit = _first_not_none(on_submit, dep.get('on_submit'))
        keyboard = _first_not_none(keyboard_type, dep.get('keyboard_type'))
        self._keyboard_type = (
            normalize_keyboard(
                keyboard,
                owner="TextField",
                field="keyboard_type",
            )
            if keyboard is not None else None
        )
        capitalization = _first_not_none(
            autocapitalization,
            dep.get('autocapitalization'),
        )
        self._autocapitalization = (
            normalize_keyboard(
                capitalization,
                owner="TextField",
                field="autocapitalization",
                default="sentences",
            )
            if capitalization is not None else None
        )
        acd = dep.get('autocorrection_disabled')
        if acd is None:
            acd = None
        self._autocorrection_disabled = normalize_bool(
            acd if acd is not None else autocorrection_disabled,
            owner="TextField",
            field="autocorrection_disabled",
            default=False,
        )
        submit = _first_not_none(submit_label, dep.get('submit_label'))
        self._submit_label = (
            normalize_keyboard(
                submit,
                owner="TextField",
                field="submit_label",
                default="return",
            )
            if submit is not None else None
        )
        _reject_unknown_kwargs('TextField()', kwargs)
        self._aurora_handle = 0

    def _props(self):
        text = evaluate_view_slot(
            self._text,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="text",
        )
        p = {'placeholder': self._placeholder, 'text': '' if text is None else str(text)}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        if self._on_submit:
            p['on_submit_id'] = _register_callback(self._on_submit, suffix='sub')
        if self._keyboard_type:
            p['keyboard_type'] = self._keyboard_type
        if self._autocapitalization:
            p['autocapitalization'] = self._autocapitalization
        if self._autocorrection_disabled:
            p['autocorrection_disabled'] = True
        if self._submit_label:
            p['submit_label'] = self._submit_label
        return _attach_binding_metadata(p, self._binding)

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_text(self, text):
        """Update text field content via Aurora binary fast-path.

        Falls back to JSON rebuild if Aurora is inactive or the buffer
        cannot fit the string.
        """
        self._text = text
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            ok = am.set_string(self._aurora_handle,
                               am.PROP_TF_TEXT, str(text))
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "TextField.aurora_set_text")


class SecureField(View):
    _type = 'secure_field'
    text = Prop(0x0200, val_type='string', attr='_text')

    def __init__(self, placeholder='', text='', on_change=None, on_submit=None,
                 onChange=None, onSubmit=None):
        dep = _deprecate_camel('SecureField', dict(onChange=onChange, onSubmit=onSubmit),
                               {'onChange': 'on_change', 'onSubmit': 'on_submit'})
        super().__init__()
        self._placeholder = placeholder
        text, resolved_on_change, binding = _controlled_value(
            text,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._text = text
        self._on_change = resolved_on_change
        self._binding = binding
        self._on_submit = _first_not_none(on_submit, dep.get('on_submit'))

    def _props(self):
        text = evaluate_view_slot(
            self._text,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="text",
        )
        p = {'placeholder': self._placeholder, 'text': '' if text is None else str(text)}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        if self._on_submit:
            p['on_submit_id'] = _register_callback(self._on_submit, suffix='sub')
        return _attach_binding_metadata(p, self._binding)


class TextEditor(View):
    _type = 'text_editor'
    text = Prop(0x0200, val_type='string', attr='_text')

    def __init__(self, text='', on_change=None, onChange=None, *, selection=None,
                 on_selection_change=None, find_presented=False,
                 on_find_presented_change=None, find_disabled=False,
                 replace_disabled=False, writing_tools_behavior='automatic',
                 keyboard_type='default', autocapitalization='sentences',
                 autocorrection_disabled=False, onSelectionChange=None, findPresented=None,
                 onFindPresentedChange=None):
        dep = _deprecate_camel(
            'TextEditor',
            dict(
                onChange=onChange,
                onSelectionChange=onSelectionChange,
                findPresented=findPresented,
                onFindPresentedChange=onFindPresentedChange,
            ),
            {
                'onChange': 'on_change',
                'onSelectionChange': 'on_selection_change',
                'findPresented': 'find_presented',
                'onFindPresentedChange': 'on_find_presented_change',
            },
        )
        super().__init__()
        text, resolved_on_change, binding = _controlled_value(
            text,
            _first_not_none(on_change, dep.get('on_change')),
        )
        selection, resolved_selection_change, selection_binding = _controlled_value(
            selection,
            _first_not_none(on_selection_change, dep.get('on_selection_change')),
        )
        resolved_find_presented = dep.get('find_presented', find_presented)
        resolved_find_presented, resolved_find_change, find_binding = _controlled_value(
            resolved_find_presented,
            _first_not_none(
                on_find_presented_change,
                dep.get('on_find_presented_change'),
            ),
        )
        behavior = str(writing_tools_behavior).strip().lower()
        if behavior not in {'automatic', 'complete', 'limited', 'disabled'}:
            raise ValueError(
                'TextEditor writing_tools_behavior must be automatic, '
                'complete, limited, or disabled'
            )
        self._text = text
        self._on_change = resolved_on_change
        self._binding = binding
        self._selection = selection
        self._on_selection_change = resolved_selection_change
        self._selection_binding = selection_binding
        self._find_presented = resolved_find_presented
        self._on_find_presented_change = resolved_find_change
        self._find_binding = find_binding
        self._find_disabled = normalize_bool(
            find_disabled, owner="TextEditor", field="find_disabled", default=False
        )
        self._replace_disabled = normalize_bool(
            replace_disabled,
            owner="TextEditor",
            field="replace_disabled",
            default=False,
        )
        self._writing_tools_behavior = behavior
        self._keyboard_type = normalize_keyboard(
            keyboard_type, owner="TextEditor", field="keyboard_type"
        )
        self._autocapitalization = normalize_keyboard(
            autocapitalization,
            owner="TextEditor",
            field="autocapitalization",
            default="sentences",
        )
        self._autocorrection_disabled = normalize_bool(
            autocorrection_disabled,
            owner="TextEditor",
            field="autocorrection_disabled",
            default=False,
        )

    @staticmethod
    def _selection_payload(value):
        if value is None:
            return None
        if isinstance(value, TextSelection):
            return value.to_dict()
        if isinstance(value, dict):
            start = value.get('start', value.get('location', 0))
            if 'length' in value:
                length = value['length']
            else:
                length = int(value.get('end', start)) - int(start)
        elif isinstance(value, (tuple, list)) and len(value) == 2:
            start, length = value
        else:
            raise TypeError(
                'TextEditor selection must be a (start, length) pair, '
                'TextSelection, a mapping, Binding, or None'
            )
        return {
            'start': max(0, int(start)),
            'length': max(0, int(length)),
        }

    def _props(self):
        text = evaluate_view_slot(
            self._text,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="text",
        )
        p = {'text': '' if text is None else str(text)}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        selection = evaluate_view_slot(
            self._selection,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name='selection',
        )
        selection = self._selection_payload(selection)
        if selection is not None:
            p['selection'] = selection
        if self._on_selection_change:
            p['on_selection_change_id'] = _register_callback(
                self._on_selection_change,
                suffix='selection',
            )
        find_presented = evaluate_view_slot(
            self._find_presented,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name='find_presented',
        )
        p.update({
            'find_presented': normalize_bool(
                find_presented,
                owner="TextEditor",
                field="find_presented",
                default=False,
            ),
            'find_disabled': self._find_disabled,
            'replace_disabled': self._replace_disabled,
            'writing_tools_behavior': self._writing_tools_behavior,
            'keyboard_type': self._keyboard_type,
            'autocapitalization': self._autocapitalization,
            'autocorrection_disabled': self._autocorrection_disabled,
        })
        if self._on_find_presented_change:
            p['on_find_presented_change_id'] = _register_callback(
                self._on_find_presented_change,
                suffix='find',
            )
        if self._selection_binding is not None:
            p['selection_binding_id'] = self._selection_binding['binding_id']
            p['selection_binding_field'] = self._selection_binding['binding_field']
            p['selection_binding_revision'] = self._selection_binding[
                'binding_revision'
            ]
        if self._find_binding is not None:
            p['find_binding_id'] = self._find_binding['binding_id']
            p['find_binding_field'] = self._find_binding['binding_field']
            p['find_binding_revision'] = self._find_binding[
                'binding_revision'
            ]
        return _attach_binding_metadata(p, self._binding)


class Toggle(View):
    _type = 'toggle'
    is_on = Prop(0x0300, val_type='bool', attr='_is_on')

    def __init__(self, label='', is_on=False, on_change=None, isOn=None, onChange=None,
                 value=None):
        dep = _deprecate_camel('Toggle', dict(isOn=isOn, onChange=onChange),
                               {'isOn': 'is_on', 'onChange': 'on_change'})
        super().__init__()
        self._label = label
        if value is not None and is_on is False and dep.get('is_on') is None:
            is_on = value
        is_on = dep.get('is_on', is_on)
        is_on, resolved_on_change, binding = _controlled_value(
            is_on,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._is_on = is_on
        self._on_change = resolved_on_change
        self._binding = binding
        self._aurora_handle = 0

    def _props(self):
        is_on = evaluate_view_slot(
            self._is_on,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="is_on",
        )
        p = {'label': self._label, 'is_on': normalize_bool(
            is_on, owner="Toggle", field="is_on", default=False
        )}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_is_on(self, value):
        """Update toggle state via Aurora binary fast-path."""
        normalized = normalize_bool(
            value, owner="Toggle", field="is_on", default=False
        )
        self._is_on = normalized
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            ok = am.set_bool(self._aurora_handle,
                             am.PROP_TOGGLE_IS_ON, normalized)
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "Toggle.aurora_set_is_on")


class Slider(View):
    _type = 'slider'
    value = Prop(0x0400, val_type='double', attr='_value')

    def __init__(self, value=0.0, minimum=0.0, maximum=1.0, step=None,
                 label='', on_change=None, onChange=None, min_value=None,
                 max_value=None, minValue=None, maxValue=None):
        dep = _deprecate_camel('Slider', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        value, resolved_on_change, binding = _controlled_value(
            value,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._value = value
        minimum = minValue if minValue is not None else (
            min_value if min_value is not None else minimum)
        maximum = maxValue if maxValue is not None else (
            max_value if max_value is not None else maximum)
        self._min, self._max, self._step = _validated_numeric_range(
            'Slider', minimum, maximum, step,
        )
        self._label = label
        self._on_change = resolved_on_change
        self._binding = binding
        self._aurora_handle = 0

    def _props(self):
        value = evaluate_view_slot(
            self._value,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="value",
        )
        p = {'value': value, 'min': self._min,
             'max': self._max, 'label': self._label}
        if self._step is not None:
            p['step'] = self._step
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_value(self, value):
        """Update slider value via Aurora binary fast-path.

        Skips the full JSON rebuild — writes a 20-byte op directly into
        the shared C buffer.  Falls back to JSON rebuild if Aurora is
        inactive or the buffer is full.
        """
        self._value = value
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            ok = am.set_double(self._aurora_handle,
                               am.PROP_SLIDER_VALUE, float(value))
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "Slider.aurora_set_value")


class Stepper(View):
    _type = 'stepper'
    value = Prop(0x0700, val_type='int', attr='_value')

    def __init__(self, label='', value=0, minimum=0, maximum=100,
                 step=1, on_change=None, onChange=None):
        dep = _deprecate_camel('Stepper', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._label = label
        value, resolved_on_change, binding = _controlled_value(
            value,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._value = value
        self._min, self._max, self._step = _validated_numeric_range(
            'Stepper', minimum, maximum, step, integer=True,
        )
        self._on_change = resolved_on_change
        self._binding = binding
        self._aurora_handle = 0

    def _props(self):
        value = evaluate_view_slot(
            self._value,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="value",
        )
        p = {'label': self._label, 'value': value,
             'min': self._min, 'max': self._max, 'step': self._step}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_value(self, value):
        """Update stepper value via Aurora binary fast-path."""
        self._value = int(value)
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            ok = am.set_int(self._aurora_handle,
                            am.PROP_STEPPER_VALUE, int(value))
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "Stepper.aurora_set_value")


class Picker(View):
    _type = 'picker'
    selection = Prop(0x1000, val_type='json', attr='_selection')

    def __init__(self, label='', selection=None, options=None, on_change=None, onChange=None):
        dep = _deprecate_camel('Picker', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._label = label
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._options = normalize_options(
            [] if options is None else options,
            owner="Picker",
        )
        self._on_change = normalize_callback(
            resolved_on_change,
            owner="Picker",
            field="on_change",
        )
        self._binding = binding

    def _props(self):
        p = {'label': self._label, 'options': self._options}
        if self._selection is not None:
            selection = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            p['selection'] = selection
        if self._on_change is not None:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)


class DatePicker(View):
    _type = 'date_picker'
    selection = Prop(0x1000, val_type='string', attr='_selection')

    def __init__(self, label='', selection=None, components='date', on_change=None, onChange=None):
        dep = _deprecate_camel('DatePicker', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._label = label
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._components = components
        self._on_change = resolved_on_change
        self._binding = binding

    def _props(self):
        p = {'label': self._label, 'components': self._components}
        if self._selection is not None:
            selection = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            p['selection'] = selection
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)


class ColorPicker(View):
    _type = 'color_picker'
    selection = Prop(0x1000, val_type='string', attr='_selection')

    def __init__(self, label='', selection=None, on_change=None, onChange=None):
        dep = _deprecate_camel('ColorPicker', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._label = label
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._on_change = resolved_on_change
        self._binding = binding

    def _props(self):
        p = {'label': self._label}
        if self._selection is not None:
            selection = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            p['selection'] = _color_str(selection)
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)


class Menu(View):
    _type = 'menu'

    def __init__(self, title='', content=None, children=None,
                 system_image=None, image=None, systemImage=None):
        dep = _deprecate_camel('Menu', dict(systemImage=systemImage),
                               {'systemImage': 'system_image'})
        super().__init__()
        self._title = title
        self._content = content or children or []
        self._system_image = system_image or dep.get('system_image')
        self._image = image

    def _props(self):
        p = {'title': self._title}
        if self._system_image:
            p['system_image'] = self._system_image
        if self._image:
            p['image'] = self._image
        return p

    def _children(self):
        content = normalize_children(
            self._content,
            owner="Menu",
            field="content",
            max_items=64,
        )
        for index, item in enumerate(content):
            if isinstance(item, View):
                _diagnose_legacy_action_view(
                    item,
                    owner="Menu",
                    path=f"content[{index}]",
                )
        return content


# ==================== Layout Views ====================

class VStack(View):
    _type = 'vstack'

    def __init__(self, content=None, alignment='center', spacing=None):
        super().__init__()
        self._content = content or []
        self._alignment = alignment
        self._spacing = spacing

    def _props(self):
        p = {'alignment': self._alignment}
        if self._spacing is not None:
            p['spacing'] = self._spacing
        return p

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        return self._content

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class HStack(View):
    _type = 'hstack'

    def __init__(self, content=None, alignment='center', spacing=None):
        super().__init__()
        self._content = content or []
        self._alignment = alignment
        self._spacing = spacing

    def _props(self):
        p = {'alignment': self._alignment}
        if self._spacing is not None:
            p['spacing'] = self._spacing
        return p

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        return self._content

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class ZStack(View):
    _type = 'zstack'

    def __init__(self, content=None, alignment='center'):
        super().__init__()
        self._content = content or []
        self._alignment = alignment

    def _props(self):
        return {'alignment': self._alignment}

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        return self._content

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class LazyVStack(View):
    _type = 'lazy_vstack'

    def __init__(self, content=None, alignment='center', spacing=None):
        super().__init__()
        self._content = content or []
        self._alignment = alignment
        self._spacing = spacing

    def _props(self):
        p = {'alignment': self._alignment}
        if self._spacing is not None:
            p['spacing'] = self._spacing
        return p

    def _children(self):
        return self._content


class LazyHStack(View):
    _type = 'lazy_hstack'

    def __init__(self, content=None, alignment='center', spacing=None):
        super().__init__()
        self._content = content or []
        self._alignment = alignment
        self._spacing = spacing

    def _props(self):
        p = {'alignment': self._alignment}
        if self._spacing is not None:
            p['spacing'] = self._spacing
        return p

    def _children(self):
        return self._content


class ScrollView(View):
    _type = 'scroll_view'

    def __init__(self, content=None, axes='vertical', shows_indicators=True, showsIndicators=None):
        dep = _deprecate_camel('ScrollView', dict(showsIndicators=showsIndicators),
                               {'showsIndicators': 'shows_indicators'})
        super().__init__()
        self._content = content or []
        self._axes = normalize_scroll_axes(axes, owner="ScrollView")
        si = dep.get('shows_indicators')
        self._shows_indicators = si if si is not None else shows_indicators

    def _props(self):
        return {'axes': self._axes, 'shows_indicators': self._shows_indicators}

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        return self._content if isinstance(self._content, list) else [self._content]

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class ScrollViewReader(View):
    """Wraps children in ScrollViewReader for programmatic scrolling.

    Use scroll_to() to programmatically scroll to a child with a matching .id().
    """
    _type = 'scroll_view_reader'

    def __init__(self, content=None, axes='vertical', shows_indicators=True,
                 scroll_to=None, anchor='top', showsIndicators=None, scrollTo=None,
                 children=None):
        dep = _deprecate_camel('ScrollViewReader',
                               dict(showsIndicators=showsIndicators, scrollTo=scrollTo),
                               {'showsIndicators': 'shows_indicators', 'scrollTo': 'scroll_to'})
        super().__init__()
        self._content = content or children or []
        self._axes = normalize_scroll_axes(axes, owner="ScrollViewReader")
        si = dep.get('shows_indicators')
        self._shows_indicators = si if si is not None else shows_indicators
        self._scroll_to = _first_not_none(scroll_to, dep.get('scroll_to'))
        self._anchor = normalize_scroll_anchor(anchor, owner="ScrollViewReader")

    def _props(self):
        p = {'axes': self._axes, 'shows_indicators': self._shows_indicators,
             'anchor': self._anchor}
        if self._scroll_to is not None:
            p['scroll_to'] = self._scroll_to
        return p

    def _children(self):
        return self._content if isinstance(self._content, list) else [self._content]


class Spacer(View):
    _type = 'spacer'

    def __init__(self, min_length=None, minLength=None):
        super().__init__()
        self._min_length = min_length if min_length is not None else minLength

    def _props(self):
        if self._min_length is not None:
            return {'min_length': self._min_length}
        return {}


class Divider(View):
    _type = 'divider'


class LazyVGrid(View):
    _type = 'lazy_vgrid'

    def __init__(self, columns=None, content=None, spacing=None, children=None):
        super().__init__()
        raw_columns = [GridItem.flexible()] if columns is None else columns
        self._columns = normalize_grid_items(
            raw_columns,
            owner="LazyVGrid",
            field="columns",
        )
        if not self._columns:
            self._columns = [GridItem.flexible().to_wire()]
            _diagnostics.record_fallback(
                "validation.empty_grid_items",
                owner="LazyVGrid",
                field="columns",
            )
        self._content = _first_not_none(content, children, [])
        self._spacing = spacing

    def _props(self):
        p = {'columns': self._columns}
        if self._spacing is not None:
            p['spacing'] = self._spacing
        return p

    def _children(self):
        return self._content


class LazyHGrid(View):
    _type = 'lazy_hgrid'

    def __init__(self, rows=None, content=None, spacing=None, children=None):
        super().__init__()
        raw_rows = [GridItem.flexible()] if rows is None else rows
        self._rows = normalize_grid_items(
            raw_rows,
            owner="LazyHGrid",
            field="rows",
        )
        if not self._rows:
            self._rows = [GridItem.flexible().to_wire()]
            _diagnostics.record_fallback(
                "validation.empty_grid_items",
                owner="LazyHGrid",
                field="rows",
            )
        self._content = _first_not_none(content, children, [])
        self._spacing = spacing

    def _props(self):
        p = {'rows': self._rows}
        if self._spacing is not None:
            p['spacing'] = self._spacing
        return p

    def _children(self):
        return self._content


# ==================== Navigation ====================

class NavigationStack(View):
    """Navigation container supporting both direct-view and value-based routing.

    Args:
        content: Root content view.
        path: Optional ``NavigationPath`` for programmatic navigation.
        destinations: Optional dict mapping tag strings to builder functions
            for value-based navigation. Each builder receives the ``data``
            payload and must return a ``View``::

                NavigationStack(
                    content=my_list(),
                    path=path,
                    destinations={
                        'detail': lambda data: DetailPage(data),
                        'settings': lambda data: SettingsPage(),
                    }
                )
    """
    _type = 'navigation_stack'

    def __init__(self, content=None, path=None, destinations=None):
        super().__init__()
        self._content = content
        self._nav_path = path
        self._destinations = destinations or {}

    def _props(self):
        p = {}
        if self._nav_path is not None and isinstance(self._nav_path, NavigationPath):
            _, route_ids, revision = self._nav_path._snapshot()
            p['path_count'] = len(route_ids)
            p['path_ids'] = route_ids
            p['path_revision'] = revision
        return p

    def _children(self):
        if self._content:
            return [self._content] if isinstance(self._content, View) else self._content
        return []

    def _build(self, path="0"):
        d = super()._build(path)
        if self._nav_path and isinstance(self._nav_path, NavigationPath):
            nav = self._nav_path
            nav_snapshot, route_ids, revision = nav._snapshot()

            def _nav_pop(value=None, _revision=revision):
                if isinstance(value, dict):
                    remaining = value.get('remaining_route_ids')
                    base = value.get('base_route_ids')
                    event_revision = value.get('path_revision', _revision)
                    if isinstance(remaining, list):
                        nav._apply_native_pop(event_revision, remaining, base)
                        return
                # Backward compatibility with hosts that only send a count.
                try:
                    count = max(1, int(value)) if value is not None else 1
                except (TypeError, ValueError):
                    count = 1
                nav.pop(count=count)

            d['props']['on_pop_id'] = _register_callback(
                _nav_pop, key=f"{path}.nav_pop")
            destinations = []
            for i, (route_id, item) in enumerate(zip(route_ids, nav_snapshot)):
                view = None
                if isinstance(item, View):
                    view = item
                elif isinstance(item, dict) and 'tag' in item:
                    tag = item['tag']
                    data = item.get('data')
                    builder = self._destinations.get(tag)
                    if builder is None:
                        builder = self._destinations.get(str(tag))
                    if builder:
                        view = _call_navigation_destination_builder(builder, data)
                elif isinstance(item, (str, int)) and not isinstance(item, bool):
                    builder = self._destinations.get(item)
                    if builder is None:
                        builder = self._destinations.get(str(item))
                    if builder:
                        view = _call_navigation_destination_builder(builder, item)

                if not isinstance(view, View):
                    _diagnostics.record(
                        "navigation.destination_unresolved",
                        route_id=route_id,
                        item_type=type(item).__name__,
                        path=path,
                    )
                    if _diagnostics.strict_enabled():
                        raise ValueError(
                            "NavigationPath item has no View destination: "
                            f"{item!r}"
                        )
                    view = ContentUnavailableView(
                        title="Navigation Destination Unavailable",
                        system_image="exclamationmark.triangle",
                        description=(
                            "Add a matching destination builder for this route."
                        ),
                    )
                destinations.append(view._build(f"{path}.dest.{route_id}"))
            d['props']['destinations'] = destinations
            # Re-read the authoritative snapshot after super()._build(): the
            # builder above must stay aligned with the props captured for this
            # exact render transaction.
            d['props']['path_count'] = len(route_ids)
            d['props']['path_ids'] = route_ids
            d['props']['path_revision'] = revision
        return d


class NavigationLink(View):
    _type = 'navigation_link'

    def __init__(self, title=None, destination=None, label=None):
        super().__init__()
        if isinstance(label, str):
            self._title = label
            self._label = None
        else:
            self._title = title
            self._label = label
        self._destination = destination

    def _props(self):
        p = {}
        if self._title:
            p['title'] = self._title
        return p

    def _children(self):
        if self._label:
            return [self._label] if isinstance(self._label, View) else self._label
        return None

    def _build(self, path="0"):
        d = super()._build(path)
        if self._destination:
            d['props']['destination'] = self._destination._build(f"{path}.dest")
        return d


class TabView(View):
    _type = 'tab_view'

    def __init__(self, tabs=None, selection=None, on_change=None, onChange=None):
        dep = _deprecate_camel('TabView', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        raw = snapshot_iterable(
            tabs or [], owner="TabView", field="tabs", max_items=64
        )
        converted = []
        for i, tab in enumerate(raw):
            if isinstance(tab, Tab):
                if tab._tag is None:
                    tab._tag = i
                if tab._identity_key() is None:
                    tab._implicit_key = f"tab:{tab._tag}"
                converted.append(tab)
            elif isinstance(tab, (tuple, list)) and len(tab) >= 2:
                title = tab[0]
                icon = tab[1] if len(tab) > 1 else None
                content = tab[2] if len(tab) > 2 else None
                t = Tab(title=title, system_image=icon, content=content, tag=i)
                converted.append(t)
            elif isinstance(tab, View):
                converted.append(Tab(content=tab, tag=i, key=f"compat:{i}"))
            else:
                raise TypeError(
                    f"TabView.tabs[{i}] must be a Tab, View, or legacy tab tuple"
                )
        tags = []
        for index, tab in enumerate(converted):
            if not isinstance(tab, Tab):
                continue
            if isinstance(tab._tag, bool) or not isinstance(tab._tag, (int, str)):
                raise TypeError(
                    f"TabView.tabs[{index}].tag must be a string or integer"
                )
            tags.append(tab._tag)
        if len(tags) != len(set(tags)):
            raise ValueError("TabView tab tags must be unique")
        self._tabs = converted
        self._tab_tags = tuple(tags)
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._on_change = resolved_on_change
        self._binding = binding

    def _props(self):
        p = {}
        if self._selection is not None:
            selected = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            selection_matches = (
                not isinstance(selected, bool)
                and isinstance(selected, (int, str))
                and any(
                    type(selected) is type(tag) and selected == tag
                    for tag in self._tab_tags
                )
            )
            if not selection_matches:
                _diagnostics.record_fallback(
                    "tab.selection_not_found",
                    selection=selected,
                    available_tags=self._tab_tags,
                )
                if _diagnostics.strict_enabled():
                    raise ValueError(
                        f"TabView selection {selected!r} does not match a tab tag"
                    )
                selected = self._tab_tags[0] if self._tab_tags else None
            if selected is not None:
                p['selection'] = selected
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='tab_change')
        return _attach_binding_metadata(p, self._binding)

    def _children(self):
        return self._tabs


class Tab(View):
    _type = 'tab'

    def __init__(self, title='', system_image=None, image=None,
                 content=None, badge=None, tag=None, systemImage=None, role=None,
                 key=None):
        dep = _deprecate_camel('Tab', dict(systemImage=systemImage),
                               {'systemImage': 'system_image'})
        super().__init__()
        self._title = title
        self._system_image = system_image or dep.get('system_image')
        self._image = image
        self._content = content
        self._badge_val = badge
        self._tag = tag
        self._role = role
        if key is not None:
            self._explicit_key = str(key)
        elif tag is not None:
            self._implicit_key = f"tab:{tag}"

    def _props(self):
        p = {'title': self._title}
        if self._system_image:
            p['system_image'] = self._system_image
        if self._image:
            p['image'] = self._image
        if self._badge_val is not None:
            p['badge'] = self._badge_val
        if self._tag is not None:
            p['tag'] = self._tag
        if self._role:
            p['role'] = self._role
        return p

    def _children(self):
        if self._content:
            return [self._content] if isinstance(self._content, View) else self._content
        return []

    def badge(self, count):
        self._badge_val = count
        return self


# ==================== Data Display ====================

class List(View):
    _type = 'list'

    def __init__(self, content=None, selection=None, on_change=None,
                 edit_mode=None, onChange=None, editMode=None):
        dep = _deprecate_camel('List', dict(onChange=onChange, editMode=editMode), {
            'onChange': 'on_change',
            'editMode': 'edit_mode',
        })
        super().__init__()
        self._content = content or []
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._on_change = resolved_on_change
        self._binding = binding
        self._edit_mode = normalize_edit_mode(
            edit_mode if edit_mode is not None else dep.get('edit_mode'),
            owner="List",
        )

    def _props(self):
        p = {}
        selection = self._selection
        if selection is not None:
            selection = evaluate_view_slot(
                selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            if not isinstance(selection, str):
                selection = normalize_sequence(
                    selection,
                    owner="List",
                    field="selection",
                    optional=False,
                    allow_scalar=True,
                    allow_set=True,
                    max_items=10_000,
                )
            p['selection'] = selection
            p['selection_mode'] = (
                'multiple' if isinstance(selection, list) else 'single'
            )
        if self._on_change:
            p['on_change_id'] = _register_callback(
                self._on_change,
                suffix='list_selection',
            )
        if self._edit_mode is not None:
            p['edit_mode'] = self._edit_mode
        return _attach_binding_metadata(p, self._binding)

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        return self._content

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class ForEach(View):
    """Iterate data and build a view for each item.

    Args:
        data: Iterable of items.
        row_builder: Function that takes an item and returns a View.
        key: Optional function that returns a stable key for each item.
    """
    _type = 'for_each'

    def __init__(self, data, row_builder=None, key=None, rowBuilder=None,
                 content=None, edit_actions=None, on_move=None,
                 on_delete=None, editActions=None, onMove=None,
                 onDelete=None):
        dep = _deprecate_camel('ForEach', dict(
            editActions=editActions,
            onMove=onMove,
            onDelete=onDelete,
        ), {
            'editActions': 'edit_actions',
            'onMove': 'on_move',
            'onDelete': 'on_delete',
        })
        super().__init__()
        self._data = snapshot_iterable(
            data,
            owner="ForEach",
            field="data",
            max_items=10_000,
            allow_mapping=True,
        )
        self._row_builder = row_builder or rowBuilder or content
        if self._row_builder is not None and not callable(self._row_builder):
            raise TypeError("ForEach row_builder/content must be callable")
        self._key_func = key
        raw_actions = (
            edit_actions if edit_actions is not None
            else dep.get('edit_actions')
        )
        self._on_move = normalize_callback(
            _first_not_none(on_move, dep.get('on_move')),
            owner="ForEach",
            field="on_move",
        )
        self._on_delete = normalize_callback(
            _first_not_none(on_delete, dep.get('on_delete')),
            owner="ForEach",
            field="on_delete",
        )
        self._edit_actions = normalize_edit_actions(raw_actions, owner="ForEach")
        if self._on_move is not None and "move" not in self._edit_actions:
            self._edit_actions.append("move")
        if self._on_delete is not None and "delete" not in self._edit_actions:
            self._edit_actions.append("delete")
        self._edit_actions.sort()

    def _props(self):
        p = {}
        if self._edit_actions:
            p['edit_actions'] = self._edit_actions
        if self._on_move is not None:
            p['on_move_id'] = _register_callback(self._on_move, suffix='move')
        if self._on_delete is not None:
            p['on_delete_id'] = _register_callback(
                self._on_delete, suffix='delete'
            )
        return p

    def _resolve_key(self, item):
        return resolve_collection_identity(item, self._key_func)

    def _children(self):
        if self._row_builder is None:
            return []
        results = []
        seen = set()
        for index, item in enumerate(self._data):
            view = self._row_builder(item)
            if not isinstance(view, View):
                _diagnostics.record(
                    "collection.row_builder_invalid",
                    owner="ForEach",
                    index=index,
                    value_type=type(view).__name__,
                )
                raise TypeError(
                    f"ForEach row_builder must return View at index {index}, "
                    f"not {type(view).__name__}"
                )
            raw_key, source = self._resolve_key(item)
            stable_key = validate_identity(
                raw_key,
                owner="ForEach",
                index=index,
                seen=seen,
                source=source,
            )
            if stable_key is None:
                stable_key = f"compat-index:{index}"
            view._explicit_key = stable_key
            results.append(view)
        return results


class Form(View):
    _type = 'form'

    def __init__(self, content=None):
        super().__init__()
        self._content = content or []

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        return self._content

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class Section(View):
    _type = 'section'

    def __init__(self, content=None, header=None, footer=None, children=None,
                 key=None):
        super().__init__()
        if key is not None:
            self._explicit_key = str(key)
        if isinstance(content, str) and self._is_child_content(header):
            self._content = header
            self._header = content
        elif isinstance(content, str) and header is None and children is not None:
            self._content = children
            self._header = content
        else:
            self._content = content if content is not None else (children or [])
            self._header = header
        self._footer = footer

    @staticmethod
    def _is_child_content(value):
        return isinstance(value, (list, tuple, View))

    def _props(self):
        p = {}
        if self._header and not isinstance(self._header, View):
            p['header'] = self._header
        if self._footer and not isinstance(self._footer, View):
            p['footer'] = self._footer
        return p

    def _build(self, path="0"):
        d = super()._build(path)
        props = d.setdefault('props', {})
        if isinstance(self._header, View):
            props['header_view'] = self._header._build(f"{path}.header")
        if isinstance(self._footer, View):
            props['footer_view'] = self._footer._build(f"{path}.footer")
        return d

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        if self._content is None:
            return []
        if isinstance(self._content, (list, tuple)):
            return self._content
        return [self._content]

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class GroupBox(View):
    _type = 'group_box'

    def __init__(self, label=None, content=None, children=None):
        super().__init__()
        self._label_text = label
        self._content = content or children or []

    def _props(self):
        p = {}
        if self._label_text:
            p['label'] = self._label_text
        return p

    def _children(self):
        if self._ctx_children is not None:
            return self._ctx_children
        return self._content if isinstance(self._content, list) else [self._content]

    def __enter__(self):
        return _ContainerContext(self).__enter__()

    def __exit__(self, *exc):
        return _ContainerContext._get_stack()[-1].__exit__(*exc)


class DisclosureGroup(View):
    _type = 'disclosure_group'

    def __init__(self, label='', is_expanded=None, content=None, isExpanded=None,
                 children=None, on_change=None, onChange=None):
        dep = _deprecate_camel('DisclosureGroup', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._label_text = label
        exp = isExpanded if isExpanded is not None else is_expanded
        exp = exp if exp is not None else False
        exp, resolved_on_change, binding = _controlled_value(
            exp,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._is_expanded = exp
        self._content = content or children or []
        self._on_change = resolved_on_change
        self._binding = binding

    def _props(self):
        expanded = evaluate_view_slot(
            self._is_expanded,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="is_expanded",
        )
        p = {'label': self._label_text, 'is_expanded': normalize_bool(
            expanded,
            owner="DisclosureGroup",
            field="is_expanded",
            default=False,
        )}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)

    def _children(self):
        return self._content if isinstance(self._content, list) else [self._content]


class ProgressView(View):
    _type = 'progress_view'
    value = Prop(0x0500, val_type='double', attr='_value')

    def __init__(self, label=None, value=None, total=1.0):
        super().__init__()
        self._label = label
        self._value = value
        self._total = total
        self._aurora_handle = 0

    def _props(self):
        p = {'total': self._total}
        if self._label:
            p['label'] = self._label
        if self._value is not None:
            p['value'] = evaluate_view_slot(
                self._value,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="value",
            )
        return p

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_value(self, value):
        """Update progress value via Aurora binary fast-path."""
        self._value = float(value) if value is not None else None
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle and value is not None:
            ok = am.set_double(self._aurora_handle,
                               am.PROP_PROGRESS_VALUE, float(value))
            if ok:
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "ProgressView.aurora_set_value")


class Link(View):
    _type = 'link'

    def __init__(self, title='', url=''):
        super().__init__()
        self._title = title
        self._url = url

    def _props(self):
        _require_miniapp_capability('external_navigation', 'open external link')
        return {'title': self._title, 'url': self._url}


# ==================== New Components ====================

class AsyncImage(View):
    """Load and display an image from a network URL or local file path.

    Supports phase handling::

        AsyncImage(
            url='https://example.com/photo.jpg',
            placeholder=ProgressView(),
            error_view=Image(system_name='exclamationmark.triangle'),
            content_mode='fit',  # 'fit' or 'fill'
            on_success=lambda: print('loaded'),
            on_failure=lambda: print('failed'),
        )
    """
    _type = 'async_image'

    def __init__(self, url='', placeholder=None, error_view=None,
                 content_mode='fit', on_success=None, on_failure=None, *,
                 source=None, cache_key=None, cache_version=None,
                 cache_policy=None, reload_token=None, request_headers=None,
                 target_size=None, on_progress=None, on_error_detail=None,
                 on_result=None, budget=None):
        super().__init__()
        for name, callback in (
            ('on_progress', on_progress),
            ('on_error_detail', on_error_detail),
            ('on_result', on_result),
        ):
            if callback is not None and not callable(callback):
                raise TypeError(f"AsyncImage {name} must be callable or None")
        self._url = url
        self._source = source
        self._placeholder = placeholder
        self._error_view = error_view
        self._content_mode = content_mode
        self._on_success = on_success
        self._on_failure = on_failure
        self._cache_key = self._cache_identity(cache_key, 'cache_key', 512)
        self._cache_version = self._cache_identity(
            cache_version, 'cache_version', 256
        )
        self._cache_policy = CachePolicy.from_value(cache_policy)
        self._reload_token = self._cache_identity(
            reload_token, 'reload_token', 256, stringify=True
        )
        self._request_headers = self._validated_request_headers(request_headers)
        self._target_size = self._validated_target_size(target_size)
        self._on_progress = on_progress
        self._on_error_detail = on_error_detail
        self._on_result = on_result
        self._budget = ResourceBudget.from_value(budget)

    @staticmethod
    def _cache_identity(value, name, maximum, *, stringify=False):
        if value is None:
            return None
        if stringify:
            value = str(value)
        if not isinstance(value, str):
            raise TypeError(f"AsyncImage {name} must be a string or None")
        if not value or value != value.strip() or '\x00' in value:
            raise ValueError(
                f"AsyncImage {name} must be a non-empty trimmed string"
            )
        if len(value.encode('utf-8')) > maximum:
            raise ValueError(f"AsyncImage {name} is too large")
        return value

    @staticmethod
    def _validated_request_headers(headers):
        if headers is None:
            return None
        # Reuse MediaSource's strict header normalizer rather than maintaining
        # a second security-sensitive codec for this convenience parameter.
        probe = MediaSource.remote('https://appui.invalid/', headers=headers)
        return dict(probe.headers)

    @staticmethod
    def _validated_target_size(value):
        if value is None:
            return None
        if (isinstance(value, (str, bytes, bytearray))
                or not hasattr(value, '__iter__')):
            raise TypeError("AsyncImage target_size must be a (width, height) pair")
        values = list(value)
        if len(values) != 2:
            raise ValueError("AsyncImage target_size must contain width and height")
        try:
            width, height = (float(values[0]), float(values[1]))
        except (TypeError, ValueError, OverflowError) as exc:
            raise TypeError("AsyncImage target_size values must be numbers") from exc
        if (not _math.isfinite(width) or not _math.isfinite(height)
                or width <= 0 or height <= 0
                or width > 8192 or height > 8192
                or width * height > 40_000_000):
            raise ValueError(
                "AsyncImage target_size must be positive, at most 8192 per "
                "dimension, and at most 40 million pixels"
            )
        return {'width': width, 'height': height}

    def _source_with_request_headers(self, raw_source):
        if not self._request_headers:
            return raw_source
        if isinstance(raw_source, MediaSource):
            if raw_source.kind != 'remote':
                raise ValueError(
                    "AsyncImage request_headers require a remote MediaSource"
                )
            existing = dict(raw_source.headers)
            existing_names = {name.lower() for name in existing}
            overlap = existing_names & {
                name.lower() for name in self._request_headers
            }
            if overlap:
                raise ValueError(
                    "AsyncImage request_headers duplicate MediaSource headers: "
                    + ', '.join(sorted(overlap))
                )
            existing.update(self._request_headers)
            return MediaSource.remote(raw_source.value, headers=existing)
        return MediaSource.remote(raw_source, headers=self._request_headers)

    def _props(self):
        raw_source = self._source if self._source is not None else self._url
        if self._request_headers:
            raw_source = self._source_with_request_headers(raw_source)
        source, source_payload = _media_source_wire_values(
            raw_source,
            'load AsyncImage',
            relative_is_file=True,
            asset_names_allowed=True,
        ) if raw_source else ('', None)
        p = {'url': source, 'content_mode': self._content_mode}
        if source_payload is not None:
            p['source'] = source_payload
        if self._cache_key is not None:
            p['cache_key'] = self._cache_key
        if self._cache_version is not None:
            p['cache_version'] = self._cache_version
        p['cache_policy'] = self._cache_policy.to_dict()
        if self._reload_token is not None:
            p['reload_token'] = self._reload_token
        if self._request_headers is not None:
            p['request_headers'] = dict(self._request_headers)
        if self._target_size is not None:
            p['target_size'] = dict(self._target_size)
        p['resource_budget'] = self._budget.to_dict()
        if self._on_success:
            p['on_success_id'] = _register_callback(
                self._on_success,
                suffix='async_image_success',
            )
        if self._on_failure:
            p['on_failure_id'] = _register_callback(
                self._on_failure,
                suffix='async_image_failure',
            )
        if self._on_progress:
            p['on_progress_id'] = _register_callback(
                self._on_progress,
                suffix='async_image_progress',
            )
        if self._on_error_detail:
            callback = self._on_error_detail
            p['on_error_detail_id'] = _register_callback(
                lambda payload, callback=callback: callback(
                    AppUIError.from_payload(payload)
                ),
                suffix='async_image_error_detail',
            )
        if self._on_result:
            callback = self._on_result
            p['on_result_id'] = _register_callback(
                lambda payload, callback=callback: callback(
                    OperationResult.from_payload(payload)
                ),
                suffix='async_image_result',
            )
        return p

    def _children(self):
        children = []
        if self._placeholder and isinstance(self._placeholder, View):
            children.append(self._placeholder)
        if self._error_view and isinstance(self._error_view, View):
            children.append(self._error_view)
        return children or None


class MapView(View):
    """Native MapKit view with camera, selection, controls, and overlays.

    The original coordinate/marker call shape is preserved.  ``region`` and
    ``selection`` accept first-class :class:`Binding` values, so system map
    gestures and marker taps can update Python state without polling.
    """
    _type = 'map_view'

    def __init__(self, latitude=37.7749, longitude=-122.4194,
                 span=0.05, markers=None, map_style='automatic',
                 mapStyle=None, *, region=None, on_region_change=None,
                 selection=None, on_selection_change=None,
                 on_marker_tap=None, overlays=None,
                 shows_user_location=False, controls=None,
                 interaction_modes='all', camera_frequency='on_end',
                 shows_traffic=False, elevation='automatic'):
        super().__init__()
        region, resolved_region_change, region_binding = _controlled_value(
            region,
            on_region_change,
        )
        selection, resolved_selection_change, selection_binding = _controlled_value(
            selection,
            on_selection_change,
        )
        style = str(mapStyle or map_style).strip().lower()
        if style not in ('automatic', 'standard', 'satellite', 'imagery', 'hybrid'):
            raise ValueError(
                "MapView map_style must be automatic, standard, satellite, imagery, or hybrid"
            )
        frequency = str(camera_frequency).strip().lower().replace('-', '_')
        if frequency not in ('on_end', 'continuous'):
            raise ValueError("MapView camera_frequency must be on_end or continuous")
        elevation = str(elevation).strip().lower()
        if elevation not in ('automatic', 'flat', 'realistic'):
            raise ValueError("MapView elevation must be automatic, flat, or realistic")
        modes = self._normalize_interaction_modes(interaction_modes)
        if controls is None:
            controls = []
        elif isinstance(controls, str):
            controls = [controls]
        else:
            controls = list(controls)
        controls = [str(value).strip().lower() for value in controls]
        valid_controls = {'compass', 'scale', 'user_location', 'pitch'}
        unknown_controls = set(controls) - valid_controls
        if unknown_controls:
            raise ValueError(
                "Unknown MapView controls: " + ", ".join(sorted(unknown_controls))
            )

        self._lat = latitude
        self._lon = longitude
        self._span = span
        self._markers = normalize_sequence(
            [] if markers is None else markers,
            owner="MapView",
            field="markers",
            optional=False,
            max_items=2000,
        )
        self._map_style = style
        self._region = region
        self._region_binding = region_binding
        self._on_region_change = resolved_region_change
        self._selection = selection
        self._selection_binding = selection_binding
        self._on_selection_change = resolved_selection_change
        self._on_marker_tap = on_marker_tap
        self._overlays = normalize_sequence(
            [] if overlays is None else overlays,
            owner="MapView",
            field="overlays",
            optional=False,
            max_items=512,
        )
        self._shows_user_location = normalize_bool(
            shows_user_location,
            owner="MapView",
            field="shows_user_location",
            default=False,
        )
        self._controls = controls
        self._interaction_modes = modes
        self._camera_frequency = frequency
        self._shows_traffic = normalize_bool(
            shows_traffic,
            owner="MapView",
            field="shows_traffic",
            default=False,
        )
        self._elevation = elevation
        self._aurora_handle = 0

    @staticmethod
    def _normalize_interaction_modes(value):
        if value in (None, False, '', 'none'):
            return []
        if value is True or str(value).strip().lower() == 'all':
            return ['pan', 'zoom']
        if isinstance(value, str):
            raw = value.replace(',', ' ').split()
        else:
            raw = list(value)
        modes = []
        for item in raw:
            mode = str(item).strip().lower()
            if mode not in ('pan', 'zoom'):
                raise ValueError("MapView interaction_modes supports pan and zoom")
            if mode not in modes:
                modes.append(mode)
        return modes

    @staticmethod
    def _normalize_marker(marker, index):
        if not isinstance(marker, dict):
            raise TypeError("MapView markers must be dictionaries")
        result = {
            'id': str(marker.get('id', marker.get('key', 'marker-%d' % index))),
            'latitude': float(marker.get('latitude', 0)),
            'longitude': float(marker.get('longitude', 0)),
            'title': str(marker.get('title', '')),
        }
        for source, target in (
            ('subtitle', 'subtitle'),
            ('system_image', 'system_image'),
            ('systemImage', 'system_image'),
        ):
            if marker.get(source) is not None:
                result[target] = str(marker[source])
        if marker.get('tint') is not None:
            result['tint'] = _color_str(marker['tint'])
        return result

    @staticmethod
    def _normalize_overlay(overlay, index):
        if not isinstance(overlay, dict):
            raise TypeError("MapView overlays must be dictionaries")
        kind = str(overlay.get('type', '')).strip().lower()
        if kind not in ('polyline', 'polygon', 'circle'):
            raise ValueError(
                "MapView overlay type must be polyline, polygon, or circle"
            )
        result = {
            'id': str(overlay.get('id', 'overlay-%d' % index)),
            'type': kind,
            'stroke_color': _color_str(overlay.get('stroke_color', 'blue')),
            'line_width': float(overlay.get('line_width', 3)),
        }
        if result['line_width'] <= 0:
            raise ValueError("MapView overlay line_width must be greater than zero")
        if kind in ('polyline', 'polygon'):
            coordinates = normalize_sequence(
                overlay.get('coordinates'),
                owner="MapView.overlay",
                field="coordinates",
                optional=False,
                max_items=10_000,
            )
            if len(coordinates) < (3 if kind == 'polygon' else 2):
                raise ValueError(
                    "%s overlay requires at least %d coordinates"
                    % (kind, 3 if kind == 'polygon' else 2)
                )
            normalized_coordinates = []
            for point in coordinates:
                if isinstance(point, dict):
                    normalized_coordinates.append({
                        'latitude': float(point.get('latitude', 0)),
                        'longitude': float(point.get('longitude', 0)),
                    })
                else:
                    point = normalize_sequence(
                        point,
                        owner="MapView.overlay",
                        field="coordinate",
                        optional=False,
                        max_items=2,
                    )
                    if len(point) != 2:
                        raise TypeError(
                            "MapView overlay coordinates must be dictionaries "
                            "or [latitude, longitude] pairs"
                        )
                    normalized_coordinates.append({
                        'latitude': float(point[0]),
                        'longitude': float(point[1]),
                    })
            result['coordinates'] = normalized_coordinates
            if kind == 'polygon':
                result['fill_color'] = _color_str(
                    overlay.get('fill_color', 'clear')
                )
        else:
            result['latitude'] = float(overlay.get('latitude', 0))
            result['longitude'] = float(overlay.get('longitude', 0))
            result['radius'] = float(overlay.get('radius', 100))
            if result['radius'] <= 0:
                raise ValueError("MapView circle radius must be greater than zero")
            result['fill_color'] = _color_str(
                overlay.get('fill_color', 'clear')
            )
        return result

    def _props(self):
        region = self._region
        if region is not None:
            region = evaluate_view_slot(
                region,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name='region',
            )
            if not isinstance(region, dict):
                raise TypeError("MapView region Binding must contain a dictionary")
            latitude = float(region.get('latitude', self._lat))
            longitude = float(region.get('longitude', self._lon))
            span = float(region.get('span', region.get('latitude_delta', self._span)))
            longitude_span = float(
                region.get(
                    'longitude_span',
                    region.get('longitude_delta', span),
                )
            )
        else:
            latitude = float(self._lat)
            longitude = float(self._lon)
            span = float(self._span)
            longitude_span = span
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise ValueError("MapView coordinates are outside the valid latitude/longitude range")
        if span <= 0 or longitude_span <= 0:
            raise ValueError("MapView span values must be greater than zero")
        if self._shows_user_location or 'user_location' in self._controls:
            _require_miniapp_capability('location', 'show the user location on a map')

        p = {
            'latitude': latitude,
            'longitude': longitude,
            'span': span,
            'longitude_span': longitude_span,
            'interaction_modes': self._interaction_modes,
            'camera_frequency': self._camera_frequency,
            'shows_user_location': self._shows_user_location,
            'shows_traffic': self._shows_traffic,
            'elevation': self._elevation,
        }
        if self._map_style != 'automatic':
            p['map_style'] = self._map_style
        if self._markers:
            p['markers'] = [
                self._normalize_marker(marker, index)
                for index, marker in enumerate(self._markers)
            ]
        if self._overlays:
            p['overlays'] = [
                self._normalize_overlay(overlay, index)
                for index, overlay in enumerate(self._overlays)
            ]
        if self._controls:
            p['controls'] = self._controls
        if self._selection is not None:
            p['selection'] = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name='selection',
            )
        if self._on_region_change:
            p['on_region_change_id'] = _register_callback(
                self._on_region_change,
                suffix='map_region',
            )
        if self._on_selection_change:
            p['on_selection_change_id'] = _register_callback(
                self._on_selection_change,
                suffix='map_selection',
            )
        if self._on_marker_tap:
            p['on_marker_tap_id'] = _register_callback(
                self._on_marker_tap,
                suffix='map_marker',
            )
        if self._region_binding is not None:
            p['region_binding_id'] = self._region_binding['binding_id']
            p['region_binding_field'] = self._region_binding['binding_field']
            p['region_binding_revision'] = self._region_binding[
                'binding_revision'
            ]
        if self._selection_binding is not None:
            p['selection_binding_id'] = self._selection_binding['binding_id']
            p['selection_binding_field'] = self._selection_binding['binding_field']
            p['selection_binding_revision'] = self._selection_binding[
                'binding_revision'
            ]
        return p

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_center(self, latitude, longitude):
        """Update map center via Aurora binary fast-path."""
        self._lat = float(latitude)
        self._lon = float(longitude)
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            if am.set_latlon(self._aurora_handle, self._lat, self._lon):
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "MapView.aurora_set_center")

    def aurora_set_span(self, span):
        """Update map span via Aurora binary fast-path."""
        self._span = float(span)
        am = _get_aurora()
        if am and am.is_active() and self._aurora_handle:
            if am.set_double(self._aurora_handle, am.PROP_MAP_SPAN, self._span):
                return
            _aurora_fallback_rebuild()
            return
        _schedule_view_rebuild(self, "MapView.aurora_set_span")


class Gauge(View):
    """Display a gauge indicator."""
    _type = 'gauge'

    def __init__(self, value=0.0, min_value=0.0, max_value=1.0, label='',
                 minValue=None, maxValue=None):
        super().__init__()
        self._value = value
        minimum = minValue if minValue is not None else min_value
        maximum = maxValue if maxValue is not None else max_value
        self._min, self._max, _ = _validated_numeric_range(
            'Gauge', minimum, maximum,
        )
        self._label = label

    def _props(self):
        return {'value': self._value, 'min': self._min,
                'max': self._max, 'label': self._label}


class ShareLink(View):
    """Present the system share sheet."""
    _type = 'share_link'

    def __init__(self, item='', subject=None, message=None, *, items=None,
                 label=None):
        super().__init__()
        self._item = item
        self._items = items
        self._subject = subject
        self._message = message
        self._label = label

    def _props(self):
        _require_miniapp_capability(
            'external_navigation',
            'present share sheet',
        )
        if self._items is None:
            raw_items = [self._item]
            infer_legacy_file = True
        else:
            if isinstance(self._items, (str, bytes, bytearray)):
                raise TypeError("ShareLink items must be a sequence of ShareItem values")
            raw_items = list(self._items)
            infer_legacy_file = False
        payloads = []
        legacy_values = []
        for value in raw_items:
            if isinstance(value, ShareItem):
                share_item = value
            elif isinstance(value, FileResource):
                share_item = ShareItem.file(value)
            else:
                raw_value = str(value or '')
                is_legacy_file = infer_legacy_file and (
                    raw_value.startswith('/')
                    or raw_value.lower().startswith('file://')
                )
                if is_legacy_file:
                    from urllib.parse import unquote, urlparse
                    parsed = urlparse(raw_value)
                    if parsed.scheme.lower() == 'file':
                        if parsed.hostname not in (None, '', 'localhost'):
                            raise ValueError("ShareLink file URLs cannot name a remote host")
                        path = unquote(parsed.path)
                    else:
                        path = raw_value
                    share_item = ShareItem.file(FileResource(path))
                else:
                    share_item = ShareItem.text(raw_value)
            payload = _resource_share_item_payload(
                share_item,
                operation='share AppUI item',
            )
            payloads.append(payload)
            if payload['kind'] == 'file':
                from pathlib import Path
                legacy_values.append(Path(payload['file']['path']).as_uri())
            elif payload['kind'] == 'url':
                legacy_values.append(payload['url'])
            else:
                legacy_values.append(payload['value'])
        p = {
            'item': legacy_values[0] if legacy_values else '',
            'share_items': payloads,
        }
        if self._subject:
            p['subject'] = self._subject
        if self._message:
            p['message'] = self._message
        return p

    def _children(self):
        return [self._label] if isinstance(self._label, View) else None


class PhotoPicker(View):
    """Pick images from the photo library.

    Args:
        selection_limit: Max number of images (1 = single, 0 = unlimited).
        filter: 'images', 'videos', or 'all'.
        on_picked: Callback receiving a list of file-path strings for the picked media.
        label: Optional label view shown as the picker button.
    """
    _type = 'photo_picker'

    def __init__(self, selection_limit=1, filter='images', on_picked=None,
                 label=None, selectionLimit=None, onPicked=None, *,
                 on_error=None, onError=None, **kwargs):
        dep = _deprecate_camel('PhotoPicker',
                               dict(selectionLimit=selectionLimit, onPicked=onPicked,
                                    onError=onError),
                               {'selectionLimit': 'selection_limit',
                                'onPicked': 'on_picked', 'onError': 'on_error'})
        super().__init__()
        sl = dep.get('selection_limit')
        self._limit = sl if sl is not None else selection_limit
        self._filter = filter
        self._on_picked = _first_not_none(on_picked, dep.get('on_picked'))
        self._on_error = _first_not_none(on_error, dep.get('on_error'))
        self._label = label
        _reject_unknown_kwargs('PhotoPicker()', kwargs)

    def _props(self):
        _require_miniapp_capability('photos', 'present photo picker')
        p = {'selection_limit': self._limit, 'filter': self._filter}
        if self._on_picked:
            p['on_picked_id'] = _register_callback(self._on_picked, suffix='pick')
        if self._on_error:
            p['on_error_id'] = _register_callback(
                self._on_error,
                suffix='photo_pick_error',
            )
        return p

    def _children(self):
        if self._label and isinstance(self._label, View):
            return [self._label]
        return []


class CameraPicker(View):
    """Capture a photo or video using the device camera.

    Args:
        source: 'camera' (default) or 'front'.
        media_type: 'photo' (default) or 'video'.
        on_captured: Callback receiving the file-path string of the captured media.
        label: Optional label view shown as the capture button.
    """
    _type = 'camera_picker'

    def __init__(self, source='camera', media_type='photo', on_captured=None,
                 label=None, mediaType=None, onCaptured=None, *,
                 on_cancel=None, on_error=None, quality=0.9,
                 allows_editing=False, video_quality='high',
                 maximum_duration=None, **kwargs):
        dep = _deprecate_camel('CameraPicker',
                               dict(mediaType=mediaType, onCaptured=onCaptured),
                               {'mediaType': 'media_type', 'onCaptured': 'on_captured'})
        super().__init__()
        source = str(source).strip().lower()
        if source not in ('camera', 'rear', 'back', 'front'):
            raise ValueError("CameraPicker source must be camera, rear, back, or front")
        resolved_media_type = str(dep.get('media_type') or media_type).strip().lower()
        if resolved_media_type not in ('photo', 'video'):
            raise ValueError("CameraPicker media_type must be photo or video")
        quality = float(quality)
        if not 0.0 < quality <= 1.0:
            raise ValueError("CameraPicker quality must be greater than 0 and at most 1")
        video_quality = str(video_quality).strip().lower()
        if video_quality not in ('low', 'medium', 'high', 'vga640x480', 'hd1280x720'):
            raise ValueError(
                "CameraPicker video_quality must be low, medium, high, vga640x480, or hd1280x720"
            )
        if maximum_duration is not None and float(maximum_duration) <= 0:
            raise ValueError("CameraPicker maximum_duration must be greater than zero")
        self._source = source
        self._media_type = resolved_media_type
        self._on_captured = _first_not_none(on_captured, dep.get('on_captured'))
        self._on_cancel = on_cancel
        self._on_error = on_error
        self._quality = quality
        self._allows_editing = normalize_bool(
            allows_editing,
            owner="CameraPicker",
            field="allows_editing",
            default=False,
        )
        self._video_quality = video_quality
        self._maximum_duration = maximum_duration
        self._label = label
        _reject_unknown_kwargs('CameraPicker()', kwargs)

    def _props(self):
        _require_miniapp_capability('camera', 'present camera picker')
        if str(self._media_type).lower() == 'video':
            _require_miniapp_capability('microphone', 'record camera audio')
        p = {
            'source': self._source,
            'media_type': self._media_type,
            'quality': self._quality,
            'allows_editing': self._allows_editing,
            'video_quality': self._video_quality,
        }
        if self._maximum_duration is not None:
            p['maximum_duration'] = float(self._maximum_duration)
        if self._on_captured:
            p['on_captured_id'] = _register_callback(self._on_captured, suffix='cam')
        if self._on_cancel:
            p['on_cancel_id'] = _register_callback(
                self._on_cancel,
                suffix='camera_cancel',
            )
        if self._on_error:
            p['on_error_id'] = _register_callback(
                self._on_error,
                suffix='camera_error',
            )
        return p

    def _children(self):
        if self._label and isinstance(self._label, View):
            return [self._label]
        return []


class FileImporter(View):
    """Import files from the system document picker.

    Args:
        allowed_types: Optional list of type names, filename extensions, or MIME types.
        allows_multiple: Whether the picker allows more than one file.
        copy: Copy selected files into the app sandbox before returning paths.
        on_picked: Callback receiving a list of file-path strings for the imported files.
        label: Optional label view shown as the importer button.
    """
    _type = 'file_importer'

    def __init__(self, allowed_types=None, allows_multiple=False, copy=True,
                 on_picked=None, label=None, allowedTypes=None,
                 allowsMultiple=None, onPicked=None, *, on_error=None, **kwargs):
        dep = _deprecate_camel(
            'FileImporter',
            dict(allowedTypes=allowedTypes,
                 allowsMultiple=allowsMultiple,
                 onPicked=onPicked),
            {'allowedTypes': 'allowed_types',
             'allowsMultiple': 'allows_multiple',
             'onPicked': 'on_picked'})
        super().__init__()
        types = dep.get('allowed_types')
        if types is None:
            types = allowed_types
        if types is None:
            self._allowed_types = []
        elif isinstance(types, str):
            self._allowed_types = [types]
        else:
            self._allowed_types = list(types)
        multi = dep.get('allows_multiple')
        self._allows_multiple = normalize_bool(
            allows_multiple if multi is None else multi,
            owner="FilePicker",
            field="allows_multiple",
            default=False,
        )
        self._copy = normalize_bool(
            copy, owner="FilePicker", field="copy", default=True
        )
        self._on_picked = _first_not_none(on_picked, dep.get('on_picked'))
        self._on_error = on_error
        self._label = label
        _reject_unknown_kwargs('FileImporter()', kwargs)

    def _props(self):
        _require_miniapp_capability('file_system', 'present file importer')
        p = {
            'allowed_types': self._allowed_types,
            'allows_multiple': self._allows_multiple,
            'copy': self._copy,
        }
        if self._on_picked:
            p['on_picked_id'] = _register_callback(self._on_picked, suffix='file_pick')
        if self._on_error:
            p['on_error_id'] = _register_callback(
                self._on_error,
                suffix='file_import_error',
            )
        return p

    def _children(self):
        if self._label and isinstance(self._label, View):
            return [self._label]
        return []


# ==================== GeometryReader ====================

class GeometryReader(View):
    """Container that reports its layout dimensions via callback.

    The ``on_change`` / ``on_geometry`` callback receives a 'width,height'
    string whenever the container's size changes.  Children fill the
    available space.

    Usage::

        GeometryReader(
            content=VStack([Text(f"Width: {state.w}")]),
            on_change=lambda v: state.batch_update(
                w=float(v.split(',')[0]),
                h=float(v.split(',')[1])
            )
        )
    """
    _type = 'geometry_reader'

    def __init__(self, content=None, on_change=None, onChange=None,
                 children=None, on_geometry=None, onGeometry=None):
        dep = _deprecate_camel('GeometryReader',
                               dict(onChange=onChange, onGeometry=onGeometry),
                               {'onChange': 'on_change', 'onGeometry': 'on_geometry'})
        super().__init__()
        self._content = content or children
        raw_cb = _first_not_none(
            on_change,
            dep.get('on_change'),
            on_geometry,
            dep.get('on_geometry'),
        )
        if raw_cb is not None and _takes_two_args(raw_cb):
            self._on_change = lambda v: raw_cb(
                *[float(x) for x in v.split(',')]
            )
        else:
            self._on_change = raw_cb

    def _props(self):
        p = {}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='geo')
        return p

    def _children(self):
        if self._content:
            return [self._content] if isinstance(self._content, View) else self._content
        return []


# ==================== EnvironmentReader ====================

class EnvironmentReader(View):
    """Read native SwiftUI environment values into Python state.

    ``on_change`` receives a dictionary whenever the selected native
    environment values change.  Passing a first-class :class:`Binding` as
    ``values`` writes that dictionary directly into ``State``.  This is a
    transparent semantic container and does not emulate SwiftUI values.
    """
    _type = 'environment_reader'

    _KNOWN_KEYS = frozenset({
        'color_scheme',
        'color_scheme_contrast',
        'display_scale',
        'dynamic_type_size',
        'horizontal_size_class',
        'vertical_size_class',
        'layout_direction',
        'locale',
        'legibility_weight',
        'reduce_motion',
        'reduce_transparency',
        'differentiate_without_color',
        'scene_phase',
    })

    def __init__(self, content=None, values=None, on_change=None, keys=None,
                 onChange=None, children=None):
        dep = _deprecate_camel(
            'EnvironmentReader',
            dict(onChange=onChange),
            {'onChange': 'on_change'},
        )
        super().__init__()
        self._content = content if content is not None else children
        _, resolved_on_change, binding = _controlled_value(
            values,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._on_change = resolved_on_change
        self._binding = binding
        if keys is None:
            self._keys = sorted(self._KNOWN_KEYS)
        else:
            if isinstance(keys, str):
                keys = [keys]
            normalized = [str(key).strip().lower() for key in keys]
            unknown = sorted(set(normalized) - self._KNOWN_KEYS)
            if unknown:
                raise ValueError(
                    'EnvironmentReader received unsupported keys: '
                    + ', '.join(unknown)
                )
            self._keys = list(dict.fromkeys(normalized))

    def _props(self):
        p = {'keys': self._keys}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='env')
        return _attach_binding_metadata(p, self._binding)

    def _children(self):
        if self._content is None:
            return []
        return self._content if isinstance(self._content, list) else [self._content]


# ==================== Canvas ====================

class DrawingContext:
    """Builder for Canvas drawing commands.

    Chainable API for constructing a list of primitives to draw on a
    ``Canvas`` view::

        ctx = appui.DrawingContext()
        ctx.fill_rect(0, 0, 100, 100, color='blue')
        ctx.fill_circle(150, 50, 30, color='red')
        ctx.line(0, 0, 200, 200, color='green', line_width=2)
        ctx.fill_text("Hello!", 10, 120, font_size=20)
        canvas = appui.Canvas(width=300, height=250, context=ctx)
    """

    def __init__(self):
        self.commands = []

    def fill_rect(self, x, y, width, height, color='black'):
        self.commands.append({'op': 'fill_rect', 'x': x, 'y': y,
                              'w': width, 'h': height, 'c': _color_str(color)})
        return self

    def stroke_rect(self, x, y, width, height, color='black', line_width=1, lineWidth=None):
        lw = lineWidth if lineWidth is not None else line_width
        self.commands.append({'op': 'stroke_rect', 'x': x, 'y': y,
                              'w': width, 'h': height,
                              'c': _color_str(color), 'lw': lw})
        return self

    def fill_circle(self, cx, cy, radius, color='black'):
        self.commands.append({'op': 'fill_circle', 'cx': cx, 'cy': cy,
                              'r': radius, 'c': _color_str(color)})
        return self

    def stroke_circle(self, cx, cy, radius, color='black', line_width=1, lineWidth=None):
        lw = lineWidth if lineWidth is not None else line_width
        self.commands.append({'op': 'stroke_circle', 'cx': cx, 'cy': cy,
                              'r': radius, 'c': _color_str(color), 'lw': lw})
        return self

    def fill_ellipse(self, x, y, width, height, color='black'):
        self.commands.append({'op': 'fill_ellipse', 'x': x, 'y': y,
                              'w': width, 'h': height, 'c': _color_str(color)})
        return self

    def stroke_ellipse(self, x, y, width, height, color='black', line_width=1, lineWidth=None):
        lw = lineWidth if lineWidth is not None else line_width
        self.commands.append({'op': 'stroke_ellipse', 'x': x, 'y': y,
                              'w': width, 'h': height,
                              'c': _color_str(color), 'lw': lw})
        return self

    def line(self, x1, y1, x2, y2, color='black', line_width=1, lineWidth=None):
        lw = lineWidth if lineWidth is not None else line_width
        self.commands.append({'op': 'line', 'x1': x1, 'y1': y1,
                              'x2': x2, 'y2': y2,
                              'c': _color_str(color), 'lw': lw})
        return self

    def fill_text(self, text, x, y, color='black', font_size=16, fontSize=None):
        fs = fontSize if fontSize is not None else font_size
        self.commands.append({'op': 'fill_text', 't': text, 'x': x, 'y': y,
                              'c': _color_str(color), 'fs': fs})
        return self

    def fill_path(self, points, color='black', close=True):
        self.commands.append({'op': 'fill_path',
                              'pts': [[p[0], p[1]] for p in points],
                              'c': _color_str(color), 'close': close})
        return self

    def stroke_path(self, points, color='black', line_width=1, close=False, lineWidth=None):
        lw = lineWidth if lineWidth is not None else line_width
        self.commands.append({'op': 'stroke_path',
                              'pts': [[p[0], p[1]] for p in points],
                              'c': _color_str(color), 'lw': lw,
                              'close': close})
        return self

    def arc(self, cx, cy, radius, start_angle=0, end_angle=360, *,
            color='black', line_width=1, fill=False,
            startAngle=None, endAngle=None, lineWidth=None):
        """Draw an arc/sector. Angles are in degrees."""
        sa = startAngle if startAngle is not None else start_angle
        ea = endAngle if endAngle is not None else end_angle
        lw = lineWidth if lineWidth is not None else line_width
        self.commands.append({'op': 'arc', 'cx': cx, 'cy': cy, 'r': radius,
                              'sa': sa, 'ea': ea,
                              'c': _color_str(color), 'lw': lw,
                              'fill': fill})
        return self

    def rounded_rect(self, x, y, width, height, corner_radius=8,
                     color='black', line_width=1, fill=True,
                     cornerRadius=None, lineWidth=None):
        cr = cornerRadius if cornerRadius is not None else corner_radius
        lw = lineWidth if lineWidth is not None else line_width
        self.commands.append({'op': 'rounded_rect', 'x': x, 'y': y,
                              'w': width, 'h': height, 'cr': cr,
                              'c': _color_str(color), 'lw': lw,
                              'fill': fill})
        return self

    def gradient_rect(self, x, y, width, height, colors=None, vertical=True):
        """Fill a rectangle with a linear gradient."""
        cols = [_color_str(c) for c in (colors or ['black', 'white'])]
        self.commands.append({'op': 'gradient_rect', 'x': x, 'y': y,
                              'w': width, 'h': height,
                              'colors': cols, 'vertical': vertical})
        return self


class ChartField:
    """A typed reference to one key in each Chart data row."""

    _VALUE_TYPES = frozenset(("auto", "category", "number", "date"))

    def __init__(self, key, label=None, value_type="auto"):
        key = str(key).strip()
        if not key or "\x00" in key:
            raise ValueError("ChartField key must be a non-empty string")
        value_type = str(value_type).strip().lower()
        if value_type not in self._VALUE_TYPES:
            raise ValueError("ChartField value_type must be auto, category, number, or date")
        self.key = key
        self.label = str(label).strip() if label is not None else key
        self.value_type = value_type

    def _descriptor(self):
        return {
            "source": "field",
            "key": self.key,
            "label": self.label,
            "value_type": self.value_type,
        }


class ChartValue:
    """A constant plottable value used by a Chart mark."""

    def __init__(self, value, label="Value", value_type="auto"):
        if isinstance(value, bool) or not isinstance(
            value, (str, int, float, _date, _datetime)
        ):
            raise TypeError("ChartValue must be a string, number, date, or datetime")
        if isinstance(value, float) and not _math.isfinite(value):
            raise ValueError("ChartValue numbers must be finite")
        if isinstance(value, _datetime):
            # Use an absolute numeric wire value. ISO8601DateFormatter does
            # not accept every valid Python isoformat() variant (notably naive
            # datetimes and six-digit fractional seconds). Naive values are
            # deliberately interpreted as UTC so the same MiniApp renders
            # identically across device time zones.
            if value.tzinfo is None:
                value = value.replace(tzinfo=_timezone.utc)
            value = value.timestamp()
            if value_type == "auto":
                value_type = "date"
        elif isinstance(value, _date):
            value = value.isoformat()
            if value_type == "auto":
                value_type = "date"
        value_type = str(value_type).strip().lower()
        if value_type not in ChartField._VALUE_TYPES:
            raise ValueError("ChartValue value_type must be auto, category, number, or date")
        self.value = value
        self.label = str(label).strip() or "Value"
        self.value_type = value_type

    def _descriptor(self):
        return {
            "source": "value",
            "value": self.value,
            "label": self.label,
            "value_type": self.value_type,
        }


def _chart_coordinate(value, name, required=True):
    if value is None:
        if required:
            raise ValueError(name + " is required")
        return None
    if isinstance(value, (ChartField, ChartValue)):
        return value._descriptor()
    if isinstance(value, str):
        return ChartField(value)._descriptor()
    if isinstance(value, bool):
        raise TypeError(name + " cannot be bool")
    if isinstance(value, (int, float, _date, _datetime)):
        return ChartValue(value, label=name)._descriptor()
    raise TypeError(name + " must be a field name, ChartField, or ChartValue")


class _ChartMark:
    _POSITIONS = frozenset(("top", "bottom", "leading", "trailing", "overlay"))

    def __init__(
        self,
        mark_type,
        coordinates,
        *,
        series=None,
        foreground_style=None,
        opacity=1.0,
        annotation=None,
        annotation_position="top",
    ):
        opacity = float(opacity)
        if not _math.isfinite(opacity) or not 0 <= opacity <= 1:
            raise ValueError("Chart mark opacity must be between 0 and 1")
        position = str(annotation_position).strip().lower()
        if position not in self._POSITIONS:
            raise ValueError(
                "annotation_position must be top, bottom, leading, trailing, or overlay"
            )
        descriptor = {
            "type": mark_type,
            "opacity": opacity,
            "annotation_position": position,
        }
        descriptor.update({
            key: coordinate
            for key, coordinate in coordinates.items()
            if coordinate is not None
        })
        if series is not None:
            descriptor["series"] = _chart_coordinate(series, "series")
        if foreground_style is not None:
            descriptor["foreground_style"] = _color_str(foreground_style)
        if annotation is not None:
            descriptor["annotation"] = _chart_coordinate(annotation, "annotation")
        self._mark_descriptor = descriptor

    def _descriptor(self):
        return dict(self._mark_descriptor)


def _chart_stacking(value):
    result = str(value).strip().lower()
    if result not in {"standard", "normalized", "center", "unstacked"}:
        raise ValueError("stacking must be standard, normalized, center, or unstacked")
    return result


def _chart_interpolation(value):
    result = str(value).strip().lower().replace("-", "_")
    allowed = {
        "linear", "monotone", "cardinal", "catmull_rom",
        "step_start", "step_center", "step_end",
    }
    if result not in allowed:
        raise ValueError("Unsupported chart interpolation: " + result)
    return result


def _chart_symbol(value):
    if value is None:
        return None
    result = str(value).strip().lower()
    allowed = {
        "circle", "square", "triangle", "diamond", "pentagon",
        "plus", "cross", "asterisk",
    }
    if result not in allowed:
        raise ValueError("Unsupported chart symbol: " + result)
    return result


class BarMark(_ChartMark):
    """Native Swift Charts BarMark descriptor."""

    def __init__(
        self,
        x=None,
        y=None,
        *,
        x_start=None,
        x_end=None,
        y_start=None,
        y_end=None,
        series=None,
        stacking="standard",
        width=None,
        corner_radius=None,
        foreground_style=None,
        opacity=1.0,
        annotation=None,
        annotation_position="top",
    ):
        has_x_range = x_start is not None or x_end is not None
        has_y_range = y_start is not None or y_end is not None
        if has_x_range and has_y_range:
            raise ValueError(
                "BarMark cannot use both x and y ranges; use RectangleMark instead"
            )
        if (x is None) == (not has_x_range):
            raise ValueError("BarMark requires either x or both x_start/x_end")
        if (y is None) == (not has_y_range):
            raise ValueError("BarMark requires either y or both y_start/y_end")
        if has_x_range and (x_start is None or x_end is None):
            raise ValueError("BarMark x_start and x_end must be provided together")
        if has_y_range and (y_start is None or y_end is None):
            raise ValueError("BarMark y_start and y_end must be provided together")
        super().__init__(
            "bar",
            {
                "x": _chart_coordinate(x, "x", required=False),
                "y": _chart_coordinate(y, "y", required=False),
                "x_start": _chart_coordinate(x_start, "x_start", required=False),
                "x_end": _chart_coordinate(x_end, "x_end", required=False),
                "y_start": _chart_coordinate(y_start, "y_start", required=False),
                "y_end": _chart_coordinate(y_end, "y_end", required=False),
            },
            series=series,
            foreground_style=foreground_style,
            opacity=opacity,
            annotation=annotation,
            annotation_position=annotation_position,
        )
        self._mark_descriptor["stacking"] = _chart_stacking(stacking)
        if width is not None:
            width = float(width)
            if not _math.isfinite(width) or width <= 0:
                raise ValueError("BarMark width must be greater than zero")
            self._mark_descriptor["width"] = width
        if corner_radius is not None:
            corner_radius = float(corner_radius)
            if not _math.isfinite(corner_radius) or corner_radius < 0:
                raise ValueError("BarMark corner_radius must be non-negative")
            self._mark_descriptor["corner_radius"] = corner_radius


class LineMark(_ChartMark):
    """Native Swift Charts LineMark descriptor."""

    def __init__(
        self,
        x,
        y,
        *,
        series=None,
        interpolation="linear",
        line_width=2.0,
        dash=None,
        symbol=None,
        symbol_size=None,
        foreground_style=None,
        opacity=1.0,
        annotation=None,
        annotation_position="top",
    ):
        super().__init__(
            "line",
            {
                "x": _chart_coordinate(x, "x"),
                "y": _chart_coordinate(y, "y"),
            },
            series=series,
            foreground_style=foreground_style,
            opacity=opacity,
            annotation=annotation,
            annotation_position=annotation_position,
        )
        line_width = float(line_width)
        if not _math.isfinite(line_width) or line_width <= 0:
            raise ValueError("LineMark line_width must be greater than zero")
        self._mark_descriptor["interpolation"] = _chart_interpolation(interpolation)
        self._mark_descriptor["line_width"] = line_width
        if dash is not None:
            dash = normalize_sequence(
                dash,
                owner="LineMark",
                field="dash",
                optional=False,
                max_items=64,
            )
            if not dash:
                raise ValueError("LineMark dash must be a non-empty number sequence")
            values = [float(item) for item in dash]
            if any(not _math.isfinite(item) or item < 0 for item in values):
                raise ValueError("LineMark dash values must be finite and non-negative")
            self._mark_descriptor["dash"] = values
        resolved_symbol = _chart_symbol(symbol)
        if resolved_symbol is not None:
            self._mark_descriptor["symbol"] = resolved_symbol
        if symbol_size is not None:
            symbol_size = float(symbol_size)
            if not _math.isfinite(symbol_size) or symbol_size <= 0:
                raise ValueError("LineMark symbol_size must be greater than zero")
            self._mark_descriptor["symbol_size"] = symbol_size


class AreaMark(_ChartMark):
    """Native Swift Charts AreaMark descriptor."""

    def __init__(
        self,
        x,
        y=None,
        *,
        y_start=None,
        y_end=None,
        series=None,
        interpolation="linear",
        stacking="standard",
        foreground_style=None,
        opacity=0.3,
        annotation=None,
        annotation_position="top",
    ):
        has_range = y_start is not None or y_end is not None
        if (y is None) == (not has_range):
            raise ValueError("AreaMark requires y or both y_start/y_end")
        if has_range and (y_start is None or y_end is None):
            raise ValueError("AreaMark y_start and y_end must be provided together")
        super().__init__(
            "area",
            {
                "x": _chart_coordinate(x, "x"),
                "y": _chart_coordinate(y, "y", required=False),
                "y_start": _chart_coordinate(y_start, "y_start", required=False),
                "y_end": _chart_coordinate(y_end, "y_end", required=False),
            },
            series=series,
            foreground_style=foreground_style,
            opacity=opacity,
            annotation=annotation,
            annotation_position=annotation_position,
        )
        self._mark_descriptor["interpolation"] = _chart_interpolation(interpolation)
        self._mark_descriptor["stacking"] = _chart_stacking(stacking)


class PointMark(_ChartMark):
    """Native Swift Charts PointMark descriptor."""

    def __init__(
        self,
        x,
        y,
        *,
        series=None,
        symbol="circle",
        symbol_size=30,
        foreground_style=None,
        opacity=1.0,
        annotation=None,
        annotation_position="top",
    ):
        super().__init__(
            "point",
            {
                "x": _chart_coordinate(x, "x"),
                "y": _chart_coordinate(y, "y"),
            },
            series=series,
            foreground_style=foreground_style,
            opacity=opacity,
            annotation=annotation,
            annotation_position=annotation_position,
        )
        self._mark_descriptor["symbol"] = _chart_symbol(symbol)
        symbol_size = float(symbol_size)
        if not _math.isfinite(symbol_size) or symbol_size <= 0:
            raise ValueError("PointMark symbol_size must be greater than zero")
        self._mark_descriptor["symbol_size"] = symbol_size


class RuleMark(_ChartMark):
    """Native Swift Charts RuleMark descriptor."""

    def __init__(
        self,
        *,
        x=None,
        y=None,
        series=None,
        line_width=1.0,
        dash=None,
        foreground_style=None,
        opacity=1.0,
        annotation=None,
        annotation_position="top",
    ):
        if (x is None) == (y is None):
            raise ValueError("RuleMark requires exactly one of x or y")
        super().__init__(
            "rule",
            {
                "x": _chart_coordinate(x, "x", required=False),
                "y": _chart_coordinate(y, "y", required=False),
            },
            series=series,
            foreground_style=foreground_style,
            opacity=opacity,
            annotation=annotation,
            annotation_position=annotation_position,
        )
        line_width = float(line_width)
        if not _math.isfinite(line_width) or line_width <= 0:
            raise ValueError("RuleMark line_width must be greater than zero")
        self._mark_descriptor["line_width"] = line_width
        if dash is not None:
            dash = normalize_sequence(
                dash,
                owner="RuleMark",
                field="dash",
                optional=False,
                max_items=64,
            )
            values = [float(item) for item in dash]
            if not values or any(
                not _math.isfinite(item) or item < 0 for item in values
            ):
                raise ValueError("RuleMark dash must contain non-negative finite values")
            self._mark_descriptor["dash"] = values


class RectangleMark(_ChartMark):
    """Native Swift Charts RectangleMark range descriptor."""

    def __init__(
        self,
        x_start,
        x_end,
        y_start,
        y_end,
        *,
        series=None,
        corner_radius=None,
        foreground_style=None,
        opacity=1.0,
        annotation=None,
        annotation_position="overlay",
    ):
        super().__init__(
            "rectangle",
            {
                "x_start": _chart_coordinate(x_start, "x_start"),
                "x_end": _chart_coordinate(x_end, "x_end"),
                "y_start": _chart_coordinate(y_start, "y_start"),
                "y_end": _chart_coordinate(y_end, "y_end"),
            },
            series=series,
            foreground_style=foreground_style,
            opacity=opacity,
            annotation=annotation,
            annotation_position=annotation_position,
        )
        if corner_radius is not None:
            corner_radius = float(corner_radius)
            if not _math.isfinite(corner_radius) or corner_radius < 0:
                raise ValueError("RectangleMark corner_radius must be non-negative")
            self._mark_descriptor["corner_radius"] = corner_radius


class SectorMark(_ChartMark):
    """Native iOS 17+ Swift Charts SectorMark descriptor."""

    def __init__(
        self,
        angle,
        *,
        series=None,
        inner_radius=0.0,
        outer_radius=1.0,
        angular_inset=0.0,
        foreground_style=None,
        opacity=1.0,
        annotation=None,
        annotation_position="overlay",
    ):
        super().__init__(
            "sector",
            {"angle": _chart_coordinate(angle, "angle")},
            series=series,
            foreground_style=foreground_style,
            opacity=opacity,
            annotation=annotation,
            annotation_position=annotation_position,
        )
        inner_radius = float(inner_radius)
        outer_radius = float(outer_radius)
        angular_inset = float(angular_inset)
        if (
            not all(_math.isfinite(value) for value in (
                inner_radius, outer_radius, angular_inset
            ))
            or not 0 <= inner_radius < outer_radius <= 1
            or angular_inset < 0
        ):
            raise ValueError(
                "SectorMark radii must satisfy 0 <= inner < outer <= 1 and inset >= 0"
            )
        self._mark_descriptor.update({
            "inner_radius": inner_radius,
            "outer_radius": outer_radius,
            "angular_inset": angular_inset,
        })


# Runtime-visible counterparts of the public typing aliases.  Keeping these
# real attributes fixes evaluated annotations and ``from appui import ...``.
ViewChild = _typing.Union[View, _typing.Sequence[View]]
ChartCoordinate = _typing.Union[str, int, float, ChartField, ChartValue]
ChartMark = _typing.Union[
    BarMark,
    LineMark,
    AreaMark,
    PointMark,
    RuleMark,
    RectangleMark,
    SectorMark,
]


class Chart(View):
    """Native Swift Charts view (iOS 16+).

    Usage::

        data = [
            {'x': 'Mon', 'y': 10},
            {'x': 'Tue', 'y': 25},
            {'x': 'Wed', 'y': 15},
        ]

        Chart(data, x='x', y='y', type='bar')
        Chart(data, x='x', y='y', type='line', color='blue')
        Chart(data, x='x', y='y', type='area', color='green')

    Supported types: ``bar``, ``line``, ``area``, ``point`` and ``rule``.
    The original six positional arguments remain source-compatible.  Advanced
    options are keyword-only and map to native Swift Charts behavior rather
    than a Python-drawn chart surface.

    For multi-series, use ``series`` param::

        data = [
            {'month': 'Jan', 'value': 10, 'category': 'A'},
            {'month': 'Jan', 'value': 20, 'category': 'B'},
        ]
        Chart(data, x='month', y='value', series='category', type='line')
    """
    _type = 'chart'

    _CHART_TYPES = frozenset(('bar', 'line', 'area', 'point', 'rule'))
    _X_TYPES = frozenset(('auto', 'category', 'number', 'date'))
    _INTERPOLATIONS = frozenset((
        'linear', 'monotone', 'cardinal', 'catmull_rom',
        'step_start', 'step_center', 'step_end',
    ))
    _STACKING = frozenset(('standard', 'normalized', 'center', 'unstacked'))
    _SYMBOLS = frozenset((
        'circle', 'square', 'triangle', 'diamond', 'pentagon',
        'plus', 'cross', 'asterisk',
    ))

    def __init__(self, data=None, x='x', y='y', type='bar',
                 color=None, series=None, *, x_type='auto',
                 interpolation='linear', stacking='standard', symbol=None,
                 symbol_size=None, show_legend=True, show_x_axis=True,
                 show_y_axis=True, y_domain=None, selection=None,
                 on_selection_change=None, on_select=None,
                 scrollable_axes=None, visible_domain=None,
                 annotation_key=None, area_opacity=0.3, marks=None,
                 selection_x=None):
        super().__init__()
        chart_type = str(type).strip().lower()
        if chart_type not in self._CHART_TYPES:
            raise ValueError(
                "Chart type must be one of: " + ", ".join(sorted(self._CHART_TYPES))
            )
        x_type = str(x_type).strip().lower()
        if x_type not in self._X_TYPES:
            raise ValueError("Chart x_type must be auto, category, number, or date")
        interpolation = str(interpolation).strip().lower().replace('-', '_')
        if interpolation not in self._INTERPOLATIONS:
            raise ValueError(
                "Chart interpolation must be one of: "
                + ", ".join(sorted(self._INTERPOLATIONS))
            )
        stacking = str(stacking).strip().lower()
        if stacking not in self._STACKING:
            raise ValueError(
                "Chart stacking must be standard, normalized, center, or unstacked"
            )
        if symbol is not None:
            symbol = str(symbol).strip().lower()
            if symbol not in self._SYMBOLS:
                raise ValueError(
                    "Chart symbol must be one of: " + ", ".join(sorted(self._SYMBOLS))
                )
        axes = None
        if scrollable_axes not in (None, False, '', 'none'):
            axes = str(scrollable_axes).strip().lower()
            if axes not in ('horizontal', 'vertical', 'both'):
                raise ValueError(
                    "Chart scrollable_axes must be horizontal, vertical, both, or None"
                )
        domain = None
        if y_domain is not None:
            y_domain = normalize_sequence(
                y_domain,
                owner="Chart",
                field="y_domain",
                optional=False,
                max_items=2,
            )
            if len(y_domain) != 2:
                raise ValueError("Chart y_domain must contain exactly [minimum, maximum]")
            domain = [
                float(normalize_finite_number(
                    item, owner="Chart", field="y_domain"
                ))
                for item in y_domain
            ]
            if domain[0] >= domain[1]:
                raise ValueError("Chart y_domain minimum must be less than maximum")
        if visible_domain is not None and float(visible_domain) <= 0:
            raise ValueError("Chart visible_domain must be greater than zero")
        if symbol_size is not None and float(symbol_size) <= 0:
            raise ValueError("Chart symbol_size must be greater than zero")
        opacity = float(area_opacity)
        if not 0.0 <= opacity <= 1.0:
            raise ValueError("Chart area_opacity must be between 0 and 1")

        selection, resolved_selection_change, selection_binding = _controlled_value(
            selection,
            on_selection_change,
        )
        mark_descriptors = None
        if marks is not None:
            if isinstance(marks, _ChartMark):
                marks = [marks]
            marks = normalize_sequence(
                marks,
                owner="Chart",
                field="marks",
                optional=False,
                max_items=32,
            )
            if not marks:
                raise ValueError("Chart marks must be a non-empty mark sequence")
            if len(marks) > 32 or not all(isinstance(mark, _ChartMark) for mark in marks):
                raise ValueError("Chart supports 1...32 BarMark/LineMark/etc. descriptors")
            mark_descriptors = [mark._descriptor() for mark in marks]
        self._data = normalize_chart_rows(data)
        self._x = str(selection_x if selection_x is not None else x)
        self._y = y
        self._chart_type = chart_type
        self._color = color
        self._series = series
        self._x_type = x_type
        self._interpolation = interpolation
        self._stacking = stacking
        self._symbol = symbol
        self._symbol_size = symbol_size
        self._show_legend = normalize_bool(
            show_legend, owner="Chart", field="show_legend", default=True
        )
        self._show_x_axis = normalize_bool(
            show_x_axis, owner="Chart", field="show_x_axis", default=True
        )
        self._show_y_axis = normalize_bool(
            show_y_axis, owner="Chart", field="show_y_axis", default=True
        )
        self._y_domain = domain
        self._selection = selection
        self._selection_binding = selection_binding
        self._on_selection_change = normalize_callback(
            resolved_selection_change,
            owner="Chart",
            field="on_selection_change",
        )
        self._on_select = normalize_callback(
            on_select,
            owner="Chart",
            field="on_select",
        )
        self._scrollable_axes = axes
        self._visible_domain = visible_domain
        self._annotation_key = annotation_key
        self._area_opacity = opacity
        self._marks = mark_descriptors
        self._aurora_handle = 0

    def _props(self):
        p = {
            'data': self._data,
            'x_key': self._x,
            'y_key': self._y,
            'chart_type': self._chart_type,
            'x_type': self._x_type,
            'interpolation': self._interpolation,
            'stacking': self._stacking,
            'show_legend': self._show_legend,
            'show_x_axis': self._show_x_axis,
            'show_y_axis': self._show_y_axis,
            'area_opacity': self._area_opacity,
        }
        if self._color:
            p['color'] = _color_str(self._color)
        if self._series:
            p['series_key'] = self._series
        if self._symbol:
            p['symbol'] = self._symbol
        if self._symbol_size is not None:
            p['symbol_size'] = float(self._symbol_size)
        if self._y_domain is not None:
            p['y_domain'] = self._y_domain
        if self._selection is not None:
            p['selection'] = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name='selection',
            )
        if self._on_selection_change:
            p['on_selection_change_id'] = _register_callback(
                self._on_selection_change,
                suffix='chart_selection',
            )
        if self._on_select:
            p['on_select_id'] = _register_callback(
                self._on_select,
                suffix='chart_select',
            )
        if self._scrollable_axes:
            p['scrollable_axes'] = self._scrollable_axes
        if self._visible_domain is not None:
            p['visible_domain'] = float(self._visible_domain)
        if self._annotation_key:
            p['annotation_key'] = str(self._annotation_key)
        if self._marks is not None:
            p['marks'] = self._marks
            p['chart_mode'] = 'marks_v2'
        if self._selection_binding is not None:
            p['selection_binding_id'] = self._selection_binding['binding_id']
            p['selection_binding_field'] = self._selection_binding['binding_field']
            p['selection_binding_revision'] = self._selection_binding[
                'binding_revision'
            ]
        return p

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_data(self, data):
        """Update chart data via Aurora binary UPDATE_PROPS fast-path.

        Sends the new data array as a JSON patch, avoiding a full tree rebuild.
        Falls back to JSON rebuild if Aurora is inactive.
        """
        self._data = normalize_chart_rows(data)
        handle = self._aurora_handle
        if handle and _aurora_active():
            am = _get_aurora()
            if am and hasattr(am, 'set_json'):
                if am.set_json(handle, am.PROP_CHART_DATA, self._data):
                    return
            set_custom_prop(handle, 'data', self._data)
            return
        _schedule_view_rebuild(self, "Chart.set_data")


class Canvas(View):
    """Freeform drawing surface rendered via SwiftUI Canvas (iOS 15+).

    Accepts either a pre-built list of command dicts or a ``DrawingContext``
    for a chainable API::

        ctx = appui.DrawingContext()
        ctx.fill_rect(10, 10, 80, 80, color='red')
        canvas = appui.Canvas(width=200, height=200, context=ctx)
    """
    _type = 'canvas'

    def __init__(self, width=300, height=300, commands=None, context=None):
        super().__init__()
        self._width = float(normalize_finite_number(
            width, owner="Canvas", field="width", minimum=0, maximum=16_384
        ))
        self._height = float(normalize_finite_number(
            height, owner="Canvas", field="height", minimum=0, maximum=16_384
        ))
        if context and isinstance(context, DrawingContext):
            self._commands = normalize_canvas_commands(context.commands)
        else:
            self._commands = normalize_canvas_commands(commands)
        self._aurora_handle = 0

    def _props(self):
        return {'width': self._width, 'height': self._height,
                'commands': self._commands}

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_commands(self, commands=None, context=None):
        """Update canvas draw commands via Aurora binary fast-path."""
        if context and isinstance(context, DrawingContext):
            self._commands = normalize_canvas_commands(context.commands)
        else:
            self._commands = normalize_canvas_commands(commands)
        handle = self._aurora_handle
        if handle and _aurora_active():
            am = _get_aurora()
            if am and hasattr(am, 'set_json'):
                if am.set_json(handle, am.PROP_CANVAS_CMDS, self._commands):
                    return
            set_custom_prop(handle, 'commands', self._commands)
            return
        _schedule_view_rebuild(self, "Canvas.set_commands")


# ==================== WebView ====================

class WebView(View):
    """Embed a lifecycle-safe native WKWebView.

    In addition to URL/HTML display, this exposes general WebKit primitives:
    navigation state, a ``window.webkit.messageHandlers.appui`` channel, host
    policy, and idempotent commands.  Commands are dictionaries with a stable
    ``id`` and one of ``reload``, ``stop``, ``go_back``, ``go_forward``,
    ``evaluate_javascript``, ``load_url`` or ``load_html``.

    Usage::

        WebView(url='https://example.com').frame(height=400)
        WebView(html='<h1>Hello</h1>').frame(height=300)
    """
    _type = 'web_view'

    _COMMANDS = frozenset((
        'reload', 'stop', 'go_back', 'go_forward',
        'evaluate_javascript', 'load_url', 'load_html',
        'get_cookies', 'set_cookie', 'delete_cookie', 'clear_website_data',
    ))
    _WEBSITE_DATA_TYPES = frozenset((
        'cookies', 'disk_cache', 'memory_cache', 'local_storage',
        'session_storage', 'indexed_db', 'service_workers',
    ))
    _WEBSITE_DATA_COMMANDS = frozenset((
        'get_cookies', 'set_cookie', 'delete_cookie', 'clear_website_data',
    ))

    def __init__(self, url=None, html=None, *, base_url=None,
                 allows_javascript=True,
                 allows_navigation_gestures=True,
                 allows_link_preview=True, custom_user_agent=None,
                 allowed_hosts=None, data_store='default',
                 navigation_state=None, on_navigation_change=None,
                 on_message=None, on_error=None, command=None,
                 on_command_result=None, allows_downloads=False,
                 on_download=None, on_download_error=None,
                 progress_minimum_interval=0.1, budget=None):
        super().__init__()
        if url is not None and html is not None:
            raise ValueError("WebView accepts either url or html, not both")
        data_store = str(data_store).strip().lower().replace('-', '_')
        if data_store not in ('default', 'non_persistent'):
            raise ValueError("WebView data_store must be default or non_persistent")
        interval = float(progress_minimum_interval)
        if not 0.05 <= interval <= 5.0:
            raise ValueError(
                "WebView progress_minimum_interval must be between 0.05 and 5 seconds"
            )
        downloads_enabled = normalize_bool(
            allows_downloads,
            owner="WebView",
            field="allows_downloads",
            default=False,
        )
        if downloads_enabled and on_download is None:
            raise ValueError("WebView allows_downloads=True requires on_download")
        if on_download is not None and not downloads_enabled:
            raise ValueError("WebView on_download requires allows_downloads=True")
        if on_download is not None and not callable(on_download):
            raise TypeError("WebView on_download must be callable")
        import miniapp_security as security

        maximum_hosts, maximum_host_bytes = security.network_host_rule_limits()
        if allowed_hosts is None:
            requested_hosts = None
        else:
            values = (allowed_hosts,) if isinstance(allowed_hosts, str) else allowed_hosts
            requested_hosts = []
            requested_host_bytes = 0
            for value in values:
                if len(requested_hosts) >= maximum_hosts:
                    raise ValueError(
                        "WebView allowed_hosts cannot contain more than %d rules"
                        % maximum_hosts
                    )
                raw_value = str(value)
                requested_host_bytes += len(raw_value.encode('utf-8', errors='strict'))
                if requested_host_bytes > maximum_host_bytes:
                    raise ValueError(
                        "WebView allowed_hosts exceeds the %d-byte UTF-8 budget"
                        % maximum_host_bytes
                    )
                requested_hosts.append(_normalize_network_host_rule(raw_value))
        navigation_state, resolved_navigation_change, navigation_binding = _controlled_value(
            navigation_state,
            on_navigation_change,
        )
        self._url = url
        self._html = html
        self._base_url = base_url
        self._allows_javascript = normalize_bool(
            allows_javascript,
            owner="WebView",
            field="allows_javascript",
            default=True,
        )
        self._allows_navigation_gestures = normalize_bool(
            allows_navigation_gestures,
            owner="WebView",
            field="allows_navigation_gestures",
            default=True,
        )
        self._allows_link_preview = normalize_bool(
            allows_link_preview,
            owner="WebView",
            field="allows_link_preview",
            default=True,
        )
        self._custom_user_agent = custom_user_agent
        self._requested_hosts = requested_hosts
        self._data_store = data_store
        self._navigation_state = navigation_state
        self._navigation_binding = navigation_binding
        self._on_navigation_change = normalize_callback(
            resolved_navigation_change,
            owner="WebView",
            field="on_navigation_change",
        )
        self._on_message = normalize_callback(
            on_message, owner="WebView", field="on_message"
        )
        self._on_error = normalize_callback(
            on_error, owner="WebView", field="on_error"
        )
        self._command = command
        self._on_command_result = normalize_callback(
            on_command_result,
            owner="WebView",
            field="on_command_result",
        )
        self._allows_downloads = downloads_enabled
        self._on_download = normalize_callback(
            on_download, owner="WebView", field="on_download"
        )
        self._on_download_error = normalize_callback(
            on_download_error,
            owner="WebView",
            field="on_download_error",
        )
        self._progress_minimum_interval = interval
        self._budget = ResourceBudget.from_value(budget)

    def _effective_host_policy(self):
        import miniapp_security as security

        requested = self._requested_hosts
        if security.profile() != 'declared':
            return list(requested or ()), requested is not None

        if not security.network_host_policy_is_valid():
            raise security.MiniAppCapabilityError(
                "miniapp.json allowedNetworkHosts exceeds the runtime policy budget"
            )

        manifest = sorted(security.allowed_network_hosts())
        if requested is None:
            return manifest, True
        for child in requested:
            if not any(_network_host_rule_contains(parent, child) for parent in manifest):
                raise security.MiniAppCapabilityError(
                    "WebView allowed_hosts cannot broaden miniapp.json allowedNetworkHosts"
                )
        return list(dict.fromkeys(requested)), True

    def _normalized_command(self):
        if self._command is None:
            return None
        command = evaluate_view_slot(
            self._command,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name='command',
        )
        if not isinstance(command, dict):
            raise TypeError("WebView command must be a dictionary")
        command = dict(command)
        command_id = str(command.get('id', '')).strip()
        operation = str(command.get('op', command.get('operation', ''))).strip().lower()
        if not command_id:
            raise ValueError("WebView command requires a stable non-empty id")
        if operation not in self._COMMANDS:
            raise ValueError(
                "WebView command op must be one of: " + ", ".join(sorted(self._COMMANDS))
            )
        command['id'] = command_id
        command['op'] = operation
        command.pop('operation', None)
        if operation == 'load_url':
            target = command.get('url', command.get('value'))
            if not target:
                raise ValueError("WebView load_url command requires url or value")
            has_local_source = (
                self._url is not None and _is_local_webview_url(self._url)
            ) or (
                self._html is not None
                and self._base_url is not None
                and _is_local_webview_url(self._base_url)
            )
            target_is_local = _is_local_webview_url(target)
            if target_is_local and not has_local_source:
                raise ValueError(
                    "WebView file load_url requires a local file URL or local "
                    "HTML base_url on the same WebView"
                )
            if has_local_source and not target_is_local:
                raise ValueError(
                    "WebView with local file access cannot navigate to a network "
                    "URL; use a separate WebView without a local file scope"
                )
            command['url'] = _normalize_miniapp_webview_url(
                target,
                'navigate WebView',
            )
        elif operation == 'load_html':
            if command.get('html', command.get('value')) is None:
                raise ValueError("WebView load_html command requires html or value")
            command['html'] = str(command.get('html', command.get('value')))
        elif operation == 'evaluate_javascript':
            if command.get('script', command.get('value')) is None:
                raise ValueError(
                    "WebView evaluate_javascript command requires script or value"
                )
            command['script'] = str(command.get('script', command.get('value')))
        elif operation == 'set_cookie':
            cookie = command.get('cookie')
            if not isinstance(cookie, dict):
                raise TypeError("WebView set_cookie command requires a cookie dictionary")
            required = ('name', 'value', 'domain')
            missing = [key for key in required if not str(cookie.get(key, '')).strip()]
            if missing:
                raise ValueError(
                    "WebView set_cookie cookie requires: " + ", ".join(missing)
                )
            normalized_cookie = dict(cookie)
            domain = str(normalized_cookie['domain']).strip().lower()
            _normalize_network_host_rule(domain.lstrip('.'))
            normalized_cookie['domain'] = domain
            path = str(normalized_cookie.get('path', '/'))
            if not path.startswith('/'):
                raise ValueError("WebView cookie path must start with /")
            normalized_cookie['path'] = path
            if 'expires' in normalized_cookie:
                expires = float(normalized_cookie['expires'])
                if not _math.isfinite(expires):
                    raise ValueError("WebView cookie expires must be finite")
                normalized_cookie['expires'] = expires
            command['cookie'] = normalized_cookie
        elif operation == 'delete_cookie':
            if not str(command.get('name', '')).strip():
                raise ValueError("WebView delete_cookie command requires name")
            if command.get('domain') is not None:
                domain = str(command['domain']).strip().lower()
                _normalize_network_host_rule(domain.lstrip('.'))
                command['domain'] = domain
        elif operation == 'clear_website_data':
            data_types = command.get('data_types')
            if data_types is not None:
                data_types = normalize_sequence(
                    data_types,
                    owner="WebView.clear_website_data",
                    field="data_types",
                    optional=False,
                    max_items=64,
                )
                normalized = [
                    str(value).strip().lower().replace('-', '_')
                    for value in data_types
                ]
                if not normalized:
                    raise ValueError(
                        "WebView clear_website_data data_types cannot be empty; "
                        "omit it to clear all supported data"
                    )
                unknown = sorted(set(normalized) - self._WEBSITE_DATA_TYPES)
                if unknown:
                    raise ValueError(
                        "WebView clear_website_data has unsupported data_types: "
                        + ", ".join(unknown)
                    )
                command['data_types'] = normalized
            if command.get('modified_since') is not None:
                modified_since = float(command['modified_since'])
                if not _math.isfinite(modified_since):
                    raise ValueError("WebView modified_since must be finite")
                command['modified_since'] = modified_since
        command.pop('value', None)
        return command

    def _props(self):
        import miniapp_security as security

        allowed_hosts, policy_restricted = self._effective_host_policy()
        data_store = self._data_store
        if security.profile() == 'declared':
            # WKWebsiteDataStore.default() is process-global. A declared MiniApp
            # must not inherit cookies/cache/storage from another app simply
            # because it kept the historical default argument.
            data_store = 'non_persistent'
        p = {
            'allows_javascript': self._allows_javascript,
            'allows_navigation_gestures': self._allows_navigation_gestures,
            'allows_link_preview': self._allows_link_preview,
            'data_store': data_store,
            'allowed_hosts': allowed_hosts,
            'network_policy_restricted': policy_restricted,
            'progress_minimum_interval': self._progress_minimum_interval,
            'allows_downloads': self._allows_downloads,
            'resource_budget': self._budget.to_dict(),
        }
        if self._allows_downloads or self._on_download:
            _require_miniapp_capability('file_system', 'download WebView files')
        if self._url:
            p['url'] = _normalize_miniapp_webview_url(
                self._url,
                'load WebView',
            )
        if self._html is not None:
            p['html'] = str(self._html)
        if self._base_url:
            base_url = str(self._base_url)
            if base_url.lower().startswith(('http://', 'https://')):
                _require_miniapp_network_url(base_url, 'resolve WebView HTML resources')
            elif base_url.lower().startswith('file://') or base_url.startswith('/'):
                base_url = _normalize_miniapp_webview_url(
                    base_url,
                    'resolve WebView local HTML resources',
                    allow_directory=True,
                )
            elif base_url != 'about:blank':
                raise ValueError(
                    "WebView base_url must use http, https, file, an absolute "
                    "local path, or about:blank"
                )
            p['base_url'] = base_url
        if self._custom_user_agent:
            p['custom_user_agent'] = str(self._custom_user_agent)
        if self._on_navigation_change:
            p['on_navigation_change_id'] = _register_callback(
                self._on_navigation_change,
                suffix='web_navigation',
            )
        if self._on_message:
            p['on_message_id'] = _register_callback(
                self._on_message,
                suffix='web_message',
            )
        if self._on_error:
            p['on_error_id'] = _register_callback(
                self._on_error,
                suffix='web_error',
            )
        command = self._normalized_command()
        if command is not None:
            if command['op'] in self._WEBSITE_DATA_COMMANDS:
                _require_miniapp_capability(
                    'network',
                    'manage WebView website data',
                )
            command_domain = None
            if command['op'] == 'set_cookie':
                command_domain = command['cookie']['domain']
            elif command['op'] == 'delete_cookie':
                command_domain = command.get('domain')
            if command_domain and policy_restricted:
                host = str(command_domain).lstrip('.')
                if not any(
                    _network_host_rule_contains(rule, host)
                    for rule in allowed_hosts
                ):
                    from miniapp_security import MiniAppCapabilityError
                    raise MiniAppCapabilityError(
                        "WebView cookie domain is outside its allowed host policy"
                    )
            if (command['op'] == 'clear_website_data'
                    and policy_restricted
                    and data_store != 'non_persistent'
                    and command.get('modified_since') is not None):
                raise ValueError(
                    "WebView modified_since requires data_store='non_persistent' "
                    "under a restricted host policy"
                )
            p['command'] = command
        if self._on_command_result:
            p['on_command_result_id'] = _register_callback(
                self._on_command_result,
                suffix='web_command_result',
            )
        if self._on_download:
            p['on_download_id'] = _register_callback(
                self._on_download,
                suffix='web_download',
            )
        if self._on_download_error:
            p['on_download_error_id'] = _register_callback(
                self._on_download_error,
                suffix='web_download_error',
            )
        if self._navigation_binding is not None:
            p['navigation_binding_id'] = self._navigation_binding['binding_id']
            p['navigation_binding_field'] = self._navigation_binding[
                'binding_field'
            ]
            p['navigation_binding_revision'] = self._navigation_binding[
                'binding_revision'
            ]
        return p


# ==================== Additional Components (SwiftUI parity) ====================

def _safe_player_callback_key(player_id, event):
    raw = str(player_id or "default")
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in raw)
    return "player.%s.%s" % (safe[:64] or "default", event)


class PlayerController:
    """AppUI-bound AVPlayer controller.

    Use ``VideoPlayer(player=controller)`` when a MiniApp needs script-level
    playback control, progress persistence, automatic next-episode handling, or
    PiP/status events. ``VideoPlayer(url=...)`` remains the lightweight view API.
    """

    def __init__(self, id="main", url="", autoplay=False, loop=False,
                 rate=1.0, volume=1.0, allows_pip=True, allows_airplay=True,
                 video_gravity="resizeAspect", pause_on_disappear=True, *,
                 source=None):
        self.id = str(id or "main")
        self.source = source if source is not None else url
        self.url = self._validated_source(self.source) if self.source else ""
        self.autoplay = normalize_bool(
            autoplay, owner="PlayerController", field="autoplay", default=False
        )
        self.loop = normalize_bool(
            loop, owner="PlayerController", field="loop", default=False
        )
        self.rate = float(rate or 1.0)
        self.volume = float(volume)
        self.allows_pip = normalize_bool(
            allows_pip, owner="PlayerController", field="allows_pip", default=True
        )
        self.allows_airplay = normalize_bool(
            allows_airplay,
            owner="PlayerController",
            field="allows_airplay",
            default=True,
        )
        self.video_gravity = video_gravity
        self.pause_on_disappear = normalize_bool(
            pause_on_disappear,
            owner="PlayerController",
            field="pause_on_disappear",
            default=True,
        )
        self._on_progress = None
        self._progress_interval = 1.0
        self._on_finished = None
        self._on_error = None
        self._on_status_change = None
        self._on_pip_change = None
        self._native = None

    @staticmethod
    def _validated_source(url):
        _require_miniapp_capability('media', 'play AppUI media')
        return _normalize_miniapp_media_source(
            url,
            'load AppUI player media',
            relative_is_file=True,
            asset_names_allowed=True,
        )

    @property
    def native(self):
        if self._native is None:
            import avplayer
            self._native = avplayer.Player(self.id, self.source or None)
        return self._native

    @property
    def current_time(self):
        return self.native.current_time()

    @property
    def duration(self):
        return self.native.duration()

    @property
    def is_playing(self):
        return self.native.is_playing()

    def load(self, url=None, autoplay=None, *, source=None):
        self.source = source if source is not None else url
        if not self.source:
            raise ValueError("PlayerController.load requires url or source")
        self.url = self._validated_source(self.source)
        ok = self.native.load(self.source)
        should_autoplay = self.autoplay if autoplay is None else normalize_bool(
            autoplay,
            owner="PlayerController.load",
            field="autoplay",
            default=False,
        )
        if should_autoplay:
            self.play(rate=self.rate)
        return ok

    def play(self, rate=None):
        if rate is not None:
            self.set_rate(rate)
        self.native.play()
        return self

    def pause(self):
        self.native.pause()
        return self

    def stop(self):
        self.native.stop()
        return self

    def seek(self, seconds):
        self.native.seek(seconds)
        return self

    def set_rate(self, rate):
        self.rate = float(rate or 1.0)
        self.native.set_rate(self.rate)
        return self

    def set_volume(self, volume):
        self.volume = max(0.0, min(1.0, float(volume)))
        self.native.set_volume(self.volume)
        return self

    def on_progress(self, action=None, interval=1.0):
        self._progress_interval = max(0.1, float(interval or 1.0))
        if action is None:
            def decorator(fn):
                self._on_progress = fn
                return fn
            return decorator
        self._on_progress = action
        return self

    def on_finished(self, action=None):
        if action is None:
            def decorator(fn):
                self._on_finished = fn
                return fn
            return decorator
        self._on_finished = action
        return self

    def on_error(self, action=None):
        if action is None:
            def decorator(fn):
                self._on_error = fn
                return fn
            return decorator
        self._on_error = action
        return self

    def on_status_change(self, action=None):
        if action is None:
            def decorator(fn):
                self._on_status_change = fn
                return fn
            return decorator
        self._on_status_change = action
        return self

    def on_pip_change(self, action=None):
        if action is None:
            def decorator(fn):
                self._on_pip_change = fn
                return fn
            return decorator
        self._on_pip_change = action
        return self

    def cleanup(self):
        self.native.cleanup()

    def _registered_event_props(self):
        props = {}
        if self._on_progress is not None:
            props["on_progress_id"] = _register_callback(
                self._on_progress,
                key=_safe_player_callback_key(self.id, "progress"),
            )
            props["progress_interval"] = self._progress_interval
        if self._on_finished is not None:
            props["on_finished_id"] = _register_callback(
                self._on_finished,
                key=_safe_player_callback_key(self.id, "finished"),
            )
        if self._on_error is not None:
            props["on_error_id"] = _register_callback(
                self._on_error,
                key=_safe_player_callback_key(self.id, "error"),
            )
        if self._on_status_change is not None:
            props["on_status_change_id"] = _register_callback(
                self._on_status_change,
                key=_safe_player_callback_key(self.id, "status"),
            )
        if self._on_pip_change is not None:
            props["on_pip_change_id"] = _register_callback(
                self._on_pip_change,
                key=_safe_player_callback_key(self.id, "pip"),
            )
        return props

    def _view_props(self):
        source_payload = None
        if self.source:
            self.url, source_payload = _media_source_wire_values(
                self.source,
                'load AppUI player media',
                relative_is_file=True,
                asset_names_allowed=True,
                require_media=True,
            )
        props = {
            "player_id": self.id,
            "url": self.url,
            "autoplay": self.autoplay,
            "loop": self.loop,
            "allows_pip": self.allows_pip,
            "allows_airplay": self.allows_airplay,
            "video_gravity": self.video_gravity,
            "rate": self.rate,
            "volume": self.volume,
            "pause_on_disappear": self.pause_on_disappear,
        }
        if source_payload is not None:
            props["source"] = source_payload
        props.update(self._registered_event_props())
        return props


class VideoPlayer(View):
    """AVKit VideoPlayer wrapper.

    Usage::

        VideoPlayer(url='https://example.com/video.mp4')
        VideoPlayer(url='local_video.mp4', autoplay=True, allows_fullscreen=True)
    """
    _type = 'video_player'

    def __init__(self, url='', autoplay=False, loop=False,
                 show_controls=True, presentation='inline',
                 allows_fullscreen=True, allows_pip=True, allows_airplay=True,
                 video_gravity='resizeAspect',
                 enters_fullscreen_when_playback_begins=False,
                 exits_fullscreen_when_playback_ends=True,
                 showControls=None, allowsFullscreen=None, allowsPiP=None,
                 allowsPictureInPicture=None, allowsAirPlay=None,
                 videoGravity=None, entersFullscreenWhenPlaybackBegins=None,
                 exitsFullscreenWhenPlaybackEnds=None,
                 allows_picture_in_picture=None, player=None, player_id=None,
                 pause_on_disappear=None, *, source=None):
        super().__init__()
        self._player = player
        self._player_id = player_id
        self._url = getattr(player, "url", url) if player is not None else url
        self._source = (
            getattr(player, "source", self._url)
            if player is not None
            else (source if source is not None else url)
        )
        self._autoplay = autoplay
        self._loop = loop
        self._show_controls = showControls if showControls is not None else show_controls
        self._presentation = presentation
        self._allows_fullscreen = (
            allowsFullscreen if allowsFullscreen is not None else allows_fullscreen
        )
        if allowsPictureInPicture is not None:
            self._allows_pip = allowsPictureInPicture
        elif allowsPiP is not None:
            self._allows_pip = allowsPiP
        elif allows_picture_in_picture is not None:
            self._allows_pip = allows_picture_in_picture
        else:
            self._allows_pip = allows_pip
        self._allows_airplay = allowsAirPlay if allowsAirPlay is not None else allows_airplay
        self._video_gravity = videoGravity if videoGravity is not None else video_gravity
        self._enters_fullscreen_when_playback_begins = (
            entersFullscreenWhenPlaybackBegins
            if entersFullscreenWhenPlaybackBegins is not None
            else enters_fullscreen_when_playback_begins
        )
        self._exits_fullscreen_when_playback_ends = (
            exitsFullscreenWhenPlaybackEnds
            if exitsFullscreenWhenPlaybackEnds is not None
            else exits_fullscreen_when_playback_ends
        )
        self._pause_on_disappear = pause_on_disappear

    def _props(self):
        source, source_payload = _media_source_wire_values(
            self._source,
            'load VideoPlayer media',
            relative_is_file=True,
            asset_names_allowed=True,
            require_media=True,
        ) if self._source else ('', None)
        props = {
            'url': source,
            'autoplay': self._autoplay,
            'loop': self._loop,
            'show_controls': self._show_controls,
            'presentation': self._presentation,
            'allows_fullscreen': self._allows_fullscreen,
            'allows_pip': self._allows_pip,
            'allows_airplay': self._allows_airplay,
            'video_gravity': self._video_gravity,
            'enters_fullscreen_when_playback_begins': self._enters_fullscreen_when_playback_begins,
            'exits_fullscreen_when_playback_ends': self._exits_fullscreen_when_playback_ends,
        }
        if source_payload is not None:
            props['source'] = source_payload
        if self._pause_on_disappear is not None:
            props['pause_on_disappear'] = normalize_bool(
                self._pause_on_disappear,
                owner="VideoPlayer",
                field="pause_on_disappear",
                default=True,
            )
        if self._player is not None and hasattr(self._player, "_view_props"):
            player_props = self._player._view_props()
            props.update(player_props)
            props['show_controls'] = self._show_controls
            props['presentation'] = self._presentation
            props['allows_fullscreen'] = self._allows_fullscreen
            props['enters_fullscreen_when_playback_begins'] = self._enters_fullscreen_when_playback_begins
            props['exits_fullscreen_when_playback_ends'] = self._exits_fullscreen_when_playback_ends
            if self._pause_on_disappear is not None:
                props['pause_on_disappear'] = normalize_bool(
                    self._pause_on_disappear,
                    owner="VideoPlayer",
                    field="pause_on_disappear",
                    default=True,
                )
        elif self._player_id is not None:
            props['player_id'] = str(self._player_id)
            if self._pause_on_disappear is None:
                props['pause_on_disappear'] = True
        return props


class MultiDatePicker(View):
    """Multiple-date selection picker (iOS 16+).

    Usage::

        MultiDatePicker("Select Dates", on_change=lambda v: print(v))
    """
    _type = 'multi_date_picker'

    def __init__(self, title='', on_change=None, onChange=None,
                 selection=None, value=None):
        dep = _deprecate_camel('MultiDatePicker', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._title = title
        selection = selection if selection is not None else value
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._on_change = resolved_on_change
        self._selection = selection
        self._binding = binding

    def _props(self):
        p = {'title': self._title}
        if self._selection is not None:
            selection = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            if isinstance(selection, str):
                p['selection'] = selection
            else:
                values = normalize_sequence(
                    selection,
                    owner="MultiDatePicker",
                    field="selection",
                    optional=False,
                    allow_scalar=True,
                    allow_set=True,
                    max_items=10_000,
                )
                p['selection'] = ','.join(str(item) for item in values)
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)


class TextFieldLink(View):
    """Button that opens a TextField sheet when tapped."""
    _type = 'text_field_link'

    def __init__(self, title='', prompt='', on_submit=None, onSubmit=None):
        dep = _deprecate_camel('TextFieldLink', dict(onSubmit=onSubmit),
                               {'onSubmit': 'on_submit'})
        super().__init__()
        self._title = title
        self._prompt = prompt
        self._on_submit = _first_not_none(on_submit, dep.get('on_submit'))

    def _props(self):
        p = {'title': self._title, 'prompt': self._prompt}
        if self._on_submit:
            p['on_submit_id'] = _register_callback(self._on_submit, suffix='sub')
        return p


class ControlGroup(View):
    """Groups multiple controls with a shared label (iOS 15+).

    Usage::

        ControlGroup(label="Font", content=[
            Button("Bold", action=bold_action),
            Button("Italic", action=italic_action),
        ])
    """
    _type = 'control_group'

    def __init__(self, label='', content=None, children=None):
        super().__init__()
        self._label = label
        self._content = content or children or []

    def _props(self):
        return {'label': self._label}

    def _children(self):
        return self._content


class ContentUnavailableView(View):
    """Full-screen placeholder when content is empty (iOS 17+).

    Usage::

        ContentUnavailableView(
            title="No Results",
            system_image="magnifyingglass",
            description="Try a different search term."
        )
    """
    _type = 'content_unavailable_view'

    def __init__(self, title='', system_image=None, description=None,
                 systemImage=None):
        dep = _deprecate_camel('ContentUnavailableView', dict(systemImage=systemImage),
                               {'systemImage': 'system_image'})
        super().__init__()
        self._title = title
        self._system_image = dep.get('system_image') or system_image
        self._description = description

    def _props(self):
        p = {'title': self._title}
        if self._system_image:
            p['system_image'] = self._system_image
        if self._description:
            p['description'] = self._description
        return p


class Popover(View):
    """Attach popover content to a trigger view.

    Usage::

        Button("Info", action=lambda: None).popover(
            is_presented=state.show_info,
            content=Text("Details here")
        )

    Or standalone::

        Popover(
            is_presented=True,
            content=[Text("Hello")],
            trigger=Button("Tap me", action=toggle),
        )
    """
    _type = 'popover'

    def __init__(self, is_presented=False, content=None, trigger=None,
                 isPresented=None, on_dismiss=None, onDismiss=None):
        dep = _deprecate_camel(
            'Popover',
            dict(isPresented=isPresented, onDismiss=onDismiss),
            {'isPresented': 'is_presented', 'onDismiss': 'on_dismiss'},
        )
        super().__init__()
        ip = dep.get('is_presented')
        raw_presented = ip if ip is not None else is_presented
        self._presented_state_field = self._capture_presented_state_field(raw_presented)
        presented, _, binding = _controlled_value(raw_presented)
        self._is_presented = presented
        self._binding = binding
        self._on_dismiss = normalize_callback(
            _first_not_none(on_dismiss, dep.get('on_dismiss')),
            owner="Popover",
            field="on_dismiss",
        )
        self._content = (
            LazyPresentationContent(content)
            if callable(content) and not isinstance(content, View)
            else (
                content
                if isinstance(content, View)
                else normalize_children(
                    content,
                    owner="Popover",
                    field="content",
                    max_items=64,
                )
            )
        )
        self._trigger = trigger

    @staticmethod
    def _capture_presented_state_field(is_presented_value):
        try:
            import appui_presentation as _presentation
            return _presentation.take_presentation_binding(
                is_presented_value,
                _core._runtime_session.user_state,
            )
        except Exception:
            return None

    def _props(self):
        presented = evaluate_view_slot(
            self._is_presented,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="is_presented",
        )
        p = {'is_presented': normalize_bool(
            presented, owner="Popover", field="is_presented", default=False
        )}
        if self._presented_state_field:
            p['presented_state_field'] = self._presented_state_field
        content = self._content
        if isinstance(content, LazyPresentationContent):
            slot_id = f"{_core._get_current_path()}.presentation"
            generation = _core._presentation_content_generation(
                slot_id,
                presented=p['is_presented'],
            )
            p.update({
                'lazy_content': True,
                'presentation_slot_id': slot_id,
                'presentation_generation': generation,
                'content_materialized': False,
            })
            if p['is_presented']:
                materialized = content.materialize()
                if not isinstance(materialized, View):
                    raise TypeError(
                        "Popover content builder must return a View, not "
                        + type(materialized).__name__
                    )
                p['content'] = materialized._build(
                    f"{_core._get_current_path()}.content.g{generation}"
                )
                p['content_materialized'] = True
        elif isinstance(content, View):
            p['content'] = content._build(f"{_core._get_current_path()}.content")
        elif isinstance(content, list) and content:
            wrapper = VStack(content=content)
            p['content'] = wrapper._build(f"{_core._get_current_path()}.content")
        if p['is_presented'] and 'content' not in p:
            p['content_missing'] = True
        return _attach_binding_metadata(p, self._binding)

    def _children(self):
        if self._trigger:
            return [self._trigger]
        return []


class ConfirmationDialog(View):
    """System confirmation dialog attached to a view.

    Usage::

        ConfirmationDialog(
            title="Delete?",
            is_presented=state.show_delete,
            actions=[
                Button("Delete", action=do_delete),
                Button("Cancel", action=cancel),
            ]
        )
    """
    _type = 'confirmation_dialog'

    def __init__(self, title='', message=None, is_presented=False,
                 actions=None, isPresented=None, on_dismiss=None,
                 onDismiss=None):
        dep = _deprecate_camel(
            'ConfirmationDialog',
            dict(isPresented=isPresented, onDismiss=onDismiss),
            {'isPresented': 'is_presented', 'onDismiss': 'on_dismiss'},
        )
        super().__init__()
        self._title = title
        self._message = message
        ip = dep.get('is_presented')
        raw_presented = ip if ip is not None else is_presented
        self._presented_state_field = Popover._capture_presented_state_field(raw_presented)
        presented, _, binding = _controlled_value(raw_presented)
        self._is_presented = presented
        self._binding = binding
        self._on_dismiss = normalize_callback(
            _first_not_none(on_dismiss, dep.get('on_dismiss')),
            owner="ConfirmationDialog",
            field="on_dismiss",
        )
        self._actions = actions or []

    def _props(self):
        presented = evaluate_view_slot(
            self._is_presented,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="is_presented",
        )
        p = {'title': self._title, 'is_presented': normalize_bool(
            presented,
            owner="ConfirmationDialog",
            field="is_presented",
            default=False,
        )}
        if self._presented_state_field:
            p['presented_state_field'] = self._presented_state_field
        if self._message:
            p['message'] = self._message
        if self._actions:
            p['actions'] = _build_action_nodes(
                self._actions,
                owner="ConfirmationDialog",
                path=_core._get_current_path(),
            )
        return _attach_binding_metadata(p, self._binding)

    def _children(self):
        return []


class Alert(View):
    """System alert dialog.

    Usage::

        Alert(
            title="Error",
            message="Something went wrong",
            is_presented=state.show_error,
            actions=[Button("OK", action=dismiss)]
        )
    """
    _type = 'alert'

    def __init__(self, title='', message=None, is_presented=False,
                 actions=None, isPresented=None, on_dismiss=None,
                 onDismiss=None):
        dep = _deprecate_camel(
            'Alert',
            dict(isPresented=isPresented, onDismiss=onDismiss),
            {'isPresented': 'is_presented', 'onDismiss': 'on_dismiss'},
        )
        super().__init__()
        self._title = title
        self._message = message
        ip = dep.get('is_presented')
        raw_presented = ip if ip is not None else is_presented
        self._presented_state_field = Popover._capture_presented_state_field(raw_presented)
        presented, _, binding = _controlled_value(raw_presented)
        self._is_presented = presented
        self._binding = binding
        self._on_dismiss = normalize_callback(
            _first_not_none(on_dismiss, dep.get('on_dismiss')),
            owner="Alert",
            field="on_dismiss",
        )
        self._actions = actions or []

    def _props(self):
        presented = evaluate_view_slot(
            self._is_presented,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="is_presented",
        )
        p = {'title': self._title, 'is_presented': normalize_bool(
            presented,
            owner="Alert",
            field="is_presented",
            default=False,
        )}
        if self._presented_state_field:
            p['presented_state_field'] = self._presented_state_field
        if self._message:
            p['message'] = self._message
        if self._actions:
            p['actions'] = _build_action_nodes(
                self._actions,
                owner="Alert",
                path=_core._get_current_path(),
            )
        return _attach_binding_metadata(p, self._binding)

    def _children(self):
        return []


class Badge(View):
    """Numeric or text badge overlay.

    Usage::

        Badge(count=5)
        Badge(text="New")
    """
    _type = 'badge'

    def __init__(self, count=None, text=None):
        super().__init__()
        self._count = count
        self._text = text

    def _props(self):
        p = {}
        if self._count is not None:
            p['value'] = self._count
            p['count'] = self._count
        if self._text is not None:
            p['value'] = self._text
            p['text'] = self._text
        return p


class SearchField(View):
    """Search bar (searchable modifier).

    Usage::

        SearchField(
            text=state.search_query,
            placeholder="Search...",
            on_change=lambda v: setattr(state, 'search_query', v),
            on_submit=lambda v: do_search(v),
        )
    """
    _type = 'search_field'
    text = Prop(0x0200, val_type='string', attr='_text')

    def __init__(self, text='', placeholder='Search',
                 on_change=None, onChange=None,
                 on_submit=None, onSubmit=None):
        dep = _deprecate_camel('SearchField',
                               dict(onChange=onChange, onSubmit=onSubmit),
                               {'onChange': 'on_change', 'onSubmit': 'on_submit'})
        super().__init__()
        text, resolved_on_change, binding = _controlled_value(
            text,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._text = text
        self._placeholder = placeholder
        self._on_change = resolved_on_change
        self._on_submit = _first_not_none(on_submit, dep.get('on_submit'))
        self._binding = binding

    def _props(self):
        text = evaluate_view_slot(
            self._text,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name="text",
        )
        p = {'text': '' if text is None else str(text), 'placeholder': self._placeholder}
        if self._on_change:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        if self._on_submit:
            p['on_submit_id'] = _register_callback(self._on_submit, suffix='sub')
        return _attach_binding_metadata(p, self._binding)


class SegmentedControl(View):
    """Horizontal segmented picker.

    Usage::

        SegmentedControl(
            options=["Day", "Week", "Month"],
            selection=state.period,
            on_change=lambda v: setattr(state, 'period', v),
        )
    """
    _type = 'segmented_control'
    selection = Prop(0x1000, val_type='json', attr='_selection')

    def __init__(self, options=None, selection=None,
                 on_change=None, onChange=None):
        dep = _deprecate_camel('SegmentedControl', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._options = normalize_options(
            [] if options is None else options,
            owner="SegmentedControl",
        )
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._on_change = normalize_callback(
            resolved_on_change,
            owner="SegmentedControl",
            field="on_change",
        )
        self._binding = binding

    def _props(self):
        p = {'options': self._options}
        if self._selection is not None:
            selection = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            p['selection'] = selection
        if self._on_change is not None:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)


class Refreshable(View):
    """Pull-to-refresh container.

    Usage::

        Refreshable(
            on_refresh=lambda: load_data(),
            content=[List([...])]
        )
    """
    _type = 'refreshable'

    def __init__(self, on_refresh=None, onRefresh=None, content=None):
        dep = _deprecate_camel('Refreshable', dict(onRefresh=onRefresh),
                               {'onRefresh': 'on_refresh'})
        super().__init__()
        self._on_refresh = _first_not_none(on_refresh, dep.get('on_refresh'))
        self._content = content or []

    def _props(self):
        p = {}
        if self._on_refresh:
            p['on_refresh_id'] = _register_callback(self._on_refresh, suffix='refresh')
        return p

    def _children(self):
        return self._content if isinstance(self._content, list) else [self._content]


class SwipeActions(View):
    """Attach leading/trailing swipe actions to a row.

    Usage::

        SwipeActions(
            content=Text("Item"),
            leading=[Button("Pin", action=pin)],
            trailing=[Button("Delete", action=delete)],
        )
    """
    _type = 'swipe_actions'

    def __init__(self, content=None, leading=None, trailing=None):
        super().__init__()
        self._content = content
        self._leading = leading or []
        self._trailing = trailing or []

    def _props(self):
        return {}

    def _children(self):
        if not isinstance(self._content, View):
            _diagnostics.record_fallback(
                "swipe_actions.missing_content",
                owner="SwipeActions",
                value_type=type(self._content).__name__,
            )
            if _diagnostics.strict_enabled():
                raise TypeError("SwipeActions.content must be a View")
            return [ContentUnavailableView(
                title="Swipe actions unavailable",
                system_image="exclamationmark.triangle",
                description="SwipeActions requires row content.",
            )]
        return [self._content]

    def _build(self, path="0"):
        d = super()._build(path)
        if not isinstance(self._content, View):
            # Do not retain executable orphan callbacks on a compatibility
            # placeholder created only to make the contract failure visible.
            return d
        if self._leading:
            d['props']['leading'] = _build_action_nodes(
                self._leading,
                owner="SwipeActions",
                path=path,
                segment="L",
            )
        if self._trailing:
            d['props']['trailing'] = _build_action_nodes(
                self._trailing,
                owner="SwipeActions",
                path=path,
                segment="T",
            )
        return d


class Overlay(View):
    """Wraps content with an overlay view on top.

    Usage::

        Overlay(
            content=Image(system_name="photo"),
            overlay=Badge(count=3),
            alignment="topTrailing",
        )
    """
    _type = 'overlay'

    def __init__(self, content=None, overlay=None, alignment='center'):
        super().__init__()
        self._content_view = content
        self._overlay_view = overlay
        self._alignment = alignment

    def _props(self):
        return {'alignment': self._alignment}

    def _children(self):
        items = []
        if self._content_view:
            items.append(self._content_view)
        if self._overlay_view:
            items.append(self._overlay_view)
        return items


class SafeAreaInset(View):
    """Add persistent content at a screen edge (iOS 15+).

    Usage::

        SafeAreaInset(edge="bottom", content=Text("Footer"))
    """
    _type = 'safe_area_inset'

    def __init__(self, edge='bottom', content=None):
        super().__init__()
        self._edge = edge
        self._content = content

    def _props(self):
        return {'edge': self._edge}

    def _children(self):
        return [self._content] if self._content else []


class Table(View):
    """Data table with columns (iPadOS 16+, macOS 13+).

    Usage::

        Table(
            data=my_items,
            columns=[
                {"title": "Name", "key": "name"},
                {"title": "Age",  "key": "age"},
            ],
            on_select=lambda item: show_detail(item),
        )
    """
    _type = 'table'

    def __init__(self, data=None, columns=None,
                 on_select=None, onSelect=None):
        dep = _deprecate_camel('Table', dict(onSelect=onSelect),
                               {'onSelect': 'on_select'})
        super().__init__()
        self._data = normalize_table_rows(data)
        self._columns = normalize_table_columns(
            [] if columns is None else columns,
        )
        self._on_select = normalize_callback(
            _first_not_none(on_select, dep.get('on_select')),
            owner="Table",
            field="on_select",
        )

    def _props(self):
        p = {
            'data': self._data,
            'columns': self._columns,
        }
        if self._on_select is not None:
            p['on_select_id'] = _register_callback(self._on_select, suffix='sel')
        return p


class InlinePickerStyle(View):
    """Inline picker displayed without any wrapping chrome.

    Usage::

        InlinePickerStyle(
            options=["Red", "Green", "Blue"],
            selection=state.color,
            on_change=lambda v: setattr(state, 'color', v),
        )
    """
    _type = 'inline_picker'
    selection = Prop(0x1000, val_type='json', attr='_selection')

    def __init__(self, options=None, selection=None,
                 on_change=None, onChange=None):
        dep = _deprecate_camel('InlinePickerStyle', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._options = normalize_options(
            [] if options is None else options,
            owner="InlinePickerStyle",
        )
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._on_change = normalize_callback(
            resolved_on_change,
            owner="InlinePickerStyle",
            field="on_change",
        )
        self._binding = binding

    def _props(self):
        p = {'options': self._options}
        if self._selection is not None:
            selection = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            p['selection'] = selection
        if self._on_change is not None:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)


class WheelPicker(View):
    """Wheel-style picker (like UIPickerView).

    Usage::

        WheelPicker(
            options=["Opt A", "Opt B", "Opt C"],
            selection=state.choice,
            on_change=lambda v: setattr(state, 'choice', v),
        )
    """
    _type = 'wheel_picker'
    selection = Prop(0x1000, val_type='json', attr='_selection')

    def __init__(self, options=None, selection=None,
                 on_change=None, onChange=None):
        dep = _deprecate_camel('WheelPicker', dict(onChange=onChange),
                               {'onChange': 'on_change'})
        super().__init__()
        self._options = normalize_options(
            [] if options is None else options,
            owner="WheelPicker",
        )
        selection, resolved_on_change, binding = _controlled_value(
            selection,
            _first_not_none(on_change, dep.get('on_change')),
        )
        self._selection = selection
        self._on_change = normalize_callback(
            resolved_on_change,
            owner="WheelPicker",
            field="on_change",
        )
        self._binding = binding

    def _props(self):
        p = {'options': self._options}
        if self._selection is not None:
            selection = evaluate_view_slot(
                self._selection,
                node_id=_core._get_current_path(),
                bridge_type=self._type,
                slot_name="selection",
            )
            p['selection'] = selection
        if self._on_change is not None:
            p['on_change_id'] = _register_callback(self._on_change, suffix='chg')
        return _attach_binding_metadata(p, self._binding)


class PasteButton(View):
    """System paste button (iOS 16+).

    Usage::

        PasteButton(on_paste=lambda text: state.update(content=text))
    """
    _type = 'paste_button'

    def __init__(self, on_paste=None, onPaste=None):
        dep = _deprecate_camel('PasteButton', dict(onPaste=onPaste),
                               {'onPaste': 'on_paste'})
        super().__init__()
        self._on_paste = _first_not_none(on_paste, dep.get('on_paste'))

    def _props(self):
        _require_miniapp_capability('clipboard_read', 'paste clipboard content')
        p = {}
        if self._on_paste:
            p['on_paste_id'] = _register_callback(self._on_paste, suffix='paste')
        return p


class RenameButton(View):
    """Triggers the system rename action (iOS 16+)."""
    _type = 'rename_button'

    def __init__(self, action=None):
        super().__init__()
        self._action = action

    def _props(self):
        p = {}
        if self._action:
            p['action_id'] = _register_callback(self._action, suffix='act')
        return p


class EditButton(View):
    """System Edit/Done toggle button for List editing."""
    _type = 'edit_button'


class SignInWithAppleButton(View):
    """Sign in with Apple button (AuthenticationServices).

    Usage::

        SignInWithAppleButton(on_complete=lambda result: handle_auth(result))
    """
    _type = 'sign_in_with_apple'

    def __init__(self, type='signIn', on_complete=None, onComplete=None):
        dep = _deprecate_camel('SignInWithAppleButton', dict(onComplete=onComplete),
                               {'onComplete': 'on_complete'})
        super().__init__()
        self._btn_type = type
        self._on_complete = _first_not_none(on_complete, dep.get('on_complete'))

    def _props(self):
        p = {'button_type': self._btn_type}
        if self._on_complete:
            p['on_complete_id'] = _register_callback(self._on_complete, suffix='done')
        return p


# ==================== Shapes ====================

class _Shape(View):
    """Base class for shape views with fill/stroke support."""

    def fill(self, color):
        style = normalize_shape_style(color, owner=self.__class__.__name__, field="fill")
        key = "style" if isinstance(style, dict) else "color"
        self._modifiers.append(_Mod('fill', **{key: style}))
        return self

    def stroke(self, color, line_width=1, lineWidth=None):
        lw = lineWidth if lineWidth is not None else line_width
        style = normalize_shape_style(color, owner=self.__class__.__name__, field="stroke")
        key = "style" if isinstance(style, dict) else "color"
        self._modifiers.append(_Mod('stroke', **{key: style, "line_width": lw}))
        return self


class Rectangle(_Shape):
    _type = 'rectangle'


class RoundedRectangle(_Shape):
    _type = 'rounded_rectangle'

    def __init__(self, corner_radius=10, cornerRadius=None):
        super().__init__()
        self._cr = cornerRadius if cornerRadius is not None else corner_radius

    def _props(self):
        return {'corner_radius': self._cr}


class Circle(_Shape):
    _type = 'circle'


class Capsule(_Shape):
    _type = 'capsule'


class Ellipse(_Shape):
    _type = 'ellipse'


# ==================== Color View ====================

class Color(View):
    _type = 'color'

    def __init__(self, value=None, red=None, green=None, blue=None, opacity=1.0):
        super().__init__()
        if value is not None:
            self._color = _color_str(value)
        elif red is not None:
            self._color = (f"#{int(red*255):02x}{int((green or 0)*255):02x}"
                           f"{int((blue or 0)*255):02x}")
        else:
            self._color = 'clear'
        self._opacity = opacity

    def _props(self):
        return {'color': self._color, 'opacity': self._opacity}


# ==================== Grid Helpers ====================

def grid_item(type='flexible', minimum=None, maximum=None, count=None,
              spacing=None, alignment='center'):
    """Return the legacy dictionary form of a validated :class:`GridItem`."""
    return GridItem(
        kind=type,
        minimum=minimum,
        maximum=maximum,
        count=1 if count is None else count,
        spacing=spacing,
        alignment=alignment,
    ).to_wire()


def flexible(minimum=10, maximum=None):
    return grid_item('flexible', minimum=minimum, maximum=maximum)


def fixed(size):
    return grid_item('fixed', minimum=size)


def adaptive(minimum=50, maximum=None):
    return grid_item('adaptive', minimum=minimum, maximum=maximum)


def custom_font(name, size=17):
    """Reference a custom or system font by its PostScript name.

    Returns a string in 'name:size' format understood by the Swift bridge::

        Text("Hello").font(appui.custom_font("Avenir-Heavy", 24))
        Text("Code").font(appui.custom_font("Menlo", 14))
    """
    return f"{name}:{size}"


# ==================== Toolbar ====================

class ToolbarItem(View):
    _type = 'toolbar_item'

    def __init__(self, placement='automatic', content=None, role=None):
        super().__init__()
        self._placement = placement
        self._content_view = content
        self._role = role

    def _props(self):
        p = {'placement': self._placement}
        if self._role:
            p['role'] = self._role
        return p

    def _children(self):
        return [self._content_view] if self._content_view else []


class ToolbarSpacer(View):
    """A SwiftUI ToolbarSpacer item (iOS 26+).

    Use inside ``View.toolbar([...])`` next to ``ToolbarItem`` values to split
    Liquid Glass toolbar groups.
    """
    _type = 'toolbar_spacer'

    def __init__(self, sizing='fixed', placement='automatic'):
        super().__init__()
        self._sizing = sizing
        self._placement = placement

    def _props(self):
        return {
            'sizing': self._sizing,
            'placement': self._placement,
        }


# ==================== Grid (iOS 16+) ====================

class Grid(View):
    """Two-dimensional grid layout (iOS 16+).

    Usage::

        Grid([
            GridRow([Text("A"), Text("B")]),
            GridRow([Text("C"), Text("D")]),
        ], horizontal_spacing=10, vertical_spacing=10)
    """
    _type = 'grid'

    def __init__(self, content=None, alignment='center',
                 horizontal_spacing=None, vertical_spacing=None,
                 horizontalSpacing=None, verticalSpacing=None):
        super().__init__()
        self._content = content or []
        self._alignment = alignment
        self._h_spacing = _first_not_none(horizontal_spacing, horizontalSpacing)
        self._v_spacing = _first_not_none(vertical_spacing, verticalSpacing)

    def _props(self):
        p = {'alignment': self._alignment}
        if self._h_spacing is not None:
            p['horizontal_spacing'] = self._h_spacing
        if self._v_spacing is not None:
            p['vertical_spacing'] = self._v_spacing
        return p

    def _children(self):
        return self._content


class GridRow(View):
    """A row within a Grid (iOS 16+).

    Usage::

        GridRow([Text("Col 1"), Text("Col 2")])
    """
    _type = 'grid_row'

    def __init__(self, content=None, alignment=None):
        super().__init__()
        self._content = content or []
        self._alignment = alignment

    def _props(self):
        p = {}
        if self._alignment:
            p['alignment'] = self._alignment
        return p

    def _children(self):
        return self._content


# ==================== LabeledContent (iOS 16+) ====================

class LabeledContent(View):
    """A standard label-value pair for Form/List (iOS 16+).

    Usage::

        LabeledContent("Name", value="John")
        LabeledContent("Status", content=Badge(count=3))
    """
    _type = 'labeled_content'

    def __init__(self, label='', value=None, content=None):
        super().__init__()
        self._label = label
        self._value = value
        self._content_view = content

    def _props(self):
        p = {'label': self._label}
        if self._value is not None:
            p['value'] = str(self._value)
        return p

    def _children(self):
        return [self._content_view] if self._content_view else None


# ==================== ViewThatFits (iOS 16+) ====================

class ViewThatFits(View):
    """Pick the first child that fits in available space (iOS 16+).

    Usage::

        ViewThatFits([
            HStack([Text("Long horizontal layout")]),
            VStack([Text("Compact"), Text("vertical")]),
        ])
    """
    _type = 'view_that_fits'

    def __init__(self, content=None):
        super().__init__()
        self._content = content or []

    def _children(self):
        return self._content


# ==================== TimelineView (iOS 15+) ====================

class TimelineView(View):
    """Periodically updating view (iOS 15+). Good for clocks, animations.

    Usage::

        TimelineView(interval=1.0, content=[
            Text(f"Time: {time.strftime('%H:%M:%S')}")
        ])
    """
    _type = 'timeline_view'

    def __init__(self, interval=1.0, content=None):
        super().__init__()
        self._interval = interval
        self._content = content or []

    def _props(self):
        return {'interval': self._interval}

    def _children(self):
        return self._content if isinstance(self._content, list) else [self._content]


# ==================== Group (transparent container) ====================

class Group(View):
    """Transparent container that does not introduce layout of its own.

    Usage::

        Group([
            Text("A"),
            Text("B"),
        ])
    """
    _type = 'group'

    def __init__(self, content=None):
        super().__init__()
        self._content = content or []

    def _children(self):
        return self._content if isinstance(self._content, list) else [self._content]


# ==================== NavigationSplitView (iPad) ====================

class NavigationSplitView(View):
    """iPad-style two- or three-column navigation (iOS 16+).

    Usage::

        NavigationSplitView(
            sidebar=List([...]),
            detail=Text("Select an item"),
            supplementary=None,  # optional middle column
            column_visibility='all',  # 'all', 'double', 'detail'
        )
    """
    _type = 'navigation_split_view'

    def __init__(self, sidebar=None, detail=None, supplementary=None,
                 column_visibility='all', on_change=None, onChange=None):
        dep = _deprecate_camel(
            'NavigationSplitView',
            dict(onChange=onChange),
            {'onChange': 'on_change'},
        )
        super().__init__()
        self._sidebar = sidebar
        self._detail = detail
        self._supplementary = supplementary
        visibility, callback, binding = _controlled_value(
            column_visibility,
            _first_not_none(on_change, dep.get('on_change')),
        )
        if not is_dynamic(visibility):
            visibility = self._validated_column_visibility(visibility)
        self._column_visibility = visibility
        self._column_visibility_callback = callback
        self._column_visibility_binding = binding

    def _props(self):
        visibility = evaluate_view_slot(
            self._column_visibility,
            node_id=_core._get_current_path(),
            bridge_type=self._type,
            slot_name='column_visibility',
        )
        props = {
            'column_visibility': self._validated_column_visibility(visibility),
        }
        if self._column_visibility_callback is not None:
            props['on_change_id'] = _register_callback(
                self._column_visibility_callback,
                suffix='split_visibility_change',
            )
        return _attach_binding_metadata(
            props,
            self._column_visibility_binding,
        )

    @staticmethod
    def _validated_column_visibility(value):
        visibility = str(value).strip().lower()
        if visibility not in {'automatic', 'all', 'double', 'detail'}:
            raise ValueError(
                "column_visibility must be automatic, all, double, or detail"
            )
        return visibility

    def _children(self):
        children = []
        if self._sidebar:
            children.append(self._sidebar)
        if self._supplementary:
            children.append(self._supplementary)
        if self._detail:
            children.append(self._detail)
        return children or None


# ==================== Path / Custom Shape ====================

class Path(View):
    """SVG-like drawing path.

    Build paths using a list of drawing commands::

        Path(commands=[
            {'move': [50, 0]},
            {'line': [100, 100]},
            {'line': [0, 100]},
            {'close': True},
        ], fill='red', stroke='blue', line_width=2)
    """
    _type = 'path'

    def __init__(self, commands=None, fill=None, stroke=None, line_width=None):
        super().__init__()
        self._commands = normalize_path_commands(commands)
        self._fill = fill
        self._stroke = stroke
        self._line_width = (
            None if line_width is None else float(normalize_finite_number(
                line_width,
                owner="Path",
                field="line_width",
                minimum=0,
                maximum=4096,
            ))
        )
        self._aurora_handle = 0

    def _props(self):
        p = {'commands': self._commands}
        if self._fill is not None:
            p['fill'] = _color_str(self._fill)
        if self._stroke is not None:
            p['stroke'] = _color_str(self._stroke)
        if self._line_width is not None:
            p['line_width'] = self._line_width
        return p

    def _build(self, path="0"):
        d = super()._build(path)
        am = _get_aurora()
        if am and am.is_active():
            self._aurora_handle = am.register_node(path)
        return d

    def aurora_set_commands(self, commands):
        """Update path commands via Aurora binary fast-path."""
        self._commands = normalize_path_commands(commands)
        handle = self._aurora_handle
        if handle and _aurora_active():
            am = _get_aurora()
            if am and hasattr(am, 'set_json'):
                if am.set_json(handle, am.PROP_PATH_CMDS, self._commands):
                    return
            set_custom_prop(handle, 'commands', self._commands)
            return
        _schedule_view_rebuild(self, "Path.set_commands")


# ==================== AttributedText (rich text) ====================

class AttributedText(View):
    """Rich text with per-span styling.

    Usage::

        AttributedText(spans=[
            {'text': 'Hello ', 'font_size': 20, 'weight': 'bold'},
            {'text': 'World', 'color': 'red', 'italic': True},
            {'text': ' link', 'link': 'https://example.com'},
        ])
    """
    _type = 'attributed_text'

    def __init__(self, spans=None):
        super().__init__()
        self._spans = normalize_attributed_spans([] if spans is None else spans)

    def _props(self):
        return {'spans': self._spans}
