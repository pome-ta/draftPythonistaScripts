"""Serialized host adapter for the unmodified pip wheel bundled by CPython.

pip owns its CLI, requirement grammar, resolver and wheel installation. The app
owns admission, signed native packages and promotion of private staged payloads.
Never call this module from a user-code execution scope or concurrently.
"""

import contextlib
import atexit
import base64
import csv
import datetime
import email.parser
import hashlib
import importlib
import io
import json
import logging
import locale
import math
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import traceback
from urllib.parse import unquote, urljoin, urlparse, urldefrag
import warnings
import zipfile


def _record_timing(request, name, seconds):
    events = request.get("_events")
    with events.lock if events is not None else contextlib.nullcontext():
        timings = request.setdefault("_timings", {})
        timings[name] = timings.get(name, 0.0) + max(0.0, seconds)


@contextlib.contextmanager
def _timed(request, name):
    started = time.monotonic()
    try:
        yield
    finally:
        _record_timing(request, name, time.monotonic() - started)


class _Events:
    """One maintenance operation's bounded, ordered output journal."""
    def __init__(self, request):
        self.request = request
        self.lock = threading.RLock()
        self.sequence = 0
        self.bytes = 0
        self.limit = min(int(request.get("eventByteLimit", 16 * 1024 * 1024)), 32 * 1024 * 1024)
        self.file = None
        self.truncated = False
        self.started = request.setdefault("_started", time.monotonic())
        self.first_output = False
        if request.get("eventsPath"):
            path = _inside(request["eventsPath"], [Path(request["scratch"])])
            self.file = path.open("ab", buffering=0)

    def emit(self, kind, **values):
        with self.lock:
            if not self.first_output and kind in ("stdout", "stderr") and values.get("text", "").strip():
                self.first_output = True
                _record_timing(self.request, "first_output", time.monotonic() - self.started)
            if self.file is None:
                return
            if kind in ("stdout", "stderr") and len(values.get("text", "")) > 8192:
                value = values["text"]
                for offset in range(0, len(value), 8192):
                    self.emit(kind, text=value[offset:offset + 8192])
                return
            if self.bytes >= self.limit and kind in ("stdout", "stderr", "download"):
                if self.truncated:
                    return
                self.truncated = True
                kind, values = "truncated", {}
            self.sequence += 1
            item = dict(operationID=self.request.get("operationID", ""), sequence=self.sequence,
                        kind=kind, time=time.monotonic(), **values)
            data = (json.dumps(item, ensure_ascii=True) + "\n").encode("utf-8")
            try:
                remaining = memoryview(data)
                while remaining:
                    written = self.file.write(remaining)
                    if not written:
                        raise OSError("Incomplete pip output write")
                    remaining = remaining[written:]
                self.bytes += len(data)
            except OSError as error:
                self.request["outputError"] = type(error).__name__
                self.file.close()
                self.file = None

    def close(self):
        with self.lock:
            if self.file is not None:
                self.file.close()
                self.file = None


class _Output(io.StringIO):
    """Keep diagnostics while forwarding actual pip writes in arrival order."""
    def __init__(self, events, kind, terminal=False, forward=True):
        super().__init__()
        self.events, self.kind, self.terminal = events, kind, terminal
        self.forward = forward

    @property
    def encoding(self):
        return "utf-8"

    def isatty(self):
        return self.terminal

    def retain(self, value):
        """Keep already streamed text in the response without publishing twice."""
        with self.events.lock:
            forward = self.forward
            self.forward = False
            try:
                self.write(value)
            finally:
                self.forward = forward

    def write(self, value):
        with self.events.lock:
            # Bound before copying into StringIO/JSON, even when a logger
            # delivers an enormous message in a single write. Return the
            # original character count, as TextIO requires for encoding errors.
            for offset in range(0, len(value), 8192):
                part = value[offset:offset + 8192].encode("utf-8", "backslashreplace").decode("utf-8")
                super().write(part)
                if self.tell() > 512 * 1024:
                    tail = self.getvalue()[-384 * 1024:]
                    self.seek(0)
                    self.truncate()
                    super().write("[earlier pip output omitted]\n" + tail)
                if self.forward:
                    self.events.emit(self.kind, text=part)
            return len(value)


def _inside(path, roots):
    path = Path(path).resolve()
    # Foundation may provide /var/... while pathlib resolves /private/var/...
    # on iOS. Compare both operands in the same physical namespace; resolving
    # the candidate still rejects descendant symlinks that leave an allowed root.
    resolved_roots = (Path(root).resolve() for root in roots)
    if not any(path == root or root in path.parents for root in resolved_roots):
        raise ValueError("pip: file is outside the authorized workspace")
    return path


def _guard_link(link, request):
    if link is None:
        return
    if not link.is_wheel or not link.filename.lower().endswith("-none-any.whl"):
        raise ValueError("Only pure Python wheels can be acquired on iOS; native extensions need a signed builtin and source builds require a desktop")
    if link.is_file:
        _inside(link.file_path, [Path(v).resolve() for v in request.get("readRoots", [])])
    else:
        parsed = urlparse(link.url)
        if parsed.scheme != "https" or parsed.username or parsed.password:
            raise ValueError("Wheel downloads require HTTPS without embedded credentials")


def _artifact_identity(url, sha256):
    return urldefrag(url)[0] + "#sha256=" + sha256.lower()


_PYPI_SIMPLE = "https://pypi.org/simple"
_PIWHEELS = "https://www.piwheels.org"


def _fallback_python_compatible(requirement):
    from pip._internal.utils.packaging import check_requires_python

    try:
        return (requirement is None or isinstance(requirement, str) and
                check_requires_python(requirement, sys.version_info[:3]))
    except ValueError:
        return False


def _piwheels_links(session, name):
    from pip._internal.models.link import Link
    from pip._vendor.packaging.utils import canonicalize_name, parse_wheel_filename
    from pip._vendor.packaging.version import Version
    from pip._vendor.requests.exceptions import RequestException

    endpoint = f"{_PIWHEELS}/project/{name}/json/"
    try:
        with session.get(endpoint, timeout=min(session.timeout or 4, 4),
                         stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                return []
            body = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                body.extend(chunk)
                if len(body) > 8 * 1024 * 1024:
                    return []
            project = json.loads(body)
    except (RequestException, ValueError, RecursionError):
        return []
    if (not isinstance(project, dict) or not isinstance(project.get("package"), str) or
            canonicalize_name(project["package"]) != name or not isinstance(project.get("releases"), dict)):
        return []

    links = []
    for version, release in project["releases"].items():
        if not isinstance(release, dict) or release.get("yanked") is not False or not isinstance(release.get("files"), dict):
            continue
        try:
            version = Version(version)
        except ValueError:
            continue
        for filename, file in release["files"].items():
            if not filename.endswith("-none-any.whl") or not isinstance(file, dict):
                continue
            digest, raw_url = file.get("filehash"), file.get("file_url")
            requires_python = file.get("requires_python")
            size = file.get("filesize")
            if file.get("file_abi_tag") != "none" or file.get("platform") != "any" or file.get("apt_dependencies") != [] or \
                    type(size) is not int or size <= 0 or not isinstance(raw_url, str) or \
                    not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest) or \
                    not _fallback_python_compatible(requires_python):
                continue
            try:
                wheel_name, wheel_version, _, _ = parse_wheel_filename(filename)
                url = urljoin(_PIWHEELS + "/", raw_url)
                parsed = urlparse(url)
                if wheel_name != name or wheel_version != version or parsed.scheme != "https" or \
                        not re.fullmatch(r"(?:www\.|archive[0-9]+\.)?piwheels\.org", parsed.hostname or "") or \
                        parsed.port not in (None, 443) or parsed.username is not None or parsed.password is not None or \
                        parsed.query or parsed.fragment or unquote(parsed.path).rsplit("/", 1)[-1] != filename:
                    continue
            except ValueError:
                continue
            links.append((version, Link(_artifact_identity(url, digest), comes_from=endpoint, requires_python=requires_python)))
    return links


