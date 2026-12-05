"""Presentation engine helpers for AppUI rebuild routing and lint."""

from __future__ import annotations

import copy
import json
import threading

PRESENTATION_MODIFIER_TYPES = frozenset({
    'sheet',
    'alert',
    'confirmation_dialog',
    'full_screen_cover',
    'popover',
    'inspector',
    'navigation_destination',
})

STANDALONE_PRESENTATION_VIEW_TYPES = frozenset({
    'alert',
    'confirmation_dialog',
    'popover',
})

PRESENTATION_FIELD_PREFIXES = ('show_', 'present_')
PRESENTATION_FIELD_SUFFIXES = ('_presented',)


def is_presentation_field(name) -> bool:
    key = str(name or '')
    if not key:
        return False
    if key.startswith(PRESENTATION_FIELD_PREFIXES):
        return True
    return key.endswith(PRESENTATION_FIELD_SUFFIXES)


def presentation_animation_kind(change_kind: str) -> str:
    if change_kind == 'presentation':
        return 'spring'
    if change_kind == 'navigation':
        return 'default'
    return 'default'


def _looks_like_view_node(value) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get('type'), str)
        and any(key in value for key in ('id', 'props', 'children', 'modifiers'))
    )


def _walk_embedded_nodes(value, path):
    if _looks_like_view_node(value):
        yield from _walk_nodes(value, path)
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_embedded_nodes(item, f'{path}.{index}')
        return
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk_embedded_nodes(item, f'{path}.{key}')


def _walk_nodes(node, path='0'):
    if not isinstance(node, dict):
        return
    yield path, node
    children = node.get('children') or []
    if isinstance(children, list):
        for index, child in enumerate(children):
            if isinstance(child, dict):
                yield from _walk_nodes(child, f'{path}.{index}')
    destinations = (node.get('props') or {}).get('destinations')
    if isinstance(destinations, list):
        for index, child in enumerate(destinations):
            if isinstance(child, dict):
                yield from _walk_nodes(child, f'{path}.dest.{index}')
    props = node.get('props') or {}
    if isinstance(props, dict):
        for key, value in props.items():
            if key == 'destinations':
                continue
            yield from _walk_embedded_nodes(value, f'{path}.prop.{key}')
    modifiers = node.get('modifiers') or []
    if isinstance(modifiers, list):
        for mod_index, modifier in enumerate(modifiers):
            if not isinstance(modifier, dict):
                continue
            for key, value in modifier.items():
                if key == 'type':
                    continue
                yield from _walk_embedded_nodes(
                    value,
                    f'{path}.mod.{mod_index}.{key}',
                )


def _modifier_items(node):
    modifiers = node.get('modifiers') or []
    if not isinstance(modifiers, list):
        return []
    items = []
    for index, modifier in enumerate(modifiers):
        if not isinstance(modifier, dict):
            continue
        mod_type = str(modifier.get('type') or '')
        items.append((index, mod_type, modifier))
    return items


def presentation_modifier_snapshot(tree):
    snapshot = {}
    if not isinstance(tree, dict):
        return snapshot
    for path, node in _walk_nodes(tree):
        node_type = str(node.get('type') or '')
        if node_type in STANDALONE_PRESENTATION_VIEW_TYPES:
            key = f'{path}#node:{node_type}'
            snapshot[key] = bool((node.get('props') or {}).get('is_presented'))
        for index, mod_type, modifier in _modifier_items(node):
            if mod_type not in PRESENTATION_MODIFIER_TYPES:
                continue
            key = f'{path}#{index}:{mod_type}'
            snapshot[key] = bool(modifier.get('is_presented'))
    return snapshot


def navigation_snapshot(tree):
    snapshot = {}
    if not isinstance(tree, dict):
        return snapshot
    for path, node in _walk_nodes(tree):
        if str(node.get('type') or '') != 'navigation_stack':
            continue
        props = node.get('props') or {}
        snapshot[path] = int(props.get('path_count') or 0)
    return snapshot


