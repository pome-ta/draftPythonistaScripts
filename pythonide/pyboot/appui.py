"""Public facade for the appui SwiftUI bridge.

The implementation lives in ``appui_impl.py`` while this module stays small
and stable for user scripts that do ``import appui``.
"""

from appui_runtime import *  # noqa: F401,F403
from appui_state import *  # noqa: F401,F403
from appui_views import *  # noqa: F401,F403
from appui_runtime import get_native_lib

from appui_runtime import __all__ as _runtime_all
from appui_state import __all__ as _state_all
from appui_views import __all__ as _views_all

__all__ = _state_all + _runtime_all + _views_all + ['get_native_lib']