def _guard_piwheels_candidates(protected_names):
    from pip._internal.index.collector import LinkCollector, parse_links
    from pip._internal.index.package_finder import PackageFinder
    from pip._vendor.packaging.utils import canonicalize_name, parse_sdist_filename

    fetch = LinkCollector.fetch_response
    find = PackageFinder.find_best_candidate
    official_pages = {}
    supplements = {}

    def default_index(scope):
        return not scope.no_index and not scope.find_links and [url.rstrip("/") for url in scope.index_urls] == [_PYPI_SIMPLE]

    def fetch_response(self, location, package_name=None):
        response = fetch(self, location, package_name)
        if response is not None and package_name and default_index(self.search_scope):
            name = canonicalize_name(package_name)
            if name not in protected_names and response.url == f"{_PYPI_SIMPLE}/{name}/":
                official_pages[self, name] = response
        return response

    def find_best_candidate(self, project_name, specifier=None, hashes=None):
        result = find(self, project_name, specifier, hashes)
        name = canonicalize_name(project_name)
        collector = self._link_collector
        page = official_pages.get((collector, name))
        if page is None or not default_index(self.search_scope) or self._uploaded_prior_to is not None:
            return result
        if any(not c.link.is_yanked and c.link.filename.endswith("-none-any.whl") for c in result.applicable_candidates):
            return result

        # The official Simple response authorizes exact releases. Parse its
        # source filenames only after pip has a gap in eligible wheel candidates.
        official_wheels = [c for c in self.find_all_candidates(project_name) if c.link.filename.endswith("-none-any.whl")]
        wheel_versions = {c.version for c in official_wheels}
        source_versions = set()
        for link in parse_links(page):
            if link.is_yanked or link.is_wheel:
                continue
            try:
                source_name, version = parse_sdist_filename(link.filename)
            except ValueError:
                continue
            if source_name == name and version not in wheel_versions and \
                    (specifier is None or specifier.contains(version, prereleases=True)) and \
                    _fallback_python_compatible(link.requires_python):
                source_versions.add(version)
        if not source_versions:
            return result

        if name not in supplements:
            supplements[name] = _piwheels_links(collector.session, name)
        evaluator = self.make_link_evaluator(project_name)
        wheels = self.evaluate_links(evaluator, (link for version, link in supplements[name] if version in source_versions))
        if not wheels:
            return result
        candidate_evaluator = self.make_candidate_evaluator(project_name, specifier, hashes)
        return candidate_evaluator.compute_best_candidate(official_wheels + wheels)

    LinkCollector.fetch_response = fetch_response
    PackageFinder.find_best_candidate = find_best_candidate


@contextlib.contextmanager
def _without_log_messages(name, messages):
    """Hide only adapter-internal upstream records on this maintenance thread."""
    logger, owner = logging.getLogger(name), threading.get_ident()
    def keep(record):
        return record.thread != owner or record.msg not in messages
    logger.addFilter(keep)
    try:
        yield
    finally:
        logger.removeFilter(keep)


@contextlib.contextmanager
def _without_dry_run_summary():
    from pip._internal.commands import install
    original, owner = install.write_output, threading.get_ident()
    def write(message, *args, **kwargs):
        if threading.get_ident() != owner or message != "Would install %s":
            return original(message, *args, **kwargs)
    install.write_output = write
    try:
        yield
    finally:
        install.write_output = original


@contextlib.contextmanager
def _resolution_warnings(published, live):
    """Omit only plain pip warnings already shown by the initial solve.

    Filter records at upstream's console handlers after its normal filters,
    before formatting. Raw stderr, errors, tracebacks and other threads are
    never guessed from text or discarded. The ledger is operation-local.
    """
    from pip._internal.cli import base_command
    from pip._internal.utils.logging import get_indentation
    original, owner = base_command.setup_logging, threading.get_ident()
    handlers = []

    def keep(record):
        if record.thread != owner or record.levelno != logging.WARNING or \
                not record.name.startswith("pip.") or record.exc_info or record.exc_text or record.stack_info or getattr(record, "rich", False):
            return True
        try:
            message = record.getMessage()
        except Exception:
            # Let the original handler own malformed-record diagnostics.
            return True
        if len(message) > 8192:
            return True
        identity = (record.name, record.pathname, record.lineno, get_indentation(),
                    record.msg if isinstance(record.msg, str) else None, message)
        key = hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode("ascii")).digest()
        if live:
            if len(published) < 1024:
                published.add(key)
            return True
        return key not in published

    def configure(*args, **kwargs):
        result = original(*args, **kwargs)
        for handler in logging.root.handlers:
            if handler.name in ("console_errors", "console_subprocess"):
                handlers.append(handler)
                handler.addFilter(keep)
        return result

    try:
        base_command.setup_logging = configure
        yield
    finally:
        base_command.setup_logging = original
        for handler in handlers:
            handler.removeFilter(keep)


def _guard_candidates(request):
    from pip._internal.operations.prepare import RequirementPreparer
    from pip._internal.network.session import PipSession
    original = RequirementPreparer.prepare_linked_requirement
    original_more = RequirementPreparer.prepare_linked_requirements_more
    original_header = RequirementPreparer._log_preparing_link
    supplemental_hashes = request.setdefault("_preparedSHA256", {})
    reported = set(request.get("reportedArtifacts", []))

    def header(self, requirement):
        link = requirement.link
        repeated = link is not None and link.hash_name == "sha256" and \
            _artifact_identity(link.url, link.hash) in reported
        # Call upstream even for an already displayed source. It owns header
        # bookkeeping and the separate "Using cached" message.
        with _without_log_messages("pip._internal.operations.prepare",
                {"Collecting %s", "Processing %s"} if repeated else set()):
            original_header(self, requirement)
        if link is not None and request.get("_streamingResolution") and \
                logging.getLogger("pip._internal.operations.prepare").isEnabledFor(logging.INFO):
            request.setdefault("_visibleSources", set()).add(urldefrag(link.url)[0])

    def capture_sha256(requirement):
        # A URL pinned with (for example) SHA-512 may produce a report with
        # only that digest. Hash pip's already verified download while its
        # temporary file is alive; do not fetch it again or invent a SHA-256.
        info = requirement.download_info
        if requirement.local_file_path and info is not None:
            request.setdefault("_sizes", {})[urldefrag(info.url)[0]] = Path(requirement.local_file_path).stat().st_size
        if info is None or info.archive_info is None or (info.archive_info.hashes or {}).get("sha256"):
            return
        path = requirement.local_file_path
        if path:
            artifact = _inside(path, [Path(request["scratch"]).resolve()] +
                               [Path(v).resolve() for v in request.get("readRoots", [])])
            with artifact.open("rb") as stream:
                supplemental_hashes[urldefrag(info.url)[0]] = hashlib.file_digest(stream, "sha256").hexdigest()

    def prepare(self, requirement, *args, **kwargs):
        _guard_link(requirement.link, request)
        result = original(self, requirement, *args, **kwargs)
        capture_sha256(requirement)
        return result

    def prepare_more(self, requirements):
        requirements = list(requirements)
        result = original_more(self, requirements)
        for requirement in requirements:
            capture_sha256(requirement)
        return result

    RequirementPreparer.prepare_linked_requirement = prepare
    RequirementPreparer.prepare_linked_requirements_more = prepare_more
    RequirementPreparer._log_preparing_link = header
    original_send = PipSession.send

    def send(self, prepared, **kwargs):
        parsed = urlparse(prepared.url)
        if parsed.scheme != "https" or parsed.username or parsed.password:
            raise ValueError("pip transport requires HTTPS without embedded credentials")
        try:
            # Requests may follow redirects and consume non-streamed bodies.
            # This is inclusive work, not a standalone socket/headers budget.
            with _timed(request, "http_exchange_inclusive"):
                response = original_send(self, prepared, **kwargs)
        except Exception as error:
            request["_lastTransportError"] = type(error).__name__ + ": " + str(error)[:4096]
            raise
        item = request.get("_downloadItems", {}).get(urldefrag(prepared.url)[0])
        if item is not None and prepared.method == "GET":
            response._pythonide_download_item = item
        if getattr(response, "_pythonide_stream_guarded", False):
            return response
        response._pythonide_stream_guarded = True
        original_stream = response.raw.stream
        def stream(*args, **kwargs):
            stream_started = time.monotonic()
            offset = 0
            value = response.request.headers.get("Range", "")
            if response.status_code == 206 and value.startswith("bytes="):
                value = value[6:].split("-", 1)[0]
                if value.isascii() and value.isdigit() and len(value) <= 18:
                    offset = int(value)
            received, last_publication = offset, 0
            total_value = response.headers.get("Content-Length", "")
            total = int(total_value) + offset if total_value.isascii() and total_value.isdigit() and len(total_value) <= 18 else None
            def progress(complete=False):
                nonlocal last_publication
                selected = getattr(response, "_pythonide_download_item", None)
                now = time.monotonic()
                if selected is not None and (complete or now - last_publication >= 0.1):
                    last_publication = now
                    request["_events"].emit("download", packageName=selected["normalizedName"],
                        receivedBytes=received, totalBytes=total, complete=complete)
            try:
                for chunk in original_stream(*args, **kwargs):
                    received += len(chunk)
                    progress()
                    yield chunk
                progress(complete=True)
            except Exception as error:
                request["_lastTransportError"] = type(error).__name__ + ": " + str(error)[:4096]
                raise
            finally:
                _record_timing(request, "response_stream_inclusive", time.monotonic() - stream_started)
        response.raw.stream = stream
        length = response.headers.get("Content-Length", "")
        if length.isdigit() and response.status_code == 200:
            request.setdefault("_sizes", {})[urldefrag(prepared.url)[0]] = int(length)
        return response

    PipSession.send = send


