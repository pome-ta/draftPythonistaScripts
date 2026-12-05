"""Lightweight AppUI diagnostics counters.

The runtime uses this module to make compatibility fallbacks observable while
AppUI migrates toward schema-backed strict validation and typed fast paths.
"""

from __future__ import annotations

import os
import threading
import time
from collections import Counter, deque
from contextlib import contextmanager
from typing import Any


_lock = threading.Lock()
_counters: Counter[str] = Counter()
_metrics: Counter[str] = Counter()
_events = deque(maxlen=256)

# Phase A: sampled timing spans, keyed by stable label. We keep a bounded ring
# of recent millisecond samples per label so before/after refactor comparisons
# survive and so the hot path never grows unbounded memory.
_TIMING_RING = 512
_timings: dict[str, deque] = {}

# Canonical commit routes. Keeping the set explicit makes the fast-path hit
# rate unambiguous instead of inferring it from scattered event names.
ROUTE_FULL_REBUILD = "full_rebuild"
ROUTE_TREE_DIFF = "tree_diff"
ROUTE_COORDINATOR = "coordinator"
ROUTE_DYNAMIC_SLOT = "dynamic_slot"
ROUTE_NOOP = "noop"

_FAST_PATH_ROUTES = frozenset(
    {ROUTE_TREE_DIFF, ROUTE_COORDINATOR, ROUTE_DYNAMIC_SLOT}
)


def strict_enabled() -> bool:
    value = os.environ.get("APPUI_STRICT_DIAGNOSTICS", "")
    return value.lower() in {"1", "true", "yes", "on", "strict"}


def record(event: str, **fields: Any) -> None:
    with _lock:
        _counters[event] += 1
        _events.append((event, dict(fields)))


def record_route(route: str, **fields: Any) -> None:
    """Record which commit path an update actually took.

    This is the single source of truth for the fast-path hit rate. Every
    terminal branch of the rebuild pipeline must call this exactly once.
    """
    with _lock:
        _counters[f"route.{route}"] += 1
        if route == ROUTE_FULL_REBUILD:
            _counters["appui.full_rebuild.count"] += 1
            _counters["appui.fast_path.miss"] += 1
        elif route in _FAST_PATH_ROUTES:
            _counters["appui.fast_path.hit"] += 1
            if route == ROUTE_TREE_DIFF:
                _counters["appui.tree_diff.count"] += 1
        _events.append((f"route.{route}", dict(fields)))


def record_timing(label: str, ms: float) -> None:
    with _lock:
        ring = _timings.get(label)
        if ring is None:
            ring = deque(maxlen=_TIMING_RING)
            _timings[label] = ring
        ring.append(float(ms))


@contextmanager
def span(label: str):
    """Measure wall time for a pipeline stage and store it as a sample.

    Cheap enough for the hot path: a single perf_counter pair plus a bounded
    deque append. No allocation per call beyond the sample float.
    """
    start = time.perf_counter()
    try:
        yield
    finally:
        record_timing(label, (time.perf_counter() - start) * 1000.0)


def _percentile(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac


def timing_summary() -> dict[str, dict[str, float]]:
    with _lock:
        rings = {label: list(ring) for label, ring in _timings.items()}
    summary: dict[str, dict[str, float]] = {}
    for label, samples in rings.items():
        summary[label] = {
            "count": len(samples),
            "p50": round(_percentile(samples, 50), 4),
            "p95": round(_percentile(samples, 95), 4),
            "p99": round(_percentile(samples, 99), 4),
            "max": round(max(samples), 4) if samples else 0.0,
        }
    return summary


def native_kernel_snapshot() -> dict[str, Any]:
    """Read the bounded Swift/C pipeline telemetry when running in the app.

    Desktop unit tests and older hosts do not export this symbol, so absence is
    intentionally reported as an empty mapping instead of becoming a runtime
    compatibility failure.
    """
    try:
        import ctypes
        import json

        library = ctypes.CDLL(None)
        copy_json = library.appui_kernel_telemetry_copy_json
        copy_json.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_int32]
        copy_json.restype = ctypes.c_int32
        required = int(copy_json(None, 0))
        if required <= 0 or required > 1_048_576:
            return {}
        buffer = (ctypes.c_uint8 * required)()
        copied = int(copy_json(buffer, required))
        if copied != required:
            return {}
        payload = json.loads(bytes(buffer).decode("utf-8"))
        if not isinstance(payload, dict):
            return {}
        if payload.get("schema") != "pythonide.appui.native_kernel_telemetry.v1":
            return {}
        return payload
    except Exception:
        return {}