def _strip_presentation_modifiers(node):
    if not isinstance(node, dict):
        return node
    cloned = dict(node)
    props = dict(cloned.get('props') or {})
    cloned['props'] = props
    modifiers = []
    for modifier in cloned.get('modifiers') or []:
        if not isinstance(modifier, dict):
            continue
        mod_type = str(modifier.get('type') or '')
        if mod_type in PRESENTATION_MODIFIER_TYPES:
            continue
        modifiers.append(modifier)
    cloned['modifiers'] = modifiers
    children = []
    for child in cloned.get('children') or []:
        if isinstance(child, dict):
            children.append(_strip_presentation_modifiers(child))
    cloned['children'] = children
    destinations = props.get('destinations')
    if isinstance(destinations, list):
        props['destinations'] = [
            _strip_presentation_modifiers(child)
            for child in destinations
            if isinstance(child, dict)
        ]
    return cloned


def _normalize_node(node):
    if not isinstance(node, dict):
        return node
    normalized = {
        'type': node.get('type'),
        'props': _normalize_props(
            node.get('props') or {},
            node_type=str(node.get('type') or ''),
        ),
        'children': [
            _normalize_node(child)
            for child in (node.get('children') or [])
            if isinstance(child, dict)
        ],
        'modifiers': [
            _normalize_modifier(modifier)
            for modifier in (node.get('modifiers') or [])
            if isinstance(modifier, dict)
        ],
    }
    key = node.get('key')
    if key is not None:
        normalized['key'] = key
    return normalized