class _InstallImportAudit:
    """One interpreter hook; retain an upstream callback only during pip."""
    version = 1

    def __init__(self):
        self.callback = None

    def __call__(self, event, arguments):
        callback = self.callback
        if callback is not None:
            callback(event, arguments)


@contextlib.contextmanager
def _scoped_install_audit():
    # CPython audit hooks cannot be removed. Use one dispatcher across
    # bundled pip sessions and scope upstream import blocking to the command.
    from pip._internal.commands import install
    original_registration = install._prevent_further_imports
    upstream_hook = install._prevent_import_hook
    activated = []

    @contextlib.contextmanager
    def register(*, until_process_exit=False):
        dispatcher = getattr(sys, "_pythonide_pip_install_audit", None)
        if dispatcher is None:
            dispatcher = _InstallImportAudit()
            sys.addaudithook(dispatcher)
            sys._pythonide_pip_install_audit = dispatcher
        if getattr(dispatcher, "version", None) != 1 or dispatcher.callback is not None:
            raise RuntimeError("pip import audit scope is unavailable")
        dispatcher.callback = upstream_hook
        activated.append(dispatcher)
        install._IMPORT_AUDIT_HOOK_INSTALLED = True
        try:
            with original_registration(until_process_exit=False):
                yield
        finally:
            dispatcher.callback = None

    install._prevent_further_imports = register
    try:
        yield
    finally:
        for dispatcher in activated:
            dispatcher.callback = None
        install._prevent_further_imports = original_registration


@contextlib.contextmanager
def _interruptible_transport(checkpoint):
    """Interrupt only sockets created by this vendored pip transport.

    Never close the embedded interpreter's global socket registry: user tasks
    and native bridges can own unrelated connections. DNS still follows the
    platform resolver; connect/read retain the user's finite pip timeout.
    """
    from pip._vendor.urllib3.util import connection
    from pip._vendor.urllib3.util import ssl_ as tls
    from pip._vendor.urllib3.connection import HTTPSConnection
    from pip._vendor.cachecontrol import filewrapper
    original_temporary = filewrapper.NamedTemporaryFile
    temporary_files = []
    def temporary(*args, **kwargs):
        value = original_temporary(*args, **kwargs)
        temporary_files.append(value)
        return value
    original_socket = connection.socket
    original_wrap = tls._ssl_wrap_socket_impl
    original_connect = getattr(HTTPSConnection, "connect", None)
    lock, sockets, finished = threading.Lock(), [], threading.Event()

    def remember(sock):
        with lock:
            sockets[:] = [value for value in sockets if value.fileno() >= 0 and value is not sock]
            sockets.append(sock)
        return sock

    class SocketModule:
        def __getattr__(self, name):
            return getattr(original_socket, name)

        def socket(self, *args, **kwargs):
            checkpoint()
            return remember(original_socket.socket(*args, **kwargs))

    def connect(self):
        result = original_connect(self)
        if self.sock is not None:
            remember(self.sock)
        checkpoint()
        return result

    def wrap(sock, ssl_context, tls_in_tls, server_hostname=None):
        # Register the live SSL socket before handshake detaches the TCP
        # socket. Preserve the context's original wrapping and trust checks,
        # including truststore and HTTPS proxy TLS-in-TLS behavior.
        context = getattr(ssl_context, "_ctx", ssl_context)
        socket_class = getattr(context, "sslsocket_class", None)
        if socket_class is None or tls_in_tls:
            remember(sock)
            return original_wrap(sock, ssl_context, tls_in_tls, server_hostname)
        class TrackedTLS(socket_class):
            def do_handshake(self, *args, **kwargs):
                remember(self)
                checkpoint()
                return super().do_handshake(*args, **kwargs)
        context.sslsocket_class = TrackedTLS
        try:
            return original_wrap(sock, ssl_context, tls_in_tls, server_hostname)
        finally:
            context.sslsocket_class = socket_class

    def watch():
        while not finished.wait(0.05):
            try:
                checkpoint()
            except (KeyboardInterrupt, TimeoutError):
                with lock:
                    active = list(sockets)
                for sock in active:
                    with contextlib.suppress(OSError):
                        sock.shutdown(original_socket.SHUT_RDWR)
                    with contextlib.suppress(OSError):
                        sock.close()

    filewrapper.NamedTemporaryFile = temporary
    connection.socket = SocketModule()
    tls._ssl_wrap_socket_impl = wrap
    if original_connect is not None:
        HTTPSConnection.connect = connect
    watcher = threading.Thread(target=watch, name="pythonide.pip.transport", daemon=True)
    try:
        watcher.start()
        yield
        checkpoint()
    finally:
        finished.set()
        if watcher.ident is not None:
            watcher.join(timeout=1)
        if original_connect is not None:
            HTTPSConnection.connect = original_connect
        connection.socket = original_socket
        tls._ssl_wrap_socket_impl = original_wrap
        filewrapper.NamedTemporaryFile = original_temporary
        for stream in temporary_files:
            stream.close()
        temporary_files.clear()
        # An interrupted transfer can leave a response/pool alive until GC.
        # These sockets belong only to this completed pip maintenance scope.
        with lock:
            for sock in sockets:
                with contextlib.suppress(OSError):
                    sock.close()
            sockets.clear()


