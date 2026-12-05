"""
appui_impl — Python SwiftUI Bridge internals
用 Python 声明式语法创建原生 SwiftUI 界面

用法:
    import appui

    state = appui.State(count=0)

    def body():
        return appui.VStack([
            appui.Text(f"计数: {state.count}").font("title").bold(),
            appui.Button("+1", action=lambda: setattr(state, 'count', state.count + 1))
                .button_style("bordered_prominent"),
        ], spacing=16).padding()

    appui.run(body, state=state)
"""

from __future__ import annotations

import ctypes
import asyncio as _asyncio
import contextvars as _contextvars
import contextlib as _contextlib
import copy as _copy
import hashlib as _hashlib
import json
import math
import stat as _stat
import threading
import sys
import os as _os
import weakref as _weakref
import inspect as _inspect
import struct as _struct

import appui_diagnostics as _diagnostics
import appui_events as _events
import appui_presentation as _presentation
import appui_routing as _routing
import miniapp_import_runtime as _miniapp_import_runtime
import miniapp_event_contract as _miniapp_event_contract
import miniapp_execution_context as _miniapp_execution_context
from appui_contract_values import normalize_callback
from appui_semantics import Animation, Gesture, Namespace, Transition
from appui_dependencies import (
    abort_generation,
    begin_generation,
    capture_body_reads,
    commit_generation,
)
from appui_lowering import (
    lower_tree_to_typed_ir,
    thaw_typed_value,
    typed_modifier_slot_changes,
    typed_slot_changes,
)
from appui_schema import AURORA_BINDABLE_TYPES as _SCHEMA_AURORA_BINDABLE_TYPES
from appui_callback_executor import CallbackWork, SessionCallbackExecutor


def _get_state_module():
    import appui_impl_state as _state_mod
    return _state_mod


def _get_views_module():
    import appui_impl_views as _views_mod
    return _views_mod


def _mark_presentation_fields_animated(fields):
    names = tuple(fields or ())
    if not names:
        return
    session = _runtime_session
    registry = session.presentation_registry or {}
    if not any(
        _presentation.is_presentation_field(name) or str(name) in registry
        for name in names
    ):
        return
    with session.rebuild_lock:
        # Legacy MiniApps sometimes mount the presentation modifier only after
        # a show_* flag becomes true, so no registry entry exists at the time
        # of the first tap.  Still commit that callback immediately; the Swift
        # bridge owns any required post-system-modal settling delay.
        mutation = _callback_mutation_context.get()
        if mutation is not None:
            with mutation.lock:
                mutation.has_presentation_change = True
        if session.animate_next is None:
            session.animate_next = _presentation.presentation_animation_kind('presentation')


def _partition_presentation_fields(fields):
    """Split fields using the mounted registry, with legacy names as fallback."""
    registry = _runtime_session.presentation_registry or {}
    presentation_fields = []
    content_fields = []
    for field in fields or ():
        if str(field) in registry or _presentation.is_presentation_field(field):
            presentation_fields.append(field)
        else:
            content_fields.append(field)
    return tuple(presentation_fields), tuple(content_fields)

# ==================== Process-level Native Cache ====================

_lib = None
_aurora_mod = None  # lazy import of aurora module
_session_identity_lock = threading.Lock()
_next_session_token = 1
_NO_CALLBACK_VALUE = object()
_thread_epoch_context = _contextvars.ContextVar(
    'appui_thread_epoch',
    default=None,
)
_thread_provenance_hook_lock = threading.Lock()
_thread_provenance_hook_installed = False
_original_thread_start = threading.Thread.start


def _install_thread_provenance_hook():
    """Tag Python threads with the immutable MiniApp epoch that created them.

    This preserves existing ``threading.Thread``/ThreadPool code while making
    a late write from an abandoned run rejectable.  Threads started outside an
    AppUI run keep normal Python behavior.
    """
    global _thread_provenance_hook_installed
    with _thread_provenance_hook_lock:
        if _thread_provenance_hook_installed:
            return

        def start_with_appui_epoch(thread, *args, **kwargs):
            provenance = getattr(
                thread,
                '_appui_forced_epoch_provenance',
                None,
            ) or _thread_epoch_context.get()
            if provenance is not None and not getattr(
                thread, '_appui_epoch_wrapped', False
            ):
                original_run = thread.run

                def run_with_appui_epoch(*run_args, **run_kwargs):
                    token = _thread_epoch_context.set(provenance)
                    try:
                        return original_run(*run_args, **run_kwargs)
                    finally:
                        _thread_epoch_context.reset(token)

                thread.run = run_with_appui_epoch
                thread._appui_epoch_wrapped = True
                thread._appui_epoch_provenance = provenance
            return _original_thread_start(thread, *args, **kwargs)

        threading.Thread.start = start_with_appui_epoch
        _thread_provenance_hook_installed = True


def _allocate_session_token():
    global _next_session_token
    with _session_identity_lock:
        token = _next_session_token
        _next_session_token += 1
        if _next_session_token > 0xFFFFFFFFFFFFFFFF:
            _next_session_token = 1
        return token


def _invoke_transaction_completion(callback, status):
    try:
        _invoke_compatible_callable(callback, status)
    except Exception:
        _diagnostics.record(
            'ui_transaction.completion_failed',
            status=str(status),
        )


def _invoke_compatible_callable(callback, *preferred_args):
    """Select a compatible callback signature, then invoke exactly once."""
    try:
        signature = _inspect.signature(callback)
    except (TypeError, ValueError):
        return callback(*preferred_args)
    try:
        signature.bind(*preferred_args)
    except TypeError as preferred_error:
        try:
            signature.bind()
        except TypeError:
            raise preferred_error
        return callback()
    else:
        return callback(*preferred_args)


def _settle_callbacks(callbacks, status):
    for callback in callbacks or ():
        _invoke_transaction_completion(callback, status)


class _SessionResourceLease:
    """Identity-bound handle for one resource owned by an AppUI run.

    A lease is deliberately private: public MiniApp syntax does not need to
    know about the kernel's cancellation bookkeeping.  Timer/task/module
    adapters use it to reject late work after hot reload, dismissal, or a new
    run generation.
    """

    __slots__ = ('_registry_ref', 'resource_id', 'session_token', 'generation')

    def __init__(self, registry, resource_id, session_token, generation):
        self._registry_ref = _weakref.ref(registry)
        self.resource_id = int(resource_id)
        self.session_token = int(session_token)
        self.generation = int(generation)

    @property
    def active(self):
        registry = self._registry_ref()
        return bool(registry and registry.is_active(self))

    def release(self):
        registry = self._registry_ref()
        if registry:
            registry.release(self.resource_id)

    def cancel(self, reason='explicit_cancel'):
        registry = self._registry_ref()
        if registry:
            registry.cancel(self.resource_id, reason=reason)


class _SessionResourceRegistry:
    """Own every cancellable resource created by one AppUI runtime session."""

    def __init__(self, owner):
        self._owner_ref = _weakref.ref(owner)
        self._lock = owner.epoch_lock
        self._next_id = 1
        self._records = {}

    def register(self, kind, cancel, label=None, scope='generation', activate=None):
        owner = self._owner_ref()
        if not callable(cancel):
            raise TypeError('AppUI session resource cancel handler must be callable')
        if activate is not None and not callable(activate):
            raise TypeError('AppUI session resource activate handler must be callable')
        scope = str(scope or 'generation').strip().lower()
        if scope not in {'generation', 'session'}:
            raise ValueError("AppUI resource scope must be 'generation' or 'session'")
        with self._lock:
            if owner is None:
                return None
            pending = not owner.running
            session_token = 0 if pending else int(owner.session_token)
            if pending:
                generation = 0
            staged = bool(
                not pending
                and owner.staged_generation is not None
                and owner.staged_thread_id == threading.get_ident()
            )
            if staged:
                generation = int(owner.staged_generation)
            else:
                generation = int(owner.generation)
            resource_id = self._next_id
            self._next_id += 1
            record = {
                'kind': str(kind or 'resource'),
                'label': str(label or ''),
                'cancel': cancel,
                'session_token': session_token,
                'generation': generation,
                'scope': scope,
                'pending': pending,
                'staged': staged,
                'activate': activate,
                'activated': False,
            }
            lease = _SessionResourceLease(
                self, resource_id, session_token, generation
            )
            record['lease'] = lease
            self._records[resource_id] = record
        _diagnostics.record(
            'session.resource_registered',
            resource_id=resource_id,
            resource_kind=str(kind or 'resource'),
            session_token=session_token,
            generation=generation,
            scope=scope,
            pending=pending,
        )
        if not pending and not staged and owner.native_event_session_active:
            self.activate_session()
        return lease

    def adopt_pending(self):
        owner = self._owner_ref()
        with self._lock:
            if owner is None or not owner.running:
                return
            for record in self._records.values():
                if not record.get('pending'):
                    continue
                record['pending'] = False
                record['staged'] = False
                record['session_token'] = int(owner.session_token)
                record['generation'] = int(owner.generation)
                lease = record.get('lease')
                if lease is not None:
                    lease.session_token = int(owner.session_token)
                    lease.generation = int(owner.generation)

    def activate_session(self):
        owner = self._owner_ref()
        with self._lock:
            if owner is None or not owner.running:
                return
            candidates = []
            for resource_id, record in self._records.items():
                activate = record.get('activate')
                if (record.get('pending') or record.get('activated')
                        or record.get('staged')
                        or not callable(activate)):
                    continue
                if record['session_token'] != owner.session_token:
                    continue
                record['activated'] = True
                candidates.append((resource_id, record, activate))
        for resource_id, record, activate in candidates:
            try:
                result = activate()
                if result is False:
                    raise RuntimeError('resource activation was rejected')
            except Exception as exc:
                _diagnostics.record(
                    'session.resource_activation_failed',
                    resource_id=resource_id,
                    resource_kind=record['kind'],
                    error=str(exc),
                )
                self.cancel(resource_id, reason='activation_failed')

    def commit_staged(self, session_token, generation):
        owner = self._owner_ref()
        with self._lock:
            for record in self._records.values():
                if (record.get('staged')
                        and record['session_token'] == int(session_token)
                        and record['generation'] == int(generation)):
                    record['staged'] = False
        if owner is not None and owner.native_event_session_active:
            self.activate_session()

    def roll_over_generation(self, session_token, previous, target):
        """Keep the mounted generation's resources alive during hot cutover."""
        with self._lock:
            for record in self._records.values():
                if (record.get('pending')
                        or record.get('staged')
                        or record['scope'] != 'generation'
                        or record['session_token'] != int(session_token)
                        or record['generation'] != int(previous)):
                    continue
                record['generation'] = int(target)
                record['rolled_over_from'] = int(previous)
                lease = record.get('lease')
                if lease is not None:
                    lease.generation = int(target)

    def cancel_rolled_over(self, session_token, generation, reason):
        with self._lock:
            doomed = [
                (resource_id, record)
                for resource_id, record in self._records.items()
                if (record.get('rolled_over_from') is not None
                    and record['session_token'] == int(session_token)
                    and record['generation'] == int(generation))
            ]
            for resource_id, _ in doomed:
                self._records.pop(resource_id, None)
        self._cancel_detached(doomed, reason)

    def keep_rolled_over(self, session_token, generation):
        with self._lock:
            for record in self._records.values():
                if (record['session_token'] == int(session_token)
                        and record['generation'] == int(generation)):
                    record.pop('rolled_over_from', None)

    def cancel_active(self, reason):
        with self._lock:
            doomed = [
                (resource_id, record)
                for resource_id, record in self._records.items()
                if not record.get('pending')
            ]
            for resource_id, _ in doomed:
                self._records.pop(resource_id, None)
        for resource_id, record in reversed(doomed):
            self._invoke_cancel(resource_id, record, reason)

    def cancel_pending(self, reason):
        with self._lock:
            doomed = [
                (resource_id, record)
                for resource_id, record in self._records.items()
                if record.get('pending')
            ]
            for resource_id, _ in doomed:
                self._records.pop(resource_id, None)
        for resource_id, record in reversed(doomed):
            self._invoke_cancel(resource_id, record, reason)

    def is_active(self, lease):
        owner = self._owner_ref()
        with self._lock:
            record = self._records.get(lease.resource_id)
            if record and record.get('pending'):
                return True
            if owner is None or not owner.running:
                return False
            if lease.session_token != owner.session_token:
                return False
            return bool(
                record
                and record['session_token'] == lease.session_token
                and (
                    record['scope'] == 'session'
                    or (record['generation'] == lease.generation
                        and (
                            lease.generation == owner.generation
                            or lease.generation == owner.staged_generation
                        ))
                )
            )

    def release(self, resource_id):
        with self._lock:
            self._records.pop(int(resource_id), None)

    def cancel(self, resource_id, reason='session_cancel'):
        with self._lock:
            record = self._records.pop(int(resource_id), None)
        if record is not None:
            self._invoke_cancel(int(resource_id), record, reason)

    def cancel_generation(self, session_token, generation, reason):
        with self._lock:
            doomed = self._detach_generation_locked(session_token, generation)
        for resource_id, record in reversed(doomed):
            self._invoke_cancel(resource_id, record, reason)

    def _detach_generation_locked(self, session_token, generation):
        doomed = [
            (resource_id, record)
            for resource_id, record in self._records.items()
            if (record['scope'] == 'generation'
                and record['session_token'] == int(session_token)
                and record['generation'] == int(generation))
        ]
        for resource_id, _ in doomed:
            self._records.pop(resource_id, None)
        return doomed

    def detach_staged(self, session_token, generation):
        """Detach every uncommitted candidate resource, regardless of scope."""
        with self._lock:
            doomed = [
                (resource_id, record)
                for resource_id, record in self._records.items()
                if (record.get('staged')
                    and record['session_token'] == int(session_token)
                    and record['generation'] == int(generation))
            ]
            for resource_id, _ in doomed:
                self._records.pop(resource_id, None)
        return doomed

    def _cancel_detached(self, records, reason):
        for resource_id, record in reversed(records):
            self._invoke_cancel(resource_id, record, reason)

    def cancel_all(self, reason):
        with self._lock:
            doomed = list(self._records.items())
            self._records.clear()
        for resource_id, record in reversed(doomed):
            self._invoke_cancel(resource_id, record, reason)

    def snapshot(self):
        with self._lock:
            by_kind = {}
            for record in self._records.values():
                kind = record['kind']
                by_kind[kind] = by_kind.get(kind, 0) + 1
            return {
                'count': len(self._records),
                'by_kind': dict(sorted(by_kind.items())),
            }

    @staticmethod
    def _invoke_cancel(resource_id, record, reason):
        try:
            record['cancel']()
            _diagnostics.record(
                'session.resource_cancelled',
                resource_id=resource_id,
                resource_kind=record['kind'],
                reason=str(reason),
                session_token=record['session_token'],
                generation=record['generation'],
            )
        except Exception as exc:
            _diagnostics.record(
                'session.resource_cancel_failed',
                resource_id=resource_id,
                resource_kind=record['kind'],
                reason=str(reason),
                error=str(exc),
            )


