"""Owner-isolated persistent key-value storage.

``storage`` always addresses the current file or MiniApp's private namespace.
Different owners may freely use the same logical key. ``storage.shared`` is an
explicit app-wide namespace for data that is intentionally shared.

MiniApps must declare both ``storage`` (to import this module) and
``shared_storage`` (to use the shared namespace). The native bridge resolves
physical keys and validates a per-run token, so changing environment variables
or calling the legacy C ABI cannot cross into another owner's data.

Usage::

    import storage

    storage.set_int('age', 18)              # private to this file/MiniApp
    storage.shared.set('theme', 'dark')     # deliberately shared
    print(storage.shared.get('theme'))
"""

import ctypes
import json
import os
import threading
import uuid

__all__ = [
    'get', 'set', 'get_int', 'set_int',
    'get_float', 'set_float', 'get_bool', 'set_bool',
    'get_json', 'set_json',
    'remove', 'has_key', 'all_keys', 'shared',
]

_lib = None
_MINIAPP_STORAGE_PREFIX = 'pythonide.miniapp.'
_GLOBAL_STORAGE_PREFIX = 'pythonide.storage.global.'
_SHARED_STORAGE_PREFIX = 'pythonide.storage.shared.'
_MINIAPP_ID_ENV = 'PYTHONIDE_MINIAPP_ID'
_MINIAPP_ACTIVE_ENV = 'PYTHONIDE_MINIAPP_ACTIVE'
_MINIAPP_DIR_ENV = 'PYTHONIDE_MINIAPP_DIR'
_MAXIMUM_LOGICAL_KEY_BYTES = 900
_MINIMUM_INT64 = -(1 << 63)
_MAXIMUM_INT64 = (1 << 63) - 1
_V2_UNAVAILABLE = object()
_MISSING = object()
_THREAD_OWNER_ATTRIBUTE = '_pythonide_storage_owner_v2'
_CHECKED_MUTATIONS = (
    ('storage_set_string_checked', [ctypes.c_char_p, ctypes.c_char_p]),
    ('storage_set_int_checked', [ctypes.c_char_p, ctypes.c_int64]),
    ('storage_set_double_checked', [ctypes.c_char_p, ctypes.c_double]),
    ('storage_set_bool_checked', [ctypes.c_char_p, ctypes.c_bool]),
    ('storage_set_json_checked', [ctypes.c_char_p, ctypes.c_char_p]),
    ('storage_remove_checked', [ctypes.c_char_p]),
    ('storage_remove_keys_checked', [ctypes.c_char_p]),
)


def _configure_function(lib, name, restype, argtypes):
    function = getattr(lib, name, None)
    if function is None:
        return None
    function.restype = restype
    function.argtypes = argtypes
    return function


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        lib = ctypes.CDLL(None)
        _configure_function(lib, 'storage_context_json', ctypes.c_void_p, [])
        _configure_function(
            lib,
            'python_storage_context_bind_current_thread',
            ctypes.c_bool,
            [ctypes.c_char_p],
        )
        _configure_function(
            lib,
            'python_storage_context_clear_current_thread',
            None,
            [],
        )
        _configure_function(
            lib, 'storage_v2_request', ctypes.c_void_p, [ctypes.c_char_p]
        )
        _configure_function(
            lib, 'storage_set_string', None, [ctypes.c_char_p, ctypes.c_char_p]
        )
        _configure_function(lib, 'storage_get_string', ctypes.c_void_p, [ctypes.c_char_p])
        _configure_function(lib, 'storage_set_int', None, [ctypes.c_char_p, ctypes.c_int64])
        _configure_function(lib, 'storage_get_int', ctypes.c_int64, [ctypes.c_char_p])
        _configure_function(lib, 'storage_set_double', None, [ctypes.c_char_p, ctypes.c_double])
        _configure_function(lib, 'storage_get_double', ctypes.c_double, [ctypes.c_char_p])
        _configure_function(lib, 'storage_set_bool', None, [ctypes.c_char_p, ctypes.c_bool])
        _configure_function(lib, 'storage_get_bool', ctypes.c_bool, [ctypes.c_char_p])
        _configure_function(
            lib, 'storage_set_json', None, [ctypes.c_char_p, ctypes.c_char_p]
        )
        _configure_function(lib, 'storage_get_json', ctypes.c_void_p, [ctypes.c_char_p])
        _configure_function(lib, 'storage_remove', None, [ctypes.c_char_p])
        _configure_function(lib, 'storage_has_key', ctypes.c_bool, [ctypes.c_char_p])
        _configure_function(lib, 'storage_all_keys', ctypes.c_void_p, [ctypes.c_char_p])
        for name, argument_types in _CHECKED_MUTATIONS:
            _configure_function(lib, name, ctypes.c_bool, argument_types)
        _configure_function(lib, 'storage_take_last_error', ctypes.c_void_p, [])
        _configure_function(lib, 'bridge_free_cstring', None, [ctypes.c_void_p])
        _lib = lib
        return _lib
    except Exception as error:
        print(f'[storage] bridge init failed: {error}')
        return None