@contextlib.contextmanager
def _session(request):
    """Undo pip's process-wide state, including its cached vendored modules."""
    setup_started = time.monotonic()
    old_path, old_argv = sys.path[:], sys.argv[:]
    old_env, old_cwd = dict(os.environ), os.getcwd()
    old_locale = locale.setlocale(locale.LC_ALL)
    old_filters, old_showwarning = warnings.filters[:], warnings.showwarning
    old_meta, old_hooks = sys.meta_path[:], sys.path_hooks[:]
    old_modules = {k: v for k, v in sys.modules.items() if k == "pip" or k.startswith("pip.")}
    manager = logging.Logger.manager
    old_loggers = dict(manager.loggerDict)
    loggers = [logging.root] + [v for v in old_loggers.values() if isinstance(v, logging.Logger)]
    old_logging = [(v, v.handlers[:], v.filters[:], v.level, v.propagate, v.disabled) for v in loggers]
    old_disable = manager.disable
    old_logger_class = logging.getLoggerClass()
    old_record_factory = logging.getLogRecordFactory()
    old_levels = dict(logging._levelToName), dict(logging._nameToLevel)
    old_handler_refs, old_named_handlers = logging._handlerList[:], dict(logging._handlers)
    old_logging_warning = logging._warnings_showwarning
    old_umask = os.umask(0)
    os.umask(old_umask)
    old_tempdir = tempfile.tempdir
    old_dont_write = sys.dont_write_bytecode
    old_excepthook = sys.excepthook
    old_trace = sys.gettrace()
    old_thread_trace = threading.gettrace()
    deadline = time.monotonic() + min(float(request.get("deadlineSeconds", 300)), 600)
    cancel_flag = Path(request["scratch"]) / "cancelled"
    events = 0

    main_thread = threading.get_ident()
    def checkpoint():
        if cancel_flag.exists():
            if threading.get_ident() == main_thread:
                sys.settrace(old_trace)
            raise KeyboardInterrupt("pip operation cancelled; existing environment retained")
        if time.monotonic() >= deadline:
            if threading.get_ident() == main_thread:
                sys.settrace(old_trace)
            raise TimeoutError("pip operation exceeded its deadline; existing environment retained")

    def interrupt(frame, event, argument):
        nonlocal events
        events += 1
        if events % 512 == 0:
            checkpoint()
        return interrupt

    try:
        checkpoint()
        sys.settrace(interrupt)
        # Trusted pip refresh/transport threads must not inherit a completed
        # editor run's cancellation trace. Restore future-user-thread policy.
        threading.settrace(None)
        # pip configures logging as a process owner. Detach the application's
        # handlers/registry first: dictConfig otherwise closes FileHandlers even
        # with disable_existing_loggers=False. Restore the same live objects.
        logging._handlerList[:] = []
        logging._handlers.clear()
        for logger in loggers:
            logger.handlers = []
        for key in tuple(manager.loggerDict):
            if key == "pip" or key.startswith("pip."):
                del manager.loggerDict[key]
        for key in old_modules:
            del sys.modules[key]
        sys.path.insert(0, request["pipWheel"])
        # Host configuration is explicit. A user's PIP_TARGET/PIP_PREFIX must
        # never redirect an app transaction into the live environment.
        for key in tuple(os.environ):
            if key.startswith("PIP_"):
                del os.environ[key]
        os.environ.update(PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1",
                          PIP_KEYRING_PROVIDER="disabled",
                          PIP_PROGRESS_BAR="auto", PIP_ROOT_USER_ACTION="ignore")
        terminal = request.get("terminal", {})
        os.environ["COLUMNS"] = str(max(20, min(500, int(terminal.get("columns", 80)))))
        os.environ["LINES"] = str(max(2, min(200, int(terminal.get("rows", 24)))))
        if terminal.get("isTTY"):
            os.environ["TERM"] = "xterm-256color"
        scratch = Path(request["scratch"])
        scratch.mkdir(parents=True, exist_ok=True)
        os.environ["TMPDIR"] = str(scratch)
        cache = Path(request.get("cacheDirectory") or scratch / "cache")
        cache.mkdir(parents=True, exist_ok=True)
        os.environ["PIP_CACHE_DIR"] = str(cache)
        tempfile.tempdir = str(scratch)
        sys.dont_write_bytecode = True
        if request.get("workingDirectory"):
            os.chdir(request["workingDirectory"])
        with _timed(request, "pip_import"):
            import pip
        if pip.__version__ != "26.3":
            raise RuntimeError("Bundled pip version changed; adapter validation is required")
        _record_timing(request, "session_setup", time.monotonic() - setup_started)
        yield checkpoint
        checkpoint()
    finally:
        request["_traceEvents"] = events
        sys.settrace(old_trace)
        threading.settrace(old_thread_trace)
        # pip's CLI selects LC_ALL from the environment even for read commands.
        # Restoring os.environ alone does not restore this C-runtime state.
        locale.setlocale(locale.LC_ALL, old_locale)
        certifi = sys.modules.get("pip._vendor.certifi.core")
        if certifi is not None and certifi is not old_modules.get("pip._vendor.certifi.core"):
            close_certificate = getattr(certifi, "exit_cacert_ctx", None)
            if close_certificate is not None:
                atexit.unregister(close_certificate)
                if getattr(certifi, "_CACERT_CTX", None) is not None:
                    with contextlib.suppress(Exception):
                        close_certificate()
        for key in tuple(sys.modules):
            if key == "pip" or key.startswith("pip."):
                del sys.modules[key]
        sys.modules.update(old_modules)
        for logger, handlers, filters, level, propagate, disabled in old_logging:
            for handler in logger.handlers:
                if handler not in handlers:
                    handler.close()
            logger.handlers[:], logger.filters[:] = handlers, filters
            logger.setLevel(level)
            logger.propagate, logger.disabled = propagate, disabled
        for key, logger in manager.loggerDict.items():
            if key not in old_loggers and isinstance(logger, logging.Logger):
                for handler in logger.handlers:
                    handler.close()
        manager.loggerDict.clear()
        manager.loggerDict.update(old_loggers)
        logging._handlerList[:] = old_handler_refs
        logging._handlers.clear()
        logging._handlers.update(old_named_handlers)
        logging._levelToName.clear()
        logging._levelToName.update(old_levels[0])
        logging._nameToLevel.clear()
        logging._nameToLevel.update(old_levels[1])
        logging.setLoggerClass(old_logger_class)
        logging.setLogRecordFactory(old_record_factory)
        logging._warnings_showwarning = old_logging_warning
        logging.disable(old_disable)
        os.umask(old_umask)
        sys.path[:], sys.argv[:] = old_path, old_argv
        sys.meta_path[:], sys.path_hooks[:] = old_meta, old_hooks
        os.environ.clear()
        os.environ.update(old_env)
        os.chdir(old_cwd)
        warnings.filters[:], warnings.showwarning = old_filters, old_showwarning
        tempfile.tempdir = old_tempdir
        sys.dont_write_bytecode = old_dont_write
        sys.excepthook = old_excepthook
        importlib.invalidate_caches()


def _projection(request):
    """Expose the coordinator's real active snapshot to pip, without moving it.

    Some signed builtins have no filesystem dist-info. Their catalog metadata
    is projected verbatim; no version or dependency is invented or relaxed.
    """
    from pip._vendor.packaging.utils import canonicalize_name
    from pip._vendor.packaging.version import Version
    root = Path(request["scratch"]) / "inventory"
    root.mkdir()
    # pip's metadata API is the only version-pinned integration seam. Limit
    # discovery to the canonical snapshot rather than duplicate inactive roots.
    import pip._internal.metadata as metadata
    from pip._internal.metadata.base import BaseEnvironment
    original_environment = metadata.get_environment
    selected, path_cache, wheel_cache = {}, {}, {}
    for record in request.get("installed", []):
        key = canonicalize_name(record["name"])
        if not record.get("version"):
            continue
        version = Version(record["version"])
        for requirement in record.get("dependencies", []):
            if "\n" in requirement or "\r" in requirement:
                raise ValueError("Invalid installed dependency metadata; environment retained")
        paths = tuple(request.get("metadataPaths", {}).get(key, []))
        if not paths and not record.get("importMode") and record.get("wheelFilename"):
            # Persisted pre-mode wheel records are still activated by the
            # canonical bootstrap. Reuse its exact active paths; do not guess
            # another environment root or flatten their metadata/extras.
            paths = tuple(p for p in getattr(sys, "_pythonide_package_runtime_paths", ())
                          if Path(p).name == record["wheelFilename"])
        distribution = None
        for path in paths:
            if path not in path_cache:
                path_cache[path] = {d.canonical_name: d for d in
                                    original_environment([path]).iter_all_distributions()}
            candidate = path_cache[path].get(key)
            if candidate is not None:
                # Match pip's first-name-wins path precedence, even when a
                # later directory happens to contain the requested version.
                if candidate.version == version:
                    distribution = candidate
                break
        if distribution is None:
            for path in paths:
                if Path(path).suffix.lower() != ".whl":
                    continue
                if (path, key) not in wheel_cache:
                    wheel_cache[path, key] = metadata.get_wheel_distribution(metadata.FilesystemWheel(path), key)
                candidate = wheel_cache[path, key]
                if candidate.canonical_name == key and candidate.version == version:
                    distribution = candidate
                    break
        if distribution is None:
            # Only catalog-only or unmatched records need synthetic files.
            # The upstream directory adapter avoids rescanning the inventory.
            info = root / (key.replace("-", "_") + "-" + str(version) + ".dist-info")
            info.mkdir()
            lines = ["Metadata-Version: 2.4", "Name: " + record["name"], "Version: " + str(version)]
            lines += ["Requires-Dist: " + value for value in record.get("dependencies", [])]
            (info / "METADATA").write_text("\n".join(lines) + "\n\n", encoding="utf-8")
            (info / "INSTALLER").write_text("PythonIDE\n", encoding="utf-8")
            (info / "RECORD").write_text("", encoding="utf-8")
            distribution = metadata.get_directory_distribution(str(info))
        selected[key] = distribution

    class ActiveEnvironment(BaseEnvironment):
        def _iter_distributions(self):
            yield from selected.values()

        def get_distribution(self, name):
            return selected.get(canonicalize_name(name))

    environment = ActiveEnvironment()
    metadata.get_default_environment = lambda: environment
    metadata.get_environment = lambda paths: original_environment(paths) if paths else environment
    return root


