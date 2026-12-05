"""R7 owner-scoped operation adapter shared by native Python modules.

Existing synchronous facades remain source compatible.  New async entry
points use this adapter so cancellation, timeouts, partial results, byte
budgets, session teardown and structured errors have one implementation.
"""

from __future__ import annotations

import json
import inspect
import threading

import miniapp_execution_context as _execution_context

from appui_operations import (
    AppUIError,
    OperationHandle,
    OperationResult,
    ResourceBudget,
)


_MAX_MODULE_NAME_BYTES = 128
_MAX_OPERATION_NAME_BYTES = 128
_CONCURRENCY_LOCK = threading.Lock()
_ACTIVE_BY_OWNER_MODULE = {}


def _bounded_name(value, label, maximum):
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    value = value.strip().lower().replace("-", "_")
    if not value or "\x00" in value or len(value.encode("utf-8")) > maximum:
        raise ValueError(f"{label} is invalid")
    if not all(character.isalnum() or character in "._" for character in value):
        raise ValueError(f"{label} contains unsupported characters")
    return value


def owner_namespace():
    """Return a diagnostic namespace, never an authority token."""
    app_id = str(
        _execution_context.get("PYTHONIDE_MINIAPP_ID", "") or "host"
    ).strip()
    generation = str(
        _execution_context.get("PYTHONIDE_MINIAPP_GENERATION", "") or "0"
    ).strip()
    return f"miniapp:{app_id}:generation:{generation}"


def constrained_budget(
    value=None,
    *,
    max_bytes=None,
    timeout_seconds=None,
    max_concurrent=None,
):
    """Merge caller limits with module defaults without allowing widening."""
    requested = ResourceBudget.from_value(value)

    def tighter(requested_value, default_value):
        if requested_value is None:
            return default_value
        if default_value is None:
            return requested_value
        return min(requested_value, default_value)

    return ResourceBudget(
        max_bytes=tighter(requested.max_bytes, max_bytes),
        timeout_seconds=tighter(
            requested.timeout_seconds, timeout_seconds
        ),
        max_concurrent=tighter(requested.max_concurrent, max_concurrent),
    )


