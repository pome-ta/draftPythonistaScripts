"""
network — Native HTTP client and connectivity checking.

Uses iOS URLSession (much faster than Python urllib on iOS).

Usage::

    import network

    # Check connectivity
    print(network.is_connected())        # True
    print(network.connection_type())     # 'wifi'

    # HTTP requests
    resp = network.get('https://api.example.com/data')
    print(resp.status, resp.json())

    resp = network.post('https://api.example.com/submit',
                        json={'key': 'value'},
                        headers={'Authorization': 'Bearer xxx'})

    # Download file
    network.download('https://example.com/file.zip', '/path/to/save.zip')
"""

import ctypes
import base64 as _base64
import codecs as _codecs
import json as _json
import threading as _threading
import weakref as _weakref

__all__ = [
    'is_connected', 'connection_type', 'is_expensive', 'is_constrained',
    'request', 'get', 'post', 'put', 'delete', 'patch', 'stream',
    'download',
    'Response', 'StreamResponse', 'StreamError',
]

_lib = None
_REQUEST_OPTIONS_NATIVE_AVAILABLE = False
_STREAM_NATIVE_AVAILABLE = False
_OPEN_STREAMS = _weakref.WeakSet()
_OPEN_STREAMS_LOCK = _threading.RLock()
_STREAM_TEARDOWN_REGISTERED = False
_MAX_STREAM_REQUEST_BODY_BYTES = 16 * 1024 * 1024
_MAX_STREAM_HEADER_BYTES = 64 * 1024
_MAX_STREAM_LINE_CHARS = 1024 * 1024
_MAX_SSE_EVENT_CHARS = 1024 * 1024
_MAX_BUFFERED_READ_BYTES = 256 * 1024 * 1024
_FORBIDDEN_REQUEST_HEADERS = frozenset((
    'connection', 'content-length', 'host', 'transfer-encoding',
))


def _validated_headers(headers):
    values = dict(headers or {})
    if not all(isinstance(key, str) and isinstance(value, str)
               for key, value in values.items()):
        raise TypeError('headers must map strings to strings')
    if len(values) > 128:
        raise ValueError('headers may contain at most 128 fields')
    normalized_names = set()
    total_bytes = 0
    for key, value in values.items():
        normalized = key.lower()
        if (
            not key
            or '\r' in key
            or '\n' in key
            or '\r' in value
            or '\n' in value
            or normalized in normalized_names
            or normalized in _FORBIDDEN_REQUEST_HEADERS
        ):
            raise ValueError(
                'headers cannot contain duplicate/managed names or line breaks'
            )
        normalized_names.add(normalized)
        total_bytes += len(key.encode('utf-8')) + len(value.encode('utf-8'))
    if total_bytes > _MAX_STREAM_HEADER_BYTES:
        raise ValueError('headers exceed 64 KiB')
    return values


def _set_default_header(headers, name, value):
    if not any(key.lower() == name.lower() for key in headers):
        headers[name] = value