def _require_lib():
    lib = _init_lib()
    if lib is None:
        raise RuntimeError('原生存储服务暂时不可用')
    return lib


def _decode_owned_c_string(lib, pointer):
    if pointer is None:
        return None
    if isinstance(pointer, (bytes, bytearray)):
        return bytes(pointer).decode('utf-8')
    try:
        return ctypes.string_at(pointer).decode('utf-8')
    finally:
        free_string = getattr(lib, 'bridge_free_cstring', None)
        if free_string is not None:
            free_string(pointer)


def _native_context(lib=None):
    lib = lib or _init_lib()
    context_function = getattr(lib, 'storage_context_json', None) if lib else None
    if context_function is None:
        return None
    raw = _decode_owned_c_string(lib, context_function())
    if not raw:
        return None
    try:
        response = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if response.get('success') and response.get('token'):
        return response
    return None


def _owner_token(owner):
    if isinstance(owner, dict) and owner.get('version') == 2:
        return owner.get('token')
    return None


def _inherited_thread_owner():
    owner = getattr(threading.current_thread(), _THREAD_OWNER_ATTRIBUTE, None)
    if _owner_token(owner):
        return owner
    return None


def _bind_native_thread_owner(owner):
    """Bind an inherited v2 run token to this native Python worker thread."""
    token = _owner_token(owner)
    lib = _init_lib()
    binder = (
        getattr(lib, 'python_storage_context_bind_current_thread', None)
        if lib else None
    )
    if not token or binder is None:
        return False
    return bool(binder(token.encode('utf-8')))


def _clear_native_thread_owner():
    lib = _init_lib()
    clear = (
        getattr(lib, 'python_storage_context_clear_current_thread', None)
        if lib else None
    )
    if clear is not None:
        clear()


def _require_shared_capability():
    if os.environ.get(_MINIAPP_ACTIVE_ENV, '') != '1':
        return
    try:
        import miniapp_security
        miniapp_security.require(
            'shared_storage',
            operation='use storage.shared',
        )
    except ImportError:
        # The native context remains authoritative on older Python bundles.
        pass


def _v2_request(scope, operation, key='', kind=None, value=_MISSING, owner=None):
    lib = _init_lib()
    request_function = getattr(lib, 'storage_v2_request', None) if lib else None
    if request_function is None:
        return _V2_UNAVAILABLE

    token = _owner_token(owner)
    if token is None and owner is None:
        context = _native_context(lib)
        inherited_owner = _inherited_thread_owner()
        token = context.get('token') if context else _owner_token(inherited_owner)
    if not token:
        # The v2 symbol is present, so falling back to the physical-key ABI
        # would turn an unbound worker/helper thread into old global storage.
        # New runtimes must either inherit an immutable run token or fail shut.
        raise RuntimeError(
            '当前执行上下文未绑定有效的存储身份；'
            '如果这是子线程，请确保它在本次脚本运行期间创建'
        )
    if scope == 'shared':
        _require_shared_capability()

    request = {
        'token': token,
        'scope': scope,
        'operation': operation,
        'key': key,
    }
    if kind is not None:
        request['kind'] = kind
    if value is not _MISSING:
        request['value'] = value
    encoded = json.dumps(
        request,
        ensure_ascii=False,
        allow_nan=False,
        separators=(',', ':'),
    ).encode('utf-8')
    raw = _decode_owned_c_string(lib, request_function(encoded))
    if not raw:
        raise RuntimeError('原生存储服务没有返回结果')
    try:
        response = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise RuntimeError('原生存储服务返回了无效结果') from error
    if not response.get('success'):
        message = response.get('error') or '存储操作失败'
        if response.get('error_code') in {'storage_denied', 'shared_storage_denied'}:
            raise PermissionError(message)
        raise RuntimeError(message)
    return response