def _result_size(value):
    if value is None:
        return 0
    if hasattr(value, "to_dict") and callable(value.to_dict):
        value = value.to_dict()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(value)
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    try:
        return len(json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise AppUIError(
            "native_module.result",
            "result_not_serializable",
            "The native module returned a result that cannot cross the operation boundary.",
            details={"type": type(value).__name__},
        ) from exc


def _map_error(module, operation, error):
    if isinstance(error, AppUIError):
        return error
    code = getattr(error, "code", None)
    if code is None:
        code = type(error).__name__.lower()
    domain = getattr(error, "domain", None) or f"native_module.{module}"
    message = str(error) or f"{module}.{operation} failed"
    return AppUIError(
        str(domain),
        str(code),
        message,
        recoverable=str(code) in {
            "cancelled", "timeout", "timed_out", "busy", "unavailable",
            "temporarily_unavailable", "network_error",
        },
        details={"module": module, "operation": operation},
    )


def submit(
    module,
    operation,
    worker,
    *,
    cancel=None,
    budget=None,
    scope="session",
):
    """Run one legacy/native callable behind the R3 operation contract.

    ``worker`` may accept a single ``report_partial`` callable.  Zero-argument
    workers remain supported for simple adapters.  Cancellation is
    cooperative: the terminal handle changes immediately and ``cancel`` is
    invoked to stop the underlying native controller when one exists.
    """
    module = _bounded_name(module, "module name", _MAX_MODULE_NAME_BYTES)
    operation = _bounded_name(
        operation, "operation name", _MAX_OPERATION_NAME_BYTES
    )
    if not callable(worker):
        raise TypeError("worker must be callable")
    if cancel is not None and not callable(cancel):
        raise TypeError("cancel must be callable or None")
    budget = ResourceBudget.from_value(budget)
    cancelled = threading.Event()
    timer_box = {"timer": None}

    def cancel_underlying():
        cancelled.set()
        if callable(cancel):
            try:
                cancel()
            except Exception:
                pass

    handle = OperationHandle(cancel=cancel_underlying, scope=scope)
    concurrency_key = (owner_namespace(), module)
    concurrency_acquired = False
    if budget.max_concurrent is not None:
        with _CONCURRENCY_LOCK:
            active = _ACTIVE_BY_OWNER_MODULE.get(concurrency_key, 0)
            if active < budget.max_concurrent:
                _ACTIVE_BY_OWNER_MODULE[concurrency_key] = active + 1
                concurrency_acquired = True
        if not concurrency_acquired:
            handle._finish(OperationResult(
                "failed",
                error=AppUIError(
                    "native_module.operation",
                    "busy",
                    "The native module reached its concurrent operation limit.",
                    recoverable=True,
                    details={
                        "module": module,
                        "operation": operation,
                        "limit": budget.max_concurrent,
                    },
                ),
            ))
            return handle

    def release_concurrency():
        if not concurrency_acquired:
            return
        with _CONCURRENCY_LOCK:
            active = _ACTIVE_BY_OWNER_MODULE.get(concurrency_key, 0)
            if active <= 1:
                _ACTIVE_BY_OWNER_MODULE.pop(concurrency_key, None)
            else:
                _ACTIVE_BY_OWNER_MODULE[concurrency_key] = active - 1

    def enforce_size(value):
        size = _result_size(value)
        if budget.max_bytes is not None and size > budget.max_bytes:
            raise AppUIError(
                "appui.resource_budget",
                "response_too_large",
                "The native module result exceeded its byte budget.",
                recoverable=True,
                details={
                    "module": module,
                    "operation": operation,
                    "limit": budget.max_bytes,
                    "received": size,
                },
            )
        return value

    def report_partial(value):
        if cancelled.is_set() or handle.done():
            return False
        value = enforce_size(value)
        return handle._update(OperationResult(
            "running", value=value, partial=True
        ))

    # A worker receives one callable to preserve the simple report(value)
    # shape.  These read-only attributes let file-producing native bridges
    # correlate cancellation and budgets without exposing authority tokens.
    report_partial.operation_id = handle.id
    report_partial.budget = budget
    report_partial.is_cancelled = cancelled.is_set

    try:
        inspect.signature(worker).bind(report_partial)
        accepts_report = True
    except (TypeError, ValueError):
        try:
            inspect.signature(worker).bind()
            accepts_report = False
        except (TypeError, ValueError):
            accepts_report = True

    def time_out():
        if handle.done():
            return
        cancel_underlying()
        handle._finish(OperationResult(
            "timed_out",
            error=AppUIError(
                "native_module.operation",
                "timed_out",
                "The native module operation exceeded its time budget.",
                recoverable=True,
                details={"module": module, "operation": operation},
            ),
        ))

    def run():
        try:
            handle._update(OperationResult("running"))
            if cancelled.is_set() or handle.done():
                return
            value = worker(report_partial) if accepts_report else worker()
            value = enforce_size(value)
            if not cancelled.is_set():
                handle._finish(OperationResult("succeeded", value=value))
        except BaseException as error:
            if not cancelled.is_set():
                mapped = _map_error(module, operation, error)
                status = (
                    "budget_exceeded"
                    if mapped.domain == "appui.resource_budget" else "failed"
                )
                handle._finish(OperationResult(status, error=mapped))
        finally:
            timer = timer_box.get("timer")
            if timer is not None:
                timer.cancel()
            release_concurrency()

    if budget.timeout_seconds is not None:
        timer = threading.Timer(budget.timeout_seconds, time_out)
        timer.daemon = True
        timer_box["timer"] = timer
        timer.start()
    thread = threading.Thread(
        target=run,
        name=f"PythonIDE-{module}-{operation}",
        daemon=True,
    )
    thread.start()
    return handle


def unwrap(handle, *, timeout=None):
    if not isinstance(handle, OperationHandle):
        raise TypeError("handle must be an OperationHandle")
    return handle.result(timeout).unwrap()


__all__ = [
    "owner_namespace", "constrained_budget", "submit", "unwrap",
]
