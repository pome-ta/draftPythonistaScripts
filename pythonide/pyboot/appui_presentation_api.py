"""Public presentation coordinator helpers for AppUI."""

from __future__ import annotations

import appui_presentation as _presentation


def present(field_name: str, *, state=None, value: bool = True) -> bool:
    """Present a registered sheet/alert by its ``show_*`` state field."""
    state = _resolve_state(state)
    if not _presentation.is_presentation_field(field_name):
        raise ValueError(f'{field_name!r} is not a presentation state field')
    setattr(state, field_name, bool(value))
    return True


def dismiss(field_name: str, *, state=None) -> bool:
    """Dismiss a registered presentation by its ``show_*`` state field."""
    return present(field_name, state=state, value=False)


def dismiss_all(*, state=None) -> bool:
    """Dismiss every currently presented registered slot."""
    from appui_impl_core import presentation_dismiss_all
    return presentation_dismiss_all(state=_resolve_state(state))


def _resolve_state(state):
    if state is not None:
        return state
    from appui_impl_core import _runtime_session
    session = _runtime_session
    if session.user_state is None:
        raise RuntimeError('No active AppUI state; pass state= explicitly')
    return session.user_state


__all__ = ['present', 'dismiss', 'dismiss_all']