# ---------------------------------------------------------------------------
# Legacy namespace compatibility
# ---------------------------------------------------------------------------

def _miniapp_dir_name(path):
    """Return the stable MiniApps/<dir> component for a path, if present."""
    try:
        normalized = os.path.realpath(path or '')
    except Exception:
        return None
    parts = [part for part in normalized.split(os.sep) if part]
    for index, part in enumerate(parts[:-1]):
        if part == 'MiniApps':
            candidate = parts[index + 1].strip()
            if candidate and not candidate.startswith('.'):
                return candidate
    return None


def _normalized_miniapp_id(value):
    normalized = str(value or '').strip().lower()
    if len(normalized) != 36:
        return None
    try:
        parsed = str(uuid.UUID(normalized))
    except (ValueError, AttributeError, TypeError):
        return None
    return normalized if parsed == normalized else None


def _active_namespace_prefixes():
    """Legacy physical namespaces, retained for old native bridge versions."""
    cwd = ''
    app_dir = None
    try:
        cwd = os.getcwd()
        app_dir = _miniapp_dir_name(cwd)
    except Exception:
        pass
    prefixes = []
    app_id = _normalized_miniapp_id(os.environ.get(_MINIAPP_ID_ENV, ''))
    is_native_miniapp = os.environ.get(_MINIAPP_ACTIVE_ENV, '') == '1'
    if is_native_miniapp and app_id:
        prefixes.append(_MINIAPP_STORAGE_PREFIX + app_id + '.')

    if is_native_miniapp:
        declared_dir = _miniapp_dir_name(os.environ.get(_MINIAPP_DIR_ENV, ''))
        app_dir = declared_dir or app_dir
    elif not app_dir and not cwd:
        app_dir = _miniapp_dir_name(os.environ.get('PY_WORKSPACE', ''))
    if app_dir:
        prefixes.append(_MINIAPP_STORAGE_PREFIX + app_dir + '.')
    return list(dict.fromkeys(prefixes))


def _active_namespace_prefix():
    prefixes = _active_namespace_prefixes()
    return prefixes[0] if prefixes else ''


def _raw_key(key):
    return str(key)


def _validated_key(key):
    raw = _raw_key(key)
    if (
        not raw.strip()
        or len(raw.encode('utf-8')) > _MAXIMUM_LOGICAL_KEY_BYTES
        or any(ord(character) < 32 or ord(character) == 127 for character in raw)
    ):
        raise ValueError(
            '存储名称不能为空、不能包含控制字符，且 UTF-8 编码后不能超过 '
            + str(_MAXIMUM_LOGICAL_KEY_BYTES)
            + ' 字节'
        )
    return raw


def _storage_key(key):
    raw = _validated_key(key)
    prefixes = _active_namespace_prefixes()
    if prefixes and not any(raw.startswith(prefix) for prefix in prefixes):
        return prefixes[0] + raw
    if prefixes:
        return raw
    return raw if raw.startswith(_GLOBAL_STORAGE_PREFIX) else _GLOBAL_STORAGE_PREFIX + raw


def _candidate_keys(key):
    raw = _validated_key(key)
    prefixes = _active_namespace_prefixes()
    if any(raw.startswith(prefix) for prefix in prefixes):
        return [raw]
    if prefixes:
        return [prefix + raw for prefix in prefixes]
    return [raw if raw.startswith(_GLOBAL_STORAGE_PREFIX) else _GLOBAL_STORAGE_PREFIX + raw]


def _shared_candidate_keys(key):
    raw = _validated_key(key)
    if raw.startswith(_SHARED_STORAGE_PREFIX):
        logical = raw[len(_SHARED_STORAGE_PREFIX):]
    elif raw.startswith(_GLOBAL_STORAGE_PREFIX):
        logical = raw[len(_GLOBAL_STORAGE_PREFIX):]
    else:
        logical = raw
    return [_SHARED_STORAGE_PREFIX + logical, _GLOBAL_STORAGE_PREFIX + logical]