def _init_lib():
    global _lib, _REQUEST_OPTIONS_NATIVE_AVAILABLE, _STREAM_NATIVE_AVAILABLE
    if _lib is not None:
        return _lib
    try:
        # Configure a local handle completely before publishing it.  Assigning
        # `_lib` first leaves a partially bound object behind when any required
        # symbol is missing, and subsequent calls then fail in unrelated code.
        library = ctypes.CDLL(None)
        library.network_is_connected.restype = ctypes.c_bool
        library.network_is_connected.argtypes = []
        library.network_connection_type.restype = ctypes.c_void_p
        library.network_connection_type.argtypes = []
        library.network_is_expensive.restype = ctypes.c_bool
        library.network_is_expensive.argtypes = []
        library.network_is_constrained.restype = ctypes.c_bool
        library.network_is_constrained.argtypes = []
        library.network_request.restype = ctypes.c_void_p
        library.network_request.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                             ctypes.c_char_p, ctypes.c_char_p,
                                             ctypes.c_double]
        try:
            library.network_request_with_options.restype = ctypes.c_void_p
            library.network_request_with_options.argtypes = [
                ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                ctypes.c_char_p, ctypes.c_double, ctypes.c_bool,
            ]
            _REQUEST_OPTIONS_NATIVE_AVAILABLE = True
        except AttributeError:
            # New Python code can continue to use the original auto-following
            # request ABI on an older host. Manual redirect mode fails
            # explicitly at the call site instead of silently changing HTTP
            # semantics.
            _REQUEST_OPTIONS_NATIVE_AVAILABLE = False
        library.network_download.restype = ctypes.c_bool
        library.network_download.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        try:
            library.network_stream_open_json.restype = ctypes.c_void_p
            library.network_stream_open_json.argtypes = [ctypes.c_char_p]
            library.network_stream_next_json.restype = ctypes.c_void_p
            library.network_stream_next_json.argtypes = [
                ctypes.c_char_p, ctypes.c_int32, ctypes.c_double,
            ]
            library.network_stream_cancel.restype = ctypes.c_bool
            library.network_stream_cancel.argtypes = [ctypes.c_char_p]
            _STREAM_NATIVE_AVAILABLE = True
        except AttributeError:
            # Old host binaries keep buffered requests usable. The public
            # stream() API reports a precise availability error when called.
            _STREAM_NATIVE_AVAILABLE = False
        library.bridge_free_cstring.restype = None
        library.bridge_free_cstring.argtypes = [ctypes.c_void_p]
        _lib = library
        return library
    except Exception as e:
        _lib = False
        _REQUEST_OPTIONS_NATIVE_AVAILABLE = False
        _STREAM_NATIVE_AVAILABLE = False
        print(f"[network] bridge init failed: {e}")
        return None


class Response:
    """HTTP response object."""
    __slots__ = ('status', 'body', 'headers_raw')

    def __init__(self, status, body, headers_raw):
        self.status = status
        self.body = body
        self.headers_raw = headers_raw

    @property
    def ok(self):
        return 200 <= self.status < 300

    @property
    def text(self):
        return self.body

    def json(self):
        return _json.loads(self.body) if self.body else None

    @property
    def headers(self):
        try:
            return _json.loads(self.headers_raw) if self.headers_raw else {}
        except:
            return {}

    def __repr__(self):
        return f'<Response [{self.status}]>'


