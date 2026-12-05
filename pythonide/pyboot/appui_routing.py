"""Pure commit-route decision logic for AppUI rebuilds.

This module deliberately has **no** native/runtime/Aurora imports so the
routing contract is unit testable in isolation. The rebuild pipeline must
consult these helpers instead of inlining gate conditions, so that a
regression like "typing in a TextField falls back to a full JSON tree
replacement" is caught by a contract test rather than by users.

Background: a 'structural' change_kind (which is what a TextField text edit
produces, because the ``text`` prop is part of the structural signature) must
stay on the Aurora incremental fast path. Only 'presentation'/'navigation'
changes are routed away from Aurora, and those already force ``animated=True``.
"""

from __future__ import annotations

# change_kinds that are eligible for the Aurora incremental diff fast path.
# 'content' and 'structural' are intentionally BOTH included: typing mutates a
# prop and is classified 'structural', yet must not drop to full rebuild.
AURORA_DIFF_CHANGE_KINDS = frozenset({"content", "structural"})

# change_kinds handled by the presentation coordinator / animated path.
PRESENTATION_CHANGE_KINDS = frozenset({"presentation", "navigation"})

# Full-rebuild reasons that are *expected* and safe: the first mount has no
# previous tree to diff against. Animation now travels inside the same native
# transaction and is no longer a reason to replace the complete tree. Any
# other full rebuild on an established tree is a
# reconciler gap that risks clobbering live input, so it must be loud.
EXPECTED_FULL_REBUILD_REASONS = frozenset({
    "first_mount",
    # Callable sheet/popover content is absent while closed. Its opening edge
    # intentionally installs a new native subtree and cannot be a Boolean-only
    # coordinator patch.
    "presentation_materialization",
})


def aurora_diff_eligible(
    *,
    change_kind: str,
    animated: bool,
    has_previous_tree: bool,
    aurora_active: bool,
) -> bool:
    """Return True when the Aurora incremental diff should be attempted.

    The result is the deterministic *eligibility* decision (whether the diff
    path is tried), independent of whether the diff itself ends up succeeding.
    This is the exact gate that regressed and is what the contract test pins.
    """
    return (
        change_kind in AURORA_DIFF_CHANGE_KINDS
        and has_previous_tree
        and aurora_active
    )


def forces_animation(change_kind: str) -> bool:
    """Presentation/navigation changes always animate (and thus skip Aurora)."""
    return change_kind in PRESENTATION_CHANGE_KINDS


def is_unexpected_full_rebuild(reason: str) -> bool:
    """Return True when a full-JSON rebuild indicates a reconciler regression.

    ``first_mount`` rebuilds are by-design. Everything else
    (``diff_failed`` / ``diff_not_attempted`` / unknown) means the incremental
    path that should have preserved live input was skipped or failed — exactly
    the condition behind the TextField "jumping text" bug. Treat it as loud so
    a regression surfaces in telemetry instead of in user reports.
    """
    return reason not in EXPECTED_FULL_REBUILD_REASONS


def expected_route(
    *,
    change_kind: str,
    animated: bool,
    has_previous_tree: bool,
    aurora_active: bool,
    diff_succeeded: bool,
    coordinator_succeeded: bool,
    is_noop: bool = False,
) -> str:
    """Resolve the canonical commit route for a fully-evaluated rebuild.

    Returns one of: ``noop`` / ``tree_diff`` / ``coordinator`` /
    ``full_rebuild``. Mirrors the terminal branches of the rebuild pipeline so
    tests can assert the contract without a live runtime.
    """
    if is_noop:
        return "noop"
    if aurora_diff_eligible(
        change_kind=change_kind,
        animated=animated,
        has_previous_tree=has_previous_tree,
        aurora_active=aurora_active,
    ) and diff_succeeded:
        return "tree_diff"
    if coordinator_succeeded:
        return "coordinator"
    return "full_rebuild"


__all__ = [
    "AURORA_DIFF_CHANGE_KINDS",
    "PRESENTATION_CHANGE_KINDS",
    "EXPECTED_FULL_REBUILD_REASONS",
    "aurora_diff_eligible",
    "forces_animation",
    "is_unexpected_full_rebuild",
    "expected_route",
]