def _legacy_candidate_keys(scope, key):
    return _shared_candidate_keys(key) if scope == 'shared' else _candidate_keys(key)


def _legacy_storage_key(scope, key):
    return _shared_candidate_keys(key)[0] if scope == 'shared' else _storage_key(key)


def _has_physical_key(lib, key):
    return bool(lib.storage_has_key(key.encode('utf-8')))


def _existing_physical_key(lib, scope, key):
    candidates = _legacy_candidate_keys(scope, key)
    return next((item for item in candidates if _has_physical_key(lib, item)), candidates[0])


def _last_mutation_error(lib):
    take_error = getattr(lib, 'storage_take_last_error', None)
    if take_error is None:
        return '数据保存失败，原数据已保留'
    result = _decode_owned_c_string(lib, take_error())
    return result or '数据保存失败，原数据已保留'


def _mutate(lib, checked_name, legacy_name, *arguments):
    checked = getattr(lib, checked_name, None)
    if checked is None:
        getattr(lib, legacy_name)(*arguments)
        return
    if not checked(*arguments):
        raise RuntimeError(_last_mutation_error(lib))


def _legacy_remove(scope, key, owner=None):
    lib = _require_lib()
    if owner is not None and not isinstance(owner, dict):
        raw = _validated_key(key)
        prefixes = tuple(owner or ()) or (_GLOBAL_STORAGE_PREFIX,)
        candidates = [raw] if any(raw.startswith(prefix) for prefix in prefixes) else [
            prefix + raw for prefix in prefixes
        ]
    else:
        candidates = _legacy_candidate_keys(scope, key)
    remove_keys = getattr(lib, 'storage_remove_keys_checked', None)
    if remove_keys is not None:
        payload = json.dumps(candidates, ensure_ascii=False).encode('utf-8')
        if not remove_keys(payload):
            raise RuntimeError(_last_mutation_error(lib))
        return
    for candidate in candidates:
        _mutate(
            lib,
            'storage_remove_checked',
            'storage_remove',
            candidate.encode('utf-8'),
        )


# ---------------------------------------------------------------------------
# Scope implementation
# ---------------------------------------------------------------------------

def _get_value(scope, key, default, kind, legacy_getter, convert=lambda value: value, owner=None):
    logical_key = _validated_key(key)
    response = _v2_request(scope, 'get', logical_key, kind=kind, owner=owner)
    if response is not _V2_UNAVAILABLE:
        if not response.get('found'):
            return default
        try:
            return convert(response.get('value'))
        except (TypeError, ValueError):
            return default

    if scope == 'shared':
        _require_shared_capability()

    lib = _init_lib()
    if not lib:
        return default
    physical_key = _existing_physical_key(lib, scope, key)
    if not _has_physical_key(lib, physical_key):
        return default
    value = legacy_getter(lib, physical_key)
    if value is None:
        return default
    try:
        return convert(value)
    except (TypeError, ValueError):
        return default


def _set_value(scope, key, value, kind, checked_name, legacy_name, legacy_encoder):
    logical_key = _validated_key(key)
    response = _v2_request(scope, 'set', logical_key, kind=kind, value=value)
    if response is not _V2_UNAVAILABLE:
        return
    if scope == 'shared':
        _require_shared_capability()
    lib = _require_lib()
    _mutate(
        lib,
        checked_name,
        legacy_name,
        _legacy_storage_key(scope, key).encode('utf-8'),
        legacy_encoder(value),
    )


def _legacy_text(lib, physical_key):
    return _decode_owned_c_string(
        lib,
        lib.storage_get_string(physical_key.encode('utf-8')),
    )


def _legacy_json(lib, physical_key):
    return _decode_owned_c_string(
        lib,
        lib.storage_get_json(physical_key.encode('utf-8')),
    )


def _scope_get(scope, key, default=None):
    return _get_value(scope, key, default, 'text', _legacy_text)


def _scope_set(scope, key, value):
    text = str(value)
    _set_value(
        scope, key, text, 'text',
        'storage_set_string_checked', 'storage_set_string',
        lambda item: item.encode('utf-8'),
    )


def _scope_get_int(scope, key, default=0):
    return _get_value(
        scope, key, default, 'integer',
        lambda lib, physical: lib.storage_get_int(physical.encode('utf-8')),
        int,
    )


