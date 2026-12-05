"""Session-isolated, loopback-only HTTP file server.

The native runtime streams files with bounded memory and supports ``GET``,
``HEAD`` and one RFC 7233 byte range per request.  Existing ``start``/``stop``/
``status`` calls remain source compatible.
"""

import ctypes
import functools
import json
import operator
import os
import threading
from urllib.parse import urlsplit

from _native_bridge_contract import (
    HTTP_SERVER_LIMITS,
    HTTP_SERVER_POLICIES,
    HTTP_SERVER_REQUEST_DEFAULTS,
    HTTP_SERVER_RESULT_FIELDS,
)
import miniapp_security as _miniapp_security

__all__ = ['start', 'stop', 'status', 'HttpServerError']

_lib = None
_DEFAULT_PORT = int(HTTP_SERVER_REQUEST_DEFAULTS["start"]["port"])
_DEFAULT_URL_MODE = str(HTTP_SERVER_POLICIES["defaultURLMode"])
_URL_MODES = frozenset(str(value) for value in HTTP_SERVER_POLICIES["urlModes"])
_BIND_HOST = str(HTTP_SERVER_POLICIES["bindHost"])
_RANGE_POLICY = str(HTTP_SERVER_POLICIES["rangePolicy"])
_BROWSER_HOST_SUFFIX = str(HTTP_SERVER_POLICIES["browserHostSuffix"])
_ACCESS_TOKEN_HEX_LENGTH = int(HTTP_SERVER_LIMITS["accessTokenHexLength"])
_START_RESULT_FIELDS = frozenset(HTTP_SERVER_RESULT_FIELDS['start']['required'])
_REQUIRED_STATUS_FIELDS = frozenset(
    HTTP_SERVER_RESULT_FIELDS['status']['required']
)
_OPERATION_LOCK = threading.RLock()


def _serialized_operation(function):
    @functools.wraps(function)
    def locked(*args, **kwargs):
        with _OPERATION_LOCK:
            return function(*args, **kwargs)
    return locked


class HttpServerError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _stop_failed_replacement(error):
    """Stop the native owner after a failed ``start`` request."""
    _miniapp_security._revoke_local_http_server_grant(
        reason='failed_replacement'
    )
    try:
        _invoke('stop')
    except Exception as stop_error:
        # The cleanup failure is more important than the original validation
        # failure because fail-closed state could not be established.
        raise stop_error from error


def _raise_invalid_status(message):
    """Reject a malformed native snapshot without retaining Python authority."""
    _miniapp_security._revoke_local_http_server_grant(
        reason='invalid_native_response'
    )
    raise HttpServerError(message, code='invalid_native_response')


def _invalid_start_response(message):
    return HttpServerError(message, code='invalid_native_response')


def _split_server_url(value, label):
    if not isinstance(value, str) or not value:
        raise _invalid_start_response(
            'Native http_server bridge returned an invalid %s.' % label
        )
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise _invalid_start_response(
            'Native http_server bridge returned an invalid %s.' % label
        ) from exc
    if (
        parsed.scheme != 'http'
        or parsed.username is not None
        or parsed.password is not None
        or port is None
        or parsed.query
        or parsed.fragment
    ):
        raise _invalid_start_response(
            'Native http_server bridge returned an invalid %s.' % label
        )
    return parsed, port


def _validated_start_result(result, requested_port):
    if not isinstance(result, dict) or not _START_RESULT_FIELDS.issubset(result):
        raise _invalid_start_response(
            'Native http_server bridge returned an invalid start response.'
        )
    port = result.get('port')
    if (
        not isinstance(port, int)
        or isinstance(port, bool)
        or port <= 0
        or port > 65535
        or (requested_port != 0 and port != requested_port)
        or not isinstance(result.get('root_dir'), str)
        or not result['root_dir']
        or not isinstance(result.get('server_id'), str)
        or not result['server_id']
        or result.get('bind_host') != _BIND_HOST
        or result.get('range_policy') != _RANGE_POLICY
    ):
        raise _invalid_start_response(
            'Native http_server bridge returned an inconsistent start response.'
        )

    universal, universal_port = _split_server_url(result.get('url'), 'URL')
    browser, browser_port = _split_server_url(
        result.get('browser_url'),
        'browser URL',
    )
    universal_path = universal.path
    if (
        universal.hostname != _BIND_HOST
        or universal_port != port
        or len(universal_path) != _ACCESS_TOKEN_HEX_LENGTH + 2
        or not universal_path.startswith('/')
        or not universal_path.endswith('/')
    ):
        raise _invalid_start_response(
            'Native http_server bridge returned inconsistent access URLs.'
        )
    token = universal_path[1:-1]
    if (
        any(character not in '0123456789abcdef' for character in token)
        or browser.hostname != token + _BROWSER_HOST_SUFFIX
        or browser_port != port
        or browser.path != '/'
    ):
        raise _invalid_start_response(
            'Native http_server bridge returned inconsistent access URLs.'
        )
    return result


