"""database — MiniApp-scoped native SQLite storage.

Use ``database.collection()`` for common MiniApp data such as history,
favorites, settings, caches, and source lists. Use ``database.open()`` when a
MiniApp needs explicit SQL tables, indexes, migrations, and transactions.

Inside PythonIDE this module talks to the Swift SQLite bridge. The sqlite3
fallback is loaded only when the native bridge is unavailable, which keeps local
pytest runs usable without making iOS MiniApps depend on CPython's _sqlite3.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import base64
import json
import os
import re
import threading
import time
import uuid
import weakref

__all__ = [
    "DatabaseError",
    "Database",
    "Collection",
    "open",
    "connect",
    "default_database",
    "collection",
    "database_path",
    "close_default_database",
    "close_all",
]

_DEFAULT_DB = None
_DEFAULT_LOCK = threading.RLock()
_OPEN_DATABASES = weakref.WeakSet()
_OPEN_DATABASES_LOCK = threading.RLock()
_APPUI_TEARDOWN_REGISTERED = False
_NATIVE_BRIDGE = None
_NATIVE_BRIDGE_LOCK = threading.RLock()
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._ -]+$")
_ORDER_BY = {
    "updated_at desc": "updated_at DESC",
    "updated_at asc": "updated_at ASC",
    "created_at desc": "created_at DESC",
    "created_at asc": "created_at ASC",
    "key desc": "key DESC",
    "key asc": "key ASC",
}
_NATIVE_BLOB_KEY = "__pythonide_sqlite_blob_v1__"
_MAX_NATIVE_BLOB_BYTES = 16 * 1024 * 1024
_MAX_NATIVE_EXECUTEMANY_ROWS = 256
_MAX_NATIVE_EXECUTEMANY_BYTES = 24 * 1024 * 1024


def _encode_native_value(value):
    """Encode Python-only SQLite values for the JSON native bridge.

    JSON has no binary scalar.  A versioned, single-key envelope keeps BLOBs
    unambiguous while leaving every existing JSON-compatible parameter exactly
    as it was.  The native bridge enforces the same decoded-size ceiling.
    """
    if isinstance(value, memoryview):
        value = value.tobytes()
    elif isinstance(value, bytearray):
        value = bytes(value)
    if isinstance(value, bytes):
        if len(value) > _MAX_NATIVE_BLOB_BYTES:
            raise DatabaseError(
                "SQLite BLOB exceeds the 16 MiB native bridge limit.",
                code="blob_too_large",
            )
        return {_NATIVE_BLOB_KEY: base64.b64encode(value).decode("ascii")}
    return value


def _decode_native_value(value):
    if isinstance(value, dict):
        if set(value) == {_NATIVE_BLOB_KEY}:
            encoded = value.get(_NATIVE_BLOB_KEY)
            if not isinstance(encoded, str):
                raise DatabaseError(
                    "Native database bridge returned an invalid BLOB envelope.",
                    code="decode_error",
                )
            try:
                return base64.b64decode(encoded.encode("ascii"), validate=True)
            except Exception as exc:
                raise DatabaseError(
                    "Native database bridge returned invalid BLOB data.",
                    code="decode_error",
                ) from exc
        return {key: _decode_native_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_native_value(item) for item in value]
    return value


class DatabaseError(RuntimeError):
    """Raised when the native database bridge or SQLite backend fails."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _active_app_id():
    try:
        import miniapp_execution_context as _miniapp_execution_context

        is_managed = (
            _miniapp_execution_context.get("PYTHONIDE_MINIAPP_ACTIVE", "") == "1"
        )
        raw_app_id = _miniapp_execution_context.get("PYTHONIDE_MINIAPP_ID", "")
    except Exception:
        is_managed = os.environ.get("PYTHONIDE_MINIAPP_ACTIVE", "") == "1"
        raw_app_id = os.environ.get("PYTHONIDE_MINIAPP_ID", "")
    if not is_managed:
        return None
    try:
        return str(uuid.UUID(str(raw_app_id).strip())).lower()
    except (ValueError, AttributeError, TypeError) as exc:
        raise DatabaseError(
            "Managed MiniApp database identity is unavailable.",
            code="invalid_execution_context",
        ) from exc