def _guard_requirement_files(request):
    from pip._internal.req import req_file
    original = req_file.get_file_content
    roots = [Path(v).resolve() for v in request.get("readRoots", [])] + [Path(request["scratch"]).resolve()]

    def read(url, session, **kwargs):
        if urlparse(url).scheme:
            raise ValueError("Remote requirements files are not admitted by the workspace adapter")
        path = _inside(url, roots)
        if path.stat().st_size > 256 * 1024:
            raise ValueError("Requirements file exceeds the workspace adapter limit")
        return original(url, session, **kwargs)

    req_file.get_file_content = read
    original_options = req_file.handle_option_line

    def handle(opts, filename, lineno, finder=None, options=None, session=None):
        # Match pip's own resolution of local find-links relative to the file.
        for value in getattr(opts, "find_links", []) or []:
            if not urlparse(value).scheme:
                relative = Path(filename).resolve().parent / value
                _inside(relative if relative.exists() else value, roots)
        _validate_options(opts, request, requirement_file=True)
        return original_options(opts, filename, lineno, finder=finder, options=options, session=session)

    req_file.handle_option_line = handle


def _main(arguments):
    from pip._internal.cli.main import main
    os.environ["PIP_NO_INPUT"] = "1"
    try:
        return int(main(arguments) or 0)
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else (0 if error.code is None else 1)


def _parse_command_name(arguments):
    from pip._internal.cli.main_parser import create_main_parser, parse_command
    # parse_command can dispatch --python via subprocess before returning.
    # Use pip's side-effect-free global parser for admission first, including
    # abbreviations and values which happen to look like other flags.
    general, _ = create_main_parser().parse_args(arguments)
    if general.python:
        raise ValueError("--python cannot change the managed interpreter")
    return parse_command(arguments)


def _parse(arguments):
    name, rest = _parse_command_name(arguments)
    from pip._internal.commands import create_command
    command = create_command(name)
    options, args = command.parse_args(rest)
    return name, command, options, args


def _requirements(command, options, args, request):
    with command.main_context():
        session = command.get_default_session(options)
        finder = command._build_package_finder(options=options, session=session)
        requirements = command.get_requirements(args, options, finder=finder, session=session)
    result = []
    for requirement in requirements:
        if requirement.editable:
            raise ValueError("PythonIDE supports named requirements and pure wheels; source builds and editable installs require a desktop")
        _guard_link(requirement.link, request)
        if requirement.constraint:
            continue
        if requirement.req is not None:
            if requirement.link is not None and requirement.req.url is None:
                # Preserve an explicitly requested local wheel's origin; its
                # filename-derived ==version alone loses PEP 610 provenance.
                result.append(requirement.req.name + " @ " + requirement.link.url)
            else:
                result.append(str(requirement.req))
    return result


def _validate_options(options, request, requirement_file=False):
    # The host supplies these paths and owns every live write. Do not silently
    # ignore flags whose meaning cannot be preserved by the managed environment.
    forbidden = ("target_dir", "prefix_path", "root_path", "use_user_site", "python",
                 "editables", "ignore_installed", "report_file", "json_report_file", "requirements_from_scripts",
                 "dependency_groups", "platforms", "python_version", "implementation", "abis",
                 "log", "cert", "client_cert", "cache_dir", "proxy", "trusted_hosts")
    for key in forbidden:
        value = getattr(options, key, None)
        if key == "cache_dir" and (not value or value == os.environ["PIP_CACHE_DIR"]):
            continue
        if value:
            raise ValueError("pip option is incompatible with PythonIDE's managed environment: " + key)
    roots = [Path(v).resolve() for v in request.get("readRoots", [])]
    timeout = getattr(options, "timeout", None)
    retries = getattr(options, "retries", None)
    if timeout is not None and (not math.isfinite(timeout) or not 0 < timeout <= 600):
        raise ValueError("pip timeout must be finite and between 0 and 600 seconds")
    if retries is not None and not 0 <= retries <= 10:
        raise ValueError("pip retries must be between 0 and 10")
    for key in ("requirements", "constraints"):
        for value in getattr(options, key, []) or []:
            if urlparse(value).scheme:
                raise ValueError("Remote requirements files are not admitted by the workspace adapter")
            _inside(value, roots)
    for value in ([getattr(options, "index_url", "")] + (getattr(options, "extra_index_urls", []) or [])):
        if value and (urlparse(value).scheme != "https" or urlparse(value).username or urlparse(value).password):
            raise ValueError("Package indexes require HTTPS without embedded credentials")
    for value in getattr(options, "find_links", []) or []:
        parsed = urlparse(value)
        if parsed.scheme:
            if parsed.scheme != "https" or parsed.username or parsed.password:
                raise ValueError("Find-links URLs require HTTPS without embedded credentials")
        elif not requirement_file:
            _inside(value, roots)