class AppUIRuntimeSession:
    """Owns all AppUI runtime state for one active mini app session."""

    def __init__(self):
        self.epoch_lock = threading.RLock()
        self.callbacks = {}
        self.prev_callbacks = {}
        self.pending_callbacks = {}
        self.candidate_callbacks = None
        self.reload_candidate_callbacks = None
        self.callback_versions = {}
        self.callback_revision = 0
        self.candidate_callback_revision = None
        self.callback_graph_backpressured = False
        self.callback_stage_thread_id = None
        self.body_func = None
        self.running = False
        self.owner_thread_id = None
        self.owner_epoch_context_token = None
        self.user_state = None
        self.dismiss_event = threading.Event()
        self.rebuild_lock = threading.RLock()
        self.rebuild_serializer = threading.RLock()
        self.rebuild_actor_lock = threading.RLock()
        self.rebuild_actor_pending = False
        self.rebuild_actor_timer_enqueued = False
        self.rebuild_actor_schedule_id = 0
        self.render_ready = False
        self.pending_rebuild_origins = set()
        self.animate_next = None
        self.current_path = "0"
        self.last_tree_json = None
        self.last_tree_dict = None
        self.last_tree_hash = None
        self.last_typed_ir = None
        self.presentation_registry = {}
        self.presentation_registry_sig = ''
        self.presentation_bindings = {}
        self.presentation_content_generations = {}
        self.candidate_presentation_bindings = None
        self.reload_candidate_presentation_bindings = None
        self.presentation_coordinator_hits = 0
        self.presentation_coordinator_fallbacks = 0
        self.callback_queue_ptr = None
        self.callback_poll_thread = None
        self.callback_poll_cancel = threading.Event()
        self.callback_worker_token = 0
        self.user_callback_executor = None
        self.session_token = 0
        self.generation = 0
        self.last_event_sequence = 0
        self.current_event_transaction_id = 0
        self.ui_transaction_sequence = 0
        self.ui_revision = 0
        self.callback_revision = 0
        self.callback_versions = {0: self.callbacks}
        self.candidate_callback_revision = None
        self.ui_transaction_lock = threading.RLock()
        self.ui_transaction_animation_kind = None
        self.ui_transaction_change_kind = None
        self.pending_transaction_completions = []
        self.transaction_completion_callbacks = {}
        self.stale_event_count = 0
        self.staged_generation = None
        self.staged_thread_id = None
        self.staged_body_func = None
        self.staged_state = None
        self.staged_auto_refresh_lease = None
        self.staged_rebuild_requested = False
        self.hot_reload_filepath: str | None = None
        self.hot_reload_func_name: str = 'body'
        self.timeline_refresh_timer = None
        self.timeline_refresh_interval = None
        self.pending_auto_refresh_interval = None
        self.auto_refresh_lease = None
        self.resources = _SessionResourceRegistry(self)
        self.native_event_session_active = False
        self._teardown_templates = []
        self._teardown_callbacks = []
        self._teardown_lock = threading.RLock()

    def start(self, body_func, state=None):
        next_token = _allocate_session_token()
        # Preparation must not publish a half-running session. In particular,
        # the executor safety fuse can reject a launch while non-cooperative
        # callbacks from abandoned runs still occupy their threads.
        try:
            prepared_executor = SessionCallbackExecutor(next_token, 1)
        except BaseException:
            self.running = False
            self.body_func = None
            self.user_callback_executor = None
            self.dismiss_event.set()
            self._release_owner_epoch_context()
            raise
        # A previous host failure may have skipped its normal finally block.
        # Never let resources from that abandoned identity enter a new run.
        try:
            self._release_owner_epoch_context()
            if (self.owner_epoch_context_token is not None
                    and self.owner_thread_id != threading.get_ident()):
                raise RuntimeError(
                    'Previous AppUI owner thread has not finalized its run epoch'
                )
            self.callback_poll_cancel.set()
            self.resources.cancel_active('session_replaced')
            self.session_token = next_token
            self.generation = 1
            self.owner_thread_id = threading.get_ident()
            _install_thread_provenance_hook()
            self._install_owner_epoch_context()
            self.last_event_sequence = 0
            self.current_event_transaction_id = 0
            self.ui_transaction_sequence = 0
            self.ui_revision = 0
            self.callback_revision = 0
            self.callback_versions = {0: self.callbacks}
            self.candidate_callback_revision = None
            self.ui_transaction_animation_kind = None
            self.ui_transaction_change_kind = None
            self.pending_transaction_completions.clear()
            self.transaction_completion_callbacks.clear()
            self.stale_event_count = 0
            self.body_func = body_func
            self.native_event_session_active = False
            self.user_state = state
            _rebind_state_owner(state, self)
            self.dismiss_event.clear()
            self.pending_rebuild_origins.clear()
            self.callback_poll_cancel = threading.Event()
            previous_executor = self.user_callback_executor
            if previous_executor is not None:
                previous_executor.stop()
            # A non-cooperative callback from the previous epoch may still own
            # its serializer. Never reuse it in a replacement run.
            self.rebuild_serializer = threading.RLock()
            with self.rebuild_actor_lock:
                self.rebuild_actor_pending = False
                self.rebuild_actor_timer_enqueued = False
                self.rebuild_actor_schedule_id += 1
                self.render_ready = False
            self.user_callback_executor = prepared_executor
            self.animate_next = None
            self.current_path = "0"
            with self._teardown_lock:
                self._teardown_callbacks = list(self._teardown_templates)
            self.reset_callbacks()
            self.promote_pending_callbacks()
            self.reset_render_cache()
            self.presentation_bindings.clear()
            # Publish running last. Pending resources are adopted only after
            # every mandatory runtime component exists.
            self.running = True
            self.resources.adopt_pending()
        except BaseException:
            prepared_executor.stop()
            if self.user_callback_executor is prepared_executor:
                self.user_callback_executor = None
            self.running = False
            self.body_func = None
            self.user_state = None
            self.dismiss_event.set()
            self._release_owner_epoch_context()
            raise

    def prepare_next_generation_executor(self):
        with self.epoch_lock:
            if not self.running:
                raise RuntimeError('Cannot prepare an inactive AppUI generation')
            return SessionCallbackExecutor(
                self.session_token,
                self.generation + 1,
            )

    def advance_generation(self, *, callbacks=None, presentation_bindings=None,
                           prepared_executor=None, preserve_resources=False):
        prepared_callbacks = None if callbacks is None else dict(callbacks)
        prepared_bindings = (
            None if presentation_bindings is None
            else dict(presentation_bindings)
        )
        with self.epoch_lock:
            previous_generation = self.generation
            next_generation = previous_generation + 1
            token = self.session_token
        # Do not tear down the working generation until its replacement actor
        # is known to be available.
        if prepared_executor is None:
            prepared_executor = SessionCallbackExecutor(token, next_generation)
        elif (prepared_executor.session_token != token
              or prepared_executor.generation != next_generation):
            prepared_executor.stop()
            raise RuntimeError('Prepared AppUI executor has the wrong epoch')
        with self.epoch_lock:
            if (not self.running
                    or self.session_token != token
                    or self.generation != previous_generation):
                prepared_executor.stop()
                raise RuntimeError('AppUI generation changed during preparation')
            if preserve_resources:
                self.resources.roll_over_generation(
                    self.session_token,
                    previous_generation,
                    next_generation,
                )
                doomed = []
            else:
                doomed = self.resources._detach_generation_locked(
                    self.session_token,
                    previous_generation,
                )
            self.generation = next_generation
            if self.owner_thread_id == threading.get_ident():
                self._install_owner_epoch_context()
            _rebind_state_owner(self.user_state, self)
            if (self.staged_generation is not None
                    and next_generation != self.staged_generation):
                raise RuntimeError('AppUI staged generation identity drifted')
            self.last_event_sequence = 0
            self.current_event_transaction_id = 0
            self.ui_transaction_sequence = 0
            self.ui_revision = 0
            self.callback_revision = 0
            if prepared_callbacks is not None:
                self.prev_callbacks = self.callbacks
                self.callbacks = prepared_callbacks
            if prepared_bindings is not None:
                self.presentation_bindings = prepared_bindings
            self.callback_versions = {0: self.callbacks}
            self.candidate_callback_revision = None
            self.ui_transaction_animation_kind = None
            self.ui_transaction_change_kind = None
            cancelled_completions = list(self.pending_transaction_completions)
            for callbacks in self.transaction_completion_callbacks.values():
                cancelled_completions.extend(callbacks)
            self.pending_transaction_completions.clear()
            self.transaction_completion_callbacks.clear()
        try:
            _get_state_module()._prune_reactive_handle_subscriptions(
                token,
                next_generation,
            )
        except (AttributeError, ImportError):
            pass
        self.resources._cancel_detached(doomed, 'generation_replaced')
        previous_executor = self.user_callback_executor
        self.user_callback_executor = prepared_executor
        if previous_executor is not None:
            previous_executor.stop()
        self.rebuild_serializer = threading.RLock()
        with self.rebuild_actor_lock:
            self.rebuild_actor_pending = False
            self.rebuild_actor_timer_enqueued = False
            self.rebuild_actor_schedule_id += 1
        _settle_callbacks(cancelled_completions, 'generation_cancelled')
        return next_generation

    def begin_reload_stage(self):
        with self.epoch_lock:
            if self.staged_generation is not None:
                raise RuntimeError('AppUI hot reload is already in progress')
            self.staged_generation = self.generation + 1
            self.staged_thread_id = threading.get_ident()
            self.staged_body_func = None
            self.staged_state = None
            self.staged_auto_refresh_lease = None
            self.staged_rebuild_requested = False
            self.reload_candidate_callbacks = {}
            self.reload_candidate_presentation_bindings = {}
            return self.staged_generation

    def reload_candidate_graph(self):
        with self.epoch_lock:
            return (
                dict(self.reload_candidate_callbacks or {}),
                dict(self.reload_candidate_presentation_bindings or {}),
            )

    def stage_run(self, body_func, state=None):
        with self.epoch_lock:
            if (self.staged_generation is None
                    or self.staged_thread_id != threading.get_ident()):
                return False
            self.staged_body_func = body_func
            self.staged_state = state
            return True

    def finish_reload_stage(self):
        self.resources.cancel_rolled_over(
            self.session_token,
            self.generation,
            'hot_reload_committed',
        )
        self.resources.commit_staged(self.session_token, self.generation)
        with self.epoch_lock:
            if self.staged_auto_refresh_lease is not None:
                self.auto_refresh_lease = self.staged_auto_refresh_lease
            self.staged_generation = None
            self.staged_thread_id = None
            self.staged_body_func = None
            self.staged_state = None
            self.staged_auto_refresh_lease = None
            self.staged_rebuild_requested = False
            self.reload_candidate_callbacks = None
            self.reload_candidate_presentation_bindings = None

    def abort_reload_stage(self):
        with self.epoch_lock:
            generation = self.staged_generation
            dirty = bool(self.staged_rebuild_requested)
            doomed = self.resources.detach_staged(
                self.session_token,
                generation,
            ) if generation is not None else []
            self.staged_generation = None
            self.staged_thread_id = None
            self.staged_body_func = None
            self.staged_state = None
            self.staged_auto_refresh_lease = None
            self.staged_rebuild_requested = False
            self.reload_candidate_callbacks = None
            self.reload_candidate_presentation_bindings = None
        self.resources._cancel_detached(doomed, 'hot_reload_aborted')
        self.resources.keep_rolled_over(self.session_token, self.generation)
        return dirty

    def install_prebuilt_callback_stage(self, callbacks, presentation_bindings):
        """Expose a validated hot-reload graph only as the next UI revision."""
        with self.rebuild_lock:
            if self.candidate_callbacks is not None:
                raise RuntimeError('AppUI callback stage is already active')
            self.candidate_callbacks = dict(callbacks or {})
            self.candidate_presentation_bindings = dict(
                presentation_bindings or {}
            )
            self.candidate_callback_revision = self.ui_revision + 1
            self.callback_stage_thread_id = threading.get_ident()

    def replace_body(self, body_func, state=None):
        self.body_func = body_func
        if state is not None:
            self.user_state = state
            _rebind_state_owner(state, self)
        self.hot_reload_func_name = (
            body_func.__name__ if body_func is not None else 'body'
        )

    def stop(self):
        # The actor can perform the first logical stop while run()'s owner
        # thread is still unwinding.  Owner cleanup must release its ContextVar
        # lease even when every other resource has already been torn down.
        ending_session_token = int(self.session_token)
        self._release_owner_epoch_context()
        self.running = False
        self.callback_poll_cancel.set()
        with self.rebuild_lock:
            self.pending_rebuild_origins.clear()
        with self.rebuild_actor_lock:
            self.rebuild_actor_pending = False
            self.rebuild_actor_timer_enqueued = False
            self.rebuild_actor_schedule_id += 1
            self.render_ready = False
        self.dismiss_event.set()
        self.body_func = None
        executor = self.user_callback_executor
        self.user_callback_executor = None
        if executor is not None:
            executor.stop()
        self.resources.cancel_all('session_stopped')
        try:
            _get_state_module()._prune_reactive_handle_subscriptions(
                ending_session_token,
                clear_session=True,
            )
        except (AttributeError, ImportError):
            pass
        self.auto_refresh_lease = None
        with self.rebuild_lock:
            cancelled_completions = list(self.pending_transaction_completions)
            for callbacks in self.transaction_completion_callbacks.values():
                cancelled_completions.extend(callbacks)
            self.pending_transaction_completions.clear()
            self.transaction_completion_callbacks.clear()
            self.callbacks.clear()
            self.prev_callbacks.clear()
            self.pending_callbacks.clear()
            self.candidate_callbacks = None
            self.reload_candidate_callbacks = None
            self.callback_revision = 0
            self.callback_versions = {0: self.callbacks}
            self.candidate_callback_revision = None
            self.callback_stage_thread_id = None
            self.callback_graph_backpressured = False
            self.presentation_bindings.clear()
            self.candidate_presentation_bindings = None
            self.reload_candidate_presentation_bindings = None
            self.staged_generation = None
            self.staged_thread_id = None
            self.staged_body_func = None
            self.staged_state = None
            self.staged_auto_refresh_lease = None
            self.staged_rebuild_requested = False
        self.user_state = None
        self.pending_auto_refresh_interval = None
        self.timeline_refresh_timer = None
        self.timeline_refresh_interval = None
        self.hot_reload_filepath = None
        self.hot_reload_func_name = 'body'
        self.reset_render_cache()
        _settle_callbacks(cancelled_completions, 'session_cancelled')

    def _install_owner_epoch_context(self):
        """Install one resettable epoch lease in run()'s owning context."""
        if self.owner_thread_id != threading.get_ident():
            return
        previous = self.owner_epoch_context_token
        if previous is not None:
            try:
                _thread_epoch_context.reset(previous)
            except (RuntimeError, ValueError):
                # Context tokens are context-affine. This branch is defensive;
                # normal generation cutover always runs in the owner context.
                _thread_epoch_context.set(None)
        self.owner_epoch_context_token = _thread_epoch_context.set(
            (self.session_token, self.generation)
        )

    def _release_owner_epoch_context(self):
        """Release the owner lease, including after an actor-first stop."""
        if self.owner_thread_id != threading.get_ident():
            return False
        token = self.owner_epoch_context_token
        try:
            if token is not None:
                _thread_epoch_context.reset(token)
            else:
                _thread_epoch_context.set(None)
        except (RuntimeError, ValueError):
            _thread_epoch_context.set(None)
        self.owner_epoch_context_token = None
        self.owner_thread_id = None
        return True

    def reset_render_cache(self):
        self.last_tree_json = None
        self.last_tree_dict = None
        self.last_tree_hash = None
        self.last_typed_ir = None
        self.presentation_registry = {}
        self.presentation_registry_sig = ''
        self.presentation_content_generations = {}
        self.presentation_coordinator_hits = 0
        self.presentation_coordinator_fallbacks = 0

    def note_rebuild_origin(self, event_transaction_id):
        with self.rebuild_lock:
            origin = int(event_transaction_id or 0)
            if len(self.pending_rebuild_origins) < 2:
                self.pending_rebuild_origins.add(origin)
            elif origin not in self.pending_rebuild_origins:
                # Two distinct values already prove that a coalesced rebuild
                # cannot truthfully name one parent transaction.
                self.pending_rebuild_origins.add(-1)

    def take_rebuild_origin(self):
        with self.rebuild_lock:
            origins = set(self.pending_rebuild_origins)
            self.pending_rebuild_origins.clear()
        if len(origins) == 1:
            return next(iter(origins))
        if origins:
            _diagnostics.record(
                'transaction.origin_coalesced',
                origin_count=len(origins),
            )
        return 0
    def reset_callbacks(self):
        with self.rebuild_lock:
            self.callbacks.clear()
            self.prev_callbacks.clear()
            self.candidate_callbacks = None
            self.callback_versions = {self.callback_revision: self.callbacks}
            self.candidate_callback_revision = None
            self.candidate_presentation_bindings = None
            self.reload_candidate_callbacks = None
            self.reload_candidate_presentation_bindings = None
            self.callback_stage_thread_id = None

    def promote_pending_callbacks(self):
        with self.rebuild_lock:
            self.callbacks.update(self.pending_callbacks)
            self.pending_callbacks.clear()

    def begin_callback_stage(self):
        with self.rebuild_lock:
            if self.candidate_callbacks is not None:
                raise RuntimeError('AppUI callback stage is already active')
            oldest = _oldest_native_event_revision()
            self.prune_callback_versions(
                self.callback_revision if oldest is None else oldest
            )
            if len(self.callback_versions) >= _MAX_CALLBACK_GRAPH_HISTORY:
                self.callback_graph_backpressured = True
                _diagnostics.record(
                    'callback.graph_backpressure',
                    graph_count=len(self.callback_versions),
                    active_revision=self.callback_revision,
                    retained_floor=oldest,
                )
                return False
            self.candidate_callbacks = {}
            self.candidate_presentation_bindings = {}
            self.candidate_callback_revision = self.ui_revision + 1
            self.callback_stage_thread_id = threading.get_ident()
            self.callback_graph_backpressured = False
            return True

    def commit_callback_stage(self, revision=None):
        with self.rebuild_lock:
            if self.candidate_callbacks is None:
                return False
            revision = self.ui_revision if revision is None else int(revision)
            if revision != self.candidate_callback_revision:
                raise RuntimeError(
                    'AppUI callback graph revision does not match native commit'
                )
            self.callback_versions[self.callback_revision] = self.callbacks
            self.prev_callbacks = self.callbacks
            self.callbacks = self.candidate_callbacks
            self.callback_revision = revision
            self.callback_versions[revision] = self.callbacks
            self.presentation_bindings = (
                self.candidate_presentation_bindings or {}
            )
            self.candidate_callbacks = None
            self.candidate_callback_revision = None
            self.candidate_presentation_bindings = None
            self.callback_stage_thread_id = None
            oldest = _oldest_native_event_revision()
            self.prune_callback_versions(
                self.callback_revision if oldest is None else oldest
            )
            return True

    def advance_unchanged_callback_revision(self, revision):
        """Alias the current graph for an imperative/native-only UI commit.

        Aurora scalar writers and ``call_native`` use the same revision-bearing
        transaction protocol as reconciler diffs.  When no body rebuild stage is
        active, the rendered callback tokens are restamped to the target
        revision but their closures are unchanged; publish that exact alias so
        the next tap cannot fall into ``callback.graph_missing``.
        """
        with self.rebuild_lock:
            revision = int(revision)
            if (self.candidate_callbacks is not None
                    and self.candidate_callback_revision == revision):
                return False
            self.callback_versions[self.callback_revision] = self.callbacks
            self.callback_revision = revision
            self.callback_versions[revision] = self.callbacks
            return True

    def abort_callback_stage(self):
        with self.rebuild_lock:
            if self.candidate_callbacks is None:
                return False
            self.candidate_callbacks = None
            self.candidate_callback_revision = None
            self.candidate_presentation_bindings = None
            self.callback_stage_thread_id = None
            return True

    def register_callback(self, callback_id, func):
        with self.rebuild_lock:
            if not self.running and self.staged_generation is None:
                self.pending_callbacks[callback_id] = func
            elif (self.reload_candidate_callbacks is not None
                  and self.staged_thread_id == threading.get_ident()):
                self.reload_candidate_callbacks[callback_id] = func
            elif (self.candidate_callbacks is not None
                  and self.callback_stage_thread_id == threading.get_ident()):
                self.candidate_callbacks[callback_id] = func
            else:
                self.callbacks[callback_id] = func
                self.callback_versions[self.callback_revision] = self.callbacks

    def resolve_callback(self, callback_id, ui_revision=None):
        with self.rebuild_lock:
            if ui_revision is not None:
                revision = int(ui_revision)
                if (self.candidate_callbacks is not None
                        and revision == self.candidate_callback_revision):
                    return self.candidate_callbacks.get(callback_id)
                graph = self.callback_versions.get(revision)
                if graph is not None:
                    return graph.get(callback_id)
                _diagnostics.record(
                    'callback.graph_missing',
                    callback_id=str(callback_id),
                    event_revision=revision,
                    active_revision=self.callback_revision,
                )
                return None
            return (
                self.callbacks.get(callback_id)
                or self.prev_callbacks.get(callback_id)
                or self.pending_callbacks.get(callback_id)
            )

    def prune_callback_versions(self, oldest_retained_revision=None):
        """Bound closure history while preserving every mailbox-owned graph."""
        with self.rebuild_lock:
            if not self.callback_versions:
                return
            oldest = (
                int(oldest_retained_revision)
                if oldest_retained_revision is not None else self.callback_revision
            )
            recent_floor = max(0, self.callback_revision - 16)
            protected = {
                self.callback_revision,
                self.candidate_callback_revision,
            }
            for revision in sorted(tuple(self.callback_versions)):
                if (revision not in protected
                        and revision < oldest
                        and revision < recent_floor):
                    self.callback_versions.pop(revision, None)

    def register_binding(self, binding_id, field, setter, owner=None):
        """Retain the current owner for a native two-way binding identity."""
        if not binding_id or not field or not callable(setter):
            return
        try:
            owner_ref = _weakref.ref(owner) if owner is not None else None
        except TypeError:
            owner_ref = lambda: owner
        record = {
            'field': str(field),
            'setter': setter,
            'owner_ref': owner_ref,
        }
        with self.rebuild_lock:
            if (self.reload_candidate_presentation_bindings is not None
                    and self.staged_thread_id == threading.get_ident()):
                target = self.reload_candidate_presentation_bindings
            elif (self.candidate_presentation_bindings is not None
                  and self.callback_stage_thread_id == threading.get_ident()):
                target = self.candidate_presentation_bindings
            else:
                target = self.presentation_bindings
            target[str(binding_id)] = record

    def resolve_binding(self, binding_id, field):
        with self.rebuild_lock:
            record = self.presentation_bindings.get(str(binding_id))
        if record is None or record['field'] != str(field):
            return None
        return record

    def binding_ids_for_owner(self, owner, fields):
        wanted = {str(field) for field in fields or ()}
        result = set()
        with self.rebuild_lock:
            records = tuple(self.presentation_bindings.items())
        for binding_id, record in records:
            owner_ref = record.get('owner_ref')
            if (record.get('field') in wanted
                    and owner_ref is not None
                    and owner_ref() is owner):
                result.add(binding_id)
        return result

    def register_teardown(self, callback):
        if not callable(callback):
            raise TypeError("AppUI teardown callback must be callable")
        with self._teardown_lock:
            target = (
                self._teardown_callbacks
                if self.running
                else self._teardown_templates
            )
            if callback not in target:
                target.append(callback)
        return callback

    def run_teardown(self):
        with self._teardown_lock:
            callbacks = list(reversed(self._teardown_callbacks))
            self._teardown_callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                _report_error()


_runtime_session = AppUIRuntimeSession()


def _current_session():
    return _runtime_session


def _is_running():
    return _runtime_session.running


def _get_current_path():
    return _runtime_session.current_path


def _set_current_path(path):
    _runtime_session.current_path = path


def _register_teardown_callback(callback):
    """Register a resource cleanup callback for the active AppUI session."""
    return _runtime_session.register_teardown(callback)


def _register_session_resource(kind, cancel, label=None, scope='generation', activate=None):
    """Register cancellable work against a generation or the whole session."""
    return _runtime_session.resources.register(
        kind,
        cancel,
        label=label,
        scope=scope,
        activate=activate,
    )


def _dispatch_session_resource_action(lease, action, *, label='resource'):
    """Run an official Timer/resource callback on its epoch-owned UI actor."""
    if lease is None or not lease.active or not callable(action):
        return False
    session = _runtime_session
    if (not session.running
            or lease.session_token != session.session_token
            or lease.generation != session.generation):
        return False
    executor = session.user_callback_executor
    if executor is None:
        return False

    async def invoke():
        if (not lease.active
                or lease.session_token != session.session_token
                or lease.generation != session.generation):
            return
        await _invoke_callback_async(
            lease.session_token,
            lease.generation,
            f'__resource__:{label}:{lease.resource_id}',
            action,
            _NO_CALLBACK_VALUE,
            0,
        )
        if (lease.active
                and lease.session_token == session.session_token
                and lease.generation == session.generation):
            _schedule_rebuild_force()

    accepted = executor.submit(CallbackWork(
        session_token=lease.session_token,
        generation=lease.generation,
        callback_id=f'__resource__:{label}:{lease.resource_id}',
        invoke=invoke,
    ))
    if not accepted:
        _diagnostics.record(
            'session.resource_callback_rejected',
            resource_kind=str(label),
            session_token=lease.session_token,
            generation=lease.generation,
        )
    return accepted


def _register_runtime_binding(binding_id, field, setter, owner=None):
    """Register a Binding owner without exposing it in the JSON tree."""
    _runtime_session.register_binding(binding_id, field, setter, owner=owner)


def _session_resource_snapshot():
    """Return diagnostics for tests and the in-app kernel inspector."""
    return _runtime_session.resources.snapshot()


def _run_session_teardown():
    _runtime_session.run_teardown()


def _abort_pending_run_context():
    """Discard declarations from a script that exited before appui.run()."""
    session = _runtime_session
    if session.running:
        return False
    session.resources.cancel_pending('pending_run_aborted')
    with session.rebuild_lock:
        session.pending_callbacks.clear()
    try:
        _get_state_module()._abort_pending_effects()
    except Exception:
        pass
    return True


