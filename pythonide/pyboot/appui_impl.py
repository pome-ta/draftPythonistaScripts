"""Compatibility re-export layer for AppUI internals."""

from __future__ import annotations

import appui_impl_core as _core
import appui_impl_state as _state
import appui_impl_views as _views
import appui_contract_values as _contract_values
import appui_operations as _operations
import appui_resources as _resources
from appui_schema import APPUI_IMPL_EXPORTS


NavigationView = _views.NavigationStack
infinity = float("inf")

__all__ = list(APPUI_IMPL_EXPORTS)

_sources = (_core, _state, _views, _operations, _resources, _contract_values)
_missing = []
for _name in __all__:
    if _name in globals():
        continue
    for _module in _sources:
        if hasattr(_module, _name):
            globals()[_name] = getattr(_module, _name)
            break
    else:
        _missing.append(_name)

if _missing:
    raise RuntimeError(
        "appui_schema exports names missing from AppUI implementation modules: "
        + ", ".join(_missing)
    )

del _core, _state, _views, _operations, _resources, _contract_values
del _sources, _missing, _name