def _resolve(request, arguments):
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name
    name, command, options, args = _parse(arguments)
    if name != "install":
        raise ValueError("Expected pip install")
    _validate_options(options, request)
    requirements = _requirements(command, options, args, request)
    protected = [r for r in request.get("installed", []) if r["source"] == "pinned" or r["normalizedName"] == "pip"]
    protected_names = set(request.get("nativeNames", [])) | {canonicalize_name(r["name"]) for r in protected} | {"pip"}
    _guard_piwheels_candidates(protected_names)
    constraints = Path(request["scratch"]) / "native-constraints.txt"
    native_constraints = [r["name"] + "==" + r["version"] for r in protected if r.get("version")]
    current_constraints = native_constraints
    report = Path(request["scratch"]) / "report.json"
    # Suppress source preparation before resolution, including requirements-file
    # options: validate named requirements first and pass only their canonical
    # strings to pip. All remaining supported CLI options retain pip semantics.
    if getattr(options, "format_control", None) and options.format_control.no_binary:
        raise ValueError("Source builds are unavailable in the embedded iOS interpreter")
    effective = arguments + ["--dry-run", "--report", str(report), "--only-binary=:all:",
                             "--constraint", str(constraints), "--no-compile",
                             "--disable-pip-version-check", "--progress-bar=off", "--platform=any"]
    stdout, stderr = sys.stdout, sys.stderr
    stream_first = request.get("preparationPurpose") == "terminal" and not options.dry_run
    reported_artifacts, streamed_output, published_warnings = set(), "", set()
    # pip performs every dependency solve. Reconcile only the host's additional
    # invariant: requirements owned by an unchanged installed package survive.
    # Withdraw an owner's old constraints when pip actually replaces that owner.
    for attempt in range(8):
        constraints.write_text("\n".join(current_constraints) + "\n", encoding="utf-8")
        # Stream the first genuine upstream resolution for terminal commands.
        # Preservation re-solves stay internal; an explicit dry-run is printed
        # once after validation. Never present an internal "Would install" as
        # the result of a normal installation.
        live = stream_first and attempt == 0
        output = _Output(request["_events"], "stdout", terminal=stdout.isatty(), forward=live)
        errors = _Output(request["_events"], "stderr", terminal=stderr.isatty(), forward=live)
        request["_streamingResolution"] = live
        summary_scope = _without_dry_run_summary() if live else contextlib.nullcontext()
        warning_scope = _resolution_warnings(published_warnings, live) if stream_first else contextlib.nullcontext()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors), summary_scope, warning_scope:
                with _timed(request, "resolve_round_" + str(attempt + 1)):
                    code = _main(effective)
        finally:
            request["_streamingResolution"] = False
            if live:
                stdout.retain(output.getvalue())
                stderr.retain(errors.getvalue())
                streamed_output = output.getvalue()
        request["_resolveRounds"] = attempt + 1
        if code:
            if not live:
                stdout.write(output.getvalue())
                stderr.write(errors.getvalue())
            return {"exitCode": code, "kind": "output"}
        data = json.loads(report.read_text(encoding="utf-8"))
        if data.get("version") != "1":
            raise ValueError("Unsupported pip installation report version")
        if live:
            for row in data["install"]:
                info = row["download_info"]
                digest = info.get("archive_info", {}).get("hashes", {}).get("sha256")
                if digest and urldefrag(info["url"])[0] in request.get("_visibleSources", ()):
                    reported_artifacts.add(_artifact_identity(info["url"], digest))
        changed = {canonicalize_name(row["metadata"]["name"]) for row in data["install"]}
        retained_constraints = set(native_constraints)
        for record in request.get("installed", []):
            if record["normalizedName"] in changed:
                continue
            for raw in record.get("dependencies", []):
                req = Requirement(raw)
                if not req.marker or req.marker.evaluate({"extra": ""}):
                    if req.url:
                        # Named URL constraints are supported by the bundled
                        # resolver. Preserve the source and fragment/hash too.
                        retained_constraints.add(req.name + " @ " + req.url)
                    elif req.specifier:
                        retained_constraints.add(req.name + str(req.specifier))
        proposed = sorted(retained_constraints)
        if proposed == sorted(current_constraints):
            break
        current_constraints = proposed
    else:
        raise ValueError("Installed-package preservation constraints did not settle; existing environment retained")
    if options.dry_run or (not data["install"] and
                           (not stream_first or output.getvalue() != streamed_output)):
        stdout.write(output.getvalue())
    if not live:
        stderr.write(errors.getvalue())
    direct = {canonicalize_name(Requirement(raw).name) for raw in requirements}
    items = []
    for row in data["install"]:
        metadata = row["metadata"]
        key = canonicalize_name(metadata["name"])
        if key in protected_names:
            raise ValueError("The requested change would replace a signed builtin; environment retained: " + key)
        info = row["download_info"]
        url = info["url"]
        filename = unquote(urlparse(url).path.rsplit("/", 1)[-1])
        if not filename.endswith(".whl") or not filename.lower().endswith(("-none-any.whl")):
            raise ValueError("iOS requires a signed builtin for native extensions: " + metadata["name"])
        archive_hashes = dict(info.get("archive_info", {}).get("hashes", {}))
        sha256 = archive_hashes.get("sha256") or request.get("_preparedSHA256", {}).get(urldefrag(url)[0])
        if not sha256:
            raise ValueError("pip did not provide the wheel SHA-256: " + metadata["name"])
        archive_hashes["sha256"] = sha256
        items.append(dict(name=metadata["name"], normalizedName=key, version=metadata["version"],
                          action="install", isDirect=key in direct, dependencies=metadata.get("requires_dist", []),
                          importNames=[], wheel=dict(filename=filename, url=url, sha256=sha256,
                          requiresPython=metadata.get("requires_python"), yanked=row.get("is_yanked", False),
                          size=request.get("_sizes", {}).get(urldefrag(url)[0]),
                          packagetype="bdist_wheel", directURL=url if row.get("is_direct", False) else None,
                          archiveHashes=archive_hashes)))
    # Preserve the existing UI/Agent approval thresholds without a second
    # network stack. PEP 658 may resolve using metadata alone, so ask the same
    # upstream session for an optional size before approval. HEAD failure means
    # unknown size and retains confirmation; it is not an installation failure.
    missing_sizes = [item["wheel"] for item in items
                     if item["wheel"].get("size") is None and urlparse(item["wheel"]["url"]).scheme == "https"]
    if request.get("preparationPurpose") != "terminal" and not options.dry_run and missing_sizes:
        from pip._vendor.requests.exceptions import RequestException
        previous_error = request.get("_lastTransportError")
        try:
            with _timed(request, "size_probe"), command.main_context(), contextlib.redirect_stdout(_Output(request["_events"], "stdout", forward=False)), \
                    contextlib.redirect_stderr(_Output(request["_events"], "stderr", forward=False)):
                session = command.get_default_session(options)
                for wheel in missing_sizes:
                    request["_sizeProbeCount"] = request.get("_sizeProbeCount", 0) + 1
                    try:
                        with session.head(wheel["url"], allow_redirects=True, timeout=options.timeout) as response:
                            value = response.headers.get("Content-Length", "")
                            if response.status_code == 200 and value.isascii() and value.isdigit() and len(value) <= 18:
                                wheel["size"] = int(value)
                    except RequestException:
                        continue
        finally:
            if previous_error is None:
                request.pop("_lastTransportError", None)
            else:
                request["_lastTransportError"] = previous_error
    installed = {canonicalize_name(r["name"]): r for r in request.get("installed", [])}
    for key in sorted(direct - {i["normalizedName"] for i in items}):
        record = installed.get(key)
        if record:
            items.append(dict(name=record["name"], normalizedName=key, version=record.get("version"),
                              action="alreadyInstalled" if record["source"] not in ("pinned", "bundled") else "bundled",
                              isDirect=True, dependencies=record.get("dependencies", []), importNames=record.get("importNames", [])))
    _validate(request, items, requirements, not options.ignore_dependencies)
    reported_artifacts.intersection_update(_artifact_identity(item["wheel"]["url"], item["wheel"]["sha256"])
                                           for item in items if item.get("wheel"))
    return dict(exitCode=0, kind="install", items=items, requirements=requirements,
                includesDependencies=not options.ignore_dependencies, dryRun=bool(options.dry_run),
                requestTimeout=options.timeout, retries=options.retries,
                reportedArtifacts=sorted(reported_artifacts))


def _validate(request, items, requirements, dependencies):
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name
    from pip._vendor.packaging.version import Version
    records = {r["normalizedName"]: r for r in request.get("installed", [])}
    changed = {i["normalizedName"] for i in items if i["action"] == "install"}
    touched = {i["normalizedName"] for i in items}
    records.update({i["normalizedName"]: i for i in items})

    def check(raw, owner, conditional=False):
        req = Requirement(raw)
        if req.marker and not req.marker.evaluate({"extra": ""}):
            return
        key = canonicalize_name(req.name)
        if conditional and key not in touched:
            return
        version = records.get(key, {}).get("version")
        if not version or not req.specifier.contains(Version(version), prereleases=True):
            raise ValueError(owner + " requires " + raw + "; existing environment retained")
        if req.url and not _matches_direct_origin(req.url, key, records.get(key, {}), key in changed):
            raise ValueError(owner + " requires the recorded download source " + raw + "; existing environment retained")

    for raw in requirements:
        check(raw, "Requested installation")
    for key, record in records.items():
        if key in touched and not dependencies:
            continue
        for raw in record.get("dependencies", []):
            check(raw, record["name"], conditional=key not in touched)


def _matches_direct_origin(required_url, key, record, changed):
    from pip._internal.metadata import get_default_environment
    from pip._internal.models.link import Link, links_equivalent
    if changed:
        wheel = record.get("wheel", {})
        url = wheel.get("directURL") or wheel.get("url")
        hashes = dict(wheel.get("archiveHashes") or {})
        if wheel.get("sha256"):
            hashes["sha256"] = wheel["sha256"]
    else:
        distribution = get_default_environment().get_distribution(key)
        origin = distribution.direct_url if distribution is not None else None
        if origin is None:
            return False  # historical records without origin cannot prove a URL
        url = origin.url
        hashes = (origin.archive_info.hashes if origin.archive_info is not None else None) or {}
    if not url or not links_equivalent(Link(urldefrag(required_url)[0]), Link(urldefrag(url)[0])):
        return False
    requirement = Link(required_url)
    return not requirement.has_hash or hashes.get(requirement.hash_name, "").lower() == requirement.hash.lower()