def _is_managed_miniapp():
    try:
        import miniapp_execution_context as _miniapp_execution_context

        return _miniapp_execution_context.get("PYTHONIDE_MINIAPP_ACTIVE", "") == "1"
    except Exception:
        return os.environ.get("PYTHONIDE_MINIAPP_ACTIVE", "") == "1"


def _managed_database_root(app_id):
    """Resolve the native database sibling of the host-issued Files root."""
    try:
        import miniapp_execution_context as _miniapp_execution_context

        raw_files_root = _miniapp_execution_context.get(
            "PYTHONIDE_MINIAPP_DATA_DIR",
            "",
        )
    except Exception:
        return None
    if not raw_files_root:
        return None
    try:
        files_root = os.path.realpath(os.path.abspath(raw_files_root))
    except (OSError, TypeError, ValueError):
        return None

    namespace_root = os.path.dirname(files_root)
    miniapp_data_root = os.path.dirname(namespace_root)
    if (
        os.path.basename(files_root) != "Files"
        or os.path.basename(namespace_root).lower() != app_id
        or os.path.basename(miniapp_data_root) != "MiniAppData"
    ):
        return None
    return os.path.join(namespace_root, "Databases")


def _platform_home():
    """Return the process home without the declared-MiniApp virtual-home shim."""
    try:
        import miniapp_execution_context as _miniapp_execution_context

        expanduser = _miniapp_execution_context._ORIGINAL_EXPANDUSER
    except Exception:
        expanduser = getattr(
            os.path,
            "_pythonide_original_expanduser_v1",
            os.path.expanduser,
        )
    return os.path.abspath(expanduser("~"))


def _data_root():
    app_id = _active_app_id()
    # The override is a host/test facility. A managed MiniApp always uses its
    # native-owned namespace so user code cannot redirect directory creation
    # before the Swift bridge authorizes the final database URL.
    override = (
        os.environ.get("PYTHONIDE_DATABASE_DIR")
        if app_id is None
        else None
    )
    if override:
        root = os.path.abspath(os.path.expanduser(override))
    else:
        if app_id is not None:
            root = _managed_database_root(app_id)
            if root is not None:
                return root
        documents = os.path.join(_platform_home(), "Documents")
        root = os.path.join(
            documents,
            "MiniAppData",
            app_id or "default",
            "Databases",
        )
    return root


def _safe_database_name(name):
    raw = str(name or "app.db").strip() or "app.db"
    if os.path.isabs(raw) or os.sep in raw or (os.altsep and os.altsep in raw):
        raise ValueError("database name must be a file name, not a path")
    if raw in (".", "..") or not _SAFE_FILENAME_RE.match(raw):
        raise ValueError("database name contains unsupported characters")
    if not raw.endswith((".db", ".sqlite", ".sqlite3")):
        raw += ".db"
    return raw


def database_path(name="app.db"):
    """Return the MiniApp-scoped absolute path for a database file."""
    return os.path.join(_data_root(), _safe_database_name(name))


def _register_appui_teardown_once():
    global _APPUI_TEARDOWN_REGISTERED
    if _APPUI_TEARDOWN_REGISTERED:
        return
    try:
        from _appui_native import _register_teardown_callback

        _register_teardown_callback(close_all)
        _APPUI_TEARDOWN_REGISTERED = True
    except Exception:
        pass