class StreamError(RuntimeError):
    """Raised when a native HTTP stream cannot continue."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class StreamResponse:
    """Pull-based, bounded native HTTP response stream.

    URLSession pauses transport when Python consumes too slowly. Closing the
    object, ending the MiniApp run, or leaving a context manager cancels the
    native task deterministically.
    """

    __slots__ = (
        '_id', 'status', 'headers', 'url', '_closed', '_read_timeout',
        '_lock', '__weakref__',
    )

    def __init__(self, stream_id, status, headers, url, read_timeout):
        self._id = str(stream_id)
        self.status = int(status)
        self.headers = dict(headers or {})
        self.url = str(url or '')
        self._closed = False
        self._read_timeout = float(read_timeout)
        self._lock = _threading.RLock()
        with _OPEN_STREAMS_LOCK:
            _OPEN_STREAMS.add(self)
        _register_stream_teardown_once()

    @property
    def ok(self):
        return 200 <= self.status < 300

    @property
    def closed(self):
        return self._closed

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __iter__(self):
        return self.iter_bytes()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def iter_bytes(self, chunk_size=64 * 1024, timeout=None):
        """Yield response bytes without buffering the full body."""
        size = int(chunk_size)
        if size < 1 or size > 1024 * 1024:
            raise ValueError('chunk_size must be between 1 byte and 1 MiB')
        wait = self._read_timeout if timeout is None else float(timeout)
        if wait < 0:
            raise ValueError('timeout must be >= 0')
        while True:
            event = self._next(size, wait)
            kind = event.get('kind')
            if kind == 'data':
                encoded = event.get('data')
                try:
                    yield _base64.b64decode(encoded or '', validate=True)
                except Exception as exc:
                    self.close()
                    raise StreamError('Native stream returned invalid binary data.', 'decode_error') from exc
            elif kind == 'end':
                self._mark_closed()
                return
            elif kind == 'timeout':
                raise TimeoutError('Timed out waiting for the next network stream chunk.')
            else:
                self._mark_closed()
                message = str(event.get('error') or 'Network stream failed.')
                code = str(event.get('code') or 'network_stream_failed')
                raise StreamError(message, code)

    def iter_text(self, encoding='utf-8', errors='strict', chunk_size=64 * 1024, timeout=None):
        """Yield correctly decoded text across arbitrary byte boundaries."""
        decoder = _codecs.getincrementaldecoder(encoding)(errors=errors)
        for chunk in self.iter_bytes(chunk_size=chunk_size, timeout=timeout):
            text = decoder.decode(chunk, final=False)
            if text:
                yield text
        tail = decoder.decode(b'', final=True)
        if tail:
            yield tail

    def iter_lines(self, encoding='utf-8', errors='strict', chunk_size=64 * 1024,
                   timeout=None, max_line_chars=_MAX_STREAM_LINE_CHARS):
        """Yield decoded lines, preserving UTF-8 characters split across chunks."""
        limit = int(max_line_chars)
        if limit < 1 or limit > _MAX_STREAM_LINE_CHARS:
            raise ValueError('max_line_chars must be between 1 and 1 MiB')
        pending_parts = []
        pending_length = 0
        for text in self.iter_text(
            encoding=encoding,
            errors=errors,
            chunk_size=chunk_size,
            timeout=timeout,
        ):
            start = 0
            while True:
                newline = text.find('\n', start)
                if newline < 0:
                    tail = text[start:]
                    if tail:
                        pending_length += len(tail)
                        if pending_length > limit:
                            self.close()
                            raise StreamError(
                                'Network stream line exceeds max_line_chars.',
                                'line_too_large',
                            )
                        pending_parts.append(tail)
                    break
                segment = text[start:newline]
                pending_length += len(segment)
                if pending_length > limit:
                    self.close()
                    raise StreamError(
                        'Network stream line exceeds max_line_chars.',
                        'line_too_large',
                    )
                pending_parts.append(segment)
                line = ''.join(pending_parts)
                yield line[:-1] if line.endswith('\r') else line
                pending_parts = []
                pending_length = 0
                start = newline + 1
        if pending_parts:
            pending = ''.join(pending_parts)
            yield pending[:-1] if pending.endswith('\r') else pending

    def iter_sse(self, encoding='utf-8', errors='strict', timeout=None,
                 max_event_chars=_MAX_SSE_EVENT_CHARS):
        """Yield Server-Sent Events as dictionaries.

        Each result contains ``event``, ``data``, ``id`` and ``retry`` when
        present. Comments are ignored and multi-line data fields are joined
        with a newline as required by the SSE wire format.
        """
        event_limit = int(max_event_chars)
        if event_limit < 1 or event_limit > _MAX_SSE_EVENT_CHARS:
            raise ValueError('max_event_chars must be between 1 and 1 MiB')
        event = {}
        data_lines = []
        event_chars = 0
        last_event_id = None
        for line in self.iter_lines(encoding=encoding, errors=errors, timeout=timeout):
            if line == '':
                if data_lines:
                    result = dict(event)
                    result['data'] = '\n'.join(data_lines)
                    if last_event_id is not None:
                        result['id'] = last_event_id
                    yield result
                event = {}
                data_lines = []
                event_chars = 0
                continue
            if line.startswith(':'):
                continue
            field, separator, value = line.partition(':')
            if separator and value.startswith(' '):
                value = value[1:]
            event_chars += len(field) + len(value) + 1
            if event_chars > event_limit:
                self.close()
                raise StreamError(
                    'Server-Sent Event exceeds max_event_chars.',
                    'sse_event_too_large',
                )
            if field == 'data':
                data_lines.append(value)
            elif field == 'event':
                event[field] = value
            elif field == 'id' and '\x00' not in value:
                last_event_id = value
            elif field == 'retry':
                try:
                    retry = int(value)
                    if retry >= 0:
                        event[field] = retry
                except ValueError:
                    pass
        if data_lines:
            result = dict(event)
            result['data'] = '\n'.join(data_lines)
            if last_event_id is not None:
                result['id'] = last_event_id
            yield result

    def read(self, max_bytes=64 * 1024 * 1024, chunk_size=64 * 1024, timeout=None):
        """Read the remainder with an explicit memory ceiling (64 MiB default)."""
        limit = int(max_bytes)
        if limit < 0 or limit > _MAX_BUFFERED_READ_BYTES:
            raise ValueError('max_bytes must be between 0 and 256 MiB')
        output = bytearray()
        for chunk in self.iter_bytes(chunk_size=chunk_size, timeout=timeout):
            if len(output) > limit - len(chunk):
                self.close()
                raise StreamError('Stream response exceeds max_bytes.', 'response_too_large')
            output.extend(chunk)
        return bytes(output)

    def json(self, encoding='utf-8', max_bytes=64 * 1024 * 1024, timeout=None):
        return _json.loads(self.read(max_bytes=max_bytes, timeout=timeout).decode(encoding))

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            stream_id = self._id
        lib = _init_lib()
        if lib and _STREAM_NATIVE_AVAILABLE:
            lib.network_stream_cancel(stream_id.encode('ascii'))
        with _OPEN_STREAMS_LOCK:
            _OPEN_STREAMS.discard(self)

    cancel = close

    def _mark_closed(self):
        with self._lock:
            self._closed = True
        with _OPEN_STREAMS_LOCK:
            _OPEN_STREAMS.discard(self)

    def _next(self, chunk_size, timeout):
        with self._lock:
            if self._closed:
                return {'kind': 'end'}
            stream_id = self._id
        lib = _init_lib()
        if not lib or not _STREAM_NATIVE_AVAILABLE:
            raise StreamError('Native network streaming is unavailable.', 'bridge_unavailable')
        pointer = lib.network_stream_next_json(
            stream_id.encode('ascii'),
            ctypes.c_int32(chunk_size),
            ctypes.c_double(timeout),
        )
        raw = _owned_string(pointer)
        try:
            event = _json.loads(raw or '{}')
        except (TypeError, ValueError) as exc:
            self.close()
            raise StreamError('Native stream returned invalid JSON.', 'decode_error') from exc
        return event if isinstance(event, dict) else {'kind': 'error', 'error': 'decode_error'}


def _owned_string(pointer):
    if not pointer:
        return None
    try:
        return ctypes.string_at(pointer).decode('utf-8')
    finally:
        _lib.bridge_free_cstring(pointer)


def is_connected():
    lib = _init_lib()
    return bool(lib.network_is_connected()) if lib else False

def connection_type():
    """'wifi', 'cellular', 'ethernet', 'none', 'other'."""
    lib = _init_lib()
    r = lib.network_connection_type() if lib else None
    return _owned_string(r) if r else 'none'

def is_expensive():
    """True if on cellular / hotspot."""
    lib = _init_lib()
    return bool(lib.network_is_expensive()) if lib else False

def is_constrained():
    """True if Low Data Mode is enabled."""
    lib = _init_lib()
    return bool(lib.network_is_constrained()) if lib else False

def request(method, url, *, headers=None, body=None, json=None, timeout=30,
            follow_redirects=True):
    """Send an HTTP request. Returns a Response object."""
    from miniapp_security import require_network_url
    require_network_url(url, operation=f"network.{str(method).upper()}")
    lib = _init_lib()
    if not lib:
        return Response(-1, '', '')

    h = _validated_headers(headers)
    if json is not None:
        if body is not None:
            raise ValueError('body and json are mutually exclusive')
        body = _json.dumps(json, ensure_ascii=False)
        _set_default_header(h, 'Content-Type', 'application/json')
    if body is not None and not isinstance(body, str):
        raise TypeError('body must be str or None for buffered requests; use stream() for bytes')
    if body is not None and len(body.encode('utf-8')) > _MAX_STREAM_REQUEST_BODY_BYTES:
        raise ValueError('body exceeds 16 MiB; use upload/background transfer for large payloads')
    if not isinstance(follow_redirects, bool):
        raise TypeError('follow_redirects must be bool')

    arguments = (
        method.upper().encode('utf-8'),
        url.encode('utf-8'),
        _json.dumps(h).encode('utf-8'),
        body.encode('utf-8') if body else None,
        float(timeout),
    )
    if _REQUEST_OPTIONS_NATIVE_AVAILABLE:
        r = lib.network_request_with_options(
            *arguments,
            bool(follow_redirects),
        )
    elif follow_redirects:
        r = lib.network_request(*arguments)
    else:
        raise RuntimeError(
            'manual redirect handling requires an updated PythonIDE host'
        )

    raw = _owned_string(r)
    if raw:
        try:
            d = _json.loads(raw)
            return Response(d.get('status', -1), d.get('body', ''), d.get('headers', ''))
        except (TypeError, ValueError, UnicodeDecodeError):
            pass
    return Response(-1, '', '')

def get(url, **kwargs):
    return request('GET', url, **kwargs)

def post(url, **kwargs):
    return request('POST', url, **kwargs)

def put(url, **kwargs):
    return request('PUT', url, **kwargs)

def delete(url, **kwargs):
    return request('DELETE', url, **kwargs)

def patch(url, **kwargs):
    return request('PATCH', url, **kwargs)


def stream(method, url, *, headers=None, body=None, json=None, timeout=30,
           read_timeout=30, buffer_limit=1024 * 1024):
    """Open a bounded native HTTP response stream.

    This call waits only for response headers. Consume the body with
    ``iter_bytes()``, ``iter_lines()``, ``iter_sse()`` or ``read()``.
    """
    from miniapp_security import require_network_url
    require_network_url(url, operation=f"network.stream.{str(method).upper()}")
    lib = _init_lib()
    if not lib or not _STREAM_NATIVE_AVAILABLE:
        raise StreamError('Native network streaming is unavailable.', 'bridge_unavailable')
    if float(timeout) <= 0 or float(read_timeout) < 0:
        raise ValueError('timeout must be > 0 and read_timeout must be >= 0')
    limit = int(buffer_limit)
    if limit < 64 * 1024 or limit > 4 * 1024 * 1024:
        raise ValueError('buffer_limit must be between 64 KiB and 4 MiB')

    request_headers = _validated_headers(headers)
    if json is not None:
        if body is not None:
            raise ValueError('body and json are mutually exclusive')
        body = _json.dumps(json, ensure_ascii=False, separators=(',', ':'))
        _set_default_header(request_headers, 'Content-Type', 'application/json')

    configuration = {
        'method': str(method).upper(),
        'url': str(url),
        'headers': request_headers,
        'timeout': float(timeout),
        'buffer_limit': limit,
    }
    if isinstance(body, str):
        if len(body.encode('utf-8')) > _MAX_STREAM_REQUEST_BODY_BYTES:
            raise ValueError('body exceeds 16 MiB')
        configuration['body_text'] = body
    elif isinstance(body, (bytes, bytearray, memoryview)):
        raw_body = bytes(body)
        if len(raw_body) > _MAX_STREAM_REQUEST_BODY_BYTES:
            raise ValueError('body exceeds 16 MiB')
        configuration['body_base64'] = _base64.b64encode(raw_body).decode('ascii')
    elif body is not None:
        raise TypeError('body must be str, bytes-like, or None')

    pointer = lib.network_stream_open_json(
        _json.dumps(configuration, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    )
    raw = _owned_string(pointer)
    try:
        envelope = _json.loads(raw or '{}')
    except (TypeError, ValueError) as exc:
        raise StreamError('Native stream returned invalid JSON.', 'decode_error') from exc
    if not isinstance(envelope, dict) or not envelope.get('ok'):
        code = envelope.get('code') if isinstance(envelope, dict) else 'stream_open_failed'
        message = envelope.get('error') if isinstance(envelope, dict) else None
        raise StreamError(message or 'Unable to open network stream.', code)
    result = envelope.get('result') or {}
    return StreamResponse(
        result.get('id'),
        result.get('status', -1),
        result.get('headers') or {},
        result.get('url') or url,
        read_timeout,
    )


def _register_stream_teardown_once():
    global _STREAM_TEARDOWN_REGISTERED
    if _STREAM_TEARDOWN_REGISTERED:
        return
    try:
        from _appui_native import _register_teardown_callback
        _register_teardown_callback(_close_all_streams)
        _STREAM_TEARDOWN_REGISTERED = True
    except Exception:
        pass


def _close_all_streams():
    with _OPEN_STREAMS_LOCK:
        streams = list(_OPEN_STREAMS)
    for response in streams:
        response.close()

def download(url, dest_path, timeout=120):
    """Download a file to dest_path. Returns True on success."""
    from miniapp_security import require_file_path, require_network_url
    require_network_url(url, operation="network.download")
    dest_path = require_file_path(
        dest_path,
        operation="network.download destination",
        write=True,
    )
    lib = _init_lib()
    if not lib: return False
    return bool(lib.network_download(
        url.encode('utf-8'),
        dest_path.encode('utf-8'),
        float(timeout)))