def _body_func_accepts_state_arg(func):
    """Return True when ``func`` can be called as ``func(state)``."""
    if not callable(func):
        return False
    try:
        sig = _inspect.signature(func)
    except (TypeError, ValueError):
        return False
    positional = [
        p for p in sig.parameters.values()
        if p.kind in (
            _inspect.Parameter.POSITIONAL_ONLY,
            _inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    ]
    if any(p.kind == _inspect.Parameter.VAR_POSITIONAL
           for p in sig.parameters.values()):
        return True
    if not positional:
        return False
    required = [
        p for p in positional
        if p.default is _inspect.Parameter.empty
    ]
    return bool(required) or _runtime_session.user_state is not None


def _invoke_body_func(func):
    """Invoke an AppUI body function, supporting both body() and body(state)."""
    if _body_func_accepts_state_arg(func):
        return func(_runtime_session.user_state)
    return func()


# ==================== Aurora Engine Integration ====================

_AURORA_BINDABLE_TYPES = _SCHEMA_AURORA_BINDABLE_TYPES


def _get_aurora():
    """Lazy-import the aurora module and return it, or None on failure."""
    global _aurora_mod
    if _aurora_mod is not None:
        return _aurora_mod
    try:
        import aurora as _am
        _aurora_mod = _am
        return _am
    except Exception:
        return None


def _aurora_active():
    """Return True if the Aurora binary fast-path is currently active."""
    am = _get_aurora()
    return am is not None and am.is_active()


def _aurora_fallback_rebuild():
    """Buffer overflow recovery: trigger a full JSON rebuild."""
    _diagnostics.record_fallback("aurora_rebuild")
    _schedule_rebuild_force()


def _aurora_register_fallback():
    """Tell the aurora module to call us on buffer overflow."""
    am = _get_aurora()
    if am and hasattr(am, 'set_fallback_rebuild'):
        am.set_fallback_rebuild(_schedule_rebuild_force)
    if am and hasattr(am, 'set_transaction_context_provider'):
        am.set_transaction_context_provider(_next_ui_transaction_context)
    if am and hasattr(am, 'set_transaction_lock_provider'):
        am.set_transaction_lock_provider(
            lambda: _runtime_session.ui_transaction_lock
        )


def _next_ui_transaction_context():
    """Allocate a transaction identity bound to the active runtime epoch."""
    session = _runtime_session
    mutation = _callback_mutation_context.get()
    if mutation is not None and (
        not session.running
        or mutation.session_token != session.session_token
        or mutation.generation != session.generation
    ):
        _diagnostics.record(
            'transaction.rejected',
            reason='stale_callback_epoch',
            callback_session=mutation.session_token,
            callback_generation=mutation.generation,
            active_session=session.session_token,
            active_generation=session.generation,
        )
        return {
            '_appui_rejected': True,
            'reason': 'stale_callback_epoch',
        }
    if not session.running or session.session_token <= 0 or session.generation <= 0:
        return None
    session.ui_transaction_sequence += 1
    if session.ui_transaction_sequence > 0xFFFFFFFFFFFFFFFF:
        session.ui_transaction_sequence = 1
    animation_value = (
        session.ui_transaction_animation_kind
        if session.ui_transaction_animation_kind is not None
        else session.animate_next
    )
    animation_spec = _normalize_animation_spec(animation_value)
    animation_kind = _animation_kind_code(animation_spec['type'])
    change_kind = session.ui_transaction_change_kind
    flags = 0
    if animation_kind:
        flags |= 1  # AURORA_TRANSACTION_FLAG_ANIMATED
    if change_kind in ('presentation', 'navigation'):
        flags |= 2  # AURORA_TRANSACTION_FLAG_PRESENTATION
    context = {
        "transaction_id": session.ui_transaction_sequence,
        "session_token": session.session_token,
        "generation": session.generation,
        "origin_event_transaction_id": int(
            mutation.event_transaction_id
            if mutation is not None
            else (
                _rebuild_origin_context.get()
                or session.current_event_transaction_id
            )
        ),
        "base_revision": session.ui_revision,
        "target_revision": session.ui_revision + 1,
        "flags": flags,
        "animation_kind": animation_kind,
        "animation_duration": animation_spec['duration'],
        "animation_delay": animation_spec['delay'],
        "spring_response": animation_spec['response'],
        "damping_fraction": animation_spec['damping_fraction'],
        "blend_duration": animation_spec['blend_duration'],
        "commit_callback": _accept_ui_transaction_context,
    }
    with session.rebuild_lock:
        completions = list(session.pending_transaction_completions)
        session.pending_transaction_completions.clear()
        if completions:
            session.transaction_completion_callbacks[
                session.ui_transaction_sequence
            ] = completions
    return context


def _ui_transaction_context_failure_reason(context):
    """Return a stable reason when a native UI commit must not start.

    ``_next_ui_transaction_context`` intentionally returns a rejected sentinel
    for a stale callback so Aurora can distinguish it from a temporarily
    unavailable runtime.  Every direct JSON/coordinator/diff consumer must
    recognize the same sentinel before indexing transaction fields.
    """
    if context is None:
        return 'transaction_context_unavailable'
    if not isinstance(context, dict):
        return 'transaction_context_invalid'
    if context.get('_appui_rejected'):
        return str(context.get('reason') or 'transaction_context_rejected')
    required = ('transaction_id', 'session_token', 'generation')
    try:
        if any(int(context.get(key, 0) or 0) <= 0 for key in required):
            return 'transaction_context_invalid'
        base_revision = int(context.get('base_revision', -1))
        target_revision = int(context.get('target_revision', -1))
    except (TypeError, ValueError):
        return 'transaction_context_invalid'
    if base_revision < 0 or target_revision != base_revision + 1:
        return 'transaction_context_invalid'
    return None


def _settle_ui_transaction(transaction_id, status):
    callbacks = _runtime_session.transaction_completion_callbacks.pop(
        int(transaction_id), ()
    )
    _settle_callbacks(callbacks, status)


def _settle_ui_transaction_context(context, status, *, retry=False):
    if not isinstance(context, dict):
        return
    transaction_id = int(context.get('transaction_id', 0) or 0)
    callbacks = _runtime_session.transaction_completion_callbacks.pop(
        transaction_id, ()
    )
    if retry and callbacks:
        with _runtime_session.rebuild_lock:
            _runtime_session.pending_transaction_completions[0:0] = list(callbacks)
        return
    _settle_callbacks(callbacks, status)


def _settle_pending_ui_transactions(status):
    with _runtime_session.rebuild_lock:
        callbacks = list(_runtime_session.pending_transaction_completions)
        _runtime_session.pending_transaction_completions.clear()
    _settle_callbacks(callbacks, status)


def _accept_ui_transaction_context(context):
    """Advance the Python revision only after the matching native commit."""
    session = _runtime_session
    if (not isinstance(context, dict)
            or int(context.get('session_token', 0)) != session.session_token
            or int(context.get('generation', 0)) != session.generation):
        return False
    base_revision = int(context.get('base_revision', -1))
    target_revision = int(context.get('target_revision', -1))
    if base_revision != session.ui_revision or target_revision != base_revision + 1:
        _diagnostics.record(
            'ui_transaction.revision_rejected',
            current_revision=session.ui_revision,
            base_revision=base_revision,
            target_revision=target_revision,
        )
        return False
    session.ui_revision = target_revision
    if session.advance_unchanged_callback_revision(target_revision):
        oldest = _oldest_native_event_revision()
        session.prune_callback_versions(
            target_revision if oldest is None else oldest
        )
    return True


def _commit_noop_ui_revision():
    """Commit a callback-only graph change without remounting the view tree."""
    session = _runtime_session
    lib = _init_lib()
    commit = (
        getattr(lib, 'swiftui_commit_noop_revision_checked_v1', None)
        if lib is not None else None
    )
    if commit is None:
        _diagnostics.record(
            'callback.revision_commit_failed',
            reason='native_symbol_missing',
        )
        return False
    with session.ui_transaction_lock:
        context = _next_ui_transaction_context()
        context_failure = _ui_transaction_context_failure_reason(context)
        if context_failure is not None:
            _diagnostics.record(
                'callback.revision_commit_failed',
                reason=context_failure,
            )
            return False
        result = int(commit(
            context['session_token'],
            context['generation'],
            context['base_revision'],
            context['target_revision'],
            8_000,
        ))
        if result != 1:
            _settle_ui_transaction_context(
                context,
                f'callback_revision_rejected:{result}',
                retry=True,
            )
            _diagnostics.record(
                'callback.revision_commit_failed',
                reason='native_rejected',
                native_error=result,
            )
            return False
        if not _accept_ui_transaction_context(context):
            _settle_ui_transaction_context(
                context,
                'callback_revision_accept_failed',
                retry=True,
            )
            return False
        _settle_ui_transaction_context(context, 'callback_graph_committed')
    return True


def _normalize_animation_spec(value):
    """Return the internal animation wire spec while accepting legacy strings."""
    if hasattr(value, 'to_wire') and callable(value.to_wire):
        value = value.to_wire()
    if isinstance(value, dict):
        parameters = value.get('parameters')
        if not isinstance(parameters, dict):
            parameters = value
        animation_type = value.get(
            'kind', value.get('type', value.get('animation_type', 'default'))
        )
        duration = parameters.get('duration', value.get('duration', 0.0))
        delay = value.get('delay', parameters.get('delay', 0.0))
        response = parameters.get(
            'response', value.get('response', value.get('spring_response', 0.45))
        )
        damping = parameters.get(
            'damping_fraction',
            value.get('damping_fraction', value.get('damping', 0.82)),
        )
        blend = parameters.get(
            'blend_duration', value.get('blend_duration', 0.0)
        )
    else:
        animation_type = value or ''
        duration = 0.0
        delay = 0.0
        response = 0.45
        damping = 0.82
        blend = 0.0

    def finite_number(raw, default, lower, upper):
        try:
            result = float(raw)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(result):
            return default
        return min(max(result, lower), upper)

    return {
        'type': str(animation_type),
        'duration': finite_number(duration, 0.0, 0.0, 60.0),
        'delay': finite_number(delay, 0.0, 0.0, 60.0),
        'response': finite_number(response, 0.45, 0.01, 10.0),
        'damping_fraction': finite_number(damping, 0.82, 0.01, 10.0),
        'blend_duration': finite_number(blend, 0.0, 0.0, 10.0),
    }


def _animation_kind_code(name):
    token = ''.join(ch for ch in str(name or '').lower() if ch.isalnum())
    return {
        'default': 1,
        'linear': 2,
        'easein': 3,
        'easeout': 4,
        'easeinout': 5,
        'spring': 6,
        'interactivespring': 7,
        'interpolatingspring': 8,
        'smooth': 9,
        'snappy': 10,
        'bouncy': 11,
    }.get(token, 1 if token else 0)


def set_custom_prop(view_or_handle, prop_name, value):
    """Merge one arbitrary property via UPDATE_PROPS (0x08).

    Works for any prop, even ones not wrapped by a Python class.
    Other properties already stored on the node remain unchanged.
    Falls back to full JSON rebuild if Aurora is inactive.

    Args:
        view_or_handle: A View instance with ``_aurora_handle`` or an int handle.
        prop_name: The property key string.
        value: The property value (must be JSON-serializable).
    """
    target = f"custom_prop:{id(view_or_handle)}.{prop_name}"
    _events.dispatch(
        "custom_prop.write",
        source="set_custom_prop",
        target=target,
        prop_name=prop_name,
        value_type=type(value).__name__,
    )
    am = _get_aurora()
    if not am or not am.is_active():
        return _events.emit_rebuild_route(
            "custom_prop.route",
            source="event_dispatcher",
            target=target,
            schedule_rebuild=_schedule_rebuild,
            reason="aurora_inactive",
        )

    handle = view_or_handle if isinstance(view_or_handle, int) else getattr(view_or_handle, '_aurora_handle', 0)
    if not handle:
        return _events.emit_rebuild_route(
            "custom_prop.route",
            source="event_dispatcher",
            target=target,
            schedule_rebuild=_schedule_rebuild,
            reason="missing_handle",
        )

    patch = json.dumps({
        'props_mode': 'merge',
        'props': {prop_name: value},
    }, ensure_ascii=False).encode('utf-8')
    op = am.AuroraOp()
    op.handle = handle
    op.op = 0x08
    op.val_type = 8
    op.body_len = len(patch)
    op.inline_val.u32 = 0
    op.sequence_id = am._next_seq()
    sp = am._ensure_state()
    if not sp:
        return _events.emit_rebuild_route(
            "custom_prop.route",
            source="event_dispatcher",
            target=target,
            schedule_rebuild=_schedule_rebuild,
            reason="aurora_state_unavailable",
        )
    push_single = getattr(am, '_push_single_op', None)
    if push_single is None or not push_single(sp, op, patch):
        return _events.emit_rebuild_route(
            "custom_prop.route",
            source="event_dispatcher",
            target=target,
            schedule_rebuild=_schedule_rebuild,
            reason="push_failed",
        )
    _events.dispatch(
        "custom_prop.route",
        source="event_dispatcher",
        target=target,
        route="aurora_update_props",
    )
    return True


def _call_native_fallback(function_name, kwargs):
    """Dispatch a native call directly when Aurora is inactive.

    Falls back to per-function ctypes calls so that call_native works
    even before Aurora activation or after recovery.
    """
    try:
        lib = _init_lib()
        if not lib:
            return
        if function_name == "haptic":
            style = kwargs.get("style", "impact")
            try:
                lib.haptics_notification.argtypes = [ctypes.c_char_p]
                lib.haptics_notification.restype = None
                if style in ("success", "warning", "error"):
                    lib.haptics_notification(style.encode('utf-8'))
                    return
                lib.haptics_impact.argtypes = [ctypes.c_char_p, ctypes.c_double]
                lib.haptics_impact.restype = None
                intensity = float(kwargs.get("intensity", 0.5))
                lib.haptics_impact(style.encode('utf-8'), intensity)
            except (AttributeError, OSError):
                pass
        elif function_name == "open_url":
            url = kwargs.get("url")
            if url:
                try:
                    lib.shortcuts_open_url.argtypes = [ctypes.c_char_p]
                    lib.shortcuts_open_url.restype = ctypes.c_bool
                    lib.shortcuts_open_url(url.encode('utf-8'))
                except (AttributeError, OSError):
                    pass
        elif function_name == "set_clipboard":
            text = kwargs.get("text", "")
            try:
                import clipboard
                clipboard.set(text)
            except Exception:
                pass
        elif function_name == "get_clipboard":
            try:
                import clipboard
                return clipboard.get()
            except Exception:
                pass
    except Exception:
        import traceback
        traceback.print_exc()


def call_native(function_name, **kwargs):
    """Invoke an iOS native function via the Aurora command buffer.

    Pushes a CALLBACK op (0x10) with a JSON body that the Swift-side
    native dispatcher routes to iOS APIs.

    Falls back to direct ctypes dispatch when Aurora is inactive.

    Args:
        function_name: The native function to invoke (e.g. ``"haptic"``).
        **kwargs: Arguments passed as a JSON payload.

    Example::

        appui.call_native("haptic", style="success")
        appui.call_native("open_url", url="https://example.com")
    """
    security = __import__('miniapp_security')
    required_capability = {
        'haptic': 'haptics',
        'open_url': 'external_navigation',
        'set_clipboard': 'clipboard_write',
        'get_clipboard': 'clipboard_read',
    }.get(str(function_name))
    if required_capability is None:
        raise ValueError(f"Unsupported native function: {function_name}")
    security.require(required_capability, f"appui.call_native({function_name})")
    if function_name == 'open_url':
        security.require_network_url(
            kwargs.get('url', ''),
            operation='appui.call_native(open_url)',
        )

    am = _get_aurora()
    if not am or not am.is_active():
        _call_native_fallback(function_name, kwargs)
        return

    payload = {"native": function_name}
    payload.update(kwargs)
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')

    op = am.AuroraOp()
    op.handle = 0
    op.op = 0x10
    op.val_type = 8
    op.body_len = len(body)
    op.inline_val.u32 = 0
    op.sequence_id = am._next_seq()
    sp = am._ensure_state()
    if not sp:
        _call_native_fallback(function_name, kwargs)
        return
    push_single = getattr(am, '_push_single_op', None)
    if push_single is None or not push_single(sp, op, body):
        _call_native_fallback(function_name, kwargs)


# ==================== C Bridge ====================

_pump_available = False

def _init_lib():
    global _lib, _pump_available
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.swiftui_present_view.argtypes = [ctypes.c_char_p, ctypes.c_int]
        _lib.swiftui_present_view.restype = None
        try:
            _lib.swiftui_present_view_mode.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p]
            _lib.swiftui_present_view_mode.restype = None
        except AttributeError:
            pass
        try:
            _lib.swiftui_present_view_mode_checked_v2.argtypes = [
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_int32,
            ]
            _lib.swiftui_present_view_mode_checked_v2.restype = ctypes.c_int32
        except AttributeError:
            pass
        try:
            _lib.miniapp_runtime_report_start.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
            ]
            _lib.miniapp_runtime_report_start.restype = None
        except AttributeError:
            pass
        try:
            _lib.appui_async_callback_complete.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
            ]
            _lib.appui_async_callback_complete.restype = None
        except AttributeError:
            pass
        try:
            _lib.appui_binding_apply_receipt.argtypes = [
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_char_p,
                ctypes.c_int32,
            ]
            _lib.appui_binding_apply_receipt.restype = ctypes.c_int32
        except AttributeError:
            pass
        _lib.swiftui_update_view.argtypes = [ctypes.c_char_p, ctypes.c_int]
        _lib.swiftui_update_view.restype = None
        _lib.swiftui_update_view_animated.argtypes = [ctypes.c_char_p, ctypes.c_int]
        _lib.swiftui_update_view_animated.restype = None
        try:
            _lib.swiftui_update_view_checked_v2.argtypes = [
                ctypes.c_char_p,
                ctypes.c_int32,
                ctypes.c_uint8,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_int32,
            ]
            _lib.swiftui_update_view_checked_v2.restype = ctypes.c_int32
        except AttributeError:
            pass
        try:
            _lib.swiftui_update_view_checked_v3.argtypes = [
                ctypes.c_char_p,
                ctypes.c_int32,
                ctypes.c_uint8,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_int32,
            ]
            _lib.swiftui_update_view_checked_v3.restype = ctypes.c_int32
        except AttributeError:
            pass
        try:
            _lib.swiftui_commit_noop_revision_checked_v1.argtypes = [
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_int32,
            ]
            _lib.swiftui_commit_noop_revision_checked_v1.restype = ctypes.c_int32
        except AttributeError:
            pass
        try:
            _lib.swiftui_update_presentation.argtypes = [ctypes.c_char_p, ctypes.c_int]
            _lib.swiftui_update_presentation.restype = None
        except AttributeError:
            pass
        try:
            _lib.swiftui_update_presentation_checked.argtypes = [ctypes.c_char_p, ctypes.c_int]
            _lib.swiftui_update_presentation_checked.restype = ctypes.c_int32
        except AttributeError:
            pass
        try:
            _lib.swiftui_update_presentation_checked_v2.argtypes = [
                ctypes.c_char_p,
                ctypes.c_int32,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_int32,
            ]
            _lib.swiftui_update_presentation_checked_v2.restype = ctypes.c_int32
        except AttributeError:
            pass
        try:
            _lib.swiftui_update_presentation_checked_v3.argtypes = [
                ctypes.c_char_p,
                ctypes.c_int32,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_int32,
            ]
            _lib.swiftui_update_presentation_checked_v3.restype = ctypes.c_int32
        except AttributeError:
            pass
        _lib.swiftui_dismiss_view.argtypes = []
        _lib.swiftui_dismiss_view.restype = None
        try:
            _lib.swiftui_dismiss_view_checked_v1.argtypes = [
                ctypes.c_uint64,
                ctypes.c_uint64,
            ]
            _lib.swiftui_dismiss_view_checked_v1.restype = None
        except AttributeError:
            pass
        _lib.swiftui_report_error.argtypes = [ctypes.c_char_p]
        _lib.swiftui_report_error.restype = None
        try:
            _lib.swiftui_pump_events.argtypes = []
            _lib.swiftui_pump_events.restype = None
            _pump_available = True
        except AttributeError:
            _pump_available = False
        try:
            _lib.appui_event_session_begin.argtypes = [ctypes.c_uint64, ctypes.c_uint64]
            _lib.appui_event_session_begin.restype = None
            _lib.appui_event_session_end.argtypes = [ctypes.c_uint64, ctypes.c_uint64]
            _lib.appui_event_session_end.restype = None
            _lib.appui_callback_wait.argtypes = [ctypes.c_uint32]
            _lib.appui_callback_wait.restype = ctypes.c_int32
            _lib.appui_callback_wake.argtypes = []
            _lib.appui_callback_wake.restype = None
            _lib.appui_take_terminal_dismiss.argtypes = [
                ctypes.c_uint64,
                ctypes.c_uint64,
            ]
            _lib.appui_take_terminal_dismiss.restype = ctypes.c_int32
            _lib.appui_callback_payload_take.argtypes = [ctypes.c_char_p]
            _lib.appui_callback_payload_take.restype = ctypes.c_void_p
            _lib.bridge_free_cstring.argtypes = [ctypes.c_void_p]
            _lib.bridge_free_cstring.restype = None
            _lib.appui_runtime_generation_cutover.argtypes = [
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_uint64,
                ctypes.c_int32,
            ]
            _lib.appui_runtime_generation_cutover.restype = ctypes.c_int32
        except AttributeError:
            pass
        return _lib
    except Exception as e:
        print(f"[appui] 桥接初始化失败: {e}")
        return None


def get_native_lib():
    """Return the resolved ctypes library handle, or None.

    Public testing API — use instead of ``_init_lib()`` in benchmarks.
    """
    security = __import__('miniapp_security')
    security.require(
        'unsafe_native',
        'appui.get_native_lib',
        'raw process symbol access',
    )
    return _init_lib()


# ==================== Structured Callback Queue (E-1 fix) ====================
#
# Swift enqueues structured records into a lock-free ring buffer.
# Python polls this queue instead of receiving exec'd source strings.

_AURORA_CALLBACK_VALUE_MAX = _miniapp_event_contract.INLINE_VALUE_MAX_BYTES
_MAX_CALLBACK_GRAPH_HISTORY = 256


_CALLBACK_CTYPES = {
    'uint64': ctypes.c_uint64,
    'uint32': ctypes.c_uint32,
    'uint8': ctypes.c_uint8,
    'double': ctypes.c_double,
    'char': ctypes.c_char,
}


def _callback_entry_fields():
    fields = []
    for name, type_name, length in _miniapp_event_contract.CALLBACK_ENTRY_LAYOUT:
        ctype = _CALLBACK_CTYPES[type_name]
        fields.append((name, ctype * length if length is not None else ctype))
    return fields


class _AuroraCallbackEntry(ctypes.Structure):
    _fields_ = _callback_entry_fields()


def _init_callback_queue():
    """Resolve the callback queue pointer from Swift once."""
    session = _runtime_session
    if session.callback_queue_ptr is not None:
        return session.callback_queue_ptr
    lib = _init_lib()
    if not lib:
        return None
    try:
        lib.aurora_get_callback_queue_ptr.argtypes = []
        lib.aurora_get_callback_queue_ptr.restype = ctypes.c_void_p
        abi_exports = (
            'aurora_callback_entry_size_export',
            'aurora_callback_entry_ui_revision_offset_export',
            'aurora_callback_entry_event_kind_offset_export',
            'aurora_callback_entry_callback_id_offset_export',
        )
        for name in abi_exports:
            export = getattr(lib, name)
            export.argtypes = []
            export.restype = ctypes.c_uint32
        native_layout = (
            int(lib.aurora_callback_entry_size_export()),
            int(lib.aurora_callback_entry_ui_revision_offset_export()),
            int(lib.aurora_callback_entry_event_kind_offset_export()),
            int(lib.aurora_callback_entry_callback_id_offset_export()),
        )
        python_layout = (
            ctypes.sizeof(_AuroraCallbackEntry),
            _AuroraCallbackEntry.ui_revision.offset,
            _AuroraCallbackEntry.event_kind.offset,
            _AuroraCallbackEntry.callback_id.offset,
        )
        if native_layout != python_layout:
            raise RuntimeError(
                'AppUI callback ABI mismatch: '
                f'native={native_layout}, python={python_layout}'
            )
        # The C-header aurora_callback_dequeue is static inline — Python
        # cannot resolve it.  Use the @_cdecl exported Swift wrapper instead.
        lib.aurora_callback_dequeue_export.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_AuroraCallbackEntry)]
        lib.aurora_callback_dequeue_export.restype = ctypes.c_int
        lib.appui_event_revision_consumed.argtypes = [
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.c_uint64,
        ]
        lib.appui_event_revision_consumed.restype = ctypes.c_uint64
        lib.appui_event_oldest_retained_revision.argtypes = [
            ctypes.c_uint64,
            ctypes.c_uint64,
        ]
        lib.appui_event_oldest_retained_revision.restype = ctypes.c_uint64
        session.callback_queue_ptr = lib.aurora_get_callback_queue_ptr()
        if not session.callback_queue_ptr:
            print("[appui] WARNING: aurora_get_callback_queue_ptr returned NULL", file=sys.stderr)
            return None
        return session.callback_queue_ptr
    except (AttributeError, OSError) as e:
        print(f"[appui] WARNING: callback queue init failed: {e}", file=sys.stderr)
        return None


def _poll_callback_queue():
    """Drain all pending structured callbacks from the ring buffer."""
    _poll_callback_queue_counted()


_CALLBACK_WAIT_TIMEOUT_MS = 1_000
_LIFECYCLE_DISMISSED_CALLBACK_ID = (
    _miniapp_event_contract.ReservedEventID.LIFECYCLE_DISMISSED.value
)
_PRESENTATION_STATE_CALLBACK_ID = (
    _miniapp_event_contract.ReservedEventID.PRESENTATION_STATE.value
)
_BINDING_MUTATION_CALLBACK_ID = (
    _miniapp_event_contract.ReservedEventID.BINDING_MUTATION.value
)
_SYSTEM_FULL_SNAPSHOT_CALLBACK_ID = (
    _miniapp_event_contract.ReservedEventID.SYSTEM_REQUEST_FULL_SNAPSHOT.value
)
_SYSTEM_UI_TRANSACTION_CALLBACK_ID = (
    _miniapp_event_contract.ReservedEventID.SYSTEM_UI_TRANSACTION.value
)
_ASYNC_CANCEL_CALLBACK_ID = (
    _miniapp_event_contract.ReservedEventID.ASYNC_CANCEL.value
)
_ASYNC_REQUEST_KEY = _miniapp_event_contract.ASYNC_REQUEST_ID_KEY


def _callback_poll_loop(worker_token, cancel_event):
    """Event-driven callback consumer owned by one immutable run token."""
    session = _runtime_session
    lib = _init_lib()
    native_wait = getattr(lib, 'appui_callback_wait', None) if lib else None
    while (not cancel_event.is_set()
           and session.running
           and session.session_token == worker_token):
        if native_wait is not None:
            native_wait(_CALLBACK_WAIT_TIMEOUT_MS)
        elif cancel_event.wait(0.050):
            break
        if (cancel_event.is_set()
                or not session.running
                or session.session_token != worker_token):
            break
        _poll_callback_queue_counted()


def _poll_callback_queue_counted():
    """Drain callbacks and return True if at least one was processed."""
    lib = _init_lib()
    if not lib:
        return False
    if _take_terminal_dismiss(lib):
        _on_dismissed()
        return True
    # Animation completions can release renderer-owned callback graph leases
    # without emitting an action event.  The native wake primitive brings us
    # here so reclamation and bounded-history backpressure make progress even
    # when the event ring itself is empty.
    _refresh_native_revision_retention()
    qp = _init_callback_queue()
    if not qp:
        return False
    entry = _AuroraCallbackEntry()
    processed = False
    while lib.aurora_callback_dequeue_export(qp, ctypes.byref(entry)) == 1:
        processed = True
        try:
            session = _runtime_session
            if (entry.session_token != session.session_token
                    or entry.generation != session.generation):
                session.stale_event_count += 1
                _diagnostics.record(
                    "event.rejected",
                    reason="stale_session",
                    event_session=int(entry.session_token),
                    active_session=int(session.session_token),
                    event_generation=int(entry.generation),
                    active_generation=int(session.generation),
                )
                continue
            if entry.sequence <= session.last_event_sequence:
                _diagnostics.record(
                    "event.rejected",
                    reason="non_monotonic_sequence",
                    sequence=int(entry.sequence),
                    last_sequence=int(session.last_event_sequence),
                )
                continue
            session.last_event_sequence = int(entry.sequence)
            session.current_event_transaction_id = int(entry.transaction_id)
            cb_id = entry.callback_id.decode('utf-8', errors='replace').rstrip('\x00')
            vtype = entry.value_type
            value = _NO_CALLBACK_VALUE
            if vtype == _miniapp_event_contract.CallbackValueType.STRING:
                value = entry.string_val.decode('utf-8', errors='replace').rstrip('\x00')
            elif vtype == _miniapp_event_contract.CallbackValueType.DOUBLE:
                value = entry.double_val
            elif vtype == _miniapp_event_contract.CallbackValueType.BOOL:
                value = entry.bool_val != 0
            elif vtype == _miniapp_event_contract.CallbackValueType.JSON:
                raw_json = entry.string_val.decode(
                    'utf-8', errors='strict').rstrip('\x00')
                value = json.loads(raw_json)
            elif vtype == _miniapp_event_contract.CallbackValueType.EVENT_REFERENCE:
                reference = entry.string_val.decode(
                    'utf-8', errors='strict').rstrip('\x00')
                envelope = _take_native_callback_payload(reference)
                if not isinstance(envelope, dict):
                    _diagnostics.record(
                        'event.rejected',
                        reason='missing_payload_reference',
                        payload_reference=reference,
                    )
                    continue
                cb_id = str(envelope.get('callback_id') or '')
                nested_type = int(envelope.get('value_type') or 0)
                if nested_type == _miniapp_event_contract.CallbackValueType.STRING:
                    value = envelope.get('string_value')
                elif nested_type == _miniapp_event_contract.CallbackValueType.DOUBLE:
                    value = envelope.get('double_value')
                elif nested_type == _miniapp_event_contract.CallbackValueType.BOOL:
                    value = bool(envelope.get('bool_value'))
                elif nested_type == _miniapp_event_contract.CallbackValueType.JSON:
                    value = json.loads(envelope.get('string_value') or 'null')
                elif nested_type != _miniapp_event_contract.CallbackValueType.NONE:
                    raise ValueError(
                        f'Unsupported AppUI callback envelope type {nested_type}'
                    )
            elif vtype != _miniapp_event_contract.CallbackValueType.NONE:
                raise ValueError(f'Unsupported AppUI callback value type {vtype}')
            if not cb_id:
                _diagnostics.record('event.rejected', reason='empty_callback_id')
                continue
            _dispatch_native_callback(
                cb_id,
                value,
                ui_revision=int(entry.ui_revision),
                event_transaction_id=int(entry.transaction_id),
            )
        except Exception:
            _report_error()
        finally:
            _runtime_session.current_event_transaction_id = 0
            _release_native_event_revision(entry)
    return processed


def _take_terminal_dismiss(lib):
    """Consume an exact-epoch dismissal from the non-droppable native slot."""
    take = getattr(lib, 'appui_take_terminal_dismiss', None)
    session = _runtime_session
    if take is None or not session.running:
        return False
    try:
        return bool(take(
            int(session.session_token),
            int(session.generation),
        ))
    except (AttributeError, OSError, TypeError):
        # Compatibility with an older embedded bridge during development.  A
        # production build always retains this export through the symbol keeper.
        return False


def _release_native_event_revision(entry):
    """Release one native mailbox lease and prune unreachable closure graphs."""
    lib = _init_lib()
    release = getattr(lib, 'appui_event_revision_consumed', None) if lib else None
    if release is None:
        return
    oldest = int(release(
        int(entry.session_token),
        int(entry.generation),
        int(entry.ui_revision),
    ))
    session = _runtime_session
    if (entry.session_token == session.session_token
            and entry.generation == session.generation):
        session.prune_callback_versions(oldest)
        if (session.callback_graph_backpressured
                and len(session.callback_versions) < _MAX_CALLBACK_GRAPH_HISTORY):
            session.callback_graph_backpressured = False
            _schedule_rebuild_force()


def _oldest_native_event_revision():
    lib = _init_lib()
    query = (
        getattr(lib, 'appui_event_oldest_retained_revision', None)
        if lib else None
    )
    session = _runtime_session
    if query is None or not session.native_event_session_active:
        return None
    return int(query(session.session_token, session.generation))


def _refresh_native_revision_retention():
    """Prune callback graphs after mailbox or renderer leases are released."""
    session = _runtime_session
    oldest = _oldest_native_event_revision()
    if oldest is None:
        return
    session.prune_callback_versions(oldest)
    if (session.callback_graph_backpressured
            and len(session.callback_versions) < _MAX_CALLBACK_GRAPH_HISTORY):
        session.callback_graph_backpressured = False
        _schedule_rebuild_force()


def _take_native_callback_payload(reference):
    """Atomically consume one host-owned oversized callback envelope."""
    lib = _init_lib()
    take = getattr(lib, 'appui_callback_payload_take', None) if lib else None
    free = getattr(lib, 'bridge_free_cstring', None) if lib else None
    if take is None or free is None:
        return None
    pointer = take(str(reference).encode('utf-8'))
    if not pointer:
        return None
    try:
        raw = ctypes.string_at(pointer).decode('utf-8', errors='strict')
        return json.loads(raw)
    finally:
        free(pointer)


def _enqueue_runtime_control(name, action, *, event_transaction_id=0):
    """Serialize mutable runtime control work with callback/rebuild segments."""
    session = _runtime_session
    executor = session.user_callback_executor
    token = int(session.session_token)
    generation = int(session.generation)

    def guarded_action():
        if (session.running
                and session.session_token == token
                and session.generation == generation):
            origin_token = _rebuild_origin_context.set(
                int(event_transaction_id or 0)
            )
            try:
                action()
            finally:
                _rebuild_origin_context.reset(origin_token)

    if executor is not None and executor.call_soon(guarded_action):
        return True
    _diagnostics.record(
        'runtime.control_rejected',
        control=str(name),
        session_token=token,
        generation=generation,
    )
    return False