def _scope_set_int(scope, key, value):
    number = int(value)
    if number < _MINIMUM_INT64 or number > _MAXIMUM_INT64:
        raise OverflowError('整数必须在 Int64 范围内')
    _set_value(
        scope, key, number, 'integer',
        'storage_set_int_checked', 'storage_set_int', int,
    )


def _scope_get_float(scope, key, default=0.0):
    return _get_value(
        scope, key, default, 'number',
        lambda lib, physical: lib.storage_get_double(physical.encode('utf-8')),
        float,
    )


def _scope_set_float(scope, key, value):
    number = float(value)
    if number != number or number in (float('inf'), float('-inf')):
        raise ValueError('只能保存有限数字')
    _set_value(
        scope, key, number, 'number',
        'storage_set_double_checked', 'storage_set_double', float,
    )


def _scope_get_bool(scope, key, default=False):
    return _get_value(
        scope, key, default, 'boolean',
        lambda lib, physical: lib.storage_get_bool(physical.encode('utf-8')),
        bool,
    )


def _scope_set_bool(scope, key, value):
    boolean = bool(value)
    _set_value(
        scope, key, boolean, 'boolean',
        'storage_set_bool_checked', 'storage_set_bool', bool,
    )


def _scope_get_json(scope, key, default=None, owner=None):
    raw = _get_value(scope, key, None, 'json', _legacy_json, owner=owner)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _scope_set_json(scope, key, value, owner=None):
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    logical_key = _validated_key(key)
    response = _v2_request(
        scope, 'set', logical_key, kind='json', value=encoded, owner=owner
    )
    if response is not _V2_UNAVAILABLE:
        return
    if scope == 'shared':
        _require_shared_capability()
    if owner is not None and not isinstance(owner, dict):
        physical_key = _owner_candidate_keys(owner, key)[0]
    else:
        physical_key = _legacy_storage_key(scope, key)
    lib = _require_lib()
    _mutate(
        lib,
        'storage_set_json_checked',
        'storage_set_json',
        physical_key.encode('utf-8'),
        encoded.encode('utf-8'),
    )


def _scope_remove(scope, key, owner=None):
    logical_key = _validated_key(key)
    response = _v2_request(scope, 'remove', logical_key, owner=owner)
    if response is not _V2_UNAVAILABLE:
        return
    if scope == 'shared':
        _require_shared_capability()
    _legacy_remove(scope, key, owner=owner)


def _scope_has_key(scope, key):
    logical_key = _validated_key(key)
    response = _v2_request(scope, 'has', logical_key)
    if response is not _V2_UNAVAILABLE:
        return bool(response.get('found'))
    if scope == 'shared':
        _require_shared_capability()
    lib = _init_lib()
    return any(_has_physical_key(lib, candidate) for candidate in _legacy_candidate_keys(scope, key)) if lib else False


def _scope_all_keys(scope, prefix=''):
    raw_prefix = _raw_key(prefix)
    if raw_prefix:
        raw_prefix = _validated_key(raw_prefix)
    response = _v2_request(scope, 'keys', raw_prefix)
    if response is not _V2_UNAVAILABLE:
        return [str(key) for key in response.get('keys', [])]
    if scope == 'shared':
        _require_shared_capability()
    return _legacy_all_keys(scope, raw_prefix)


def _legacy_all_keys(scope, raw_prefix):
    lib = _init_lib()
    if not lib:
        return []
    result = []

    def append_decoded(raw_result, strip_prefix):
        decoded = _decode_owned_c_string(lib, raw_result)
        if decoded is None:
            return
        for physical_key in decoded.split('\n'):
            if not physical_key:
                continue
            logical_key = (
                physical_key[len(strip_prefix):]
                if physical_key.startswith(strip_prefix)
                else physical_key
            )
            if logical_key not in result:
                result.append(logical_key)

    if scope == 'shared':
        prefixes = [_SHARED_STORAGE_PREFIX, _GLOBAL_STORAGE_PREFIX]
    else:
        prefixes = _active_namespace_prefixes()
        if not prefixes:
            prefixes = [_GLOBAL_STORAGE_PREFIX]

    matching_namespace = next(
        (namespace for namespace in prefixes if raw_prefix.startswith(namespace)),
        None,
    )
    if matching_namespace is not None:
        append_decoded(
            lib.storage_all_keys(raw_prefix.encode('utf-8')),
            matching_namespace,
        )
        return result
    for namespace in prefixes:
        append_decoded(
            lib.storage_all_keys((namespace + raw_prefix).encode('utf-8')),
            namespace,
        )
    return result