def _validated_legacy_url(value, requested_port):
    parsed, port = _split_server_url(value, 'legacy URL')
    if (
        parsed.hostname != _BIND_HOST
        or port <= 0
        or port > 65535
        or (requested_port != 0 and port != requested_port)
        or not parsed.path.startswith('/')
    ):
        raise _invalid_start_response(
            'Native http_server bridge returned an invalid legacy URL.'
        )
    return value


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.http_server_invoke_json.restype = ctypes.c_void_p
        _lib.http_server_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.http_server_free_string.restype = None
        _lib.http_server_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise HttpServerError(
            'Native http_server bridge is unavailable.',
            code='bridge_unavailable',
        )
    payload_bytes = None
    if payload is not None:
        try:
            payload_bytes = json.dumps(
                payload,
                ensure_ascii=False,
                separators=(',', ':'),
            ).encode('utf-8', errors='strict')
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise HttpServerError(
                'HTTP server request is not valid UTF-8 JSON.',
                code='invalid_input',
            ) from exc
    ptr = lib.http_server_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise HttpServerError(
            'Native http_server bridge returned no response.',
            code='empty_response',
        )
    try:
        try:
            text_value = ctypes.string_at(ptr).decode('utf-8', errors='strict')
        except UnicodeDecodeError as exc:
            raise HttpServerError(
                'Native http_server bridge returned an invalid response.',
                code='invalid_native_response',
            ) from exc
    finally:
        lib.http_server_free_string(ptr)
    try:
        response = json.loads(text_value)
    except (TypeError, ValueError) as exc:
        raise HttpServerError(
            'Native http_server bridge returned an invalid response.',
            code='invalid_native_response',
        ) from exc
    if not isinstance(response, dict):
        raise HttpServerError(
            'Native http_server bridge returned an invalid response.',
            code='invalid_native_response',
        )
    ok = response.get('ok')
    if type(ok) is not bool:
        raise HttpServerError(
            'Native http_server bridge returned an invalid response envelope.',
            code='invalid_native_response',
        )
    if ok is True:
        if 'result' not in response:
            raise HttpServerError(
                'Native http_server bridge returned an invalid success envelope.',
                code='invalid_native_response',
            )
        return response['result']
    message = response.get('error')
    code = response.get('code')
    if not isinstance(message, str) or not message or not isinstance(code, str) or not code:
        raise HttpServerError(
            'Native http_server bridge returned an invalid failure envelope.',
            code='invalid_native_response',
        )
    raise HttpServerError(message, code=code)