class _NativeBridge:
    def __init__(self):
        try:
            lib = ctypes.CDLL(None)
            lib.database_invoke_json.restype = ctypes.c_void_p
            lib.database_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.database_free_string.restype = None
            lib.database_free_string.argtypes = [ctypes.c_void_p]
        except Exception as exc:
            self.available = False
            self.error = exc
            self.lib = None
            return
        self.available = True
        self.error = None
        self.lib = lib

    def invoke(self, command, payload=None):
        if not self.available or not self.lib:
            raise DatabaseError("Native database bridge is unavailable.", code="bridge_unavailable")
        payload_bytes = json.dumps(
            payload or {},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        ptr = self.lib.database_invoke_json(command.encode("utf-8"), payload_bytes)
        if not ptr:
            raise DatabaseError("Native database bridge returned no response.", code="empty_response")
        try:
            text = ctypes.string_at(ptr).decode("utf-8")
        finally:
            self.lib.database_free_string(ptr)
        try:
            response = json.loads(text)
        except Exception as exc:
            raise DatabaseError("Native database bridge returned invalid JSON.", code="decode_error") from exc
        if response.get("ok"):
            return response.get("result")
        raise DatabaseError(
            response.get("error") or "Database operation failed.",
            code=response.get("code"),
        )


def _native_bridge():
    global _NATIVE_BRIDGE
    with _NATIVE_BRIDGE_LOCK:
        if _NATIVE_BRIDGE is None:
            _NATIVE_BRIDGE = _NativeBridge()
        return _NATIVE_BRIDGE


class _NativeConnection:
    def __init__(self, path, *, timeout=5.0, pragmas=True):
        self.bridge = _native_bridge()
        result = self.bridge.invoke(
            "open",
            {"path": path, "timeout": float(timeout), "pragmas": bool(pragmas)},
        )
        self.handle = result.get("handle")
        self.path = result.get("path") or path
        if self.handle is None:
            raise DatabaseError("Native database bridge did not return a handle.", code="invalid_response")

    def execute(self, sql, params=None):
        result = self.bridge.invoke(
            "execute",
            {
                "handle": self.handle,
                "sql": str(sql),
                "params": [_encode_native_value(value) for value in (params or [])],
            },
        )
        return int((result or {}).get("rowcount") or 0)

    def executemany(self, sql, seq_of_params):
        sql = str(sql)
        affected = 0
        batch = []
        batch_bytes = 0

        def flush():
            nonlocal affected, batch, batch_bytes
            if not batch:
                return
            result = self.bridge.invoke(
                "executemany",
                {"handle": self.handle, "sql": sql, "params_list": batch},
            )
            affected += int((result or {}).get("rowcount") or 0)
            batch = []
            batch_bytes = 0

        for item in seq_of_params or []:
            encoded = [_encode_native_value(value) for value in (item or [])]
            encoded_bytes = len(json.dumps(
                encoded,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8"))
            if encoded_bytes > _MAX_NATIVE_EXECUTEMANY_BYTES:
                raise DatabaseError(
                    "One executemany parameter set exceeds the native bridge budget.",
                    code="batch_too_large",
                )
            if batch and (
                len(batch) >= _MAX_NATIVE_EXECUTEMANY_ROWS
                or batch_bytes > _MAX_NATIVE_EXECUTEMANY_BYTES - encoded_bytes
            ):
                flush()
            batch.append(encoded)
            batch_bytes += encoded_bytes
        flush()
        return affected

    def executescript(self, script):
        self.bridge.invoke(
            "executescript",
            {"handle": self.handle, "script": str(script)},
        )

    def query(self, sql, params=None):
        result = self.bridge.invoke(
            "query",
            {
                "handle": self.handle,
                "sql": str(sql),
                "params": [_encode_native_value(value) for value in (params or [])],
            },
        )
        rows = (result or {}).get("rows") or []
        return [
            {
                key: _decode_native_value(value)
                for key, value in row.items()
            }
            for row in rows
            if isinstance(row, dict)
        ]

    def close(self):
        if self.handle is None:
            return
        handle = self.handle
        self.handle = None
        try:
            self.bridge.invoke("close", {"handle": handle})
        except Exception:
            pass


class _SQLiteFallbackConnection:
    def __init__(self, path, *, timeout=5.0, pragmas=True):
        import sqlite3

        self.sqlite3 = sqlite3
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.conn = sqlite3.connect(
            path,
            timeout=float(timeout),
            isolation_level=None,
            check_same_thread=False,
        )
        self.conn.row_factory = sqlite3.Row
        if pragmas:
            self.execute("PRAGMA foreign_keys = ON")
            self.execute("PRAGMA busy_timeout = 5000")
            try:
                self.execute("PRAGMA journal_mode = WAL")
            except sqlite3.DatabaseError:
                pass

    def execute(self, sql, params=None):
        cursor = self.conn.execute(str(sql), params or [])
        try:
            return int(cursor.rowcount)
        finally:
            cursor.close()

    def executemany(self, sql, seq_of_params):
        cursor = self.conn.executemany(str(sql), seq_of_params)
        try:
            return int(cursor.rowcount)
        finally:
            cursor.close()

    def executescript(self, script):
        self.conn.executescript(str(script))

    def query(self, sql, params=None):
        cursor = self.conn.execute(str(sql), params or [])
        try:
            return [dict(row) for row in cursor.fetchall()]
        finally:
            cursor.close()

    def close(self):
        self.conn.close()


class Database:
    """Thread-safe SQLite connection wrapper for MiniApps."""

    def __init__(self, name="app.db", *, timeout=5.0, pragmas=True):
        self.path = database_path(name)
        self._lock = threading.RLock()
        self._transaction_depth = 0
        self._closed = False
        bridge = _native_bridge()
        is_managed = _is_managed_miniapp()
        force_fallback = (
            not is_managed
            and os.environ.get("PYTHONIDE_DATABASE_FORCE_SQLITE_FALLBACK") == "1"
        )
        if bridge.available and not force_fallback:
            self._backend = _NativeConnection(self.path, timeout=timeout, pragmas=pragmas)
        elif is_managed:
            raise DatabaseError(
                "Managed MiniApps require the native database runtime.",
                code="bridge_unavailable",
            )
        else:
            self._backend = _SQLiteFallbackConnection(self.path, timeout=timeout, pragmas=pragmas)
        with _OPEN_DATABASES_LOCK:
            _OPEN_DATABASES.add(self)
        _register_appui_teardown_once()

    def __enter__(self):
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __del__(self):
        # Native session teardown remains authoritative. This best-effort path
        # releases ordinary short-lived connections promptly when user code
        # drops its last reference outside an AppUI teardown cycle.
        try:
            self.close()
        except Exception:
            pass

    def _ensure_open(self):
        if self._closed:
            raise DatabaseError("database connection is closed", code="closed")

    @property
    def user_version(self):
        row = self.query_one("PRAGMA user_version")
        if not row:
            return 0
        return int(next(iter(row.values())))

    @user_version.setter
    def user_version(self, value):
        self.execute("PRAGMA user_version = %d" % int(value))

    def execute(self, sql, params=None):
        """Execute one SQL statement and return its affected row count."""
        with self._lock:
            self._ensure_open()
            return self._backend.execute(sql, params or [])

    def executemany(self, sql, seq_of_params):
        """Execute one SQL statement for multiple parameter sets."""
        with self._lock:
            self._ensure_open()
            return self._backend.executemany(sql, seq_of_params or [])

    def executescript(self, script):
        with self._lock:
            self._ensure_open()
            self._backend.executescript(script)
            return self

    def query(self, sql, params=None):
        """Run a SELECT statement and return ``list[dict]`` rows."""
        with self._lock:
            self._ensure_open()
            return self._backend.query(sql, params or [])

    def query_one(self, sql, params=None, default=None):
        rows = self.query(sql, params)
        return rows[0] if rows else default

    def scalar(self, sql, params=None, default=None):
        row = self.query_one(sql, params)
        if not row:
            return default
        return next(iter(row.values()))

    @contextmanager
    def transaction(self):
        """Run statements atomically. Nested transactions share the outer one."""
        with self._lock:
            self._ensure_open()
            outer = self._transaction_depth == 0
            if outer:
                self.execute("BEGIN")
            self._transaction_depth += 1
            try:
                yield self
            except Exception:
                self._transaction_depth -= 1
                if outer:
                    self.execute("ROLLBACK")
                raise
            else:
                self._transaction_depth -= 1
                if outer:
                    self.execute("COMMIT")

    def collection(self, name):
        return Collection(self, name)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._backend.close()
        with _OPEN_DATABASES_LOCK:
            try:
                _OPEN_DATABASES.discard(self)
            except Exception:
                pass


class Collection:
    """JSON document collection backed by SQLite.

    This is the recommended API for most MiniApps. It gives stable upsert,
    delete, ordering, limits, and transactions without making users write SQL.
    """

    def __init__(self, db, name):
        self.db = db
        self.name = str(name or "").strip()
        if not self.name:
            raise ValueError("collection name cannot be empty")
        self._ensure_table()

    def _ensure_table(self):
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS appui_collections (
                collection TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (collection, key)
            )
            """
        )
        self.db.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_appui_collections_updated
            ON appui_collections(collection, updated_at DESC)
            """
        )

    def upsert(self, key, value):
        now = time.time()
        payload = json.dumps(value, ensure_ascii=False)
        self.db.execute(
            """
            INSERT INTO appui_collections(collection, key, value, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(collection, key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            [self.name, str(key), payload, now, now],
        )
        return value

    def get(self, key, default=None):
        row = self.db.query_one(
            "SELECT value FROM appui_collections WHERE collection = ? AND key = ?",
            [self.name, str(key)],
        )
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    def delete(self, key):
        return self.db.execute(
            "DELETE FROM appui_collections WHERE collection = ? AND key = ?",
            [self.name, str(key)],
        )

    def clear(self):
        return self.db.execute(
            "DELETE FROM appui_collections WHERE collection = ?",
            [self.name],
        )

    def count(self):
        return int(
            self.db.scalar(
                "SELECT COUNT(*) FROM appui_collections WHERE collection = ?",
                [self.name],
                default=0,
            )
        )

    def items(self, order_by="updated_at desc", limit=None, offset=0):
        order_sql = _ORDER_BY.get(str(order_by or "").lower())
        if not order_sql:
            raise ValueError("unsupported order_by value")
        sql = (
            "SELECT key, value, created_at, updated_at "
            "FROM appui_collections WHERE collection = ? "
            "ORDER BY " + order_sql
        )
        params = [self.name]
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend([int(limit), int(offset or 0)])
        rows = self.db.query(sql, params)
        result = []
        for row in rows:
            try:
                value = json.loads(row["value"])
            except Exception:
                value = None
            result.append(
                {
                    "key": row["key"],
                    "value": value,
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            )
        return result

    def list(self, order_by="updated_at desc", limit=None, offset=0):
        return [row["value"] for row in self.items(order_by=order_by, limit=limit, offset=offset)]

    def migrate_from_storage(self, storage_key, *, key_field="id", remove=False):
        import storage

        data = storage.get_json(storage_key, None)
        if data is None:
            return 0
        count = 0
        if isinstance(data, list):
            for index, item in enumerate(data):
                if isinstance(item, dict) and key_field in item:
                    key = item[key_field]
                else:
                    key = index
                self.upsert(key, item)
                count += 1
        elif isinstance(data, dict):
            for key, value in data.items():
                self.upsert(key, value)
                count += 1
        else:
            self.upsert(storage_key, data)
            count = 1
        if remove:
            storage.remove(storage_key)
        return count


def open(name="app.db", **kwargs):
    return Database(name, **kwargs)


connect = open


def default_database():
    global _DEFAULT_DB
    with _DEFAULT_LOCK:
        if _DEFAULT_DB is None or getattr(_DEFAULT_DB, "_closed", False):
            _DEFAULT_DB = Database()
        return _DEFAULT_DB


def collection(name):
    return default_database().collection(name)


def close_default_database():
    global _DEFAULT_DB
    with _DEFAULT_LOCK:
        db = _DEFAULT_DB
        _DEFAULT_DB = None
    if db is not None:
        db.close()


def close_all():
    close_default_database()
    with _OPEN_DATABASES_LOCK:
        databases = list(_OPEN_DATABASES)
    for db in databases:
        db.close()
    bridge = _native_bridge()
    if bridge.available:
        try:
            bridge.invoke("close_all", {})
        except Exception:
            pass