def _verify_archive(item, wheel):
    with wheel.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != item["wheel"]["sha256"]:
        raise ValueError(item["name"] + ": wheel SHA-256 mismatch")
    archive_hashes = {"sha256": digest}
    for algorithm, expected in (item["wheel"].get("archiveHashes") or {}).items():
        if algorithm == "sha256":
            actual = digest
        else:
            with wheel.open("rb") as stream:
                actual = hashlib.file_digest(stream, algorithm).hexdigest()
        if actual.lower() != expected.lower():
            raise ValueError(item["name"] + ": wheel archive hash mismatch")
        archive_hashes[algorithm] = actual
    with zipfile.ZipFile(wheel) as archive:
        entries = archive.infolist()
        if len(entries) > 25000 or sum(v.file_size for v in entries) > 512 * 1024 * 1024:
            raise ValueError("Wheel exceeds extraction limits")
        paths = set()
        for member in entries:
            path = member.filename
            components = path.rstrip("/").split("/")
            folded = path.rstrip("/").casefold()
            if path.startswith("/") or "\\" in path or any(p in ("", ".", "..") for p in components) or stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError("Unsafe wheel path")
            if member.file_size > 128 * 1024 * 1024 or folded in paths:
                raise ValueError("Duplicate or oversized wheel member")
            paths.add(folded)
        # Vendored packages (for example Bleach's html5lib) can carry their own
        # dist-info. Only the wheel's top-level metadata declares its layout.
        metadata = [p for p in archive.namelist() if p.count("/") == 1 and p.endswith(".dist-info/WHEEL")]
        wheel_metadata = email.parser.BytesParser().parsebytes(archive.read(metadata[0])) if len(metadata) == 1 else None
        if wheel_metadata is None or wheel_metadata.get("Root-Is-Purelib", "").strip().lower() != "true":
            raise ValueError("Only pure Python wheels may be installed dynamically on iOS")