def _dispatch_native_callback(
    callback_id,
    value=_NO_CALLBACK_VALUE,
    *,
    ui_revision=None,
    event_transaction_id=0,
):
    """Route structured native events through the single callback queue."""
    if callback_id == _LIFECYCLE_DISMISSED_CALLBACK_ID:
        _on_dismissed()
        return
    if callback_id == _PRESENTATION_STATE_CALLBACK_ID:
        _enqueue_runtime_control(
            'presentation_state',
            lambda: _handle_native_presentation_state(value),
            event_transaction_id=event_transaction_id,
        )
        return
    if callback_id == _BINDING_MUTATION_CALLBACK_ID:
        _enqueue_native_binding_mutation(
            value,
            ui_revision=ui_revision,
            event_transaction_id=event_transaction_id,
        )
        return
    if callback_id == _SYSTEM_FULL_SNAPSHOT_CALLBACK_ID:
        _diagnostics.record(
            "native.full_snapshot_requested",
            payload=value,
        )
        _enqueue_runtime_control(
            'full_snapshot',
            _schedule_rebuild_force,
            event_transaction_id=event_transaction_id,
        )
        return
    if callback_id == _SYSTEM_UI_TRANSACTION_CALLBACK_ID:
        _enqueue_runtime_control(
            'ui_transaction_status',
            lambda: _handle_native_ui_transaction_status(value),
            event_transaction_id=event_transaction_id,
        )
        return
    if callback_id == _ASYNC_CANCEL_CALLBACK_ID:
        request_id = (
            str(value.get('request_id') or '')
            if isinstance(value, dict) else str(value or '')
        )
        executor = _runtime_session.user_callback_executor
        if request_id and executor is not None:
            executor.cancel(request_id)
        return
    _enqueue_user_callback(
        callback_id,
        value,
        ui_revision=ui_revision,
        event_transaction_id=event_transaction_id,
    )


