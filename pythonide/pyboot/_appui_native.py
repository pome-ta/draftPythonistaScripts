"""Private AppUI native bridge hooks.

This module is intentionally separate from ``appui`` so user scripts and
agent-authored MiniApps do not learn private runtime entry points. Swift and
Python runtime modules may import these names when they need to cross the
native bridge boundary.
"""

from appui_impl_core import (
    _AURORA_BINDABLE_TYPES,
    _ContainerContext,
    _LIFECYCLE_DISMISSED_CALLBACK_ID,
    _OP_REMOVE_NODE,
    _aurora_active,
    _dispatch_native_callback,
    _get_aurora,
    _handle_callback,
    _hash_tree,
    _init_lib,
    _on_dismissed,
    _push_tree_diff,
    _register_callback,
    _register_session_resource,
    _register_teardown_callback,
    _sanitize_tree_for_json,
    _session_resource_snapshot,
    _schedule_rebuild,
    _schedule_rebuild_force,
    _trigger_hot_reload,
)

__all__ = [
    "_AURORA_BINDABLE_TYPES",
    "_ContainerContext",
    "_LIFECYCLE_DISMISSED_CALLBACK_ID",
    "_OP_REMOVE_NODE",
    "_aurora_active",
    "_dispatch_native_callback",
    "_get_aurora",
    "_handle_callback",
    "_hash_tree",
    "_init_lib",
    "_on_dismissed",
    "_push_tree_diff",
    "_register_callback",
    "_register_session_resource",
    "_register_teardown_callback",
    "_sanitize_tree_for_json",
    "_session_resource_snapshot",
    "_schedule_rebuild",
    "_schedule_rebuild_force",
    "_trigger_hot_reload",
]
