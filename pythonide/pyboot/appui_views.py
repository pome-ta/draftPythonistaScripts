"""Schema-driven view and component exports for appui."""

from __future__ import annotations

import appui_impl_views as _impl
from appui_schema import VIEW_MODULE_EXPORTS


__all__ = list(VIEW_MODULE_EXPORTS)

_missing = []
for _name in __all__:
    try:
        globals()[_name] = getattr(_impl, _name)
    except AttributeError:
        _missing.append(_name)

if _missing:
    raise RuntimeError(
        "appui_schema exports names missing from appui_impl_views: "
        + ", ".join(_missing)
    )

del _impl, _missing, _name
