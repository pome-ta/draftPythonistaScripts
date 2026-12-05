"""Session-owned execution lane for AppUI user callbacks.

Native ingress and lifecycle events must never wait for user Python code.  The
executor owns a dedicated asyncio loop, serializes user callbacks, supports
real awaitables, and provides cooperative cancellation for SwiftUI ``task``
and ``refreshable`` operations.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import threading
from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class CallbackWork:
    session_token: int
    generation: int
    callback_id: str
    invoke: Callable[[], Any]
    validate: Callable[[], bool] | None = None
    request_id: str | None = None
    complete: Callable[[str, str | None], None] | None = None


class SessionCallbackExecutor:
    """Bounded, serial, cancellable callback executor for one run epoch."""

    _abandoned_lock = threading.RLock()
    _abandoned: set["SessionCallbackExecutor"] = set()
    _maximum_abandoned = 4

    def __init__(self, session_token: int, generation: int, capacity: int = 1024):
        self._assert_executor_capacity()
        self.session_token = int(session_token)
        self.generation = int(generation)
        self.capacity = max(1, int(capacity))
        self._lock = threading.RLock()
        self._ready = threading.Event()
        self._stopped = False
        self._pending = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._exclusive_released: asyncio.Event | None = None
        self._exclusive_owner: asyncio.Task | None = None
        self._exclusive_depth = 0
        self._deferred_controls: list[Callable[[], Any]] = []
        self._futures: set[concurrent.futures.Future] = set()
        self._requests: dict[str, concurrent.futures.Future] = {}
        self._cancel_tombstones: dict[str, None] = {}
        self._maximum_cancel_tombstones = 2_048
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"AppUICallbacks-{self.session_token}",
            daemon=True,
        )
        # AppUI's scoped Thread.start hook consumes this without coupling this
        # executor module back to the runtime session singleton.
        self._thread._appui_forced_epoch_provenance = (
            self.session_token,
            self.generation,
        )
        self._thread.start()
        if not self._ready.wait(timeout=2.0):
            raise RuntimeError("AppUI callback executor failed to start")

    @classmethod
    def _assert_executor_capacity(cls) -> None:
        with cls._abandoned_lock:
            cls._abandoned = {
                executor for executor in cls._abandoned
                if executor._thread.is_alive()
            }
            if len(cls._abandoned) >= cls._maximum_abandoned:
                raise RuntimeError(
                    "Too many non-cooperative AppUI callbacks are still "
                    "running; restart the MiniApp runtime before launching "
                    "another app"
                )

    @property
    def pending_count(self) -> int:
        with self._lock:
            return self._pending

    def owns_current_thread(self) -> bool:
        """Return whether the caller is executing on this epoch's actor."""
        return threading.current_thread() is self._thread

    def begin_exclusive_transaction(self) -> bool:
        """Prevent other callback/control segments entering across an await."""
        if not self.owns_current_thread():
            return False
        task = asyncio.current_task(loop=self._loop)
        if task is None:
            return False
        if self._exclusive_owner is task:
            self._exclusive_depth += 1
            return True
        if self._exclusive_owner is not None:
            return False
        self._exclusive_owner = task
        self._exclusive_depth = 1
        if self._exclusive_released is not None:
            self._exclusive_released.clear()
        return True

    def end_exclusive_transaction(self) -> None:
        if not self.owns_current_thread():
            return
        task = asyncio.current_task(loop=self._loop)
        if task is None or self._exclusive_owner is not task:
            return
        self._exclusive_depth -= 1
        if self._exclusive_depth > 0:
            return
        self._exclusive_owner = None
        self._exclusive_depth = 0
        if self._exclusive_released is not None:
            self._exclusive_released.set()
        deferred = self._deferred_controls
        self._deferred_controls = []
        loop = self._loop
        if loop is not None:
            for callback in deferred:
                loop.call_soon(self._run_control, callback)

    def state_mutation_allowed(self) -> bool:
        if not self.owns_current_thread() or self._exclusive_owner is None:
            return True
        return asyncio.current_task(loop=self._loop) is self._exclusive_owner

    def submit(self, work: CallbackWork) -> bool:
        cancelled_before_submit = False
        with self._lock:
            if self._stopped or self._loop is None or self._pending >= self.capacity:
                return False
            if (work.request_id
                    and work.request_id in self._cancel_tombstones):
                self._cancel_tombstones.pop(work.request_id, None)
                cancelled_before_submit = True
            if cancelled_before_submit:
                future = None
            else:
                self._pending += 1
                loop = self._loop
                future = asyncio.run_coroutine_threadsafe(
                    self._execute(work),
                    loop,
                )
                self._futures.add(future)
                if work.request_id:
                    self._requests[work.request_id] = future
        if cancelled_before_submit:
            if work.complete is not None:
                work.complete("cancelled", None)
            return True
        future.add_done_callback(lambda completed: self._finished(work, completed))
        return True

    def cancel(self, request_id: str) -> bool:
        request_id = str(request_id)
        with self._lock:
            future = self._requests.get(request_id)
            if future is None and not self._stopped:
                self._cancel_tombstones[request_id] = None
                while (len(self._cancel_tombstones)
                       > self._maximum_cancel_tombstones):
                    oldest = next(iter(self._cancel_tombstones))
                    self._cancel_tombstones.pop(oldest, None)
                return True
        if future is None:
            return False
        return future.cancel()

    def call_soon(self, callback: Callable[[], Any]) -> bool:
        """Enqueue trusted runtime work on this epoch's event-loop actor.

        Runtime work has a separate lane from the bounded user-callback
        mailbox: a saturated application must not be able to starve its own
        lifecycle or reconciler.  The wrapper re-checks the stopped flag on
        the actor thread so a callback queued immediately before ``stop()``
        cannot enter the next run epoch.
        """
        with self._lock:
            if self._stopped or self._loop is None:
                return False
            loop = self._loop
        loop.call_soon_threadsafe(self._run_control, callback)
        return True

    def call_later(self, delay: float, callback: Callable[[], Any]) -> bool:
        """Schedule trusted runtime work without blocking the actor thread."""
        delay = max(0.0, float(delay))
        with self._lock:
            if self._stopped or self._loop is None:
                return False
            loop = self._loop

        def install_timer() -> None:
            with self._lock:
                if self._stopped:
                    return
            loop.call_later(delay, self._run_control, callback)

        loop.call_soon_threadsafe(install_timer)
        return True

    def stop(self) -> None:
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            futures = tuple(self._futures)
            loop = self._loop
            self._cancel_tombstones.clear()
        for future in futures:
            future.cancel()
        if loop is not None:
            loop.call_soon_threadsafe(self._cancel_loop_tasks)
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=0.005)
        if self._thread.is_alive():
            with self._abandoned_lock:
                self._abandoned.add(self)

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lock:
            self._loop = loop
            self._exclusive_released = asyncio.Event()
            self._exclusive_released.set()
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()
            with self._abandoned_lock:
                self._abandoned.discard(self)

    async def _execute(self, work: CallbackWork) -> None:
        with self._lock:
            if self._stopped:
                raise asyncio.CancelledError
        await self._wait_for_exclusive_access()
        if work.validate is not None and not work.validate():
            raise asyncio.CancelledError
        # The event loop naturally serializes synchronous Python sections.
        # Awaiting tasks yield cooperatively, allowing buttons, gestures, and
        # lifecycle-adjacent user work to continue while `.task` is suspended.
        result = work.invoke()
        if inspect.isawaitable(result):
            await self._drive_awaitable_segments(result)

    async def _drive_awaitable_segments(self, awaitable: Any) -> Any:
        """Resume user coroutines only after crossing the transaction gate.

        A callback can start, suspend, and become runnable before another
        callback opens an async AppUI transaction.  Letting asyncio resume the
        original coroutine directly would execute its next synchronous Python
        segment inside the other callback's transaction.  Deferring individual
        state methods cannot preserve synchronous return values (`pop`,
        `setdefault`, augmented assignment, and user-defined mutators).

        Driving the coroutine one suspension at a time moves the gate to the
        only general boundary available in Python: every await resumption.  No
        user operation is replayed, and normal return/exception/cancellation
        semantics remain intact.
        """
        iterator = awaitable.__await__()
        started = False
        send_value: Any = None
        pending_error: BaseException | None = None
        try:
            while True:
                try:
                    await self._wait_for_exclusive_access()
                except BaseException as error:
                    if not started:
                        raise
                    pending_error = error

                try:
                    if pending_error is None:
                        yielded = iterator.send(send_value)
                    else:
                        error = pending_error
                        pending_error = None
                        yielded = iterator.throw(
                            type(error),
                            error,
                            error.__traceback__,
                        )
                    started = True
                except StopIteration as completed:
                    return completed.value

                send_value = None
                if yielded is None:
                    try:
                        await asyncio.sleep(0)
                    except BaseException as error:
                        pending_error = error
                    continue
                if not inspect.isawaitable(yielded):
                    raise RuntimeError(
                        "AppUI callback yielded a non-awaitable object: "
                        f"{type(yielded).__name__}"
                    )

                # A Future marks itself as already consumed while its parent
                # coroutine yields it.  The executor becomes that parent for
                # one segment, so clear the private protocol bit just as
                # asyncio.Task does before installing its wakeup callback.
                if getattr(yielded, "_asyncio_future_blocking", False):
                    yielded._asyncio_future_blocking = False
                try:
                    send_value = await yielded
                except BaseException as error:
                    pending_error = error
        finally:
            # If cancellation happens before the first segment, or an invalid
            # awaitable escapes, close the user iterator so context managers
            # and async-generator finalizers do not leak session resources.
            if not started:
                close = getattr(iterator, "close", None)
                if callable(close):
                    close()

    def _run_control(self, callback: Callable[[], Any]) -> None:
        with self._lock:
            if self._stopped:
                return
        if self._exclusive_owner is not None:
            self._deferred_controls.append(callback)
            return
        callback()

    async def _wait_for_exclusive_access(self) -> None:
        while True:
            owner = self._exclusive_owner
            current = asyncio.current_task(loop=self._loop)
            if owner is None or owner is current:
                return
            released = self._exclusive_released
            if released is None:
                await asyncio.sleep(0)
            else:
                await released.wait()

    def _finished(
        self,
        work: CallbackWork,
        future: concurrent.futures.Future,
    ) -> None:
        with self._lock:
            self._futures.discard(future)
            if work.request_id and self._requests.get(work.request_id) is future:
                self._requests.pop(work.request_id, None)
            self._pending = max(0, self._pending - 1)
        status = "completed"
        message = None
        if future.cancelled():
            status = "cancelled"
        else:
            try:
                future.result()
            except concurrent.futures.CancelledError:
                status = "cancelled"
            except BaseException as exc:  # delivered to the runtime diagnostic lane
                status = "failed"
                message = str(exc) or exc.__class__.__name__
        if work.complete is not None:
            work.complete(status, message)

    def _cancel_loop_tasks(self) -> None:
        loop = self._loop
        if loop is None:
            return
        for task in asyncio.all_tasks(loop):
            task.cancel()
        self._deferred_controls = []
        # A synchronous callback cannot be interrupted safely.  For an idle or
        # cooperatively-cancelled loop, stop after cancellation callbacks run.
        loop.call_soon(loop.stop)


__all__ = ["CallbackWork", "SessionCallbackExecutor"]