def _installed_record(item, wheel, destination):
    archive_hashes = dict(item["wheel"].get("archiveHashes") or {})
    archive_hashes["sha256"] = item["wheel"]["sha256"]
    infos = list(destination.glob("*.dist-info"))
    if len(infos) != 1:
        raise ValueError("Installed wheel has ambiguous distribution metadata")
    metadata = email.parser.Parser().parsestr((infos[0] / "METADATA").read_text(encoding="utf-8"))
    from pip._vendor.packaging.utils import canonicalize_name
    from pip._vendor.packaging.version import Version
    if canonicalize_name(metadata["Name"]) != item["normalizedName"] or Version(metadata["Version"]) != Version(item["version"]):
        raise ValueError("Installed wheel identity does not match the plan")
    dependencies = metadata.get_all("Requires-Dist", [])
    if sorted(dependencies) != sorted(item.get("dependencies", [])):
        raise ValueError("Wheel dependency metadata changed after resolution")
    # pip installed from a private local copy. Publish the real requested
    # origin, not that soon-deleted staging URL, and retain REQUESTED only
    # for actual roots. Rebase RECORD to the final per-package payload root.
    direct_url = infos[0] / "direct_url.json"
    origin = item["wheel"].get("directURL")
    if origin:
        direct_url.write_text(json.dumps({"url": urldefrag(origin)[0],
            "archive_info": {"hashes": archive_hashes}}), encoding="utf-8")
    else:
        direct_url.unlink(missing_ok=True)
    if not item["isDirect"]:
        (infos[0] / "REQUESTED").unlink(missing_ok=True)
    record_file = infos[0] / "RECORD"
    with record_file.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        for installed in sorted(destination.rglob("*")):
            if not installed.is_file():
                continue
            relative = installed.relative_to(destination).as_posix()
            if installed == record_file:
                writer.writerow([relative, "", ""])
            else:
                with installed.open("rb") as contents:
                    checksum = hashlib.file_digest(contents, "sha256").digest()
                writer.writerow([relative, "sha256=" + base64.urlsafe_b64encode(checksum).decode().rstrip("="), installed.stat().st_size])
    top = infos[0] / "top_level.txt"
    imports = top.read_text(encoding="utf-8").splitlines() if top.exists() else []
    if not imports:
        imports = [p.stem for p in destination.iterdir() if p.stem.isidentifier() and
                   (p.is_file() and p.suffix == ".py" or p.is_dir() and
                    ((p / "__init__.py").is_file() or p.name not in ("bin", "share", "include") and next(p.rglob("*.py"), None) is not None))]
    return dict(name=metadata["Name"], normalizedName=item["normalizedName"], version=metadata["Version"],
                source="user" if item["isDirect"] else "dependency", importNames=imports,
                dependencies=dependencies, requiredBy=[], wheelFilename=wheel.name,
                sha256=item["wheel"]["sha256"], installedFiles=[], importMode="expanded",
                installedAt=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


def _installation_arguments(command, options, items, constraint_path):
    # Serialize upstream's parsed options, not a second requirement grammar.
    # Roots are the approved URL+hash set from the joint upstream solve. Omit
    # only planning/destination inputs whose authority belongs to the host.
    excluded = {"help", "version", "requirements", "constraints", "target_dir", "prefix_path",
                "root_path", "use_user_site", "python", "report_file", "json_report_file", "dry_run", "ignore_dependencies",
                "ignore_installed", "format_control", "platforms", "python_version", "implementation", "abis",
                "cache_dir", "compile", "warn_script_location", "disable_pip_version_check"}
    arguments, seen = ["install"], set()
    option_list = list(command.parser.option_list)
    for group in command.parser.option_groups:
        option_list.extend(group.option_list)
    for option in option_list:
        if not option.dest or option.dest in excluded or option.dest in seen:
            continue
        value = getattr(options, option.dest, None)
        flag = option.get_opt_string()
        if value is None or not flag.startswith("--"):
            continue
        if option.action == "store" and isinstance(value, (str, int, float)) and not isinstance(value, bool):
            arguments += [flag, str(value)]
        elif option.action == "append" and isinstance(value, (tuple, list)):
            for entry in value:
                arguments += [flag, str(entry)]
        elif option.action == "count" and isinstance(value, int):
            arguments += [flag] * value
        elif option.action in ("store_true", "store_false"):
            if value == (option.action == "store_true"):
                arguments.append(flag)
        else:
            continue
        seen.add(option.dest)
    if options.cache_dir is False:
        arguments.append("--no-cache-dir")
    arguments += ["--constraint", str(constraint_path), "--only-binary=:all:", "--no-deps",
                  "--no-compile", "--disable-pip-version-check", "--no-warn-script-location"]
    for item in items:
        arguments.append(item["name"] + " @ " + urldefrag(item["wheel"]["url"])[0] +
                         "#sha256=" + item["wheel"]["sha256"])
    return arguments


def _install(request):
    """Run one real upstream install; only its live-write boundary is hosted.

    pip owns resolution, HTTP acquisition, progress, wheel installation and
    summaries. The host owns a frozen plan and per-distribution private roots.
    No upstream uninstall or install is allowed to touch the active environment.
    """
    from pip._internal.commands import install as command_module
    from pip._internal.models.link import Link, links_equivalent
    from pip._internal.utils.temp_dir import TempDirectory
    from pip._vendor.requests.models import PreparedRequest
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name
    items = [i for i in request.get("items", []) if i["action"] == "install"]
    expected = {i["normalizedName"]: i for i in items}
    request["_downloadItems"] = {}
    for item in items:
        transport_request = PreparedRequest()
        transport_request.prepare_url(urldefrag(item["wheel"]["url"])[0], None)
        request["_downloadItems"][transport_request.url] = item
    if len(expected) != len(items):
        raise ValueError("The approved installation has duplicate distributions")
    protected = set(request.get("nativeNames", [])) | {"pip"}
    protected.update(r["normalizedName"] for r in request.get("installed", []) if r["source"] == "pinned")
    if protected.intersection(expected):
        raise ValueError("A signed builtin cannot be replaced dynamically")
    root = _inside(request["outputRoot"], [Path(request["scratch"]).parent.resolve()] +
                   [Path(v).resolve() for v in request.get("writeRoots", [])])
    root.mkdir(parents=True, exist_ok=True)
    requirements = request.get("requirements", [])
    arguments = request.get("arguments") or ["install", *requirements]
    name, command, options, _ = _parse(arguments)
    if name != "install" or options.dry_run:
        raise ValueError("Expected an approved, non-dry-run pip install")
    _validate_options(options, request)
    _validate(request, request.get("items", []), requirements, request.get("includesDependencies", True))
    if not items:
        return dict(exitCode=0, kind="installed", records=[], files=[], successSummary=None)

    # Exact URL constraints fence the approved artifacts without pretending the
    # installation report is an upstream lock file. Preserve untouched owners.
    constraints = []
    for item in items:
        url = urldefrag(item["wheel"]["url"])[0]
        constraints.append(item["name"] + " @ " + url + "#sha256=" + item["wheel"]["sha256"])
    for installed in request.get("installed", []):
        if installed["normalizedName"] not in expected:
            for raw in installed.get("dependencies", []):
                req = Requirement(raw)
                if not req.marker or req.marker.evaluate({"extra": ""}):
                    if req.url or req.specifier:
                        constraints.append(req.name + (" @ " + req.url if req.url else str(req.specifier)))
    constraint_path = Path(request["scratch"]) / "approved-constraints.txt"
    constraint_path.write_text("\n".join(sorted(set(constraints))) + "\n", encoding="utf-8")
    effective = _installation_arguments(command, options, items, constraint_path)
    original_given = command_module.install_given_reqs
    original_summary = command_module.installed_packages_summary
    original_environment = command_module.get_environment
    records, files, staged_roots = [], [], []
    summary = None

    def install_given(requirements_to_install, **kwargs):
        selected = list(requirements_to_install)
        keys = [canonicalize_name(r.name) for r in selected]
        if len(keys) != len(set(keys)) or set(keys) != set(expected):
            raise ValueError("pip selected a different installation than the approved plan")
        restored = []
        try:
            request["_events"].emit("phase", phase="verifyingArtifact")
            # Validate and acquire all selected archives before any installation.
            for requirement, key in zip(selected, keys):
                item = expected[key]
                if not requirement.is_wheel or not requirement.local_file_path:
                    raise ValueError("pip did not acquire the approved pure wheel")
                link = requirement.link
                if link is None or not links_equivalent(Link(urldefrag(link.url)[0]),
                                                        Link(urldefrag(item["wheel"]["url"])[0])):
                    raise ValueError("pip changed the approved wheel source")
                wheel = root / Path(unquote(urlparse(item["wheel"]["url"]).path)).name
                if not wheel.name.lower().endswith("-none-any.whl") or wheel.parent != root:
                    raise ValueError("Invalid approved wheel filename")
                source = Path(requirement.local_file_path)
                with _timed(request, "artifact_verification"):
                    _verify_archive(item, source)
                if source.resolve() != wheel.resolve():
                    shutil.copyfile(source, wheel)
                destination = root / ("expanded-" + key)
                if destination.exists():
                    raise ValueError("Private installation target already exists")
                original_install = requirement.install
                reinstall = requirement.should_reinstall

                def install_private(*args, _original=original_install, _item=item,
                                    _wheel=wheel, _destination=destination, **install_options):
                    if args:
                        raise ValueError("Unsupported upstream wheel installation signature")
                    with TempDirectory(kind="target", globally_managed=False) as home:
                        install_options.update(root=None, home=home.path, prefix=None,
                                               use_user_site=False, warn_script_location=False)
                        with _timed(request, "wheel_install"):
                            _original(**install_options)
                            command._handle_target_dir(str(_destination), home, False)
                    record = _installed_record(_item, _wheel, _destination)
                    records.append(record)
                    files.append(dict(item=_item, wheelPath=str(_wheel)))
                    staged_roots.append(str(_destination))

                restored.append((requirement, original_install, reinstall))
                requirement.install = install_private
                requirement.should_reinstall = False
            request["_events"].emit("phase", phase="installing")
            return original_given(selected, **kwargs)
        finally:
            for requirement, install, reinstall in restored:
                requirement.install = install
                requirement.should_reinstall = reinstall

    def installed_summary(installed, environment):
        nonlocal summary
        # Retain upstream's exact text, but publish final success only after the
        # app's journal commit and runtime synchronization have actually settled.
        value = original_summary(installed, original_environment(staged_roots))
        if not options.quiet:
            summary = value or None
        return ""

    command_module.install_given_reqs = install_given
    command_module.installed_packages_summary = installed_summary
    old_user = os.environ.get("PIP_USER")
    os.environ["PIP_USER"] = "0"
    try:
        with _timed(request, "install_cli"):
            code = _main(effective)
    finally:
        command_module.install_given_reqs = original_given
        command_module.installed_packages_summary = original_summary
        if old_user is None:
            os.environ.pop("PIP_USER", None)
        else:
            os.environ["PIP_USER"] = old_user
    if code:
        return dict(exitCode=code, kind="output")
    if len(records) != len(items):
        raise ValueError("pip did not stage every approved distribution")
    return dict(exitCode=0, kind="installed", records=records, files=files, successSummary=summary)


def _operation(request, checkpoint):
    operation = request["operation"]
    name = None
    if operation == "command":
        arguments = request["arguments"]
        # Upstream's global --version/help can finish without discovering the
        # environment or importing the installation/network machinery.
        with _timed(request, "command_parse"):
            name, _ = _parse_command_name(arguments)
    # Establish the upstream metadata seam before importing command modules:
    # several of them bind get_default_environment with a from-import.
    if name != "help":
        with _timed(request, "metadata_projection"):
            _projection(request)
    if operation == "command":
        with _timed(request, "command_parse"):
            name, command, options, args = _parse(arguments)
        _validate_options(options, request)
        if name not in ("install", "uninstall", "help", "list", "show", "freeze", "check", "inspect", "debug", "index"):
            raise ValueError("This pip command is not exposed by the iOS managed-environment adapter: " + name)
        if getattr(options, "path", None) or getattr(options, "python", None):
            raise ValueError("This pip option bypasses PythonIDE's active environment")
    with contextlib.ExitStack() as scope:
        network_list = name == "list" and (options.outdated or options.uptodate)
        if operation == "install" or name in ("install", "uninstall", "index") or network_list:
            with _timed(request, "admission_setup"):
                scope.enter_context(_scoped_install_audit())
                scope.enter_context(_interruptible_transport(checkpoint))
                _guard_requirement_files(request)
                _guard_candidates(request)
        if operation == "install":
            return _install(request)
        if operation == "validate":
            _validate(request, request["items"], request.get("requirements", []), request["includesDependencies"])
            return {"exitCode": 0, "kind": "validated"}
        if name == "install":
            return _resolve(request, arguments)
        if name == "uninstall":
            packages = list(args)
            if options.requirements:
                from pip._internal.req.req_file import parse_requirements
                for filename in options.requirements:
                    with command.main_context():
                        packages += [r.requirement for r in parse_requirements(filename, session=command.get_default_session(options))]
            from pip._vendor.packaging.requirements import Requirement
            return {"exitCode": 0, "kind": "uninstall", "packages": [Requirement(p).name for p in packages],
                    "assumeYes": options.yes, "noInput": options.no_input}
        return {"exitCode": _main(arguments), "kind": "output"}


def run(request_path, response_path):
    started = time.monotonic()
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    request["_started"] = started
    events = _Events(request)
    terminal = bool(request.get("terminal", {}).get("isTTY", False))
    stdout, stderr = _Output(events, "stdout", terminal), _Output(events, "stderr", terminal)
    request["_events"] = events
    payload = {"exitCode": 1, "kind": "output"}
    events.emit("phase", phase="resolving" if request["operation"] == "command" else "downloading")
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                with _session(request) as checkpoint:
                    payload = _operation(request, checkpoint)
            except SystemExit as error:
                payload["exitCode"] = error.code if isinstance(error.code, int) else (0 if error.code is None else 1)
            except KeyboardInterrupt:
                payload["exitCode"] = 130
                # Acknowledged cancellation is a normal outcome. Upstream pip
                # and the terminal own its user-facing cancellation messages;
                # keep real failures below fully diagnostic.
            except Exception:
                traceback.print_exc()
            if payload["exitCode"] not in (0, 130) and request.get("_lastTransportError"):
                print("Caused by: " + request["_lastTransportError"], file=sys.stderr)
        payload.update(stdout=stdout.getvalue(), stderr=stderr.getvalue(), phase=request["operation"],
                       outputError=request.get("outputError"), outputTruncated=events.truncated)
        _record_timing(request, "total", time.monotonic() - started)
        payload.update(timings=request.get("_timings", {}),
                       timingCounts=dict(resolveRounds=request.get("_resolveRounds", 0),
                                         sizeProbes=request.get("_sizeProbeCount", 0),
                                         traceEvents=request.get("_traceEvents", 0),
                                         installedRecords=len(request.get("installed", []))))
        target = Path(response_path)
        temporary = target.with_suffix(".pending")
        temporary.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")
        temporary.replace(target)
        events.emit("finished", exitCode=payload["exitCode"])
    finally:
        events.close()