def _reset_native_kernel_telemetry() -> None:
    try:
        import ctypes

        reset_native = ctypes.CDLL(None).appui_kernel_telemetry_reset
        reset_native.argtypes = []
        reset_native.restype = None
        reset_native()
    except Exception:
        pass


def routing_summary() -> dict[str, Any]:
    """Roll up commit routes into an unambiguous fast-path hit rate."""
    with _lock:
        routes = {
            key.removeprefix("route."): value
            for key, value in _counters.items()
            if key.startswith("route.")
        }
        fallback_counts = {
            key.removeprefix("fallback."): value
            for key, value in _counters.items()
            if key.startswith("fallback.") and key != "fallback"
        }
        unexpected_total = _counters.get("unexpected_full_rebuild", 0)
        unexpected_reasons = {
            key.removeprefix("unexpected_full_rebuild."): value
            for key, value in _counters.items()
            if key.startswith("unexpected_full_rebuild.")
            and key != "unexpected_full_rebuild"
        }
    committed = {k: v for k, v in routes.items() if k != ROUTE_NOOP}
    total_commits = sum(committed.values())
    fast_hits = sum(committed.get(r, 0) for r in _FAST_PATH_ROUTES)
    full_rebuilds = committed.get(ROUTE_FULL_REBUILD, 0)
    hit_rate = (fast_hits / total_commits) if total_commits else 0.0
    return {
        "routes": routes,
        "total_commits": total_commits,
        "fast_path_hits": fast_hits,
        "full_rebuilds": full_rebuilds,
        "fast_path_hit_rate": round(hit_rate, 4),
        "fallback_counts": fallback_counts,
        # Loud regression gate: must stay 0 across input-bearing flows.
        "unexpected_full_rebuilds": unexpected_total,
        "unexpected_full_rebuild_reasons": unexpected_reasons,
    }


def add_metric(name: str, value: int | float = 1) -> None:
    with _lock:
        _metrics[name] += value


def add_metrics(prefix: str, values: dict[str, int | float]) -> None:
    with _lock:
        for key, value in values.items():
            _metrics[f"{prefix}.{key}"] += value


def record_fallback(reason: str, **fields: Any) -> None:
    if not isinstance(reason, str) or not reason.strip():
        reason = "unknown"
    record("fallback", reason=reason, **fields)
    record(f"fallback.{reason}", **fields)


def record_unexpected_full_rebuild(reason: str, **fields: Any) -> None:
    """Record a full-JSON rebuild that should not have happened.

    These are reconciler gaps (diff skipped/failed on an established tree) that
    can clobber live user input. Kept on a dedicated, prominent counter so the
    regression gate can assert ``unexpected_full_rebuild == 0`` for input flows.
    """
    record("unexpected_full_rebuild", reason=reason, **fields)
    record(f"unexpected_full_rebuild.{reason}", **fields)


def snapshot() -> dict[str, Any]:
    with _lock:
        return {
            "counters": dict(_counters),
            "metrics": dict(_metrics),
            "events": list(_events),
        }