@_serialized_operation
def start(port=_DEFAULT_PORT, root_dir=None, *, url_mode=_DEFAULT_URL_MODE):
    """Start this run's loopback file server and return its base URL.

    ``port=0`` asks iOS to choose an available port.  MiniApps default to their
    own workspace; normal scripts retain the historical Documents default.
    Calling ``start`` again replaces only the current run's server.

    ``url_mode="universal"`` (the default) works in URLSession, WebKit and
    ordinary clients. ``url_mode="browser"`` returns an isolated localhost
    origin that keeps root-relative web assets working in Safari/WKWebView.
    """
    # A call to start is a replacement request from the moment it enters this
    # serialized facade. Revoke the Python mirror and synchronously stop the
    # native owner before any user-extensible conversion
    # (``__index__``/``__fspath__``) can run. Native ``start`` repeats the
    # stop-before-validation rule inside its owner gate.
    _miniapp_security._revoke_local_http_server_grant(reason='restarted')
    _invoke('stop')
    try:
        try:
            if isinstance(port, bool):
                raise TypeError
            if isinstance(port, str):
                # V1 used ``int(port)``. Preserve its documented-in-the-wild
                # decimal-string behavior while keeping floats and booleans out
                # of the typed V2 bridge request.
                normalized_port = int(port, 10)
            else:
                normalized_port = operator.index(port)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                'port must be an integer from 0 through 65535'
            ) from exc
        if normalized_port < 0 or normalized_port > 65535:
            raise ValueError('port must be an integer from 0 through 65535')
        if not isinstance(url_mode, str) or url_mode not in _URL_MODES:
            choices = ', '.join(sorted(_URL_MODES))
            raise ValueError('url_mode must be one of: ' + choices)
        if root_dir is not None:
            try:
                root_dir = os.fspath(root_dir)
            except TypeError as exc:
                raise TypeError(
                    'root_dir must be a path-like value or None'
                ) from exc
            if not isinstance(root_dir, str):
                raise TypeError('root_dir must resolve to a string path')
    except Exception as validation_error:
        _stop_failed_replacement(validation_error)
        raise

    # A path/index conversion may itself have re-entered this facade. Clear any
    # such temporary mirror before the native replace operation linearizes.
    _miniapp_security._revoke_local_http_server_grant(reason='restarted')
    try:
        result = _invoke('start', {
            'port': normalized_port,
            'root_dir': root_dir,
        })
    except Exception as start_error:
        _stop_failed_replacement(start_error)
        raise
    try:
        if not isinstance(result, dict):
            if (
                url_mode == _DEFAULT_URL_MODE
                and _miniapp_security.profile() != 'declared'
            ):
                return _validated_legacy_url(result, normalized_port)
            raise _invalid_start_response(
                'Native http_server bridge returned an invalid URL response.'
            )
        result = _validated_start_result(result, normalized_port)
    except HttpServerError as failure:
        _stop_failed_replacement(failure)
        raise failure
    field = 'browser_url' if url_mode == 'browser' else 'url'
    value = result.get(field)
    if _miniapp_security.profile() == 'declared':
        registered = _miniapp_security._register_local_http_server_grant(
            result.get('browser_url'),
            result.get('url'),
        )
        if not registered:
            _miniapp_security._revoke_local_http_server_grant(
                reason='invalid_native_response'
            )
            failure = HttpServerError(
                'Native http_server bridge returned inconsistent access URLs.',
                code='invalid_native_response',
            )
            _stop_failed_replacement(failure)
            raise failure
    return value


@_serialized_operation
def stop():
    """Idempotently stop only the current run's local HTTP server."""
    try:
        _invoke('stop')
    finally:
        _miniapp_security._revoke_local_http_server_grant(reason='stopped')


@_serialized_operation
def status():
    """Return server state plus bounded operational diagnostics.

    The original ``running``, ``port``, ``url`` and ``root_dir`` fields remain.
    New runtimes also report connection/request/byte counters and bind policy.
    """
    result = _invoke('status')
    valid = (
        isinstance(result, dict)
        and _REQUIRED_STATUS_FIELDS.issubset(result)
        and type(result.get('running')) is bool
        and isinstance(result.get('port'), int)
        and not isinstance(result.get('port'), bool)
        and 0 <= result['port'] <= 65535
        and (result.get('url') is None or isinstance(result.get('url'), str))
        and isinstance(result.get('root_dir'), str)
        and result.get('bind_host') == _BIND_HOST
        and result.get('range_policy') == _RANGE_POLICY
    )
    if not valid:
        _raise_invalid_status(
            'Native http_server bridge returned an invalid status response.'
        )
    if result['running']:
        if (
            result['port'] == 0
            or not result['url']
            or any(
                not isinstance(result.get(field), str)
                or not result[field]
                for field in ('browser_url', 'server_id', 'started_at')
            )
        ):
            _raise_invalid_status(
                'Native http_server bridge returned inconsistent running state.'
            )
    elif result['port'] != 0 or result['url'] is not None:
        _raise_invalid_status(
            'Native http_server bridge returned inconsistent stopped state.'
        )
    for field in ('active_connections', 'requests_served', 'bytes_sent'):
        value = result.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            _raise_invalid_status(
                'Native http_server bridge returned invalid status counters.'
            )
    for field in ('browser_url', 'server_id', 'started_at'):
        if field in result and (
            not isinstance(result[field], str) or not result[field]
        ):
            _raise_invalid_status(
                'Native http_server bridge returned invalid status metadata.'
            )
    if result['running'] is False:
        _miniapp_security._revoke_local_http_server_grant(
            reason='native_server_not_running'
        )
    return result