def _normalize_embedded_value(value):
    if _looks_like_view_node(value):
        return _normalize_node(value)
    if isinstance(value, list):
        return [_normalize_embedded_value(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _normalize_embedded_value(item)
            for key, item in value.items()
        }
    return value


def _normalize_props(props, *, node_type=''):
    ignored = {
        'path_count',
        'ui_change_kind',
        'ui_animation_type',
        'presentation_only_update',
        '_h',
    }
    result = {}
    for key, value in props.items():
        if key in ignored:
            continue
        if (
            node_type in STANDALONE_PRESENTATION_VIEW_TYPES
            and key == 'is_presented'
        ):
            continue
        if key == 'destinations' and isinstance(value, list):
            result[key] = [_normalize_node(item) for item in value if isinstance(item, dict)]
            continue
        result[key] = _normalize_embedded_value(value)
    return result


def _normalize_modifier(modifier):
    mod_type = str(modifier.get('type') or '')
    values = {}
    for key, value in modifier.items():
        if key == 'type':
            continue
        if mod_type in PRESENTATION_MODIFIER_TYPES and key == 'is_presented':
            continue
        values[key] = _normalize_embedded_value(value)
    return {'type': mod_type, **values}


def structural_signature(tree):
    import json
    # ``_normalize_modifier`` removes only the live ``is_presented`` bit while
    # retaining the modifier and its embedded content.  Removing the entire
    # modifier here used to make changed sheet/alert content look like a
    # presentation-only update, leaving stale native content mounted.
    normalized = _normalize_node(tree)
    return json.dumps(normalized, sort_keys=True, ensure_ascii=False, default=str)


def classify_tree_change(old_tree, new_tree):
    if not isinstance(new_tree, dict):
        return 'structural'
    if not isinstance(old_tree, dict):
        return 'structural'

    old_presence = set(presentation_modifier_snapshot(old_tree))
    new_presence = set(presentation_modifier_snapshot(new_tree))
    if old_presence != new_presence:
        return 'structural'

    old_pres = presentation_modifier_snapshot(old_tree)
    new_pres = presentation_modifier_snapshot(new_tree)
    if old_pres != new_pres:
        return 'presentation'

    old_nav = navigation_snapshot(old_tree)
    new_nav = navigation_snapshot(new_tree)
    if old_nav != new_nav:
        return 'navigation'

    if structural_signature(old_tree) != structural_signature(new_tree):
        return 'structural'

    return 'content'


def presentation_only_update(old_tree, new_tree, change_kind):
    if change_kind != 'presentation':
        return False
    if not isinstance(old_tree, dict) or not isinstance(new_tree, dict):
        return False
    return structural_signature(old_tree) == structural_signature(new_tree)


def tree_has_presentation_surface(tree) -> bool:
    """Cheap, early-exit check for anything the presentation engine cares about.

    Returns ``True`` as soon as a presentation modifier (sheet/alert/...),
    a standalone presentation view, or a ``navigation_stack`` is found. This
    is O(nodes) with no JSON serialization, so the rebuild hot path can skip
    the full classification pipeline for plain content trees (e.g. forms that
    only contain TextFields), where typing must not pay for presentation work.
    """
    if not isinstance(tree, dict):
        return False
    for _path, node in _walk_nodes(tree):
        node_type = str(node.get('type') or '')
        if node_type == 'navigation_stack':
            return True
        if node_type in STANDALONE_PRESENTATION_VIEW_TYPES:
            return True
        for _index, mod_type, _modifier in _modifier_items(node):
            if mod_type in PRESENTATION_MODIFIER_TYPES:
                return True
    return False


def tree_requires_materialized_content(tree) -> bool:
    """Whether this tree carries an opened callable presentation generation."""
    if not isinstance(tree, dict):
        return False
    for _path, node in _walk_nodes(tree):
        if str(node.get('type') or '') in STANDALONE_PRESENTATION_VIEW_TYPES:
            props = node.get('props') or {}
            if (props.get('lazy_content')
                    and props.get('content_materialized')
                    and props.get('is_presented')):
                return True
        for _index, mod_type, modifier in _modifier_items(node):
            if mod_type not in PRESENTATION_MODIFIER_TYPES:
                continue
            if (modifier.get('lazy_content')
                    and modifier.get('content_materialized')
                    and modifier.get('is_presented')):
                return True
    return False


def classify_tree_change_fast(old_tree, new_tree):
    """Routing-only classifier that never computes ``structural_signature``.

    Content vs. structural edits are both routed through the Aurora
    incremental fast path identically, so distinguishing them is pure cost.
    This returns ``'presentation'`` / ``'navigation'`` when the cheap
    snapshots disagree, and otherwise ``'structural'`` as the generic
    non-presentation bucket. The expensive precise classifier
    (:func:`classify_tree_change`) is retained for diagnostics and tests.
    """
    if not isinstance(new_tree, dict) or not isinstance(old_tree, dict):
        return 'structural'
    old_snap = presentation_modifier_snapshot(old_tree)
    new_snap = presentation_modifier_snapshot(new_tree)
    if set(old_snap) != set(new_snap):
        return 'structural'
    if old_snap != new_snap:
        return 'presentation'
    if navigation_snapshot(old_tree) != navigation_snapshot(new_tree):
        return 'navigation'
    return 'structural'


def lint_presentation_tree_change(old_tree, new_tree):
    warnings = []
    if not isinstance(old_tree, dict) or not isinstance(new_tree, dict):
        return warnings
    old_keys = set(presentation_modifier_snapshot(old_tree))
    new_keys = set(presentation_modifier_snapshot(new_tree))
    if old_keys != new_keys:
        warnings.append(
            'presentation modifiers were mounted or unmounted; '
            'always attach .sheet/.alert with is_presented instead of conditional wrapping'
        )
    return warnings


def annotate_tree_metadata(
    tree,
    *,
    change_kind,
    presentation_only,
    animation_type=None,
):
    if not isinstance(tree, dict):
        return tree
    props = dict(tree.get('props') or {})
    props['ui_change_kind'] = str(change_kind or 'content')
    props['presentation_only_update'] = bool(presentation_only)
    if animation_type:
        props['ui_animation_type'] = str(animation_type)
    else:
        props.pop('ui_animation_type', None)
    tree['props'] = props
    return tree


# ==================== Tier 4: Presentation Coordinator ====================

_BINDING_SUFFIX = {
    'sheet': 'sheet',
    'alert': 'alert',
    'confirmation_dialog': 'confirmation_dialog',
    'full_screen_cover': 'fsc',
    'popover': 'popover',
    'inspector': 'inspector',
    'navigation_destination': 'nav_dest',
}

_presentation_capture = threading.local()


def reset_presentation_binding_capture() -> None:
    _presentation_capture.reads = []


def note_presentation_state_read(state, field) -> None:
    if not getattr(_presentation_capture, 'active', False):
        return
    reads = getattr(_presentation_capture, 'reads', None)
    if reads is None:
        reads = []
        _presentation_capture.reads = reads
    reads.append((id(state), str(field)))


def begin_presentation_binding_capture() -> None:
    _presentation_capture.active = True
    _presentation_capture.reads = []


def end_presentation_binding_capture() -> None:
    _presentation_capture.active = False
    _presentation_capture.reads = []


def take_presentation_binding(is_presented_value, user_state) -> str | None:
    """Match the latest state read to a presentation modifier's is_presented value."""
    explicit_field = getattr(is_presented_value, 'field_name', None)
    explicit_binding = getattr(is_presented_value, 'binding_id', None)
    if explicit_binding and explicit_field:
        return str(explicit_field)
    reads = getattr(_presentation_capture, 'reads', None) or []
    if not user_state or not reads:
        return None
    state_id = id(user_state)
    target = bool(is_presented_value)
    for index in range(len(reads) - 1, -1, -1):
        read_state_id, field = reads[index]
        if read_state_id != state_id:
            continue
        try:
            if bool(user_state[field]) != target:
                continue
        except Exception:
            continue
        del reads[index]
        return field
    return None


def binding_key_for_modifier(node_id: str, mod_index: int, mod_type: str) -> str:
    suffix = _BINDING_SUFFIX.get(mod_type, mod_type)
    return f'{node_id}_m{mod_index}_{suffix}'


def _registry_entry(
    *,
    field: str,
    binding_key: str,
    node_id: str,
    mod_type: str,
    path: str,
    state_id,
    slot_kind: str,
    mod_index=None,
    binding_id=None,
    lazy_content=False,
    content_materialized=False,
    presentation_generation=0,
    presentation_slot_id='',
):
    return {
        'binding_key': binding_key,
        'node_id': node_id,
        'mod_index': mod_index,
        'mod_type': mod_type,
        'path': path,
        'state_id': state_id,
        'slot_kind': slot_kind,
        'binding_id': str(binding_id or ''),
        'lazy_content': bool(lazy_content),
        'content_materialized': bool(content_materialized),
        'presentation_generation': int(presentation_generation or 0),
        'presentation_slot_id': str(presentation_slot_id or ''),
    }


def build_presentation_registry(tree, *, state_id=None) -> dict[str, dict]:
    """Map ``show_*`` state fields to Swift presentation binding slots."""
    registry: dict[str, dict] = {}
    if not isinstance(tree, dict):
        return registry
    for path, node in _walk_nodes(tree):
        node_id = str(node.get('id') or path)
        node_type = str(node.get('type') or '')
        props = node.get('props') or {}
        if node_type in STANDALONE_PRESENTATION_VIEW_TYPES:
            field = props.get('presented_state_field')
            if field:
                suffix = 'popover' if node_type == 'popover' else node_type
                _append_registry_entry(registry, str(field), _registry_entry(
                    field=str(field),
                    binding_key=f'{node_id}_m0_{suffix}',
                    node_id=node_id,
                    mod_type=node_type,
                    path=path,
                    state_id=state_id,
                    slot_kind='node',
                    binding_id=props.get('binding_id'),
                    lazy_content=props.get('lazy_content'),
                    content_materialized=props.get('content_materialized'),
                    presentation_generation=props.get('presentation_generation'),
                    presentation_slot_id=props.get('presentation_slot_id'),
                ))
        for index, mod_type, modifier in _modifier_items(node):
            if mod_type not in PRESENTATION_MODIFIER_TYPES:
                continue
            field = modifier.get('presented_state_field')
            if not field:
                continue
            _append_registry_entry(registry, str(field), _registry_entry(
                field=str(field),
                binding_key=binding_key_for_modifier(node_id, index, mod_type),
                node_id=node_id,
                mod_type=mod_type,
                path=path,
                state_id=state_id,
                slot_kind='modifier',
                mod_index=index,
                binding_id=modifier.get('binding_id'),
                lazy_content=modifier.get('lazy_content'),
                content_materialized=modifier.get('content_materialized'),
                presentation_generation=modifier.get('presentation_generation'),
                presentation_slot_id=modifier.get('presentation_slot_id'),
            ))
    return registry


def _append_registry_entry(registry, field: str, entry: dict) -> None:
    """Keep the legacy primary-entry shape while retaining every binding.

    Older coordinator callers read ``registry[field]['binding_key']``.  The
    primary entry remains directly accessible, and ``slots`` carries all
    concrete native surfaces when one state field is intentionally reused.
    """
    existing = registry.get(field)
    if existing is None:
        primary = dict(entry)
        primary['slots'] = [dict(entry)]
        registry[field] = primary
        return
    slots = existing.setdefault('slots', [_entry_without_slots(existing)])
    binding_key = entry.get('binding_key')
    if any(slot.get('binding_key') == binding_key for slot in slots):
        return
    slots.append(dict(entry))


def _entry_without_slots(entry):
    return {key: value for key, value in entry.items() if key != 'slots'}


def _registry_slots(entry):
    if not isinstance(entry, dict):
        return ()
    slots = entry.get('slots')
    if isinstance(slots, list) and slots:
        return tuple(slot for slot in slots if isinstance(slot, dict))
    return (_entry_without_slots(entry),)


def registry_slot(registry, field, binding_key, binding_id=''):
    """Resolve one exact native presentation slot identity."""
    entry = (registry or {}).get(str(field))
    key = str(binding_key or '')
    owner = str(binding_id or '')
    if not entry or not key:
        return None
    for slot in _registry_slots(entry):
        if str(slot.get('binding_key') or '') != key:
            continue
        slot_owner = str(slot.get('binding_id') or '')
        if slot_owner != owner:
            continue
        return slot
    return None


def registry_contains_binding(registry, field, binding_key, binding_id='') -> bool:
    return registry_slot(registry, field, binding_key, binding_id) is not None


def registry_signature(registry) -> str:
    return json.dumps(registry or {}, sort_keys=True, ensure_ascii=False, default=str)


def can_coordinator_fast_path(changed_fields, registry) -> bool:
    if not registry:
        return False
    fields = tuple(changed_fields or ())
    if not fields:
        return False
    # Registry membership is authoritative.  Valid state names such as
    # ``modal_open`` must work even though they do not follow show_* naming.
    return all(str(name) in registry for name in fields)


def requires_lazy_materialization(registry, values, *, binding_ids=None) -> bool:
    """Return True when an opening edge needs Python to build callable content."""
    allowed_binding_ids = (
        {str(value) for value in binding_ids}
        if binding_ids is not None else None
    )
    for field, presented in (values or {}).items():
        if not presented:
            continue
        entry = (registry or {}).get(str(field))
        for slot in _registry_slots(entry):
            if (allowed_binding_ids is not None
                    and str(slot.get('binding_id') or '') not in allowed_binding_ids):
                continue
            if slot.get('lazy_content'):
                return True
    return False


def closed_lazy_slot_ids(registry, values) -> tuple[str, ...]:
    """Return stable callable-content slots affected by closing state edges."""
    result = []
    for field, presented in (values or {}).items():
        if presented:
            continue
        entry = (registry or {}).get(str(field))
        for slot in _registry_slots(entry):
            slot_id = str(slot.get('presentation_slot_id') or '')
            if slot.get('lazy_content') and slot_id:
                result.append(slot_id)
    return tuple(dict.fromkeys(result))


def split_presentation_fields(changed_fields):
    fields = tuple(changed_fields or ())
    presentation = tuple(
        name for name in fields if is_presentation_field(name)
    )
    content = tuple(name for name in fields if name not in presentation)
    return presentation, content


def patch_presentation_values(
    tree,
    registry,
    values: dict[str, bool],
    *,
    binding_ids=None,
):
    """Patch ``is_presented`` on registered modifiers without rebuilding body()."""
    if not isinstance(tree, dict) or not registry or not values:
        return tree
    cloned = copy.deepcopy(tree)
    allowed_binding_ids = (
        {str(value) for value in binding_ids}
        if binding_ids is not None else None
    )
    for field, presented in values.items():
        entry = registry.get(str(field))
        if not entry:
            continue
        for slot in _registry_slots(entry):
            if (allowed_binding_ids is not None
                    and str(slot.get('binding_id') or '') not in allowed_binding_ids):
                continue
            _patch_presentation_slot(cloned, slot, presented)
    return cloned


def patch_presentation_binding(
    tree,
    registry,
    *,
    field,
    binding_key,
    binding_id='',
    is_presented,
):
    """Patch exactly the native slot that emitted a lifecycle edge."""
    if not isinstance(tree, dict):
        return tree
    slot = registry_slot(registry, field, binding_key, binding_id)
    if slot is None:
        return tree
    cloned = copy.deepcopy(tree)
    _patch_presentation_slot(cloned, slot, is_presented)
    return cloned


def _patch_presentation_slot(tree, slot, presented):
    path = slot['path']
    node = _node_at_path(tree, path)
    if not isinstance(node, dict):
        return
    if slot.get('slot_kind') == 'node':
        props = dict(node.get('props') or {})
        props['is_presented'] = bool(presented)
        if not presented and props.get('lazy_content'):
            props.pop('content', None)
            props['content_materialized'] = False
        node['props'] = props
        return
    mod_index = slot.get('mod_index')
    if mod_index is None:
        return
    modifiers = node.get('modifiers') or []
    if mod_index >= len(modifiers):
        return
    modifier = modifiers[mod_index]
    if not isinstance(modifier, dict):
        return
    modifier['is_presented'] = bool(presented)
    if not presented and modifier.get('lazy_content'):
        modifier.pop('content', None)
        modifier['content_materialized'] = False


def _node_at_path(tree, path: str):
    if not isinstance(tree, dict):
        return None
    for candidate_path, node in _walk_nodes(tree):
        if candidate_path == path:
            return node
    return None


def coordinator_payload(
    updates: list[dict],
    *,
    animate: bool = True,
    animation_type=None,
    dismiss_all: bool = False,
    session_token: int | None = None,
    generation: int | None = None,
    transaction_id: int | None = None,
) -> str:
    payload = {
        'updates': updates,
        'animate': bool(animate),
        'change_kind': 'presentation',
        'dismiss_all': bool(dismiss_all),
    }
    if animation_type:
        payload['animation_type'] = str(animation_type)
    if session_token is not None:
        payload['session_token'] = int(session_token)
    if generation is not None:
        payload['generation'] = int(generation)
    if transaction_id is not None:
        payload['transaction_id'] = int(transaction_id)
    return json.dumps(payload, ensure_ascii=False)


def build_coordinator_updates(
    registry,
    values: dict[str, bool],
    *,
    binding_ids=None,
) -> list[dict]:
    payload = []
    allowed_binding_ids = (
        {str(value) for value in binding_ids}
        if binding_ids is not None else None
    )
    for field, presented in values.items():
        entry = registry.get(str(field))
        if not entry:
            continue
        for slot in _registry_slots(entry):
            if (allowed_binding_ids is not None
                    and str(slot.get('binding_id') or '') not in allowed_binding_ids):
                continue
            payload.append({
                'key': slot['binding_key'],
                'is_presented': bool(presented),
                'presented_state_field': str(field),
                'node_id': slot['node_id'],
                'mod_index': slot['mod_index'],
                'mod_type': slot['mod_type'],
                'binding_id': str(slot.get('binding_id') or ''),
            })
    return payload


def build_coordinator_updates_from_tree(registry, tree) -> list[dict]:
    """Build per-slot updates from the candidate tree, preserving owners."""
    payload = []
    for field, entry in (registry or {}).items():
        for slot in _registry_slots(entry):
            node = _node_at_path(tree, slot.get('path'))
            if not isinstance(node, dict):
                continue
            if slot.get('slot_kind') == 'node':
                presented = bool((node.get('props') or {}).get('is_presented'))
            else:
                index = slot.get('mod_index')
                modifiers = node.get('modifiers') or []
                if index is None or index >= len(modifiers):
                    continue
                modifier = modifiers[index]
                if not isinstance(modifier, dict):
                    continue
                presented = bool(modifier.get('is_presented'))
            payload.append({
                'key': slot['binding_key'],
                'is_presented': presented,
                'presented_state_field': str(field),
                'node_id': slot['node_id'],
                'mod_index': slot['mod_index'],
                'mod_type': slot['mod_type'],
                'binding_id': str(slot.get('binding_id') or ''),
            })
    return payload