def debug_report(*, include_events: bool = True, event_limit: int = 80) -> dict[str, Any]:
    """Return a stable AppUI runtime report for tests and developer tooling."""
    diagnostics = snapshot()
    try:
        import appui_events as _runtime_events

        runtime_events = _runtime_events.snapshot()["events"]
    except Exception:
        runtime_events = []

    route_counts: Counter[str] = Counter()
    rebuild_reasons: Counter[str] = Counter()
    route_events: list[dict[str, Any]] = []
    fast_path_routes = {
        "aurora_binary",
        "aurora_bound_callback",
        "aurora_prop",
        "aurora_update_props",
        "dynamic_slot",
        "fast_path",
    }

    for event in runtime_events:
        payload = event.get("payload") if isinstance(event, dict) else None
        if not isinstance(payload, dict):
            continue
        route = payload.get("route")
        if not isinstance(route, str):
            continue
        route_counts[route] += 1
        if route == "rebuild":
            reason = payload.get("reason") or "unknown"
            rebuild_reasons[str(reason)] += 1
        route_events.append(event)

    counters = diagnostics.get("counters", {})
    metrics = diagnostics.get("metrics", {})
    fallback_counts = {
        key.removeprefix("fallback."): value
        for key, value in counters.items()
        if key.startswith("fallback.")
    }

    report = {
        "schema": "pythonide.appui.debug_report.v1",
        "summary": {
            "event_count": len(runtime_events),
            "diagnostic_event_count": len(diagnostics.get("events", [])),
            "route_counts": dict(route_counts),
            "rebuild_reasons": dict(rebuild_reasons),
            "fallback_counts": fallback_counts,
            "fast_path_hits": sum(route_counts.get(route, 0) for route in fast_path_routes),
            "rebuild_routes": route_counts.get("rebuild", 0),
            "dynamic_slot_push_success": metrics.get("dynamic_slot.push.success", 0),
            "dynamic_slot_push_miss": counters.get("dynamic_slot.push.miss", 0),
            "tree_diff_success": counters.get("tree_diff.success", 0),
            "tree_diff_miss": counters.get("tree_diff.miss", 0),
            "tree_diff_batch_count": metrics.get("tree_diff.batch.count", 0),
            "tree_diff_batch_success": metrics.get("tree_diff.batch.success", 0),
            "tree_diff_batch_failure": metrics.get("tree_diff.batch.failure", 0),
            "tree_diff_batch_planned_ops": metrics.get("tree_diff.batch.planned_total", 0),
            "tree_diff_batch_c_ops": metrics.get("tree_diff.batch.op_total", 0),
            "tree_diff_batch_body_bytes": metrics.get("tree_diff.batch.body_bytes", 0),
            "tree_diff_children_keyed": metrics.get("tree_diff.children.keyed", 0),
            "tree_diff_children_positional": metrics.get("tree_diff.children.positional", 0),
            "tree_diff_opcode_counts": {
                "set_prop": metrics.get("tree_diff.batch.op.set_prop", 0),
                "set_mod": metrics.get("tree_diff.batch.op.set_mod", 0),
                "update_props": metrics.get("tree_diff.batch.op.update_props", 0),
                "remove": metrics.get("tree_diff.batch.op.remove", 0),
                "move": metrics.get("tree_diff.batch.op.move", 0),
                "insert": metrics.get("tree_diff.batch.op.insert", 0),
            },
            "canonical": {
                "full_rebuild_count": counters.get("appui.full_rebuild.count", 0),
                "tree_diff_count": counters.get("appui.tree_diff.count", 0),
                "fast_path_hit": counters.get("appui.fast_path.hit", 0),
                "fast_path_miss": counters.get("appui.fast_path.miss", 0),
                "c_batch_count": metrics.get("appui.c_batch.count", 0),
                "c_op_count": metrics.get("appui.c_op.count", 0),
                "buffer_overflow": counters.get("appui.buffer_overflow", 0),
                "dropped_op": counters.get("appui.dropped_op", 0),
                "binding_cycle": counters.get("appui.binding_cycle", 0),
            },
        },
        "diagnostics": diagnostics,
        "routing": routing_summary(),
        "timing": timing_summary(),
        "native_kernel": native_kernel_snapshot(),
    }
    if include_events:
        report["runtime_events"] = runtime_events[-event_limit:]
        report["route_events"] = route_events[-event_limit:]
    return report


def reset() -> None:
    with _lock:
        _counters.clear()
        _metrics.clear()
        _events.clear()
        _timings.clear()
    _reset_native_kernel_telemetry()


__all__ = [
    "strict_enabled",
    "record",
    "record_route",
    "record_timing",
    "span",
    "timing_summary",
    "native_kernel_snapshot",
    "routing_summary",
    "add_metric",
    "add_metrics",
    "debug_report",
    "record_fallback",
    "record_unexpected_full_rebuild",
    "snapshot",
    "reset",
    "ROUTE_FULL_REBUILD",
    "ROUTE_TREE_DIFF",
    "ROUTE_COORDINATOR",
    "ROUTE_DYNAMIC_SLOT",
    "ROUTE_NOOP",
]