# ---------------------------------------------------------------------------
# Public private-scope API
# ---------------------------------------------------------------------------

def get(key, default=None):
    """Return a private string value."""
    return _scope_get('private', key, default)


def set(key, value):
    """Save a private string value."""
    _scope_set('private', key, value)


def get_int(key, default=0):
    return _scope_get_int('private', key, default)


def set_int(key, value):
    _scope_set_int('private', key, value)


def get_float(key, default=0.0):
    return _scope_get_float('private', key, default)


def set_float(key, value):
    _scope_set_float('private', key, value)


def get_bool(key, default=False):
    return _scope_get_bool('private', key, default)


def set_bool(key, value):
    _scope_set_bool('private', key, value)


def get_json(key, default=None):
    return _scope_get_json('private', key, default)


def set_json(key, value):
    _scope_set_json('private', key, value)


def remove(key):
    _scope_remove('private', key)


def has_key(key):
    return _scope_has_key('private', key)


def all_keys(prefix=''):
    return _scope_all_keys('private', prefix)


class _SharedStorage:
    """Explicit app-wide namespace shared by authorized scripts/MiniApps."""

    def get(self, key, default=None):
        return _scope_get('shared', key, default)

    def set(self, key, value):
        _scope_set('shared', key, value)

    def get_int(self, key, default=0):
        return _scope_get_int('shared', key, default)

    def set_int(self, key, value):
        _scope_set_int('shared', key, value)

    def get_float(self, key, default=0.0):
        return _scope_get_float('shared', key, default)

    def set_float(self, key, value):
        _scope_set_float('shared', key, value)

    def get_bool(self, key, default=False):
        return _scope_get_bool('shared', key, default)

    def set_bool(self, key, value):
        _scope_set_bool('shared', key, value)

    def get_json(self, key, default=None):
        return _scope_get_json('shared', key, default)

    def set_json(self, key, value):
        _scope_set_json('shared', key, value)

    def remove(self, key):
        _scope_remove('shared', key)

    def has_key(self, key):
        return _scope_has_key('shared', key)

    def all_keys(self, prefix=''):
        return _scope_all_keys('shared', prefix)


shared = _SharedStorage()


# ---------------------------------------------------------------------------
# AppUI delayed persistence helpers (private, but intentionally stable)
# ---------------------------------------------------------------------------

def _capture_namespace_owner():
    context = _native_context()
    if context:
        return {'version': 2, 'token': context['token']}
    inherited_owner = _inherited_thread_owner()
    if inherited_owner:
        return dict(inherited_owner)
    prefixes = tuple(_active_namespace_prefixes())
    return prefixes or (_GLOBAL_STORAGE_PREFIX,)


def _owner_candidate_keys(owner, key):
    raw = _validated_key(key)
    prefixes = tuple(owner or ()) or (_GLOBAL_STORAGE_PREFIX,)
    if any(raw.startswith(prefix) for prefix in prefixes):
        return [raw]
    return [prefix + raw for prefix in prefixes]


def _get_json_for_owner(owner, key, default=None):
    response = _v2_request(
        'private', 'get', _validated_key(key), kind='json', owner=owner
    )
    if response is not _V2_UNAVAILABLE:
        if not response.get('found'):
            return default
        try:
            return json.loads(response.get('value'))
        except (TypeError, ValueError):
            return default

    lib = _init_lib()
    if not lib:
        return default
    candidates = _owner_candidate_keys(owner, key)
    resolved = next(
        (candidate for candidate in candidates if _has_physical_key(lib, candidate)),
        candidates[0],
    )
    result = _legacy_json(lib, resolved)
    if result is not None:
        try:
            return json.loads(result)
        except (TypeError, ValueError):
            pass
    return default


def _set_json_for_owner(owner, key, value):
    _scope_set_json('private', key, value, owner=owner)


def _remove_for_owner(owner, key):
    _scope_remove('private', key, owner=owner)