def _send_native_binding_receipt(
    *,
    input_key,
    binding_id,
    mutation_id,
    result,
    ui_revision,
):
    """Return a bounded canonical Binding acknowledgement to Swift."""
    session = _runtime_session
    payload = {
        "schema": "pythonide.binding-receipt.v1",
        "input_key": str(input_key),
        "binding_id": str(binding_id),
        "mutation_id": int(mutation_id),
        "status": str(result.status),
        "canonical_value": result.canonical_value,
        "revision": int(result.revision),
    }
    if result.error is not None:
        payload["error"] = result.error.to_dict()
    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        payload["status"] = "error"
        payload["canonical_value"] = None
        payload["error"] = {
            "$error": "pythonide.error.v1",
            "domain": "appui.binding",
            "code": "receipt_not_serializable",
            "message": str(exc),
            "recoverable": True,
            "details": {"binding_id": str(binding_id)},
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    if len(encoded) > _miniapp_event_contract.INLINE_VALUE_MAX_BYTES:
        _diagnostics.record(
            "binding.receipt_rejected",
            reason="payload_too_large",
            binding_id=str(binding_id),
            byte_count=len(encoded),
        )
        _schedule_rebuild_force()
        return False
    lib = _init_lib()
    apply_receipt = (
        getattr(lib, "appui_binding_apply_receipt", None)
        if lib is not None else None
    )
    if apply_receipt is None:
        _diagnostics.record(
            "binding.receipt_fallback",
            reason="native_symbol_missing",
            binding_id=str(binding_id),
        )
        _schedule_rebuild_force()
        return False
    accepted = int(apply_receipt(
        int(session.session_token),
        int(session.generation),
        int(ui_revision or 0),
        encoded,
        len(encoded),
    )) == 1
    if not accepted:
        _diagnostics.record(
            "binding.receipt_rejected",
            reason="native_epoch_or_mutation_mismatch",
            binding_id=str(binding_id),
            mutation_id=int(mutation_id),
        )
        _schedule_rebuild_force()
    return accepted


def _enqueue_native_binding_mutation(
    value,
    *,
    ui_revision=None,
    event_transaction_id=0,
):
    """Apply one revision-checked native proposal on the UI actor."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            value = None
    if not isinstance(value, dict):
        _diagnostics.record(
            "binding.mutation_rejected",
            reason="invalid_payload",
        )
        return False

    binding_id = str(value.get("binding_id") or "")
    binding_field = str(value.get("binding_field") or "")
    callback_id = str(value.get("callback_id") or "")
    input_key = str(value.get("input_key") or "")
    mutation_id = value.get("mutation_id")
    source_revision = value.get("binding_revision")
    try:
        mutation_id = int(mutation_id)
        source_revision = int(source_revision)
    except (TypeError, ValueError):
        mutation_id = 0
        source_revision = -1
    if (
        not binding_id
        or not binding_field
        or not callback_id
        or not input_key
        or mutation_id <= 0
        or source_revision < 0
    ):
        _diagnostics.record(
            "binding.mutation_rejected",
            reason="invalid_fields",
            binding_id=binding_id,
        )
        return False

    session = _runtime_session
    callback = session.resolve_callback(callback_id, ui_revision=ui_revision)
    binding = getattr(callback, "binding", None)
    if (
        not callable(callback)
        or not callable(getattr(callback, "propose", None))
        or getattr(binding, "binding_id", None) != binding_id
        or getattr(binding, "field_name", None) != binding_field
    ):
        _diagnostics.record(
            "binding.mutation_rejected",
            reason="callback_or_binding_mismatch",
            binding_id=binding_id,
            callback_id=callback_id,
            ui_revision=ui_revision,
        )
        return False

    proposed_value = value.get("value")
    token = session.session_token
    generation = session.generation

    async def apply_proposal():
        result = callback.propose(
            proposed_value,
            source_revision=source_revision,
            mutation_id=mutation_id,
        )
        _send_native_binding_receipt(
            input_key=input_key,
            binding_id=binding_id,
            mutation_id=mutation_id,
            result=result,
            ui_revision=ui_revision,
        )
        if result.accepted:
            observer_result = callback.notify(result)
            if _inspect.isawaitable(observer_result):
                await observer_result
        else:
            # Also publish a canonical tree for older native views and sibling
            # controls that share the same State field.
            _schedule_rebuild_force()

    async def invoke():
        await _invoke_callback_async(
            token,
            generation,
            callback_id,
            apply_proposal,
            _NO_CALLBACK_VALUE,
            int(event_transaction_id or 0),
        )

    executor = session.user_callback_executor
    if executor is None:
        try:
            _asyncio.run(invoke())
            return True
        except Exception:
            _report_error()
            return False
    work = CallbackWork(
        session_token=token,
        generation=generation,
        callback_id=callback_id,
        validate=lambda: (
            session.running
            and session.session_token == token
            and session.generation == generation
            and session.resolve_callback(
                callback_id,
                ui_revision=ui_revision,
            ) is callback
        ),
        invoke=invoke,
    )
    if executor.submit(work):
        return True
    _diagnostics.record(
        "binding.mutation_rejected",
        reason="executor_overflow",
        binding_id=binding_id,
    )
    _fail_callback_executor_overload()
    return False


def _handle_native_ui_transaction_status(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            value = None
    if not isinstance(value, dict):
        _diagnostics.record(
            "ui_transaction.status_rejected",
            reason="invalid_payload",
        )
        return
    transaction_id = value.get('transaction_id')
    status = str(value.get('status') or '')
    if not isinstance(transaction_id, int) or transaction_id <= 0 or not status:
        _diagnostics.record(
            "ui_transaction.status_rejected",
            reason="invalid_fields",
        )
        return
    _diagnostics.record(
        "ui_transaction.status",
        transaction_id=transaction_id,
        status=status,
        animated=bool(value.get('animated')),
        origin_event_transaction_id=int(
            value.get('origin_event_transaction_id') or 0
        ),
        revision=int(value.get('revision') or 0),
    )
    animated = bool(value.get('animated'))
    terminal = (
        status in {
            'animation_completed',
            'animation_cancelled',
            'full_tree_applied',
            'presentation_completed',
        }
        or status.startswith(('rejected_', 'full_tree_rejected_',
                              'presentation_rejected_'))
        or (status == 'applied' and not animated)
    )
    if terminal:
        _settle_ui_transaction(transaction_id, status)


def _handle_native_presentation_state(value):
    """Mirror a system-driven presentation change into Python state.

    SwiftUI writes a presentation binding to ``false`` for interactive sheet
    dismissal, alert actions, and navigation pops.  Keeping that mutation only
    in Swift made the next unrelated rebuild resurrect the surface from stale
    Python state.
    """
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            _diagnostics.record(
                "presentation.native_state_rejected",
                reason="invalid_json",
            )
            return False
    if not isinstance(value, dict):
        _diagnostics.record(
            "presentation.native_state_rejected",
            reason="invalid_payload",
        )
        return False

    field = str(value.get("field") or "")
    binding_key = str(value.get("binding_key") or "")
    binding_id = str(value.get("binding_id") or "")
    is_presented = value.get("is_presented")
    session = _runtime_session
    state = session.user_state
    if (
        not field
        or not binding_key
        or not isinstance(is_presented, bool)
        or field not in (session.presentation_registry or {})
        or not _presentation.registry_contains_binding(
            session.presentation_registry,
            field,
            binding_key,
            binding_id,
        )
    ):
        _diagnostics.record(
            "presentation.native_state_rejected",
            reason="unregistered_or_stale_binding",
            field=field,
            binding_key=binding_key,
            binding_id=binding_id,
        )
        return False

    if not is_presented:
        _mark_presentation_content_closed(
            session.presentation_registry,
            {field: False},
        )

    binding_record = (
        session.resolve_binding(binding_id, field)
        if binding_id else None
    )
    if binding_id and binding_record is None:
        _diagnostics.record(
            "presentation.native_state_rejected",
            reason="binding_owner_missing",
            field=field,
            binding_key=binding_key,
            binding_id=binding_id,
        )
        return False
    binding_owner = None
    if binding_record is not None:
        binding_record['setter'](is_presented)
        owner_ref = binding_record.get('owner_ref')
        binding_owner = owner_ref() if owner_ref is not None else None
    elif state is not None:
        # Compatibility adapter for legacy boolean expressions that predate
        # explicit Binding identities.
        _write_presentation_values_silent(state, {field: is_presented})
    else:
        _diagnostics.record(
            "presentation.native_state_rejected",
            reason="legacy_state_owner_missing",
            field=field,
            binding_key=binding_key,
        )
        return False
    if session.last_tree_dict is not None:
        patched = _presentation.patch_presentation_binding(
            session.last_tree_dict,
            session.presentation_registry,
            field=field,
            binding_key=binding_key,
            binding_id=binding_id,
            is_presented=is_presented,
        )
        if not _accept_native_cache_patch(
            patched,
            phase="native_presentation_backwrite",
        ):
            _schedule_rebuild_force()

    persistence_owner = binding_owner if binding_owner is not None else state
    schedule_persist = getattr(persistence_owner, "_schedule_persist", None)
    if callable(schedule_persist):
        try:
            schedule_persist(field)
        except Exception:
            pass
    _diagnostics.record(
        "presentation.native_state_applied",
        field=field,
        is_presented=is_presented,
        binding_key=binding_key,
        binding_id=binding_id,
    )
    _events.emit_rebuild_request(
        "presentation.native_state_rebuild",
        source="native_presentation_binding",
        target=field,
        schedule_rebuild=_schedule_rebuild,
        reason="native_state_backwrite",
    )
    return True


def _start_callback_poller():
    """Start exactly one event consumer for the current immutable run."""
    session = _runtime_session
    thread = session.callback_poll_thread
    if (thread is not None and thread.is_alive()
            and session.callback_worker_token == session.session_token
            and not session.callback_poll_cancel.is_set()):
        return
    if thread is not None and thread.is_alive():
        session.callback_poll_cancel.set()
        lib = _init_lib()
        wake = getattr(lib, 'appui_callback_wake', None) if lib else None
        if wake is not None:
            wake()
        if thread is not threading.current_thread():
            thread.join(timeout=1.0)
        if thread.is_alive():
            raise RuntimeError('Previous AppUI callback worker did not stop')
    qp = _init_callback_queue()
    if qp:
        print(f"[appui] Callback poller starting (queue ptr=0x{qp:x})", file=sys.stderr)
    else:
        print("[appui] WARNING: Callback poller starting WITHOUT valid queue ptr", file=sys.stderr)
    cancel_event = threading.Event()
    worker_token = int(session.session_token)
    session.callback_poll_cancel = cancel_event
    session.callback_worker_token = worker_token
    session.callback_poll_thread = threading.Thread(
        target=_callback_poll_loop,
        args=(worker_token, cancel_event),
        name=f'AppUICallback-{worker_token}',
        daemon=True,
    )
    session.callback_poll_thread.start()


def _stop_callback_poller():
    session = _runtime_session
    session.callback_poll_cancel.set()
    lib = _init_lib()
    wake = getattr(lib, 'appui_callback_wake', None) if lib else None
    if wake is not None:
        wake()
    thread = session.callback_poll_thread
    if (thread is not None and thread.is_alive()
            and thread is not threading.current_thread()):
        thread.join(timeout=1.0)
        if thread.is_alive():
            _diagnostics.record(
                'callback.worker_stop_timeout',
                session_token=session.callback_worker_token,
            )


def _begin_native_event_session():
    session = _runtime_session
    lib = _init_lib()
    begin = getattr(lib, "appui_event_session_begin", None) if lib else None
    if begin is not None:
        begin(session.session_token, session.generation)
    session.native_event_session_active = True
    session.resources.activate_session()


def _cut_over_native_generation(previous_generation, *, target_generation=None):
    """Advance every native AppUI identity before publishing new UI work."""
    session = _runtime_session
    lib = _init_lib()
    cutover = getattr(lib, 'appui_runtime_generation_cutover', None) if lib else None
    if cutover is None:
        raise RuntimeError(
            'AppUI native kernel does not support atomic generation cutover'
        )
    target_generation = int(
        session.generation
        if target_generation is None else target_generation
    )
    result = int(cutover(
        session.session_token,
        int(previous_generation),
        target_generation,
        8_000,
    ))
    if result != 1:
        _diagnostics.record(
            'session.generation_cutover_failed',
            session_token=session.session_token,
            previous_generation=int(previous_generation),
            generation=target_generation,
            native_error=result,
        )
        raise RuntimeError(
            f'AppUI native generation cutover failed ({result})'
        )
    _diagnostics.record(
        'session.generation_cutover',
        session_token=session.session_token,
        previous_generation=int(previous_generation),
        generation=target_generation,
    )


def _end_native_event_session():
    session = _runtime_session
    lib = _init_lib()
    end = getattr(lib, "appui_event_session_end", None) if lib else None
    if end is not None:
        end(session.session_token, session.generation)
    session.native_event_session_active = False


def _report_miniapp_start(status, message=''):
    """Resolve the native MiniApp launch ticket, when this is a managed run."""
    ticket = _miniapp_execution_context.get(
        'PYTHONIDE_MINIAPP_RUN_TICKET', ''
    ).strip()
    if not ticket:
        return
    report = getattr(_init_lib(), 'miniapp_runtime_report_start', None)
    if report is None:
        return
    try:
        report(
            ticket.encode('utf-8'),
            str(status).encode('utf-8'),
            str(message or '').encode('utf-8'),
        )
    except Exception:
        _diagnostics.record(
            "startup.ack_failed",
            status=str(status),
        )


# ==================== Callback Management (Stable-Key + Generation-Based) ====================

def _takes_two_args(func):
    """Return True if *func* accepts exactly 2 positional parameters."""
    import inspect
    try:
        sig = inspect.signature(func)
        params = [p for p in sig.parameters.values()
                  if p.default is inspect.Parameter.empty
                  and p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                 inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        return len(params) == 2
    except (ValueError, TypeError):
        return False


def _call_navigation_destination_builder(builder, data):
    """Call a NavigationStack destination builder with the right arity.

    Value routes conceptually pass the payload to the builder even when the
    payload is None.  Older examples also used no-arg builders for routes that
    ignore data, so support both forms.
    """
    return _invoke_compatible_callable(builder, data)


def _register_callback(func, suffix=None, key=None):
    """Register a callback for the current build cycle.

    Called during _build() (via _props / _Mod._build_value), so callbacks are
    always registered into the *current* generation after the swap.

    Args:
        func:   Callable to register. None → returns None.
        suffix: Appended to _current_path for a stable ID (used in _props).
        key:    Explicit full key (used in _Mod._build_value paths).
    """
    if func is None:
        return None
    func = normalize_callback(
        func,
        owner="AppUI",
        field="callback",
        optional=False,
    )
    if key:
        cb_id = key
    elif suffix:
        cb_id = f"{_runtime_session.current_path}.{suffix}"
    else:
        import uuid as _uuid
        cb_id = _uuid.uuid4().hex[:12]
    _runtime_session.register_callback(cb_id, func)
    return cb_id


class _CallbackMutationContext:
    __slots__ = (
        'session_token',
        'generation',
        'event_transaction_id',
        'needs_rebuild',
        'has_presentation_change',
        'is_async',
        'flush_scheduled',
        'lock',
    )

    def __init__(self, session_token, generation, event_transaction_id):
        self.session_token = int(session_token)
        self.generation = int(generation)
        self.event_transaction_id = int(event_transaction_id)
        self.needs_rebuild = False
        self.has_presentation_change = False
        self.is_async = False
        self.flush_scheduled = False
        self.lock = threading.RLock()


def _mark_callback_mutation(mutation, *, presentation=False):
    with mutation.lock:
        mutation.needs_rebuild = True
        if presentation:
            mutation.has_presentation_change = True
        return mutation.is_async


def _callback_mutation_pending(mutation):
    with mutation.lock:
        return mutation.needs_rebuild


_callback_mutation_context = _contextvars.ContextVar(
    'appui_callback_mutation_context',
    default=None,
)
_rebuild_origin_context = _contextvars.ContextVar(
    'appui_rebuild_origin_event_transaction_id',
    default=0,
)


def _callback_execution_is_current(session=None):
    session = _runtime_session if session is None else session
    context = _callback_mutation_context.get()
    if context is None:
        return True
    return (
        context.session_token == session.session_token
        and context.generation == session.generation
    )


def _callback_state_mutation_is_allowed():
    """Validate an escaped callback without acquiring a cross-thread lock.

    User code can block forever, so no session-owned lock may be held across
    an arbitrary callback.  Coherent snapshots are guaranteed by executing
    every rebuild on the epoch-owned callback actor at Python yield points.
    """
    mutation = _callback_mutation_context.get()
    if mutation is None:
        return True
    session = _runtime_session
    executor = session.user_callback_executor
    return (
        _callback_execution_is_current(session)
        and session.running
        and (
            executor is None
            or (
                executor.owns_current_thread()
                and executor.state_mutation_allowed()
            )
        )
    )


@_contextlib.contextmanager
def _state_mutation_scope(owner=None):
    """Hold the epoch snapshot gate only for one concrete state operation.

    body()/tree lowering holds the same serializer, so a background Timer or
    native acknowledgement cannot change a field halfway through a snapshot.
    Unlike the removed callback-wide lock, this scope never spans arbitrary
    user code and the serializer object is replaced at every run generation.
    """
    session = _runtime_session
    provenance = _thread_epoch_context.get()
    current_epoch = (
        int(session.session_token),
        int(session.generation),
    )
    executor = session.user_callback_executor
    is_owner_thread = session.owner_thread_id == threading.get_ident()
    is_actor_thread = bool(
        executor is not None and executor.owns_current_thread()
    )
    provenance_rejected = (
        provenance is not None and provenance != current_epoch
    )
    unowned_background_thread = (
        session.running
        and session.owner_thread_id is not None
        and provenance is None
        and not is_owner_thread
        and not is_actor_thread
    )
    owner_ref = getattr(owner, '_appui_state_owner_ref', None)
    if callable(owner_ref):
        owner = owner_ref()
    owner_token = int(getattr(owner, '_appui_owner_session_token', 0) or 0)
    owner_generation = int(getattr(owner, '_appui_owner_generation', 0) or 0)
    owner_epoch_rejected = bool(
        owner_token
        and (owner_token, owner_generation) != current_epoch
    )
    if (not _callback_state_mutation_is_allowed()
            or provenance_rejected
            or unowned_background_thread
            or owner_epoch_rejected
            or (not session.running and provenance is not None)):
        _diagnostics.record(
            'state.mutation_rejected',
            reason=(
                'stale_thread_epoch'
                if provenance_rejected else
                'unowned_background_thread'
                if unowned_background_thread else
                'stale_state_owner'
                if owner_epoch_rejected else
                'inactive_thread_epoch'
                if not session.running and provenance is not None else
                'stale_or_off_actor_callback'
            ),
        )
        raise RuntimeError(
            'AppUI state mutation must run on its current UI actor; '
            'return background work to the callback before updating state'
        )
    if not session.running:
        yield
        return
    if owner is not None and owner_token == 0:
        try:
            object.__setattr__(
                owner,
                '_appui_owner_session_token',
                current_epoch[0],
            )
            object.__setattr__(
                owner,
                '_appui_owner_generation',
                current_epoch[1],
            )
        except (AttributeError, TypeError):
            pass
    token = int(session.session_token)
    generation = int(session.generation)
    serializer = session.rebuild_serializer
    serializer.acquire()
    try:
        if (not session.running
                or session.session_token != token
                or session.generation != generation
                or session.rebuild_serializer is not serializer
                or not _callback_state_mutation_is_allowed()):
            _diagnostics.record(
                'state.mutation_rejected',
                reason='epoch_changed_while_waiting',
            )
            raise RuntimeError(
                'AppUI state mutation rejected because its run epoch ended'
            )
        yield
    finally:
        serializer.release()


def _callback_mutation_requires_snapshot():
    """Fast-path writes are staged while a callback segment is open."""
    return _callback_mutation_context.get() is not None


def _rebind_state_owner(owner, session=None):
    """Adopt an explicitly reused State into a new run/generation."""
    if owner is None:
        return
    session = _runtime_session if session is None else session
    try:
        object.__setattr__(
            owner,
            '_appui_owner_session_token',
            int(session.session_token),
        )
        object.__setattr__(
            owner,
            '_appui_owner_generation',
            int(session.generation),
        )
    except (AttributeError, TypeError):
        return


def _adopt_state_owner_on_read(owner):
    """Bind a global State when the current body first reads it."""
    session = _runtime_session
    if not session.running:
        return
    executor = session.user_callback_executor
    on_runtime_thread = (
        session.owner_thread_id == threading.get_ident()
        or (executor is not None and executor.owns_current_thread())
    )
    provenance = _thread_epoch_context.get()
    if on_runtime_thread and (
        provenance is None
        or provenance == (session.session_token, session.generation)
    ):
        _rebind_state_owner(owner, session)


def _enqueue_user_callback(
    callback_id,
    value=_NO_CALLBACK_VALUE,
    *,
    ui_revision=None,
    event_transaction_id=0,
):
    """Resolve an immutable graph entry, then leave ingress immediately."""
    session = _runtime_session
    func = session.resolve_callback(callback_id, ui_revision=ui_revision)
    if not callable(func):
        _diagnostics.record(
            'callback.rejected',
            reason='handler_missing',
            callback_id=str(callback_id),
            ui_revision=ui_revision,
        )
        return False
    request_id = None
    user_value = value
    if isinstance(value, dict) and _ASYNC_REQUEST_KEY in value:
        request_id = str(value.get(_ASYNC_REQUEST_KEY) or '') or None
        user_value = _NO_CALLBACK_VALUE
    token = session.session_token
    generation = session.generation
    executor = session.user_callback_executor
    if executor is None:
        try:
            _asyncio.run(_invoke_callback_async(
                token,
                generation,
                str(callback_id),
                func,
                user_value,
                int(event_transaction_id or 0),
            ))
        except Exception as exc:
            if request_id:
                _complete_native_async_callback(
                    request_id,
                    'failed',
                    str(exc) or exc.__class__.__name__,
                )
            return False
        if request_id:
            _complete_native_async_callback(request_id, 'completed')
        return True

    work = CallbackWork(
        session_token=token,
        generation=generation,
        callback_id=str(callback_id),
        validate=lambda: (
            session.running
            and session.session_token == token
            and session.generation == generation
            and session.resolve_callback(
                callback_id,
                ui_revision=ui_revision,
            ) is func
        ),
        request_id=request_id,
        invoke=lambda: _invoke_callback_async(
            token,
            generation,
            str(callback_id),
            func,
            user_value,
            int(event_transaction_id or 0),
        ),
        complete=(
            (lambda status, message: _complete_native_async_callback(
                request_id,
                status,
                message,
            ))
            if request_id else None
        ),
    )
    if executor.submit(work):
        return True
    _diagnostics.record(
        'callback.executor_overflow',
        callback_id=str(callback_id),
        pending=executor.pending_count,
        capacity=executor.capacity,
    )
    _fail_callback_executor_overload()
    return False


async def _invoke_callback_async(
    session_token,
    generation,
    callback_id,
    func,
    value,
    event_transaction_id,
    allow_inactive=False,
    suppress_errors=False,
):
    session = _runtime_session
    if ((not allow_inactive and not session.running)
            or session.session_token != session_token
            or session.generation != generation):
        return
    mutation = _CallbackMutationContext(
        session_token,
        generation,
        event_transaction_id,
    )
    context_token = _callback_mutation_context.set(mutation)
    has_value = value is not _NO_CALLBACK_VALUE
    failure = None
    try:
        with _events.transaction(
            'callback',
            source='swift_callback',
            callback_id=callback_id,
            value_type=type(value).__name__ if has_value else 'none',
        ):
            _events.dispatch(
                'callback.invoke',
                source='swift_callback',
                target=callback_id,
                has_value=has_value,
            )
            try:
                result = (
                    _invoke_compatible_callable(func, value)
                    if has_value else func()
                )
                if _inspect.isawaitable(result):
                    with mutation.lock:
                        mutation.is_async = True
                    _flush_callback_mutations(session, mutation)
                    await result
            except _asyncio.CancelledError:
                raise
            except Exception as exc:
                _report_error()
                failure = exc
        if (session.running
                and session.session_token == session_token
                and session.generation == generation
                and _callback_mutation_pending(mutation)):
            _flush_callback_mutations(session, mutation)
        if failure is not None and not suppress_errors:
            raise failure
    finally:
        if (_callback_mutation_pending(mutation)
                and session.running
                and session.session_token == session_token
                and session.generation == generation):
            _flush_callback_mutations(session, mutation)
        _callback_mutation_context.reset(context_token)


def _queue_async_callback_flush(session, mutation):
    """Publish one coherent state snapshot after the coroutine yields.

    ``call_soon`` runs only after the currently executing synchronous portion
    of the coroutine returns to the event loop.  That gives async callbacks
    the same atomic write boundary as synchronous callbacks without freezing
    the UI for the lifetime of a network request or other long await.
    """
    with mutation.lock:
        if mutation.flush_scheduled:
            return
        mutation.flush_scheduled = True

    def _publish():
        with mutation.lock:
            mutation.flush_scheduled = False
        if (session.running
                and session.session_token == mutation.session_token
                and session.generation == mutation.generation):
            _flush_callback_mutations(session, mutation)

    executor = session.user_callback_executor
    if executor is not None and executor.call_soon(_publish):
        return
    # The compatibility-only direct callback path has no session executor.
    # It may use its local loop, but an arbitrary worker thread must never run
    # body()/SwiftUI commits inline.
    if executor is None:
        try:
            loop = _asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            loop.call_soon(_publish)
            return
    with mutation.lock:
        mutation.flush_scheduled = False
    _diagnostics.record(
        'callback.flush_rejected',
        session_token=mutation.session_token,
        generation=mutation.generation,
    )


def _flush_callback_mutations(session, mutation):
    executor = session.user_callback_executor
    if executor is not None and not executor.owns_current_thread():
        if executor.call_soon(
            lambda: _flush_callback_mutations(session, mutation)
        ):
            return
        _diagnostics.record(
            'callback.flush_rejected',
            reason='off_actor',
            session_token=mutation.session_token,
            generation=mutation.generation,
        )
        return
    with mutation.lock:
        mutation.flush_scheduled = False
        if not mutation.needs_rebuild:
            return
        mutation.needs_rebuild = False
        mutation.has_presentation_change = False
    origin_token = _rebuild_origin_context.set(mutation.event_transaction_id)
    try:
        # This function runs on the epoch-owned callback actor.  The event loop
        # cannot enter another synchronous callback segment until this native
        # commit finishes, so body() observes one complete segment snapshot.
        _rebuild_and_update(
            expected_session_token=mutation.session_token,
            expected_generation=mutation.generation,
        )
    finally:
        _rebuild_origin_context.reset(origin_token)


def _handle_callback(callback_id, value=_NO_CALLBACK_VALUE, *, string_value=None,
                     number_value=None, bool_value=None, ui_revision=None):
    """Compatibility adapter into the one canonical callback actor lane."""
    if string_value is not None:
        value = string_value
    elif number_value is not None:
        value = number_value
    elif bool_value is not None:
        value = bool_value
    return _enqueue_user_callback(
        callback_id,
        value,
        ui_revision=ui_revision,
        event_transaction_id=_runtime_session.current_event_transaction_id,
    )


def _complete_native_async_callback(request_id, status, message=None):
    if not request_id:
        return
    lib = _init_lib()
    complete = getattr(lib, 'appui_async_callback_complete', None) if lib else None
    if complete is None:
        return
    complete(
        str(request_id).encode('utf-8'),
        str(status).encode('utf-8'),
        str(message or '').encode('utf-8'),
    )


def _fail_callback_executor_overload():
    message = (
        'AppUI callback executor reached its safety limit; '
        'the MiniApp was stopped instead of losing user actions.'
    )
    lib = _init_lib()
    if lib is not None and hasattr(lib, 'swiftui_report_error'):
        lib.swiftui_report_error(message.encode('utf-8'))
    _runtime_session.stop()


def _report_error():
    """Send Python exception info to Swift for UI display."""
    import traceback as _tb
    msg = _tb.format_exc()
    print(msg, file=sys.stderr)
    lib = _init_lib()
    if lib:
        try:
            lib.swiftui_report_error(msg.encode('utf-8'))
        except Exception:
            pass


# ==================== Epoch-owned UI Rebuild Actor ====================

_REBUILD_DEBOUNCE_SECONDS = 0.016


def _arm_rebuild_actor(session, *, force=False):
    """Arm one coalesced tree rebuild on the callback event-loop actor.

    SwiftUI body evaluation must never race a synchronous Python callback.
    Scheduling it on the same asyncio actor means it can run only between
    callback segments (return/await), without holding a lock across user code.
    A monotonically increasing schedule id invalidates superseded timers.
    """
    with session.rebuild_actor_lock:
        if (not session.running
                or not session.render_ready
                or not session.rebuild_actor_pending):
            return False
        if session.rebuild_actor_timer_enqueued and not force:
            return True
        executor = session.user_callback_executor
        if executor is None:
            return False
        session.rebuild_actor_schedule_id += 1
        schedule_id = session.rebuild_actor_schedule_id
        session.rebuild_actor_timer_enqueued = True
        token = int(session.session_token)
        generation = int(session.generation)

    callback = lambda: _run_rebuild_actor(
        token,
        generation,
        schedule_id,
    )
    queued = (
        executor.call_soon(callback)
        if force
        else executor.call_later(_REBUILD_DEBOUNCE_SECONDS, callback)
    )
    if queued:
        return True
    with session.rebuild_actor_lock:
        if session.rebuild_actor_schedule_id == schedule_id:
            session.rebuild_actor_timer_enqueued = False
    _diagnostics.record(
        'rebuild.actor_rejected',
        session_token=token,
        generation=generation,
    )
    return False


def _request_rebuild_actor(session, *, force=False):
    with session.rebuild_actor_lock:
        if not session.running:
            return False
        session.rebuild_actor_pending = True
    return _arm_rebuild_actor(session, force=force)


def _mark_render_ready(session):
    with session.rebuild_actor_lock:
        if not session.running:
            return
        session.render_ready = True
    _arm_rebuild_actor(session)


def _run_rebuild_actor(session_token, generation, schedule_id):
    session = _runtime_session
    with session.rebuild_actor_lock:
        if (session.session_token != session_token
                or session.generation != generation
                or session.rebuild_actor_schedule_id != schedule_id):
            return
        session.rebuild_actor_timer_enqueued = False
        if (not session.running
                or not session.render_ready
                or not session.rebuild_actor_pending):
            return
        session.rebuild_actor_pending = False

    origin = session.take_rebuild_origin()
    origin_token = _rebuild_origin_context.set(origin)
    try:
        _rebuild_and_update(
            expected_session_token=session_token,
            expected_generation=generation,
        )
    finally:
        _rebuild_origin_context.reset(origin_token)
        # A state change that arrived during body evaluation gets its own next
        # actor turn instead of being lost behind the consumed pending bit.
        _arm_rebuild_actor(session)


def _schedule_rebuild():
    session = _runtime_session
    if not session.running or not _callback_execution_is_current(session):
        return
    if session.staged_generation is not None:
        session.staged_rebuild_requested = True
        return
    mutation = _callback_mutation_context.get()
    if mutation is not None:
        if _mark_callback_mutation(mutation):
            _events.emit_rebuild_schedule(
                'rebuild_scheduler',
                coalesced_in_async_callback=True,
            )
            _queue_async_callback_flush(session, mutation)
        else:
            _events.emit_rebuild_schedule(
                "rebuild_scheduler", coalesced_in_callback=True
            )
        return
    _events.emit_rebuild_schedule("rebuild_scheduler")
    session.note_rebuild_origin(
        _rebuild_origin_context.get()
        or session.current_event_transaction_id
    )
    _request_rebuild_actor(session)


def _schedule_rebuild_force():
    """Schedule an immediate/coalesced rebuild while preserving transactions."""
    session = _runtime_session
    if not session.running or not _callback_execution_is_current(session):
        return
    if session.staged_generation is not None:
        session.staged_rebuild_requested = True
        return
    mutation = _callback_mutation_context.get()
    if mutation is not None:
        is_async = _mark_callback_mutation(mutation)
        _events.emit_rebuild_schedule(
            "rebuild_scheduler",
            force=True,
            coalesced_in_callback=True,
        )
        if is_async:
            _queue_async_callback_flush(session, mutation)
        return
    _events.emit_rebuild_schedule("rebuild_scheduler", force=True)
    session.note_rebuild_origin(
        _rebuild_origin_context.get()
        or session.current_event_transaction_id
    )
    _request_rebuild_actor(session, force=True)


def _hash_value(v):
    """Compute a stable hash for any JSON-serializable value."""
    t = type(v)
    if t is dict:
        h = 0x345678
        for k in sorted(v):
            val = v[k]
            if k == '_h':
                continue
            h = h ^ (hash(k) * 1000003) ^ _hash_value(val)
        return h
    if t is list:
        h = 0x123456
        for item in v:
            h = (h * 1000003) ^ _hash_value(item)
        return h
    try:
        return hash(v)
    except TypeError:
        return id(v)


def _hash_tree(d):
    """Recursively compute and embed hashes into the tree dict.

    Each node dict gets a '_h' key with its content hash.
    Returns the root hash for O(1) change detection.
    """
    if not isinstance(d, dict) or 'type' not in d:
        return _hash_value(d)
    h = hash(d.get('type', ''))
    if d.get('key') is not None:
        h = (h * 1000003) ^ _hash_value(d.get('key'))
    props = d.get('props')
    if props:
        h = (h * 1000003) ^ _hash_value(props)
    children = d.get('children')
    if children:
        for c in children:
            h = (h * 1000003) ^ _hash_tree(c)
    mods = d.get('modifiers')
    if mods:
        h = (h * 1000003) ^ _hash_value(mods)
    d['_h'] = h
    return h


def _strip_hashes(d):
    """Remove _h keys before JSON serialization to keep payload clean."""
    if isinstance(d, dict):
        d.pop('_h', None)
        for v in d.values():
            _strip_hashes(v)
    elif isinstance(d, list):
        for v in d:
            _strip_hashes(v)


def _sanitize_tree_for_json(obj):
    """Assert the built tree is strict JSON data before transport.

    R5 normalizes every public prop and modifier before this final guard.
    Rewriting a non-finite value here would hide which API violated its
    contract, so the bridge now fails before encoding instead.
    """
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError("AppUI tree contains a non-finite number")
        return obj
    if isinstance(obj, dict):
        for k in obj:
            v = obj[k]
            fixed = _sanitize_tree_for_json(v)
            if fixed is not v:
                obj[k] = fixed
        return obj
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            fixed = _sanitize_tree_for_json(v)
            if fixed is not v:
                obj[i] = fixed
        return obj
    return obj


def _collect_timeline_intervals(obj, intervals):
    """Collect TimelineView refresh intervals from a built view tree."""
    if isinstance(obj, dict):
        if obj.get('type') == 'timeline_view':
            try:
                interval = float((obj.get('props') or {}).get('interval', 1.0))
            except (TypeError, ValueError):
                interval = 1.0
            if interval > 0:
                intervals.append(interval)
        for value in obj.values():
            _collect_timeline_intervals(value, intervals)
        return
    if isinstance(obj, list):
        for item in obj:
            _collect_timeline_intervals(item, intervals)


def _stop_timeline_refresh():
    """Stop the shared TimelineView refresh timer, if any."""
    session = _runtime_session
    if session.timeline_refresh_timer is not None:
        try:
            session.timeline_refresh_timer.stop()
        except Exception:
            pass
    session.timeline_refresh_timer = None
    session.timeline_refresh_interval = None


def _sync_timeline_refresh_from_tree(tree_dict):
    """Keep a single periodic rebuild timer in sync with active TimelineViews."""
    session = _runtime_session
    intervals = []
    _collect_timeline_intervals(tree_dict, intervals)
    min_interval = min(intervals) if intervals else None

    if min_interval is None:
        _stop_timeline_refresh()
        return

    if (session.timeline_refresh_timer is not None
            and session.timeline_refresh_timer.is_running
            and session.timeline_refresh_interval is not None
            and abs(session.timeline_refresh_interval - min_interval) < 1e-9):
        return

    _stop_timeline_refresh()
    session.timeline_refresh_interval = min_interval
    session.timeline_refresh_timer = Timer(interval=min_interval, repeats=True)
    session.timeline_refresh_timer.start()


# ==================== Tree Diff Engine (Phase 2) ====================

_OP_SET_PROP     = 0x01
_OP_INSERT_NODE  = 0x02
_OP_REMOVE_NODE  = 0x03
_OP_MOVE_NODE    = 0x04
_OP_SET_MOD      = 0x05
_OP_UPDATE_PROPS = 0x08


def _new_tree_diff_batch(root_path):
    return {
        "root_path": root_path,
        "planned_remove": 0,
        "planned_move": 0,
        "planned_insert": 0,
        "planned_update": 0,
        "op_update_props": 0,
        "op_set_prop": 0,
        "op_set_mod": 0,
        "op_remove": 0,
        "op_move": 0,
        "op_insert": 0,
        "body_bytes": 0,
        "failed_reason": "",
        # Private transport plan. Operations are not visible to Swift until
        # the root reconciler commits this complete list atomically.
        "_frames": [],
    }


def _batch_add(batch, key, value=1):
    if batch is not None:
        batch[key] = batch.get(key, 0) + value


def _batch_fail(batch, reason):
    if batch is not None and not batch.get("failed_reason"):
        batch["failed_reason"] = reason
    return False


def _batch_plan_op(batch, op, body=b""):
    if batch is None:
        return False
    batch["_frames"].append((op, bytes(body or b"")))
    return True


def _publish_aurora_ui_transaction(lib, sp, raw, frame_length, op_count, context):
    push_v3 = getattr(lib, 'aurora_push_transaction_v3', None)
    if push_v3 is not None:
        return int(push_v3(
            sp,
            raw,
            frame_length,
            op_count,
            int(context['transaction_id']),
            int(context['session_token']),
            int(context['generation']),
            int(context.get('origin_event_transaction_id', 0)),
            int(context.get('base_revision', 0)),
            int(context.get('target_revision', 1)),
            int(context.get('flags', 0)),
            int(context.get('animation_kind', 0)),
            float(context.get('animation_duration', 0.0)),
            float(context.get('animation_delay', 0.0)),
            float(context.get('spring_response', 0.45)),
            float(context.get('damping_fraction', 0.82)),
            float(context.get('blend_duration', 0.0)),
        ))
    push_v2 = getattr(lib, 'aurora_push_transaction_v2', None)
    if push_v2 is None:
        return -7
    return int(push_v2(
        sp,
        raw,
        frame_length,
        op_count,
        int(context['transaction_id']),
        int(context['session_token']),
        int(context['generation']),
        int(context.get('flags', 0)),
        int(context.get('animation_kind', 0)),
    ))


def _commit_tree_diff_batch(batch):
    """Commit the planned structural diff as one native transaction."""
    entries = batch.get("_frames") or []
    if not entries:
        return _commit_noop_ui_revision()

    am = _get_aurora()
    lib = am.get_native_lib() if am and hasattr(am, "get_native_lib") else None
    sp = am._ensure_state() if am else None
    if not am or not lib or not sp:
        return _batch_fail(batch, "atomic_transport_unavailable")
    encode = getattr(am, "_encode_raw_frames", None)
    if (getattr(lib, "aurora_push_transaction_v2", None) is None
            or encode is None):
        # Never degrade a UITransaction into per-op pushes: doing so can leave
        # a partially mutated native tree before the JSON recovery arrives.
        return _batch_fail(batch, "atomic_batch_api_unavailable")

    frames = encode(entries)
    if not frames:
        return True
    raw = (ctypes.c_uint8 * len(frames)).from_buffer_copy(frames)
    with _runtime_session.ui_transaction_lock:
        context = _next_ui_transaction_context()
        context_failure = _ui_transaction_context_failure_reason(context)
        if context_failure is not None:
            return _batch_fail(batch, context_failure)
        result = _publish_aurora_ui_transaction(
            lib, sp, raw, len(frames), len(entries), context
        )
        if result != 0:
            _diagnostics.record(
                "tree_diff.miss",
                reason="atomic_batch_push_failed",
                native_error=int(result),
                op_count=len(entries),
                frame_bytes=len(frames),
            )
            _settle_ui_transaction_context(
                context,
                f'atomic_batch_push_failed:{int(result)}',
                retry=True,
            )
            return _batch_fail(batch, f"atomic_batch_push_failed:{int(result)}")
        wait_for_ack = getattr(am, "wait_for_transaction_ack", None)
        if wait_for_ack is None:
            _settle_ui_transaction_context(
                context,
                'transaction_ack_api_unavailable',
                retry=True,
            )
            return _batch_fail(batch, "transaction_ack_api_unavailable")
        ack = int(wait_for_ack(context))
        if ack != 1:
            _diagnostics.record(
                "tree_diff.miss",
                reason="transaction_apply_not_acknowledged",
                native_error=ack,
                transaction_id=int(context["transaction_id"]),
            )
            _settle_ui_transaction_context(
                context,
                f'transaction_ack_failed:{ack}',
                retry=True,
            )
            return _batch_fail(batch, f"transaction_ack_failed:{ack}")
        if not _accept_ui_transaction_context(context):
            _settle_ui_transaction_context(
                context,
                'transaction_revision_commit_failed',
                retry=True,
            )
            return _batch_fail(batch, "transaction_revision_commit_failed")
    _diagnostics.add_metric("tree_diff.batch.frame_bytes", len(frames))
    return True


def _record_tree_diff_batch(batch, ok):
    if batch is None:
        return
    planned_total = (
        batch.get("planned_remove", 0)
        + batch.get("planned_move", 0)
        + batch.get("planned_insert", 0)
        + batch.get("planned_update", 0)
    )
    op_total = (
        batch.get("op_set_prop", 0)
        + batch.get("op_set_mod", 0)
        + batch.get("op_update_props", 0)
        + batch.get("op_remove", 0)
        + batch.get("op_move", 0)
        + batch.get("op_insert", 0)
    )
    status = "success" if ok else "failure"
    fields = {
        "status": status,
        "root_path": batch.get("root_path", "0"),
        "planned_total": planned_total,
        "op_total": op_total,
        "body_bytes": batch.get("body_bytes", 0),
        "planned_remove": batch.get("planned_remove", 0),
        "planned_move": batch.get("planned_move", 0),
        "planned_insert": batch.get("planned_insert", 0),
        "planned_update": batch.get("planned_update", 0),
        "op_set_prop": batch.get("op_set_prop", 0),
        "op_set_mod": batch.get("op_set_mod", 0),
        "op_update_props": batch.get("op_update_props", 0),
        "op_remove": batch.get("op_remove", 0),
        "op_move": batch.get("op_move", 0),
        "op_insert": batch.get("op_insert", 0),
    }
    if not ok:
        fields["failure_reason"] = batch.get("failed_reason") or "returned_false"

    _diagnostics.record("tree_diff.batch", **fields)
    _diagnostics.record(f"tree_diff.batch.{status}", **fields)
    _diagnostics.add_metric("tree_diff.batch.count", 1)
    _diagnostics.add_metric(f"tree_diff.batch.{status}", 1)
    _diagnostics.add_metric("tree_diff.batch.planned_total", planned_total)
    _diagnostics.add_metric("tree_diff.batch.op_total", op_total)
    # Canonical Kernel V2 telemetry names.  Keep the historical names above
    # for dashboard compatibility while making the release gate unambiguous.
    _diagnostics.add_metric("appui.c_batch.count", 1)
    _diagnostics.add_metric("appui.c_op.count", op_total)
    _diagnostics.add_metric("tree_diff.batch.body_bytes", batch.get("body_bytes", 0))
    for key in ("remove", "move", "insert", "update"):
        _diagnostics.add_metric(
            f"tree_diff.batch.planned.{key}",
            batch.get(f"planned_{key}", 0),
        )
    for key in ("set_prop", "set_mod", "update_props", "remove", "move", "insert"):
        _diagnostics.add_metric(
            f"tree_diff.batch.op.{key}",
            batch.get(f"op_{key}", 0),
        )


_SEMANTIC_COLOR_MAP = {
    'primary':                0xFE000001,
    'secondary':              0xFE000002,
    'label':                  0xFE000003,
    'secondary_label':        0xFE000004,
    'secondarylabel':         0xFE000004,
    'tertiary_label':         0xFE000005,
    'tertiarylabel':          0xFE000005,
    'quaternary_label':       0xFE000006,
    'quaternarylabel':        0xFE000006,
    'placeholder_text':       0xFE000007,
    'placeholder':            0xFE000007,
    'placeholdertext':        0xFE000007,
    'separator':              0xFE000008,
    'link':                   0xFE000009,
    'system_background':      0xFE00000A,
    'systembackground':       0xFE00000A,
    'background':             0xFE00000A,
    'secondary_background':   0xFE00000B,
    'secondary_system_background': 0xFE00000B,
    'tertiary_background':    0xFE00000C,
    'grouped_background':     0xFE00000D,
    'system_fill':            0xFE00000E,
    'fill':                   0xFE00000E,
    'accent':                 0xFE00000F,
    'accentcolor':            0xFE00000F,
}

def _color_to_rgba_u32(color_str):
    """Convert a color string to RGBA uint32 for the binary path.

    Returns a semantic marker if the color is a known semantic name,
    otherwise converts hex to packed RGBA.
    """
    lowered = color_str.lower().strip()
    sem = _SEMANTIC_COLOR_MAP.get(lowered)
    if sem is not None:
        return sem
    h = lowered.lstrip('#')
    if len(h) == 6 and all(c in '0123456789abcdef' for c in h):
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return (r << 24) | (g << 16) | (b << 8) | 0xFF
    if len(h) == 8 and all(c in '0123456789abcdef' for c in h):
        r, g, b, a = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)
        return (r << 24) | (g << 16) | (b << 8) | a
    return 0x000000FF  # fallback: opaque black


def _node_key(node_dict):
    """Extract a stable identity key from a node dict.

    Uses explicit node ``key`` first, then legacy ``props.key``. Path-based
    ``id`` is intentionally not treated as identity; unkeyed nodes stay
    positional so path changes do not masquerade as data identity.
    """
    if node_dict.get('key') is not None:
        return str(node_dict.get('key'))
    props = node_dict.get('props') or {}
    if props.get('key') is not None:
        return str(props.get('key'))
    return None


def _children_fully_keyed_unique(children):
    """Return True when every child has a unique stable identity key."""
    if not children:
        return True
    keys = [_node_key(child) for child in children]
    return all(key is not None for key in keys) and len(set(keys)) == len(keys)


def _unsafe_unkeyed_structure_reason(old_children, new_children):
    """Detect structural changes that must not be diffed positionally.

    Positional updates are safe only when the child count, child types, and
    per-position key presence remain stable. Insert/remove/move on unkeyed or
    partially-keyed children can leave SwiftUI/Aurora with stale rows because
    the transport cannot prove node identity.
    """
    if _children_fully_keyed_unique(old_children) and _children_fully_keyed_unique(new_children):
        return None

    if len(old_children) != len(new_children):
        return "unkeyed_child_count_changed"

    for index, (old_child, new_child) in enumerate(zip(old_children, new_children)):
        old_key = _node_key(old_child)
        new_key = _node_key(new_child)
        if old_key != new_key:
            return f"unkeyed_child_identity_changed:{index}"
        if old_child.get('type') != new_child.get('type'):
            return f"unkeyed_child_type_changed:{index}"

    return None


def _diff_children(old_children, new_children, parent_path):
    """Compute structural diffs between two children lists.

    Returns a list of (op_type, data) tuples:
      ('insert', index, node_dict)
      ('remove', old_index, node_dict)
      ('move', from_idx, to_idx)
      ('update', old_node, new_node, path)  -- subtree changed, needs props sync

    Uses keyed structural diff only when both child lists are fully keyed
    with unique stable keys. Unkeyed, partially keyed, or duplicate-key
    lists stay positional.
    """
    ops = []
    old_keys_in_order = [_node_key(child) for child in old_children]
    new_keys_in_order = [_node_key(child) for child in new_children]
    old_key_count = sum(key is not None for key in old_keys_in_order)
    new_key_count = sum(key is not None for key in new_keys_in_order)

    if old_key_count == 0 and new_key_count == 0:
        _diagnostics.add_metric("tree_diff.children.positional", 1)
        _diagnostics.add_metric("tree_diff.children.positional.unkeyed", 1)
        _diagnostics.record(
            "tree_diff.children",
            mode="positional",
            reason="unkeyed",
            parent_path=parent_path,
            old_count=len(old_children),
            new_count=len(new_children),
        )
        return _diff_children_positional(old_children, new_children, parent_path)

    fully_keyed = (
        old_key_count == len(old_children)
        and new_key_count == len(new_children)
    )
    if not fully_keyed:
        _diagnostics.add_metric("tree_diff.children.positional", 1)
        _diagnostics.add_metric("tree_diff.children.positional.partial_keys", 1)
        _diagnostics.record(
            "tree_diff.children",
            mode="positional",
            reason="partial_keys",
            parent_path=parent_path,
            old_count=len(old_children),
            new_count=len(new_children),
        )
        return _diff_children_positional(old_children, new_children, parent_path)

    old_keyed = {
        key: (index, child)
        for index, (key, child) in enumerate(zip(old_keys_in_order, old_children))
    }
    new_keyed = {
        key: (index, child)
        for index, (key, child) in enumerate(zip(new_keys_in_order, new_children))
    }
    if len(old_keyed) != len(old_children) or len(new_keyed) != len(new_children):
        _diagnostics.add_metric("tree_diff.children.positional", 1)
        _diagnostics.add_metric("tree_diff.children.positional.duplicate_keys", 1)
        _diagnostics.record(
            "tree_diff.children",
            mode="positional",
            reason="duplicate_keys",
            parent_path=parent_path,
            old_count=len(old_children),
            new_count=len(new_children),
        )
        return _diff_children_positional(old_children, new_children, parent_path)

    _diagnostics.add_metric("tree_diff.children.keyed", 1)
    _diagnostics.record(
        "tree_diff.children",
        mode="keyed",
        parent_path=parent_path,
        old_count=len(old_children),
        new_count=len(new_children),
    )

    old_key_set = set(old_keyed.keys())
    new_key_set = set(new_keyed.keys())

    removed_keys = old_key_set - new_key_set
    added_keys = new_key_set - old_key_set
    common_keys = old_key_set & new_key_set

    # Remove from the tail first so every advertised index is valid under
    # sequential replay (even consumers that do not remove by handle).
    for k in reversed(old_keys_in_order):
        if k in removed_keys:
            idx, node = old_keyed[k]
            ops.append(('remove', idx, node))

    # Preserve the LIS and move every other common key exactly once. Numeric
    # MOVE indices must describe the list *at the moment of application*, not
    # the original list. Work backwards and insert each moved key immediately
    # before its right-hand anchor; this yields a correct minimal move script.
    common_in_new_order = [k for k in new_keys_in_order if k in common_keys]
    old_indices_for_common = [old_keyed[k][0] for k in common_in_new_order]
    lis_set = _lis_indices(old_indices_for_common)

    working_keys = [k for k in old_keys_in_order if k in common_keys]
    for rank in range(len(common_in_new_order) - 1, -1, -1):
        if rank in lis_set:
            continue
        key = common_in_new_order[rank]
        from_idx = working_keys.index(key)
        working_keys.pop(from_idx)
        if rank + 1 < len(common_in_new_order):
            to_idx = working_keys.index(common_in_new_order[rank + 1])
        else:
            to_idx = len(working_keys)
        working_keys.insert(to_idx, key)
        if from_idx != to_idx:
            ops.append(('move', from_idx, to_idx))

    # Insertions are now applied to the correctly ordered common-key list.
    for k in new_keys_in_order:
        if k in added_keys:
            idx, node = new_keyed[k]
            ops.append(('insert', idx, node))

    for k in common_in_new_order:
        _, old_node = old_keyed[k]
        new_idx, new_node = new_keyed[k]

        child_path = f"{parent_path}.{new_idx}"
        old_h = old_node.get('_h')
        new_h = new_node.get('_h')
        if old_h is not None and new_h is not None and old_h == new_h:
            continue
        ops.append(('update', old_node, new_node, child_path))

    return ops


def _diff_children_positional(old_children, new_children, parent_path):
    """Fallback positional diff for unkeyed or unsafe-key children."""
    ops = []
    min_len = min(len(old_children), len(new_children))

    for i in range(min_len):
        child_path = f"{parent_path}.{i}"
        old_h = old_children[i].get('_h')
        new_h = new_children[i].get('_h')
        if old_h is not None and new_h is not None and old_h == new_h:
            continue
        ops.append(('update', old_children[i], new_children[i], child_path))

    for i in range(min_len, len(old_children)):
        ops.append(('remove', i, old_children[i]))

    for i in range(min_len, len(new_children)):
        ops.append(('insert', i, new_children[i]))

    return ops


def _lis_indices(arr):
    """Return the set of indices that belong to a Longest Increasing
    Subsequence (patience sorting). Used by P-2 to detect which
    elements did NOT move and thus don't need MOVE_NODE ops.
    O(N log N) complexity.
    """
    if not arr:
        return set()
    n = len(arr)
    tails = []
    tails_idx = []
    predecessors = [0] * n
    indices = [0] * n

    for i, val in enumerate(arr):
        lo, hi = 0, len(tails)
        while lo < hi:
            mid = (lo + hi) // 2
            if tails[mid] < val:
                lo = mid + 1
            else:
                hi = mid
        if lo == len(tails):
            tails.append(val)
            tails_idx.append(i)
        else:
            tails[lo] = val
            tails_idx[lo] = i
        predecessors[i] = tails_idx[lo - 1] if lo > 0 else -1
        indices[lo] = i

    lis_len = len(tails)
    result = set()
    k = indices[lis_len - 1]
    for _ in range(lis_len):
        result.add(k)
        k = predecessors[k]
    return result


def _node_props_equal(old_tree, new_tree):
    """Compare non-structural properties between two node dicts.

    Used by _push_tree_diff to detect property-level changes that
    require an UPDATE_PROPS op.
    """
    old_p = old_tree.get('props') or {}
    new_p = new_tree.get('props') or {}
    if old_p != new_p:
        return False
    old_m = old_tree.get('modifiers')
    new_m = new_tree.get('modifiers')
    if old_m != new_m:
        return False
    return True


def _typed_slot_frame(slot, am):
    """Encode one validated Typed IR slot as an Aurora SET_PROP frame."""
    value = thaw_typed_value(slot.value)
    op = am.AuroraOp()
    op.prop_id = int(slot.prop_id)
    op.op = _OP_SET_PROP
    op.sequence_id = am._next_seq()
    body = b''

    if slot.value_type == 'bool':
        op.val_type = 1
        op.inline_val.u32 = 1 if value else 0
    elif slot.value_type == 'int':
        op.val_type = 2
        op.inline_val.i32 = int(value)
    elif slot.value_type in ('double', 'float'):
        op.val_type = 4
        body = _struct.pack('<d', float(value))
    elif slot.value_type == 'string':
        op.val_type = 5
        body = str(value).encode('utf-8') or b'\x00'
    elif slot.value_type == 'latlon':
        op.val_type = 4
        latitude, longitude = value
        body = _struct.pack('<dd', float(latitude), float(longitude))
    elif slot.value_type in ('json', 'auto'):
        op.val_type = 8
        body = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    else:
        return None

    op.body_len = len(body)
    return op, body


def _typed_modifier_frame(change, am):
    """Encode one modifier field as an Aurora ``SET_MOD`` frame.

    The four-byte prefix is part of the internal V2 wire contract:
    ``uint16 modifier_id`` followed by ``uint16 modifier_index``.  The
    remaining bytes contain the typed value when it does not fit inline.
    """
    if not (0 < int(change.modifier_id) <= 0xFFFF
            and 0 <= int(change.modifier_index) <= 0xFFFF):
        return None
    slot = change.slot
    value = thaw_typed_value(slot.value)
    op = am.AuroraOp()
    op.prop_id = int(slot.prop_id)
    op.op = _OP_SET_MOD
    op.sequence_id = am._next_seq()
    op.inline_val.u32 = 0
    body = _struct.pack(
        '<HH', int(change.modifier_id), int(change.modifier_index)
    )

    if slot.value_type == 'bool':
        op.val_type = 1
        op.inline_val.u32 = 1 if value else 0
    elif slot.value_type == 'int':
        op.val_type = 2
        op.inline_val.i32 = int(value)
    elif slot.value_type in ('double', 'float'):
        op.val_type = 4
        body += _struct.pack('<d', float(value))
    elif slot.value_type == 'string':
        op.val_type = 5
        body += str(value).encode('utf-8')
    elif slot.value_type in ('json', 'auto'):
        op.val_type = 8
        body += json.dumps(
            value, ensure_ascii=False, separators=(',', ':')
        ).encode('utf-8')
    else:
        return None

    op.body_len = len(body)
    return op, body


def _push_tree_diff(old_tree, new_tree, parent_path="0", _batch=None,
                    _old_ir_index=None, _new_ir_index=None):
    """Push incremental binary ops through the Aurora buffer.

    Emits UPDATE_PROPS for property/modifier changes and
    INSERT/REMOVE/MOVE for structural changes.  Returns True if all
    diffs were successfully pushed, False if we must fall back to
    full JSON (only on root type change or buffer overflow).
    """
    root_batch = _batch is None
    if _batch is None:
        _batch = _new_tree_diff_batch(parent_path)
    ok = False
    try:
        ok = _push_tree_diff_inner(
            old_tree,
            new_tree,
            parent_path,
            _batch,
            _old_ir_index,
            _new_ir_index,
        )
        if ok and root_batch:
            ok = _commit_tree_diff_batch(_batch)
        return ok
    finally:
        if root_batch:
            _record_tree_diff_batch(_batch, ok)


def _push_tree_diff_inner(old_tree, new_tree, parent_path, _batch,
                          old_ir_index=None, new_ir_index=None):
    """Implementation for _push_tree_diff; recursive calls share one batch."""
    am = _get_aurora()
    if not am or not am.is_active():
        _diagnostics.record("tree_diff.miss", reason="aurora_inactive")
        return _batch_fail(_batch, "aurora_inactive")

    if old_tree.get('type') != new_tree.get('type'):
        _diagnostics.record("tree_diff.miss", reason="root_type_changed")
        return _batch_fail(_batch, "root_type_changed")

    # Fast-path: if the subtree hash is identical, skip entirely.
    old_h = old_tree.get('_h')
    if old_h is not None and old_h == new_tree.get('_h'):
        _diagnostics.record("tree_diff.noop")
        return True

    lib = am.get_native_lib() if hasattr(am, "get_native_lib") else None
    if not lib:
        _diagnostics.record("tree_diff.miss", reason="native_lib_unavailable")
        return _batch_fail(_batch, "native_lib_unavailable")

    sp = am._ensure_state()
    if not sp:
        _diagnostics.record("tree_diff.miss", reason="aurora_state_unavailable")
        return _batch_fail(_batch, "aurora_state_unavailable")

    node_id = new_tree.get('id') or parent_path
    old_ir = old_ir_index.get(node_id) if old_ir_index is not None else None
    new_ir = new_ir_index.get(node_id) if new_ir_index is not None else None
    props_changed = (old_tree.get('props') or {}) != (new_tree.get('props') or {})
    modifiers_changed = old_tree.get('modifiers') != new_tree.get('modifiers')
    slot_changes = typed_slot_changes(old_ir, new_ir) if props_changed else ()
    modifier_changes = (
        typed_modifier_slot_changes(old_ir, new_ir) if modifiers_changed else ()
    )

    if slot_changes is not None and slot_changes:
        handle = am.handle_for_node(node_id)
        if not handle:
            handle = am.register_node(node_id)
        for slot in slot_changes:
            frame = _typed_slot_frame(slot, am)
            if frame is None:
                return _batch_fail(_batch, 'typed_slot_encode_failed')
            op, body = frame
            op.handle = handle
            _batch_plan_op(_batch, op, body)
            _batch_add(_batch, 'op_set_prop')
            _batch_add(_batch, 'body_bytes', len(body))
            _diagnostics.add_metric('tree_diff.ops.set_prop', 1)
        _diagnostics.add_metric('tree_diff.typed_nodes', 1)

    if modifier_changes is not None and modifier_changes:
        handle = am.handle_for_node(node_id)
        if not handle:
            handle = am.register_node(node_id)
        for change in modifier_changes:
            frame = _typed_modifier_frame(change, am)
            if frame is None:
                return _batch_fail(_batch, 'typed_modifier_encode_failed')
            op, body = frame
            op.handle = handle
            _batch_plan_op(_batch, op, body)
            _batch_add(_batch, 'op_set_mod')
            _batch_add(_batch, 'body_bytes', len(body))
            _diagnostics.add_metric('tree_diff.ops.set_mod', 1)
        _diagnostics.add_metric('tree_diff.typed_modifier_nodes', 1)

    if ((props_changed and slot_changes is None)
            or (modifiers_changed and modifier_changes is None)):
        handle = am.handle_for_node(node_id)
        if not handle:
            handle = am.register_node(node_id)
        patch = {}
        if props_changed and slot_changes is None:
            patch['props_mode'] = 'replace'
            patch['props'] = new_tree.get('props') or {}
        if modifiers_changed and modifier_changes is None:
            patch['modifiers'] = new_tree.get('modifiers') or []
        if patch:
            body = json.dumps(patch, ensure_ascii=False).encode('utf-8')
            op = am.AuroraOp()
            op.handle = handle
            op.op = _OP_UPDATE_PROPS
            op.val_type = 8  # VAL_JSON
            op.body_len = len(body)
            op.sequence_id = am._next_seq()
            _batch_plan_op(_batch, op, body)
            _batch_add(_batch, "op_update_props")
            _batch_add(_batch, "body_bytes", len(body))
            _diagnostics.add_metric("tree_diff.ops.update_props", 1)

    old_children = old_tree.get('children') or []
    new_children = new_tree.get('children') or []

    unsafe_reason = _unsafe_unkeyed_structure_reason(old_children, new_children)
    if unsafe_reason:
        _diagnostics.record(
            "tree_diff.miss",
            reason=unsafe_reason,
            parent_path=parent_path,
            parent_type=old_tree.get('type'),
            old_count=len(old_children),
            new_count=len(new_children),
        )
        return _batch_fail(_batch, unsafe_reason)

    diffs = _diff_children(old_children, new_children, parent_path)

    removes = [d for d in diffs if d[0] == 'remove']
    moves   = [d for d in diffs if d[0] == 'move']
    inserts = [d for d in diffs if d[0] == 'insert']
    updates = [d for d in diffs if d[0] == 'update']
    _batch_add(_batch, "planned_remove", len(removes))
    _batch_add(_batch, "planned_move", len(moves))
    _batch_add(_batch, "planned_insert", len(inserts))
    _batch_add(_batch, "planned_update", len(updates))

    for diff_op in removes:
        _, idx, node = diff_op
        node_id = node.get('id')
        if not node_id:
            continue
        handle = am.handle_for_node(node_id)
        if not handle:
            # Structural diffs can remove container rows that were rendered
            # through the full JSON path and never received an Aurora handle.
            # Register lazily here so REMOVE_NODE still has a live lookup key.
            handle = am.register_node(node_id)
        if not handle:
            return _batch_fail(_batch, "remove_missing_handle")
        op = am.AuroraOp()
        op.handle = handle
        op.op = _OP_REMOVE_NODE
        op.val_type = 0
        op.body_len = 0
        op.sequence_id = am._next_seq()
        _batch_plan_op(_batch, op)
        _batch_add(_batch, "op_remove")
        _diagnostics.add_metric("tree_diff.ops.remove", 1)

    for diff_op in moves:
        _, from_idx, to_idx = diff_op
        parent_id = old_tree.get('id') or parent_path
        parent_handle = am.handle_for_node(parent_id)
        if not parent_handle:
            parent_handle = am.register_node(parent_id)
        op = am.AuroraOp()
        op.handle = parent_handle
        op.prop_id = from_idx & 0xFFFF
        op.op = _OP_MOVE_NODE
        op.val_type = 0
        op.body_len = 0
        op.inline_val.i32 = to_idx
        op.sequence_id = am._next_seq()
        _batch_plan_op(_batch, op)
        _batch_add(_batch, "op_move")
        _diagnostics.add_metric("tree_diff.ops.move", 1)

    for diff_op in inserts:
        _, idx, node = diff_op
        parent_id = old_tree.get('id') or parent_path
        parent_handle = am.handle_for_node(parent_id)
        if not parent_handle:
            parent_handle = am.register_node(parent_id)
        node_json = json.dumps(
            _sanitize_tree_for_json(node), ensure_ascii=False
        ).encode('utf-8')

        child_id = node.get('id') or f"{parent_path}.{idx}"
        child_handle = am.register_node(child_id)

        op = am.AuroraOp()
        op.handle = parent_handle
        op.prop_id = idx & 0xFFFF
        op.op = _OP_INSERT_NODE
        op.val_type = 8  # VAL_JSON
        op.body_len = len(node_json)
        op.inline_val.u32 = child_handle
        op.sequence_id = am._next_seq()
        _batch_plan_op(_batch, op, node_json)
        _batch_add(_batch, "op_insert")
        _batch_add(_batch, "body_bytes", len(node_json))
        _diagnostics.add_metric("tree_diff.ops.insert", 1)

    for diff_op in updates:
        _, old_node, new_node, child_path = diff_op
        if not _push_tree_diff(
            old_node,
            new_node,
            child_path,
            _batch=_batch,
            _old_ir_index=old_ir_index,
            _new_ir_index=new_ir_index,
        ):
            return False
        _diagnostics.add_metric("tree_diff.ops.update_node", 1)

    return True


def _refresh_presentation_registry(tree_dict):
    session = _runtime_session
    state_id = id(session.user_state) if session.user_state is not None else None
    registry = _presentation.build_presentation_registry(tree_dict, state_id=state_id)
    session.presentation_registry = registry
    session.presentation_registry_sig = _presentation.registry_signature(registry)
    return registry


def _presentation_content_generation(slot_id, *, presented):
    """Return one stable generation per presentation opening.

    A callable presentation builder can be evaluated by more than one tree
    rebuild while its native surface stays open.  Its generation must remain
    stable across those rebuilds and advance only after a real close/open edge.
    """
    session = _runtime_session
    key = str(slot_id or '')
    with session.rebuild_lock:
        record = session.presentation_content_generations.get(key)
        if record is None:
            record = {'generation': 0, 'active': False}
            session.presentation_content_generations[key] = record
        if presented:
            if not record['active']:
                record['generation'] += 1
                record['active'] = True
        else:
            record['active'] = False
        return int(record['generation'])


def _mark_presentation_content_closed(registry, values):
    session = _runtime_session
    closed_slots = _presentation.closed_lazy_slot_ids(registry, values)
    if not closed_slots:
        return
    with session.rebuild_lock:
        for slot_id in closed_slots:
            record = session.presentation_content_generations.get(slot_id)
            if record is not None:
                record['active'] = False


def _record_presentation_fallback(reason: str, **fields):
    session = _runtime_session
    session.presentation_coordinator_fallbacks += 1
    _diagnostics.record("presentation.coordinator_fallback", reason=reason, **fields)


class _PresentationCommitOutcome:
    """Typed result for the semantic presentation commit boundary.

    ``bool(outcome)`` preserves the legacy internal call sites.  The explicit
    fallback bit prevents a lifecycle/main-thread timeout from immediately
    repeating the same failure through a second full-tree transaction.
    """

    __slots__ = ("accepted", "allows_full_tree_fallback", "native_error")

    def __init__(self, accepted, *, allows_full_tree_fallback=False,
                 native_error=0):
        self.accepted = bool(accepted)
        self.allows_full_tree_fallback = bool(allows_full_tree_fallback)
        self.native_error = int(native_error or 0)

    def __bool__(self):
        return self.accepted


_PRESENTATION_ACCEPTED = _PresentationCommitOutcome(True)
_PRESENTATION_APPLY_TIMEOUT_MS = 1_000
_FULL_TREE_APPLY_TIMEOUT_MS = 2_000


def _presentation_rejected(*, fallback=False, native_error=0):
    return _PresentationCommitOutcome(
        False,
        allows_full_tree_fallback=fallback,
        native_error=native_error,
    )


def _push_presentation_coordinator(
    values,
    *,
    animate=True,
    animation_type=None,
    dismiss_all=False,
    binding_ids=None,
    registry_override=None,
    updates_override=None,
):
    """Push presentation-only updates through the Swift coordinator fast path."""
    session = _runtime_session
    registry = registry_override or session.presentation_registry or {}
    if not registry or (not values and not updates_override):
        _record_presentation_fallback("empty_registry_or_values")
        return _presentation_rejected(fallback=True)
    updates = updates_override or _presentation.build_coordinator_updates(
        registry,
        values,
        binding_ids=binding_ids,
    )
    if not updates:
        _record_presentation_fallback("no_matching_updates", fields=list(values))
        return _presentation_rejected(fallback=True)
    lib = _init_lib()
    if lib is None:
        _record_presentation_fallback("native_lib_unavailable")
        return _presentation_rejected(fallback=True)
    if not hasattr(lib, 'swiftui_update_presentation'):
        _record_presentation_fallback("symbol_missing")
        return _presentation_rejected(fallback=True)
    if animate and animation_type is None:
        animation_type = session.animate_next or 'spring'
    with session.ui_transaction_lock:
        context = _next_ui_transaction_context()
        context_failure = _ui_transaction_context_failure_reason(context)
        if context_failure is not None:
            _record_presentation_fallback(context_failure)
            return _presentation_rejected()
        payload = _presentation.coordinator_payload(
            updates,
            animate=animate,
            animation_type=animation_type,
            dismiss_all=dismiss_all,
            session_token=context['session_token'],
            generation=context['generation'],
            transaction_id=context['transaction_id'],
        )
        data = payload.encode('utf-8')
        if hasattr(lib, 'swiftui_update_presentation_checked_v3'):
            accepted = int(lib.swiftui_update_presentation_checked_v3(
                data,
                len(data),
                context['session_token'],
                context['generation'],
                context['transaction_id'],
                context.get('origin_event_transaction_id', 0),
                context['base_revision'],
                context['target_revision'],
                _PRESENTATION_APPLY_TIMEOUT_MS,
            ))
        elif hasattr(lib, 'swiftui_update_presentation_checked_v2'):
            accepted = int(lib.swiftui_update_presentation_checked_v2(
                data,
                len(data),
                context['session_token'],
                context['generation'],
                context['transaction_id'],
                _PRESENTATION_APPLY_TIMEOUT_MS,
            ))
        elif hasattr(lib, 'swiftui_update_presentation_checked'):
            accepted = int(lib.swiftui_update_presentation_checked(data, len(data)))
        else:
            _record_presentation_fallback("checked_symbol_missing")
            _settle_ui_transaction_context(
                context,
                'checked_symbol_missing',
                retry=True,
            )
            return _presentation_rejected(fallback=True)
        if accepted != 1:
            # Only an unmounted/legacy coordinator can be repaired by a full
            # tree. Timeout, stale session, or revision mismatch would repeat
            # the identical wait and freeze every callback behind it.
            allows_full_tree_fallback = accepted in (0, -4)
            _record_presentation_fallback(
                "native_transition_not_acknowledged",
                fields=sorted(str(key) for key in values),
                native_error=accepted,
                transaction_id=context['transaction_id'],
                allows_full_tree_fallback=allows_full_tree_fallback,
            )
            _settle_ui_transaction_context(
                context,
                f'native_transition_not_acknowledged:{accepted}',
                retry=True,
            )
            return _presentation_rejected(
                fallback=allows_full_tree_fallback,
                native_error=accepted,
            )
        if (hasattr(lib, 'swiftui_update_presentation_checked_v3')
                and not _accept_ui_transaction_context(context)):
            _record_presentation_fallback(
                "revision_commit_failed",
                transaction_id=context['transaction_id'],
            )
            _settle_ui_transaction_context(
                context,
                'revision_commit_failed',
                retry=True,
            )
            return _presentation_rejected(native_error=-8)
        if not hasattr(lib, 'swiftui_update_presentation_checked_v3'):
            _settle_ui_transaction_context(context, 'presentation_completed')
    if animation_type:
        with session.rebuild_lock:
            if session.animate_next == animation_type:
                session.animate_next = None
    session.presentation_coordinator_hits += 1
    _diagnostics.record(
        "presentation.coordinator",
        fields=sorted(str(key) for key in values),
        update_count=len(updates),
        animate=animate,
        animation_type=animation_type,
        dismiss_all=dismiss_all,
        hits=session.presentation_coordinator_hits,
    )
    return _PRESENTATION_ACCEPTED


def _read_presentation_values(state, field_names):
    values = {}
    lock = getattr(state, '_lock', None)
    try:
        data = object.__getattribute__(state, '_data')
    except AttributeError:
        data = None
    if data is not None and lock is not None:
        with lock:
            for name in field_names:
                if name in data:
                    values[str(name)] = bool(data[name])
        return values
    try:
        fields = object.__getattribute__(state, '_fields')
    except AttributeError:
        fields = None
    if fields is not None and lock is not None:
        with lock:
            for name in field_names:
                field = fields.get(name)
                if field is not None:
                    values[str(name)] = bool(field.value)
        return values
    for name in field_names:
        try:
            values[str(name)] = bool(state[name])
        except Exception:
            return {}
    return values


def _write_presentation_values_silent(state, values: dict[str, bool]):
    """Update state fields without scheduling another rebuild/coordinator pass."""
    lock = getattr(state, '_lock', None)
    if lock is None:
        return
    try:
        data = object.__getattribute__(state, '_data')
    except AttributeError:
        data = None
    if data is not None:
        with lock:
            for key, value in values.items():
                data[key] = value
        return
    try:
        fields = object.__getattribute__(state, '_fields')
    except AttributeError:
        return
    with lock:
        for key, value in values.items():
            field = fields.get(key)
            if field is not None:
                field._suppress = True
                try:
                    field.value = value
                finally:
                    field._suppress = False


def presentation_dismiss_all(state=None):
    """Dismiss every registered presentation slot that is currently presented."""
    session = _runtime_session
    state = state if state is not None else session.user_state
    if state is None or session.last_tree_dict is None:
        return False
    registry = session.presentation_registry or {}
    values = {}
    for field in registry:
        current = _read_presentation_values(state, (field,)).get(field)
        if current:
            values[field] = False
    if not values:
        return True
    if not _push_presentation_coordinator(values, animate=True, dismiss_all=True):
        return False
    _mark_presentation_content_closed(registry, values)
    patched = _presentation.patch_presentation_values(
        session.last_tree_dict,
        registry,
        values,
    )
    if not _accept_native_cache_patch(
        patched,
        phase="presentation_dismiss_all",
    ):
        _write_presentation_values_silent(state, values)
        _schedule_rebuild_force()
        return False
    _write_presentation_values_silent(state, values)
    return True


def push_presentation_state_changes(state, fields):
    """Try coordinator fast path for one or more presentation-only state writes."""
    session = _runtime_session
    if not session.running or session.last_tree_dict is None:
        return False
    field_names = tuple(fields or ())
    if not _presentation.can_coordinator_fast_path(field_names, session.presentation_registry):
        return False
    binding_ids = session.binding_ids_for_owner(state, field_names)
    if state is not session.user_state and not binding_ids:
        return False

    # A Python callback is one UI transaction.  Sending the boolean to Swift
    # here used to expose a half-applied state (presentation updated before
    # sibling content and callbacks finished), which is the main source of
    # first-tap and appears-after-tab-switch failures.
    mutation = _callback_mutation_context.get()
    if mutation is not None:
        if _mark_callback_mutation(mutation, presentation=True):
            _queue_async_callback_flush(session, mutation)
        _diagnostics.record(
            "presentation.coordinator_staged",
            fields=sorted(str(name) for name in field_names),
        )
        return True

    values = _read_presentation_values(state, field_names)
    if not values:
        _record_presentation_fallback("state_values_unavailable", fields=list(field_names))
        return False

    # Closed callable content is deliberately absent from the current tree.
    # Opening it must run body() once so Python can materialize that exact
    # generation; a coordinator-only Boolean flip would otherwise present an
    # empty or stale surface.
    if _presentation.requires_lazy_materialization(
        session.presentation_registry,
        values,
        binding_ids=binding_ids if binding_ids else None,
    ):
        _diagnostics.record(
            'presentation.lazy_materialization_rebuild',
            fields=sorted(values),
        )
        return False

    # Registration is authoritative.  Custom names such as ``modal_open``
    # deserve the same native animation as the legacy show_* convention.
    animate = any(str(name) in session.presentation_registry for name in field_names)
    if not _push_presentation_coordinator(
        values,
        animate=animate,
        binding_ids=binding_ids if binding_ids else None,
    ):
        return False

    _mark_presentation_content_closed(session.presentation_registry, values)

    patched = _presentation.patch_presentation_values(
        session.last_tree_dict,
        session.presentation_registry,
        values,
        binding_ids=binding_ids if binding_ids else None,
    )
    if not _accept_native_cache_patch(
        patched,
        phase="presentation_coordinator",
    ):
        _schedule_rebuild_force()
        return False
    _presentation.end_presentation_binding_capture()
    return True


def _push_full_tree_transaction(tree_dict, *, animated):
    """Commit the JSON compatibility/recovery path with a native apply ack."""
    lib = _init_lib()
    if lib is None:
        _diagnostics.record("json_update.rejected", reason="native_lib_unavailable")
        return False, None
    push_v3 = getattr(lib, 'swiftui_update_view_checked_v3', None)
    push_v2 = getattr(lib, 'swiftui_update_view_checked_v2', None)
    if push_v3 is None and push_v2 is None:
        _diagnostics.record("json_update.rejected", reason="checked_v2_symbol_missing")
        return False, None

    _strip_hashes(tree_dict)
    with _diagnostics.span("appui.json_encode"):
        tree = json.dumps(tree_dict, ensure_ascii=False)
    data = tree.encode('utf-8')
    with _runtime_session.ui_transaction_lock:
        context = _next_ui_transaction_context()
        context_failure = _ui_transaction_context_failure_reason(context)
        if context_failure is not None:
            _diagnostics.record(
                "json_update.rejected",
                reason=context_failure,
            )
            return False, None
        with _diagnostics.span("appui.native_push"):
            if push_v3 is not None:
                result = int(push_v3(
                    data,
                    len(data),
                    1 if animated else 0,
                    context['session_token'],
                    context['generation'],
                    context['transaction_id'],
                    context.get('origin_event_transaction_id', 0),
                    context['base_revision'],
                    context['target_revision'],
                    _FULL_TREE_APPLY_TIMEOUT_MS,
                ))
            else:
                result = int(push_v2(
                    data,
                    len(data),
                    1 if animated else 0,
                    context['session_token'],
                    context['generation'],
                    context['transaction_id'],
                    _FULL_TREE_APPLY_TIMEOUT_MS,
                ))
        if result == 1 and push_v3 is not None:
            if not _accept_ui_transaction_context(context):
                result = -8
    if result != 1:
        _diagnostics.record(
            "json_update.rejected",
            reason="native_apply_not_acknowledged",
            native_error=result,
            transaction_id=context['transaction_id'],
        )
        _settle_ui_transaction_context(
            context,
            f'full_tree_rejected_{result}',
        )
        return False, None
    if push_v3 is None:
        _settle_ui_transaction_context(context, 'full_tree_applied')
    _diagnostics.record(
        "json_update.committed",
        transaction_id=context['transaction_id'],
        bytes=len(data),
        animated=bool(animated),
    )
    return True, tree


def _accept_committed_tree(tree_dict, root_hash, *, tree_json,
                           has_presentation_surface, typed_ir=None):
    """Advance Python's render cache only after native commit acknowledgement."""
    if typed_ir is None:
        _diagnostics.record(
            "render_cache.commit_rejected",
            reason="canonical_typed_ir_missing",
        )
        raise RuntimeError(
            "AppUI native commit cannot advance without canonical Typed IR"
        )
    session = _runtime_session
    session.last_tree_hash = root_hash
    session.last_tree_dict = tree_dict
    session.last_typed_ir = typed_ir
    if tree_json is not None:
        session.last_tree_json = tree_json
    if has_presentation_surface:
        _refresh_presentation_registry(tree_dict)
    else:
        session.presentation_registry = {}
        session.presentation_registry_sig = ''


def _accept_native_cache_patch(tree_dict, *, phase):
    """Keep JSON compatibility state and canonical Typed IR in lockstep.

    Presentation and other native semantic domains can commit without calling
    ``body()``.  Those commits still have to advance both cache projections;
    otherwise the next Aurora diff compares a new JSON tree with stale Typed
    IR and can emit an invalid slot transaction.
    """
    typed_ir = _lower_canonical_tree(tree_dict, phase=phase)
    if typed_ir is None:
        _diagnostics.record(
            "render_cache.native_patch_rejected",
            phase=str(phase),
            reason="canonical_typed_ir_missing",
        )
        return False
    session = _runtime_session
    session.last_tree_hash = _hash_tree(tree_dict)
    session.last_tree_dict = tree_dict
    session.last_typed_ir = typed_ir
    return True


def _lower_canonical_tree(tree_dict, *, phase):
    """Create the immutable canonical IR used by mount and update paths.

    JSON remains the wire-compatible recovery representation, but it is no
    longer allowed to establish a render-cache state that has never passed
    through the schema-driven lowerer.
    """
    try:
        with _diagnostics.span("appui.ir_conversion"):
            typed_ir = lower_tree_to_typed_ir(tree_dict)
        lowering_stats = typed_ir.stats.to_dict()
        _diagnostics.record("rebuild.lowering", phase=str(phase), **lowering_stats)
        _diagnostics.add_metrics("lowering", lowering_stats)
        return typed_ir
    except Exception as lowering_error:
        _diagnostics.record(
            "rebuild.lowering_failed",
            phase=str(phase),
            reason=lowering_error.__class__.__name__,
            detail=str(lowering_error),
        )
        return None


def _rebuild_and_update(*, expected_session_token=None,
                        expected_generation=None):
    """Rebuild the view tree and push to Swift.

    Phase 2: attempts incremental binary diff first; falls back to
    JSON only when the diff engine cannot handle the change or the
    buffer overflows.

    Fully serialized via the session rebuild serializer so that concurrent
    callers (timer thread vs callback thread) never interleave
    ``body_func()`` / ``_build()`` execution.
    """
    session = _runtime_session
    if (not session.body_func
            or not session.running
            or (expected_session_token is not None
                and session.session_token != expected_session_token)
            or (expected_generation is not None
                and session.generation != expected_generation)):
        return

    # Capture the epoch's serializer. ``start``/generation cutover replaces
    # this lock, so a non-cooperative old callback can never pin a new run.
    serializer = session.rebuild_serializer
    with serializer:
        if (not session.body_func
                or not session.running
                or (expected_session_token is not None
                    and session.session_token != expected_session_token)
                or (expected_generation is not None
                    and session.generation != expected_generation)):
            return
        with session.rebuild_lock:
            animate_kind = session.animate_next
            animated = animate_kind is not None
            session.animate_next = None
            session.ui_transaction_animation_kind = animate_kind
            session.ui_transaction_change_kind = None
            if not session.begin_callback_stage():
                _diagnostics.record(
                    'rebuild.deferred',
                    reason='callback_graph_backpressure',
                )
                return

        # T-2 fix: do NOT clear CallbackRegistry on normal rebuilds.
        # The registry uses a per-session lifecycle; handlers registered
        # via @callback decorators persist until explicit dismiss/shutdown.

        try:
            _diagnostics.record("rebuild.start", animated=animated)
            begin_generation()
            with _diagnostics.span("appui.dependency_capture"):
                with capture_body_reads():
                    view = _invoke_body_func(session.body_func)
            if isinstance(view, View):
                with _diagnostics.span("appui.python_build"):
                    tree_dict = view._build()
                    tree_dict = _sanitize_tree_for_json(tree_dict)
                _sync_timeline_refresh_from_tree(tree_dict)
                # Perf short-circuit: only run the presentation classification
                # pipeline (snapshots, signatures, lint, registry) when the
                # tree actually contains a sheet/alert/popover/navigation
                # surface. Plain content trees (e.g. forms that are just
                # TextFields) skip all of it, so typing never pays for
                # presentation bookkeeping.
                has_presentation_surface = (
                    _presentation.tree_has_presentation_surface(tree_dict)
                    or (
                        session.last_tree_dict is not None
                        and _presentation.tree_has_presentation_surface(
                            session.last_tree_dict
                        )
                    )
                )
                if has_presentation_surface:
                    change_kind = _presentation.classify_tree_change_fast(
                        session.last_tree_dict,
                        tree_dict,
                    )
                    presentation_only = _presentation.presentation_only_update(
                        session.last_tree_dict,
                        tree_dict,
                        change_kind,
                    )
                    for warning in _presentation.lint_presentation_tree_change(
                        session.last_tree_dict,
                        tree_dict,
                    ):
                        _diagnostics.record(
                            "presentation.lint",
                            level="warning",
                            message=warning,
                        )
                    if not animated and change_kind in ('presentation', 'navigation'):
                        animate_kind = _presentation.presentation_animation_kind(change_kind)
                        animated = True
                else:
                    change_kind = 'content'
                    presentation_only = False
                session.ui_transaction_change_kind = change_kind
                tree_dict = _presentation.annotate_tree_metadata(
                    tree_dict,
                    change_kind=change_kind,
                    presentation_only=presentation_only,
                    animation_type=animate_kind if animated else None,
                )
                typed_ir = _lower_canonical_tree(tree_dict, phase="update")
                if typed_ir is None:
                    _diagnostics.record(
                        "rebuild.aborted",
                        reason="canonical_typed_ir_missing",
                    )
                    _settle_pending_ui_transactions('lowering_failed')
                    return
                root_hash = _hash_tree(tree_dict)
                if session.last_tree_hash is not None:
                    if root_hash == session.last_tree_hash:
                        _diagnostics.record("rebuild.noop")
                        _diagnostics.record_route(_diagnostics.ROUTE_NOOP)
                        _strip_hashes(tree_dict)
                        if not _commit_noop_ui_revision():
                            session.abort_callback_stage()
                            _diagnostics.record(
                                'rebuild.aborted',
                                reason='callback_revision_commit_failed',
                            )
                            return
                        commit_generation()
                        session.commit_callback_stage()
                        _settle_pending_ui_transactions('no_changes')
                        return

                _diagnostics.record(
                    "rebuild.change_kind",
                    change_kind=change_kind,
                    presentation_only=presentation_only,
                    animated=animated,
                )

                # Phase 2: attempt incremental binary diff.
                # Both 'content' and 'structural' edits (e.g. typing in a
                # TextField, which mutates a `text` prop and therefore changes
                # the structural signature) must keep using the Aurora
                # incremental fast path. Only 'presentation'/'navigation'
                # changes are excluded here, and those already force
                # ``animated = True`` above, so ``not animated`` is sufficient.
                diff_ok = False
                attempted_diff = False
                if _routing.aurora_diff_eligible(
                    change_kind=change_kind,
                    animated=animated,
                    has_previous_tree=session.last_tree_dict is not None,
                    aurora_active=_aurora_active(),
                ):
                    attempted_diff = True
                    _diagnostics.record("tree_diff.attempt")
                    try:
                        with _diagnostics.span("appui.diff"):
                            diff_ok = _push_tree_diff(
                                session.last_tree_dict,
                                tree_dict,
                                _old_ir_index=(
                                    session.last_typed_ir.nodes_by_id
                                    if session.last_typed_ir is not None else None
                                ),
                                _new_ir_index=(
                                    typed_ir.nodes_by_id if typed_ir is not None else None
                                ),
                            )
                    except Exception:
                        _diagnostics.record("tree_diff.miss", reason="exception")
                        diff_ok = False
                    if diff_ok:
                        _diagnostics.record("tree_diff.success")
                        _diagnostics.record_route(_diagnostics.ROUTE_TREE_DIFF)
                else:
                    _diagnostics.record_fallback("tree_diff_failed")

                committed = diff_ok
                committed_tree_json = None
                if not diff_ok:
                    coordinator_outcome = None
                    if (
                        presentation_only
                        and change_kind == 'presentation'
                        and session.presentation_registry
                    ):
                        candidate_registry = (
                            _presentation.build_presentation_registry(
                                tree_dict,
                                state_id=(
                                    id(session.user_state)
                                    if session.user_state is not None else None
                                ),
                            )
                        )
                        updates = _presentation.build_coordinator_updates_from_tree(
                            candidate_registry,
                            tree_dict,
                        )
                        if updates:
                            coordinator_outcome = _push_presentation_coordinator(
                                {},
                                animate=(
                                    animated
                                    or change_kind == 'presentation'
                                ),
                                animation_type=animate_kind,
                                registry_override=candidate_registry,
                                updates_override=updates,
                            )

                    if coordinator_outcome:
                        committed = True
                        _diagnostics.record(
                            "presentation.coordinator_rebuild",
                            change_kind=change_kind,
                            animated=animated,
                        )
                        _diagnostics.record_route(
                            _diagnostics.ROUTE_COORDINATOR,
                            change_kind=change_kind,
                        )
                    elif (
                        coordinator_outcome is not None
                        and not coordinator_outcome.allows_full_tree_fallback
                    ):
                        # A timeout/stale/revision failure cannot be repaired
                        # by sending the same presentation state through a
                        # slower full-tree transaction. Abort this candidate;
                        # later state or native backwrite events reconcile the
                        # latest snapshot without holding every callback for a
                        # second timeout window.
                        _diagnostics.record(
                            "presentation.full_tree_retry_suppressed",
                            native_error=coordinator_outcome.native_error,
                            change_kind=change_kind,
                        )
                        committed = False
                    else:
                        if (
                            change_kind == 'presentation'
                            and not presentation_only
                            and _presentation.tree_requires_materialized_content(
                                tree_dict
                            )
                        ):
                            full_reason = 'presentation_materialization'
                            _diagnostics.record(
                                'json_update',
                                reason=full_reason,
                            )
                        elif session.last_tree_json is None:
                            full_reason = "first_mount"
                            _diagnostics.record("json_update", reason="first_mount")
                        elif not attempted_diff:
                            full_reason = "diff_not_attempted"
                            _diagnostics.record("json_update", reason="diff_not_attempted")
                        else:
                            full_reason = "diff_failed"
                            _diagnostics.record("json_update", reason="diff_failed")
                        _diagnostics.record_route(
                            _diagnostics.ROUTE_FULL_REBUILD,
                            reason=full_reason,
                            change_kind=change_kind,
                        )
                        if _routing.is_unexpected_full_rebuild(full_reason):
                            # Reconciler gap on an established tree: the
                            # incremental path that preserves live input was
                            # skipped/failed. Make it loud so it shows up in
                            # telemetry instead of as a user-visible glitch.
                            _diagnostics.record_unexpected_full_rebuild(
                                full_reason,
                                change_kind=change_kind,
                            )
                        committed, committed_tree_json = _push_full_tree_transaction(
                            tree_dict,
                            animated=animated,
                        )

                if committed:
                    _accept_committed_tree(
                        tree_dict,
                        root_hash,
                        tree_json=committed_tree_json,
                        has_presentation_surface=has_presentation_surface,
                        typed_ir=typed_ir,
                    )
                    commit_generation()
                    session.commit_callback_stage()
                    _get_state_module()._run_effects()
                else:
                    session.abort_callback_stage()
                    _diagnostics.record(
                        "rebuild.commit_failed",
                        change_kind=change_kind,
                        animated=animated,
                    )
                    _settle_pending_ui_transactions('commit_failed')
            else:
                raise TypeError("appui body() must return a View instance")
        except Exception:
            session.abort_callback_stage()
            _settle_pending_ui_transactions('rebuild_failed')
            _report_error()
        finally:
            abort_generation()
            session.abort_callback_stage()
            session.ui_transaction_animation_kind = None
            session.ui_transaction_change_kind = None
            # Covers no-op early returns and failed body/build paths too.
            _presentation.end_presentation_binding_capture()


from appui_impl_viewbase import (
    NavigationPath,
    Timer,
    View,
    _ContainerContext,
    _Mod,
    _color_str,
    _tolerant,
)

# ==================== Animation ====================

def animate(action, type='default', completion=None):
    """Execute action and animate the resulting UI changes.

    Usage:
        appui.animate(lambda: setattr(state, 'expanded', True), type='spring')
    """
    if not callable(action):
        kind = action.__class__.__name__
        raise TypeError(
            f"animate() 第一个参数必须是可调用对象 (函数/lambda)，"
            f"收到了 {kind!r}。用法: appui.animate(lambda: ..., type='spring')"
        )
    transaction(action, animation=type, completion=completion)


class _AppUITransaction:
    """Serialize a group of state writes into one native UI transaction.

    The rebuild serializer is re-entrant, so nested transactions remain safe.
    Holding it prevents the background reconciler from observing a partially
    mutated State object.  Existing State APIs are unchanged; this is only an
    additive convenience for advanced animations and atomic multi-field edits.
    """

    def __init__(self, animation='default', *, duration=0.0, delay=0.0,
                 response=0.45, damping_fraction=0.82,
                 blend_duration=0.0, completion=None):
        self._session = _runtime_session
        self._spec = _normalize_animation_spec(animation)
        if duration:
            self._spec['duration'] = duration
        if delay:
            self._spec['delay'] = delay
        if response != 0.45:
            self._spec['response'] = response
        if damping_fraction != 0.82:
            self._spec['damping_fraction'] = damping_fraction
        if blend_duration:
            self._spec['blend_duration'] = blend_duration
        self._previous = None
        if completion is not None and not callable(completion):
            raise TypeError('transaction() completion must be callable or omitted')
        self._completion = completion
        self._entered = False
        self._outermost = False
        self._serializer = None
        self._actor_executor = None
        self._actor_exclusive = False

    def __enter__(self):
        if self._entered:
            raise RuntimeError('AppUI transaction context cannot be re-entered')
        self._entered = True
        executor = self._session.user_callback_executor
        if executor is not None and executor.owns_current_thread():
            if not executor.begin_exclusive_transaction():
                self._entered = False
                raise RuntimeError(
                    'AppUI transaction conflicts with another active async transaction'
                )
            self._actor_executor = executor
            self._actor_exclusive = True
        self._serializer = self._session.rebuild_serializer
        self._serializer.acquire()
        try:
            self._outermost = _events.begin_atomic_ui_transaction()
        except Exception:
            self._serializer.release()
            self._serializer = None
            if self._actor_exclusive:
                self._actor_executor.end_exclusive_transaction()
                self._actor_exclusive = False
            self._entered = False
            raise
        with self._session.rebuild_lock:
            self._previous = self._session.animate_next
            self._session.animate_next = self._spec
        return self

    def __exit__(self, exc_type, exc, traceback):
        outermost = False
        deferred_writes = 0
        try:
            with self._session.rebuild_lock:
                if exc_type is not None:
                    self._session.animate_next = self._previous
                elif self._previous is not None:
                    # The outermost transaction owns the eventual animation.
                    self._session.animate_next = self._previous
        finally:
            outermost, deferred_writes = _events.end_atomic_ui_transaction(
                succeeded=exc_type is None
            )
            self._serializer.release()
            self._serializer = None
            self._entered = False
            if self._actor_exclusive:
                self._actor_executor.end_exclusive_transaction()
                self._actor_exclusive = False
        if outermost and exc_type is None and deferred_writes == 0:
            # A no-op transaction must not animate the next unrelated change.
            with self._session.rebuild_lock:
                self._session.animate_next = self._previous
        if outermost and deferred_writes > 0:
            if exc_type is None and self._completion is not None:
                with self._session.rebuild_lock:
                    self._session.pending_transaction_completions.append(
                        self._completion
                    )
            _events.emit_rebuild_request(
                'transaction.commit',
                source='appui.transaction',
                target='root',
                schedule_rebuild=_schedule_rebuild,
                reason=(
                    'atomic_transaction_committed'
                    if exc_type is None
                    else 'atomic_transaction_failed_reconcile'
                ),
                animation=self._spec.get('type'),
                deferred_writes=deferred_writes,
            )
        elif (outermost and exc_type is None
              and self._completion is not None):
            _invoke_transaction_completion(self._completion, 'no_changes')
        return False


def transaction(action=None, *, animation='default', type=None, duration=0.0,
                delay=0.0, response=0.45, damping_fraction=0.82,
                blend_duration=0.0, completion=None):
    """Create or execute an atomic, optionally animated UI transaction.

    Both forms are supported::

        with appui.transaction(animation='spring', response=0.42):
            state.expanded = True
            state.opacity = 1.0

        appui.transaction(
            lambda: setattr(state, 'expanded', False),
            animation='easeInOut', duration=0.25,
        )

    ``type=`` is accepted as a compatibility spelling for ``animation=``.
    """
    if type is not None:
        animation = type
    context = _AppUITransaction(
        animation,
        duration=duration,
        delay=delay,
        response=response,
        damping_fraction=damping_fraction,
        blend_duration=blend_duration,
        completion=completion,
    )
    if action is None:
        return context
    if not callable(action):
        raise TypeError('transaction() action must be callable or omitted')
    with context:
        return action()


def runtime_features():
    """Return a copy of the negotiated AppUI runtime feature catalog."""
    return {
        'kernel_version': 3,
        'transaction_protocol': 3,
        'typed_ir': True,
        # Initial trees are lowered and validated through canonical Typed IR,
        # then encoded through the JSON-compatible mount ABI. Do not advertise
        # a binary typed mount until that transport genuinely exists.
        'typed_initial_mount': False,
        'typed_initial_validation': True,
        'sdk_native_contract': True,
        'event_driven_transport': True,
        'atomic_ui_transactions': True,
        'animation_completion_ack': True,
        'presentation_transition_ack': True,
        'reliable_event_envelope': True,
        'controlled_inputs': True,
        'ime_composition': True,
        'native_kernel_telemetry': True,
        'composable_animation': True,
        'composable_transition': True,
        'first_class_gesture': True,
        'zoom_navigation_transition': True,
        'reduce_motion_adaptation': True,
        'json_compatibility_fallback': True,
    }


def supports(feature):
    """Return whether this runtime advertises ``feature``."""
    return bool(runtime_features().get(str(feature), False))


def _start_auto_refresh_resource(interval):
    session = _runtime_session
    staging = (
        session.staged_generation is not None
        and session.staged_thread_id == threading.get_ident()
    )
    if not staging:
        previous = session.auto_refresh_lease
        if previous is not None:
            previous.cancel('auto_refresh_reconfigured')
    cancelled = threading.Event()
    lease = _register_session_resource(
        'auto_refresh',
        cancelled.set,
        label=f'{interval:.6g}s',
    )
    if staging:
        session.staged_auto_refresh_lease = lease
    else:
        session.auto_refresh_lease = lease

    def _ticker():
        try:
            while not cancelled.wait(interval):
                if (not session.running
                        or (lease is not None and not lease.active)):
                    return
                _events.emit_rebuild_request(
                    "auto_refresh.tick",
                    source="auto_refresh",
                    target="root",
                    schedule_rebuild=_schedule_rebuild,
                    reason="auto_refresh",
                    interval=interval,
                )
        finally:
            if lease is not None:
                lease.release()
            if session.auto_refresh_lease is lease:
                session.auto_refresh_lease = None
            if session.staged_auto_refresh_lease is lease:
                session.staged_auto_refresh_lease = None

    threading.Thread(target=_ticker, daemon=True).start()


def auto_refresh(interval=1.0):
    """Force periodic UI rebuilds on a background thread.

    Useful for clocks, live dashboards, or polling scenarios where external
    data changes outside of State mutations::

        appui.auto_refresh(interval=0.5)  # rebuild every 500ms
    """
    try:
        interval = float(interval)
    except (TypeError, ValueError):
        raise TypeError('auto_refresh() interval must be a number')
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError('auto_refresh() interval must be finite and greater than zero')
    session = _runtime_session
    if session.running:
        _start_auto_refresh_resource(interval)
    else:
        # Most declarative scripts configure refresh before appui.run().
        # Consume this request when the next session identity is established.
        session.pending_auto_refresh_interval = interval


# ==================== App Runner ====================

_RUN_PRESENTATION_MODES = frozenset({
    'sheet',
    'fullscreen',
    'fullscreen_with_close',
})


def _preflight_run_contract(body_func, state, presentation):
    """Validate public run() inputs before publishing a new epoch."""
    if not callable(body_func):
        raise TypeError("appui.run() body function must be callable")
    state_module = _get_state_module()
    if state is not None and not isinstance(
        state,
        (state_module.State, state_module.ReactiveState),
    ):
        raise TypeError(
            "appui.run() state must be State, ReactiveState, or None"
        )
    if presentation is None:
        presentation = _os.environ.get(
            'PYTHONIDE_APPUI_PRESENTATION',
            'sheet',
        )
    if not isinstance(presentation, str):
        raise TypeError("appui.run() presentation must be a string or None")
    if presentation not in _RUN_PRESENTATION_MODES:
        choices = ', '.join(sorted(_RUN_PRESENTATION_MODES))
        raise ValueError(
            f"appui.run() presentation must be one of: {choices}"
        )
    return presentation


def _cleanup_failed_run_start(session):
    """Return every partially initialized subsystem to the idle state."""
    native_session_started = bool(session.native_event_session_active)
    session.stop()
    try:
        if native_session_started:
            _end_native_event_session()
        _get_state_module()._teardown_effects()
    finally:
        _run_session_teardown()
        for timer in list(Timer._all_timers):
            timer.stop()

def run(body_func=None, state=None, hot_reload=False, presentation='sheet', body=None):
    """Launch a SwiftUI application.

    Args:
        body_func: A function returning the root View, re-called on state changes.
            AppUI accepts both ``body()`` and ``body(state)`` forms.
        state: Optional State instance (triggers rebuilds automatically).
        hot_reload: If True, watch the calling script for file changes and
            re-load the body function automatically.
        presentation: How to present the UI. One of:
            - ``'sheet'`` (default) — system half-screen sheet with native
              swipe-to-dismiss. Most native look.
            - ``'fullscreen'`` — full screen, no close button. You must call
              ``appui.dismiss()`` from your own UI to close.
            - ``'fullscreen_with_close'`` — full screen with a system-style
              close button in the top-right corner.
    """
    if body_func is None:
        body_func = body
    elif body is not None and body is not body_func:
        raise TypeError("appui.run() got both body_func and body")
    if body_func is None:
        raise TypeError("appui.run() missing required body function")

    presentation = _preflight_run_contract(
        body_func,
        state,
        presentation,
    )

    if not hot_reload and _os.environ.get('PYTHONIDE_APPUI_HOT_RELOAD') == '1':
        hot_reload = True

    session = _runtime_session

    if session.running:
        if session.stage_run(body_func, state=state):
            return
        previous_generation = session.generation
        target_generation = previous_generation + 1
        try:
            _cut_over_native_generation(
                previous_generation,
                target_generation=target_generation,
            )
            session.advance_generation()
            session.replace_body(body_func, state=state)
        except Exception:
            # Never leave Python and the mounted native host accepting
            # different generations after a failed cutover/prepare step.
            session.stop()
            _diagnostics.record(
                'session.generation_cutover_aborted',
                session_token=session.session_token,
                previous_generation=previous_generation,
                target_generation=target_generation,
            )
            raise
        mutation = _callback_mutation_context.get()
        replacement_origin = (
            mutation.event_transaction_id
            if mutation is not None else
            _rebuild_origin_context.get()
        )

        def schedule_replacement_generation():
            session.note_rebuild_origin(replacement_origin)
            _request_rebuild_actor(session, force=True)

        _events.emit_rebuild_request(
            "run.replace_body",
            source="appui.run",
            target="root",
            schedule_rebuild=schedule_replacement_generation,
            reason="body_replaced",
        )
        return

    try:
        session.start(body_func, state=state)
        _get_state_module()._activate_pending_effects()
        with Timer._all_timers_lock:
            existing_timers = list(Timer._all_timers)
        for timer in existing_timers:
            if timer.is_running:
                timer._bind_session()
        if session.pending_auto_refresh_interval is not None:
            pending_interval = session.pending_auto_refresh_interval
            session.pending_auto_refresh_interval = None
            _start_auto_refresh_resource(pending_interval)
        session.hot_reload_func_name = getattr(body_func, '__name__', 'body')

        caller = _inspect.stack()[1]
        if caller.filename and not caller.filename.startswith('<'):
            session.hot_reload_filepath = caller.filename

        if hot_reload:
            _start_hot_reload()

        lib = _init_lib()
        if lib:
            _begin_native_event_session()
    except BaseException:
        _cleanup_failed_run_start(session)
        raise
    if not lib:
        print("[appui] Cannot connect to SwiftUI bridge")
        _report_miniapp_start('failed', 'Cannot connect to SwiftUI bridge')
        _cleanup_failed_run_start(session)
        return
    mode = presentation
    _presented = False
    _startup_error = None

    try:
        # Initial mount must establish the same dependency graph and
        # presentation registry as every later rebuild.  Previously this path
        # skipped begin_generation/capture entirely, so the first tap could
        # not find a native presentation binding and only appeared after an
        # unrelated TabView refresh.
        with session.rebuild_serializer:
            begin_generation()
            try:
                with capture_body_reads():
                    view = _invoke_body_func(body_func)
                if not isinstance(view, View):
                    raise TypeError("appui body() must return a View instance")

                tree_dict = view._build()
                tree_dict = _sanitize_tree_for_json(tree_dict)
            finally:
                _presentation.end_presentation_binding_capture()
        _sync_timeline_refresh_from_tree(tree_dict)
        has_presentation_surface = _presentation.tree_has_presentation_surface(
            tree_dict
        )
        typed_ir = _lower_canonical_tree(tree_dict, phase="initial_mount")
        if typed_ir is None:
            raise RuntimeError("AppUI initial mount Typed IR lowering failed")
        root_hash = _hash_tree(tree_dict)
        _strip_hashes(tree_dict)
        tree = json.dumps(tree_dict, ensure_ascii=False)

        data = tree.encode('utf-8')
        if hasattr(lib, 'swiftui_present_view_mode_checked_v2'):
            mount_result = int(lib.swiftui_present_view_mode_checked_v2(
                data,
                len(data),
                mode.encode('utf-8'),
                session.session_token,
                session.generation,
                12_000,
            ))
            if mount_result != 1:
                raise RuntimeError(
                    f"SwiftUI host mount failed (code={mount_result})"
                )
        elif hasattr(lib, 'swiftui_present_view_mode'):
            lib.swiftui_present_view_mode(data, len(data), mode.encode('utf-8'))
        else:
            lib.swiftui_present_view(data, len(data))
        _presented = True

        # The render cache advances only after the native host acknowledges
        # the mount.  This keeps initial mount and every later update on the
        # same canonical Typed IR / commit invariant.
        _accept_committed_tree(
            tree_dict,
            root_hash,
            tree_json=tree,
            has_presentation_surface=has_presentation_surface,
            typed_ir=typed_ir,
        )
        commit_generation()

        am = _get_aurora()
        if am:
            try:
                am.activate()
                _aurora_register_fallback()
            except Exception:
                pass

        _get_state_module()._run_effects()
    except Exception as exc:
        abort_generation()
        _startup_error = str(exc) or exc.__class__.__name__
        _report_error()
        if not _presented:
            _views = _get_views_module()
            _err_tree = _views.VStack([
                _views.Text("⚠ Startup Error").font("title2").bold()
                    .foreground_color("#FF3B30"),
                _views.Text("Fix the code and save — Hot Reload will recover.")
                    .font("caption").foreground_color("#8E8E93"),
            ], spacing=8).padding()
            _err_dict = _sanitize_tree_for_json(_err_tree._build())
            _err_json = json.dumps(_err_dict, ensure_ascii=False).encode('utf-8')
            error_mode = 'fullscreen_with_close' if mode == 'fullscreen' else mode
            if hasattr(lib, 'swiftui_present_view_mode_checked_v2'):
                error_mount_result = int(lib.swiftui_present_view_mode_checked_v2(
                    _err_json,
                    len(_err_json),
                    error_mode.encode('utf-8'),
                    session.session_token,
                    session.generation,
                    12_000,
                ))
                _presented = error_mount_result == 1
            elif hasattr(lib, 'swiftui_present_view_mode'):
                lib.swiftui_present_view_mode(
                    _err_json, len(_err_json), error_mode.encode('utf-8'))
                _presented = True
            else:
                lib.swiftui_present_view(_err_json, len(_err_json))
                _presented = True

    if _presented:
        _mark_render_ready(session)

    if _startup_error is None and _presented:
        _report_miniapp_start('mounted', '')
    elif _startup_error is not None:
        _report_miniapp_start('failed', _startup_error)
    elif not _presented:
        _report_miniapp_start('failed', 'SwiftUI host was not mounted')
        session.stop()
        _end_native_event_session()
        _get_state_module()._teardown_effects()
        for timer in list(Timer._all_timers):
            timer.stop()
        return

    # Startup failures still present a dismissible native error surface. Its
    # lifecycle event uses the same reliable queue, so polling must begin for
    # both the successful and error mounts.
    if _presented:
        _start_callback_poller()

    try:
        if _pump_available:
            while not session.dismiss_event.is_set():
                lib.swiftui_pump_events()
        else:
            session.dismiss_event.wait()
    except Exception:
        _report_error()
    finally:
        session.stop()
        _stop_callback_poller()
        _end_native_event_session()
        _get_state_module()._teardown_effects()
        _run_session_teardown()
        for t in list(Timer._all_timers):
            t.stop()
        session.reset_callbacks()


def _trigger_hot_reload():
    """Perform one project-scoped, transactional hot-reload cycle:

    1. Clear the callback registry to prevent stale closures leaking.
    2. Re-compile and exec the user's script via ``importlib`` / ``exec``.
    3. Re-bind ``_body_func`` to the freshly defined ``body()``.
    4. Preserve compatible ``State`` and ``ReactiveState`` values, field
       revisions, and committed persistence identity across reloads.
    5. Push the new UI tree.

    If the reload raises (syntax error, import error, etc.), the
    traceback is forwarded to the Swift error overlay — the app stays
    alive and the user can fix-and-save again.
    """
    session = _runtime_session
    filepath = session.hot_reload_filepath
    func_name = session.hot_reload_func_name

    if not filepath or not session.running:
        return

    staged = False
    effects_staged = False
    native_cutover_completed = False
    generation_advanced = False
    dependency_staged = False
    prepared_executor = None
    import_transaction = None
    try:
        session.begin_reload_stage()
        staged = True
        _get_state_module()._begin_effect_stage()
        effects_staged = True

        old_state = session.user_state

        filepath = _os.path.realpath(_os.path.abspath(filepath))
        configured_root = _miniapp_execution_context.get(
            'PYTHONIDE_MINIAPP_SOURCE_DIR'
        )
        source_root = (
            _os.path.realpath(_os.path.abspath(configured_root))
            if configured_root else _os.path.dirname(filepath)
        )
        try:
            inside_configured_root = (
                _os.path.commonpath((filepath, source_root)) == source_root
            )
        except (OSError, ValueError):
            inside_configured_root = False
        if not inside_configured_root:
            source_root = _os.path.dirname(filepath)
        prepared_import_transaction = _miniapp_import_runtime.local_module_transaction(
            source_root
        )
        prepared_import_transaction.__enter__()
        import_transaction = prepared_import_transaction

        with open(filepath, 'r', encoding='utf-8') as f:
            source = f.read()
        code = compile(source, filepath, 'exec')
        candidate_module = import_transaction.new_main_module(
            filepath,
            (
                f'__pythonide_miniapp_hot_{session.session_token}_'
                f'{session.staged_generation}'
            ),
        )
        ns = candidate_module.__dict__
        exec(code, ns)

        candidate_state = session.staged_state
        state_types = (
            _get_state_module().State,
            _get_state_module().ReactiveState,
        )
        if old_state is not None:
            for name, obj in ns.items():
                if isinstance(obj, state_types) and obj is not old_state:
                    _migrate_hot_reload_state(old_state, obj)
                    if candidate_state is None:
                        candidate_state = obj
                    break

        candidate_body = session.staged_body_func or ns.get(func_name)
        if not callable(candidate_body):
            raise RuntimeError(
                f"Hot reload did not define callable {func_name}()"
            )

        # Build one complete candidate render generation. Its dependency,
        # callback, binding, effect, and resource graphs remain staged until
        # the matching native tree transaction acknowledges revision 1.
        previous_user_state = session.user_state
        if candidate_state is not None:
            session.user_state = candidate_state
        try:
            begin_generation()
            dependency_staged = True
            with capture_body_reads():
                candidate_view = _invoke_body_func(candidate_body)
            if not isinstance(candidate_view, View):
                raise TypeError("appui body() must return a View instance")
            candidate_tree = _sanitize_tree_for_json(candidate_view._build())
            candidate_tree = _presentation.annotate_tree_metadata(
                candidate_tree,
                change_kind='structural',
                presentation_only=False,
                animation_type=None,
            )
            candidate_typed_ir = _lower_canonical_tree(
                candidate_tree,
                phase='hot_reload_candidate',
            )
            if candidate_typed_ir is None:
                raise RuntimeError(
                    'Hot reload candidate could not be lowered to Typed IR'
                )
            candidate_root_hash = _hash_tree(candidate_tree)
            candidate_has_presentation = (
                _presentation.tree_has_presentation_surface(candidate_tree)
            )
        finally:
            _presentation.end_presentation_binding_capture()
            session.user_state = previous_user_state

        # Prepare the replacement actor before touching native identity. The
        # cutover restamps the still-mounted old tree as revision 0 and Python
        # retains the old graph at revision 0. Therefore a tap in the narrow
        # cutover window still invokes the old handler, never the candidate.
        candidate_callbacks, candidate_bindings = session.reload_candidate_graph()
        previous_generation = session.generation
        target_generation = previous_generation + 1
        prepared_executor = session.prepare_next_generation_executor()
        _cut_over_native_generation(
            previous_generation,
            target_generation=target_generation,
        )
        native_cutover_completed = True
        session.advance_generation(
            prepared_executor=prepared_executor,
            preserve_resources=True,
        )
        prepared_executor = None
        generation_advanced = True

        # Candidate handlers are visible only as revision 1 while the old
        # mounted graph remains revision 0. The checked native transaction can
        # resolve target events during animation, but an abort deletes that
        # candidate graph before queued work is allowed to execute.
        session.install_prebuilt_callback_stage(
            candidate_callbacks,
            candidate_bindings,
        )
        session.ui_transaction_animation_kind = None
        session.ui_transaction_change_kind = 'structural'
        _sync_timeline_refresh_from_tree(candidate_tree)
        committed, committed_tree_json = _push_full_tree_transaction(
            candidate_tree,
            animated=False,
        )
        if not committed:
            raise RuntimeError('Hot reload native tree transaction was rejected')

        _accept_committed_tree(
            candidate_tree,
            candidate_root_hash,
            tree_json=committed_tree_json,
            has_presentation_surface=candidate_has_presentation,
            typed_ir=candidate_typed_ir,
        )
        commit_generation()
        dependency_staged = False
        session.commit_callback_stage()
        if (
            old_state is not None
            and candidate_state is not None
            and candidate_state is not old_state
        ):
            _get_state_module()._adopt_persist_identity(
                old_state,
                candidate_state,
            )
        session.replace_body(candidate_body, state=candidate_state)
        session.finish_reload_stage()
        _get_state_module()._commit_effect_stage()
        effects_staged = False
        import_transaction.commit()
        staged = False
        session.ui_transaction_animation_kind = None
        session.ui_transaction_change_kind = None
        _get_state_module()._run_effects()
        _start_hot_reload(filepath=filepath)

        lib = _init_lib()
        if lib:
            lib.swiftui_report_error(b"")

        print(f"[appui] Hot reload OK: {func_name}() from {_os.path.basename(filepath)}",
              file=sys.stderr)
    except SyntaxError as e:
        import traceback as _tb
        msg = _tb.format_exc()
        print(msg, file=sys.stderr)
        lib = _init_lib()
        if lib:
            try:
                lib.swiftui_report_error(msg.encode('utf-8'))
            except Exception:
                pass
    except Exception:
        _report_error()
    finally:
        if prepared_executor is not None:
            prepared_executor.stop()
        if dependency_staged:
            abort_generation()
        session.abort_callback_stage()
        session.ui_transaction_animation_kind = None
        session.ui_transaction_change_kind = None
        replay_old_generation = False
        if staged:
            replay_old_generation = session.abort_reload_stage()
        if effects_staged:
            _get_state_module()._abort_effect_stage()
        if import_transaction is not None:
            try:
                import_transaction.__exit__(None, None, None)
            except Exception:
                # A partially restored module graph is unsafe to keep alive.
                session.stop()
                _report_error()
        if native_cutover_completed and not generation_advanced:
            # Native advanced but Python could not atomically install its
            # prepared actor. Never continue in a split identity.
            session.stop()
        elif replay_old_generation and session.running:
            _diagnostics.record(
                'hot_reload.rollback_rebuild',
                session_token=session.session_token,
                generation=session.generation,
            )
            _request_rebuild_actor(session, force=True)


def _migrate_hot_reload_state(old_state, new_state):
    """Copy values/revisions without retaining old owners or notify hooks."""
    state_module = _get_state_module()
    secure_type = getattr(state_module, 'SecureState', ())
    if secure_type and (
        isinstance(old_state, secure_type) or isinstance(new_state, secure_type)
    ):
        # A secret never crosses Keychain identities through the generic
        # in-memory field copier. A same-key candidate has already loaded the
        # authoritative Keychain value synchronously in its constructor.
        if not (
            isinstance(old_state, secure_type)
            and isinstance(new_state, secure_type)
            and old_state.key == new_state.key
        ):
            _diagnostics.record(
                'hot_reload.secure_state_migration_skipped',
                reason='key_or_type_changed',
            )
        return
    try:
        old_values = old_state.to_dict()
    except Exception:
        return
    try:
        new_fields = set(new_state.to_dict())
    except Exception:
        return
    try:
        old_revisions = dict(
            object.__getattribute__(old_state, '_field_revisions')
        )
        new_revisions = object.__getattribute__(
            new_state,
            '_field_revisions',
        )
    except (AttributeError, TypeError):
        old_revisions = {}
        new_revisions = None
    for key, value in old_values.items():
        if key not in new_fields:
            continue
        value = _clone_hot_reload_value(value)
        if hasattr(new_state, '_fields'):
            fields = object.__getattribute__(new_state, '_fields')
            fields[key].value = value
        else:
            data = object.__getattribute__(new_state, '_data')
            data[key] = _get_state_module()._wrap_value(
                value,
                new_state._make_field_notify(key),
                new_state,
            )
        if new_revisions is not None:
            new_revisions[key] = max(0, int(old_revisions.get(key, 0)))


def _clone_hot_reload_value(value):
    state_module = _get_state_module()
    if isinstance(value, state_module.ObservableList):
        return [_clone_hot_reload_value(item) for item in list(value)]
    if isinstance(value, state_module.ObservableDict):
        return {
            key: _clone_hot_reload_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_clone_hot_reload_value(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _clone_hot_reload_value(item)
            for key, item in value.items()
        }
    if isinstance(value, tuple):
        return tuple(_clone_hot_reload_value(item) for item in value)
    try:
        return _copy.deepcopy(value)
    except Exception:
        return value


def _start_hot_reload(filepath=None):
    """Watch every local Python source with one content-coalescing worker."""
    if filepath is None:
        import inspect as _inspect
        frame = _inspect.stack()[2]
        filepath = frame.filename
    if not filepath or filepath.startswith('<'):
        return

    session = _runtime_session
    session.hot_reload_filepath = filepath
    session.hot_reload_func_name = (
        session.body_func.__name__ if session.body_func else 'body'
    )

    cancelled = threading.Event()
    lease = _register_session_resource(
        'file_watcher',
        cancelled.set,
        label=_os.path.basename(filepath),
    )

    def _watcher():
        try:
            last_fingerprint = _hot_reload_source_fingerprint(filepath)
        except OSError:
            if lease is not None:
                lease.release()
            return
        try:
            while not cancelled.wait(0.25):
                if (not session.running
                        or (lease is not None and not lease.active)):
                    return
                try:
                    fingerprint = _hot_reload_source_fingerprint(filepath)
                    if fingerprint != last_fingerprint:
                        last_fingerprint = fingerprint
                        if (lease is None or lease.active):
                            _enqueue_runtime_control(
                                'file_watcher_hot_reload',
                                _trigger_hot_reload,
                            )
                except Exception:
                    _report_error()
        finally:
            if lease is not None:
                lease.release()

    t = threading.Thread(target=_watcher, daemon=True)
    t.start()


def _hot_reload_source_root(filepath):
    filepath = _os.path.realpath(_os.path.abspath(filepath))
    configured = _miniapp_execution_context.get('PYTHONIDE_MINIAPP_SOURCE_DIR')
    root = (
        _os.path.realpath(_os.path.abspath(configured))
        if configured else _os.path.dirname(filepath)
    )
    try:
        if _os.path.commonpath((filepath, root)) == root:
            return root
    except (OSError, ValueError):
        pass
    return _os.path.dirname(filepath)


def _hot_reload_source_fingerprint(filepath):
    """Hash local Python source, including same-size same-timestamp saves."""
    root = _hot_reload_source_root(filepath)
    digest = _hashlib.blake2b(digest_size=20)
    ignored = {
        '__pycache__', '.git', '.hg', '.svn', '.venv', 'venv', 'node_modules',
    }
    paths = []
    for directory, subdirectories, files in _os.walk(root, followlinks=False):
        subdirectories[:] = sorted(
            name for name in subdirectories
            if name not in ignored and not name.startswith('.')
        )
        for filename in sorted(files):
            if filename.endswith('.py'):
                paths.append(_os.path.join(directory, filename))
    for path in sorted(paths):
        info = _os.stat(path, follow_symlinks=False)
        if not _stat.S_ISREG(info.st_mode):
            continue
        relative = _os.path.relpath(path, root).replace(_os.sep, '/')
        digest.update(relative.encode('utf-8', errors='surrogateescape'))
        digest.update(b'\0')
        with open(path, 'rb') as source:
            while True:
                chunk = source.read(128 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        digest.update(b'\0')
    return digest.digest()


def preload():
    """Pre-initialize the bridge (call early to reduce first-run latency)."""
    _init_lib()


def dismiss():
    """Dismiss the current SwiftUI interface."""
    session = _runtime_session
    if not _callback_execution_is_current(session):
        return
    lib = _init_lib()
    if lib:
        # Keep the event poller alive until Swift confirms that the hosting
        # controller actually finished dismissing. Stopping it here stranded
        # the lifecycle record in the queue and leaked it into the next run.
        checked_dismiss = getattr(lib, 'swiftui_dismiss_view_checked_v1', None)
        if (checked_dismiss is not None
                and session.session_token > 0
                and session.generation > 0):
            checked_dismiss(session.session_token, session.generation)
        else:
            # Compatibility with hosts built before the checked dismiss ABI.
            lib.swiftui_dismiss_view()
    else:
        session.stop()
        _stop_callback_poller()
        _run_session_teardown()


def _on_dismissed():
    """Called by Swift when the interface is dismissed."""
    session = _runtime_session
    session.stop()
    _stop_callback_poller()
    _run_session_teardown()

    # T-2 fix: clear CallbackRegistry on dismiss (session end), not on rebuild.
    try:
        from aurora_toolkit import CallbackRegistry as _CR
        _CR._global_registry._handlers.clear()
    except Exception:
        pass

    am = _get_aurora()
    if am:
        try:
            am.auto_reset()
            am.shutdown()
        except Exception:
            pass
