"""
websocket — Native WebSocket client (URLSessionWebSocketTask).

Usage::

    import websocket

    # Blocking style
    ws = websocket.connect('wss://echo.websocket.org')
    ws.send('Hello')
    msg = ws.receive(timeout=10)
    print(msg)  # {'type': 'text', 'data': 'Hello'}
    ws.close()

    # Callback style (for use with appui)
    ws = websocket.connect('wss://echo.websocket.org')
    ws.on_message = lambda data: print('Got:', data)
    ws.on_close = lambda code: print('Closed:', code)
    ws.send('Hello')
"""

import ctypes
import json
import threading

__all__ = ['connect', 'WebSocket']

_lib = None

def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.ws_connect.restype = ctypes.c_int32
        _lib.ws_connect.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.ws_bind_current_epoch.restype = ctypes.c_bool
        _lib.ws_bind_current_epoch.argtypes = [ctypes.c_int32]
        _lib.ws_send_text.restype = ctypes.c_bool
        _lib.ws_send_text.argtypes = [ctypes.c_int32, ctypes.c_char_p]
        _lib.ws_send_binary.restype = ctypes.c_bool
        _lib.ws_send_binary.argtypes = [ctypes.c_int32, ctypes.c_char_p]
        _lib.ws_receive.restype = ctypes.c_void_p
        _lib.ws_receive.argtypes = [ctypes.c_int32, ctypes.c_double]
        _lib.ws_close.restype = None
        _lib.ws_close.argtypes = [ctypes.c_int32, ctypes.c_int32]
        _lib.ws_state.restype = ctypes.c_void_p
        _lib.ws_state.argtypes = [ctypes.c_int32]
        _lib.ws_set_on_message.restype = None
        _lib.ws_set_on_message.argtypes = [ctypes.c_int32, ctypes.c_char_p]
        _lib.ws_set_on_close.restype = None
        _lib.ws_set_on_close.argtypes = [ctypes.c_int32, ctypes.c_char_p]
        _lib.ws_set_on_error.restype = None
        _lib.ws_set_on_error.argtypes = [ctypes.c_int32, ctypes.c_char_p]
        _lib.ws_set_on_open.restype = None
        _lib.ws_set_on_open.argtypes = [ctypes.c_int32, ctypes.c_char_p]
        _lib.bridge_free_cstring.restype = None
        _lib.bridge_free_cstring.argtypes = [ctypes.c_void_p]
        return _lib
    except Exception as e:
        print(f"[websocket] bridge init failed: {e}")
        return None


