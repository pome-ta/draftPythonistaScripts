"""Shared Python traceback rendering and bounded, typed network diagnostics.

The standard library owns exception chaining, suppression, notes and groups.
Native callers supply localized labels; older/direct callers retain a technical
reason code. This module never imports a third-party client or retries a request.
"""

import errno
import sys
import traceback
from urllib.parse import urlsplit


def _visible_errors(error):
    pending, seen = [(error, None, None, False)], set()
    while pending and len(seen) < 256:
        current, host, status, network_context = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        network_context = network_context or _is_type(current, _CLIENT_MODULES, _NETWORK_NAMES) or _is_type(
            current, {"urllib.error", "socket", "_socket"}, {"URLError", "gaierror", "herror"})
        try:
            host = _host(current) or host
            status = _status(current) or status
        except Exception:
            pass  # Missing third-party metadata must not hide a typed cause.
        yield current, host, status, network_context
        if isinstance(current, BaseExceptionGroup):
            pending.extend((child, host, status, network_context) for child in reversed(current.exceptions))
        if current.__cause__ is not None:
            pending.append((current.__cause__, host, status, network_context))
        elif not current.__suppress_context__ and current.__context__ is not None:
            pending.append((current.__context__, host, status, network_context))
        # urllib exposes a transport exception as public `reason`, sometimes
        # without chaining it. Its text is already part of the visible error.
        if _is_type(current, {"urllib.error"}, {"URLError"}):
            reason = getattr(current, "reason", None)
            if isinstance(reason, BaseException):
                pending.append((reason, host, status, network_context))


def _is_type(error, modules, names):
    return any(base.__module__ in modules and base.__name__ in names for base in type(error).__mro__)


_CLIENT_MODULES = frozenset(("httpx", "httpx._exceptions", "httpcore", "httpcore._exceptions", "requests.exceptions"))
_NETWORK_NAMES = frozenset(("RequestError", "HTTPError", "TransportError"))
_REASONS = (
    ("certificate", {"ssl", "_ssl"}, {"SSLCertVerificationError"}),
    ("dns", {"socket", "_socket"}, {"gaierror", "herror"}),
    ("tls", {"ssl", "_ssl", "requests.exceptions"}, {"SSLError"}),
    ("proxy", _CLIENT_MODULES, {"ProxyError"}),
    ("connect_timeout", _CLIENT_MODULES, {"ConnectTimeout"}),
    ("read_timeout", _CLIENT_MODULES, {"ReadTimeout"}),
    ("write_timeout", _CLIENT_MODULES, {"WriteTimeout"}),
    ("pool_timeout", _CLIENT_MODULES, {"PoolTimeout"}),
    ("timeout", _CLIENT_MODULES, {"Timeout", "TimeoutException"}),
    ("connection", _CLIENT_MODULES, {"ConnectError", "ConnectionError", "NetworkError", "ReadError", "WriteError", "CloseError"}),
)


def _status(error):
    if not (_is_type(error, _CLIENT_MODULES, {"HTTPStatusError", "HTTPError"})
            or _is_type(error, {"urllib.error"}, {"HTTPError"})):
        return None
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None) if response is not None else getattr(error, "code", None)
    return int(status) if isinstance(status, int) and not isinstance(status, bool) and 400 <= status <= 599 else None


def _host(error):
    if not (_is_type(error, _CLIENT_MODULES, _NETWORK_NAMES)
            or _is_type(error, {"urllib.error"}, {"URLError"})):
        return None
    try:
        request = getattr(error, "request", None)
    except RuntimeError:  # HTTPX errors may have no request attached.
        request = None
    url = getattr(request, "url", None) if request is not None else None
    if url is None:
        url = getattr(error, "url", None) or getattr(error, "filename", None)
    if url is None:
        return None
    # Only a hostname is supplemental output: never URL credentials, path,
    # query, request headers, response body, or a proxy environment value.
    try:
        host = urlsplit(str(url)).hostname
    except ValueError:
        return None
    if host:
        host = host.encode("idna").decode("ascii")
        if len(host) <= 253 and all(c.isalnum() or c in ".-:" for c in host):
            return host
    return None


def network_hint(error, labels=None):
    """Explain only network facts supported by visible exception types/status."""
    candidates = []
    for e, host, status, network_context in _visible_errors(error):
        for rank, (reason, modules, names) in enumerate(_REASONS):
            if _is_type(e, modules, names):
                candidates.append((rank, reason, host, status))
                break
        if isinstance(e, OSError):
            if e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
                candidates.append((8.1, "unreachable", host, status))
            elif e.errno == errno.ECONNREFUSED:
                candidates.append((8.2, "refused", host, status))
            elif isinstance(e, ConnectionError):
                candidates.append((9, "connection", host, status))
            elif isinstance(e, TimeoutError) and network_context:
                candidates.append((8.5, "timeout", host, status))
        if status is not None:
            reason = {401: "authentication", 403: "forbidden", 404: "not_found", 407: "proxy", 429: "rate_limit"}.get(status)
            candidates.append((3.5, reason or ("server" if status >= 500 else "http"), host, status))
    if not candidates:
        return ""
    _, reason, host, status = min(candidates, key=lambda item: item[0])
    labels = labels if isinstance(labels, dict) else {}
    message = labels.get(reason)
    prefix = labels.get("title")
    # Technical fallback is for optional-argument compatibility and host use;
    # App callers inject Catalog strings through the existing native encoder.
    heading = (prefix + ": " + message) if isinstance(prefix, str) and isinstance(message, str) else "[PythonIDE network] reason=" + reason
    details = []
    if host:
        details.append("host=" + host)
    if status is not None:
        details.append("HTTP=" + str(status))
    return "\n" + heading + (" (" + ", ".join(details) + ")" if details else "") + "\n"


def _exception_summary(error, hide_native_wrapper=False):
    tb = error.__traceback__
    # Only PythonRunner's generated outer executor opts in. A '<string>' in a
    # user/library cause is real evidence and must never be guessed to be ours.
    if hide_native_wrapper and tb is not None and tb.tb_frame.f_code.co_filename == "<string>":
        tb = tb.tb_next
    return traceback.TracebackException(type(error), error, tb, capture_locals=False, compact=True)


def format_network_hint(error, labels=None):
    try:
        return network_hint(error, labels)
    except Exception:
        # A third-party request property must never hide the original failure.
        return ""


def format_exception(error, labels=None, *, hide_native_wrapper=False):
    return "".join(_exception_summary(error, hide_native_wrapper).format(chain=True)) + format_network_hint(error, labels)


def print_exception(error=None, labels=None, file=None):
    error = error if error is not None else sys.exception()
    file = file if file is not None else sys.stderr
    if error is None:
        file.write("NoneType: None\n")
        return
    for fragment in _exception_summary(error).format(chain=True):
        file.write(fragment)
    file.write(format_network_hint(error, labels))