class WebSocket:
    """WebSocket connection handle."""

    def __init__(self, conn_id=-1, *, url=None, protocols=None):
        self._id = conn_id
        self._url = str(url or '')
        self._protocols = tuple(protocols or ())
        self._pending_sends = []
        self._lock = threading.RLock()
        self._on_message = None
        self._on_close = None
        self._on_error = None
        self._on_open = None
        self._session_lease = None

    @property
    def state(self):
        """'open', 'connecting', 'closing', 'closed'."""
        lib = _init_lib()
        if not lib or self._id < 0:
            return 'closed'
        r = lib.ws_state(self._id)
        return _owned_string(r) if r else 'closed'

    @property
    def is_open(self):
        return self.state == 'open'

    def send(self, data):
        """Send text or bytes."""
        lib = _init_lib()
        if not lib:
            return False
        with self._lock:
            if self._id < 0:
                self._pending_sends.append(data)
                return True
        if isinstance(data, bytes):
            import base64
            b64 = base64.b64encode(data).decode('ascii')
            return bool(lib.ws_send_binary(self._id, b64.encode('utf-8')))
        return bool(lib.ws_send_text(self._id, str(data).encode('utf-8')))

    def receive(self, timeout=30):
        """Block until a message is received. Returns dict or None on timeout."""
        lib = _init_lib()
        if not lib or self._id < 0:
            return None
        r = lib.ws_receive(self._id, float(timeout))
        raw = _owned_string(r)
        if raw:
            try:
                return json.loads(raw)
            except (TypeError, ValueError, UnicodeDecodeError):
                pass
        return None

    def close(self, code=1000):
        """Close the connection."""
        lib = _init_lib()
        if lib and self._id >= 0:
            lib.ws_close(self._id, int(code))
        with self._lock:
            self._id = -1
            self._pending_sends.clear()
        lease = self._session_lease
        self._session_lease = None
        if lease is not None:
            lease.release()

    def _bind_native_epoch(self):
        lib = _init_lib()
        return bool(lib and lib.ws_bind_current_epoch(self._id))

    def _activate(self):
        lib = _init_lib()
        if not lib:
            return False
        with self._lock:
            if self._id < 0:
                protocols = ','.join(self._protocols)
                conn_id = lib.ws_connect(
                    self._url.encode('utf-8'),
                    protocols.encode('utf-8') if protocols else None,
                )
                if conn_id < 0:
                    return False
                self._id = conn_id
            if not self._bind_native_epoch():
                lib.ws_close(self._id, 1000)
                self._id = -1
                return False
            callbacks = (
                ('_on_message', 'ws_set_on_message', 'message'),
                ('_on_close', 'ws_set_on_close', 'close'),
                ('_on_error', 'ws_set_on_error', 'error'),
                ('_on_open', 'ws_set_on_open', 'open'),
            )
            for attribute, native_name, event_name in callbacks:
                self._install_native_callback(
                    getattr(self, attribute),
                    native_name,
                    event_name,
                )
            pending = list(self._pending_sends)
            self._pending_sends.clear()
        return all(self.send(item) for item in pending)

    def _install_native_callback(self, callback, native_name, event_name):
        lib = _init_lib()
        if not lib or self._id < 0:
            return
        callback_id = ''
        if callback:
            try:
                from _appui_native import _register_callback
                callback_id = _register_callback(
                    callback,
                    key=f'__websocket__:{self._id}:{event_name}',
                )
            except ImportError:
                return
        getattr(lib, native_name)(self._id, callback_id.encode('utf-8'))

    def _set_callback(self, attribute, callback, native_name, event_name):
        setattr(self, attribute, callback)
        self._install_native_callback(callback, native_name, event_name)

    @property
    def on_message(self):
        return self._on_message

    @on_message.setter
    def on_message(self, callback):
        """Set message callback. callback(data: str)."""
        self._set_callback(
            '_on_message', callback, 'ws_set_on_message', 'message'
        )

    @property
    def on_close(self):
        return self._on_close

    @on_close.setter
    def on_close(self, callback):
        self._set_callback(
            '_on_close', callback, 'ws_set_on_close', 'close'
        )

    @property
    def on_error(self):
        return self._on_error

    @on_error.setter
    def on_error(self, callback):
        self._set_callback(
            '_on_error', callback, 'ws_set_on_error', 'error'
        )

    @property
    def on_open(self):
        return self._on_open

    @on_open.setter
    def on_open(self, callback):
        self._set_callback(
            '_on_open', callback, 'ws_set_on_open', 'open'
        )

    def __repr__(self):
        return f'<WebSocket id={self._id} state={self.state}>'

    def __del__(self):
        try:
            self.close()
        except:
            pass


def _owned_string(pointer):
    if not pointer:
        return None
    try:
        return ctypes.string_at(pointer).decode('utf-8')
    finally:
        _lib.bridge_free_cstring(pointer)


def connect(url, protocols=None):
    """Connect to a WebSocket server. Returns a WebSocket handle.

    Args:
        url: WebSocket URL (ws:// or wss://)
        protocols: optional list of sub-protocol strings
    """
    from miniapp_security import require_network_url
    require_network_url(url, operation="websocket.connect")
    lib = _init_lib()
    if not lib:
        raise ConnectionError("WebSocket bridge unavailable")
    socket = WebSocket(url=url, protocols=protocols)
    registered = False
    try:
        from _appui_native import _register_session_resource
        socket._session_lease = _register_session_resource(
            'websocket',
            socket.close,
            label=str(url),
            activate=socket._activate,
        )
        registered = socket._session_lease is not None
    except ImportError:
        pass
    if not registered and not socket._activate():
        raise ConnectionError(f"Failed to connect to {url}")
    return socket
