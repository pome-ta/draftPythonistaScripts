"""
photos - Pythonista兼容的照片模块
提供访问iOS照片库、拍照、保存图片等功能
"""

import ctypes
import base64
import json
import os
import threading
from io import BytesIO

from appui_operations import AppUIError
from appui_resources import resolve_file_resource
from miniapp_security import require
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

try:
    from PIL import Image
    _PIL_AVAILABLE = True
except ImportError:
    Image = None
    _PIL_AVAILABLE = False

# 加载主程序的C函数（通过CDLL(None)访问主程序导出的符号）
_lib = None

def _init_lib():
    """初始化C函数库"""
    global _lib
    if _lib is not None:
        return _lib
    
    try:
        _lib = ctypes.CDLL(None)
        
        # 配置函数签名
        # photos_pick_image_data() -> UnsafePointer<UInt8>?
        _lib.photos_pick_image_data.restype = ctypes.POINTER(ctypes.c_ubyte)
        _lib.photos_pick_image_data.argtypes = []
        try:
            _lib.photos_pick_image_data_options.restype = ctypes.POINTER(ctypes.c_ubyte)
            _lib.photos_pick_image_data_options.argtypes = [ctypes.c_bool]
        except AttributeError:
            pass
        
        # photos_capture_image_data() -> UnsafePointer<UInt8>?
        _lib.photos_capture_image_data.restype = ctypes.POINTER(ctypes.c_ubyte)
        _lib.photos_capture_image_data.argtypes = []
        try:
            _lib.photos_capture_image_data_options.restype = ctypes.POINTER(ctypes.c_ubyte)
            _lib.photos_capture_image_data_options.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        except AttributeError:
            pass
        
        # photos_save_image(data, length, format, quality) -> Bool
        _lib.photos_save_image.restype = ctypes.c_bool
        _lib.photos_save_image.argtypes = [ctypes.POINTER(ctypes.c_ubyte), ctypes.c_int32, ctypes.c_char_p, ctypes.c_float]

        # photos_save_video(path) -> Bool
        # Older app binaries may not export this symbol; keep existing image APIs usable.
        try:
            _lib.photos_save_video.restype = ctypes.c_bool
            _lib.photos_save_video.argtypes = [ctypes.c_char_p]
        except AttributeError:
            pass
        
        # photos_get_assets_json(mediaType, limit) -> void* (返回指针，不自动转换)
        _lib.photos_get_assets_json.restype = ctypes.c_void_p
        _lib.photos_get_assets_json.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        # photos_pick_asset_json() -> void* (返回指针，不自动转换)
        _lib.photos_pick_asset_json.restype = ctypes.c_void_p
        _lib.photos_pick_asset_json.argtypes = []
        
        # photos_free_string(ptr) - 释放strdup分配的内存
        _lib.photos_free_string.restype = None
        _lib.photos_free_string.argtypes = [ctypes.c_void_p]
        
        # photos_free_data(ptr)
        _lib.photos_free_data.restype = None
        _lib.photos_free_data.argtypes = [ctypes.c_void_p]
        
        # 相册管理函数
        _lib.photos_get_albums_json.restype = ctypes.c_void_p
        _lib.photos_get_albums_json.argtypes = []
        
        _lib.photos_get_smart_albums_json.restype = ctypes.c_void_p
        _lib.photos_get_smart_albums_json.argtypes = []
        
        _lib.photos_get_moments_json.restype = ctypes.c_void_p
        _lib.photos_get_moments_json.argtypes = []
        
        _lib.photos_create_album.restype = ctypes.c_void_p
        _lib.photos_create_album.argtypes = [ctypes.c_char_p]
        
        _lib.photos_get_screenshots_album_json.restype = ctypes.c_void_p
        _lib.photos_get_screenshots_album_json.argtypes = []
        
        _lib.photos_get_recently_added_album_json.restype = ctypes.c_void_p
        _lib.photos_get_recently_added_album_json.argtypes = []
        
        _lib.photos_get_selfies_album_json.restype = ctypes.c_void_p
        _lib.photos_get_selfies_album_json.argtypes = []

        # R7 typed service. Older app binaries remain usable through the
        # historical entry points above; new APIs fail explicitly if absent.
        try:
            _lib.photos_invoke_json.restype = ctypes.c_void_p
            _lib.photos_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        except AttributeError:
            pass
        
        return _lib
        
    except Exception:
        # Importing the module on macOS/test hosts must stay quiet. Public
        # operations turn an unavailable bridge into an AppUIError (R7), while
        # ``is_available()`` remains the non-throwing feature probe.
        _lib = False
        return _lib


def _legacy_bridge(operation):
    lib = _init_lib()
    if not lib:
        raise AppUIError(
            'native_module.photos',
            'bridge_unavailable',
            f'The native Photos bridge is unavailable for {operation}.',
            recoverable=True,
            details={'operation': operation},
        )
    return lib


def _legacy_failure(operation, error):
    if isinstance(error, AppUIError):
        raise error
    raise AppUIError(
        'native_module.photos',
        'legacy_bridge_failed',
        f'Photos {operation} failed: {error}',
        recoverable=True,
        details={
            'operation': operation,
            'cause': type(error).__name__,
        },
    ) from error


def _read_data_packet(lib, pointer, operation, max_bytes=32 * 1024 * 1024):
    """Decode and always release the legacy length-prefixed image packet."""
    if not pointer:
        return None
    try:
        length = ctypes.c_uint32.from_address(
            ctypes.addressof(pointer.contents)
        ).value
        if length <= 0 or length > max_bytes:
            raise AppUIError(
                'native_module.photos',
                'image_too_large',
                f'Photos {operation} returned an empty or oversized image.',
                recoverable=True,
                details={'operation': operation, 'max_bytes': max_bytes},
            )
        data_pointer = ctypes.cast(
            ctypes.byref(pointer.contents, 4),
            ctypes.POINTER(ctypes.c_ubyte),
        )
        return bytes(data_pointer[:length])
    finally:
        lib.photos_free_data(pointer)


def _read_owned_json(lib, pointer, operation):
    """Decode a bridge-owned JSON object and release it on every branch."""
    if not pointer:
        return None
    try:
        raw = ctypes.string_at(pointer).decode('utf-8')
    finally:
        lib.photos_free_string(pointer)
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, UnicodeDecodeError) as error:
        raise AppUIError(
            'native_module.photos',
            'invalid_response',
            f'Photos {operation} returned invalid JSON.',
            details={'operation': operation},
        ) from error
    if not isinstance(value, dict):
        raise AppUIError(
            'native_module.photos',
            'invalid_response',
            f'Photos {operation} returned a non-object response.',
            details={'operation': operation},
        )
    return value


def _invoke_r7(command, payload=None):
    lib = _init_lib()
    function = getattr(lib, 'photos_invoke_json', None) if lib else None
    if function is None:
        raise AppUIError(
            'native_module.photos',
            'bridge_unavailable',
            'The installed app does not include the R7 Photos service.',
            recoverable=True,
        )
    encoded = json.dumps(
        payload or {}, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'),
    ).encode('utf-8')
    if len(encoded) > 64 * 1024:
        raise AppUIError(
            'native_module.photos', 'command_too_large',
            'The Photos command exceeds 64 KiB.'
        )
    pointer = function(str(command).encode('utf-8'), encoded)
    if not pointer:
        raise AppUIError(
            'native_module.photos', 'empty_response',
            'The Photos service returned no response.', recoverable=True,
        )
    try:
        response = json.loads(ctypes.string_at(pointer).decode('utf-8'))
    finally:
        lib.photos_free_string(pointer)
    if not isinstance(response, dict):
        raise AppUIError(
            'native_module.photos', 'invalid_response',
            'The Photos service returned an invalid response.'
        )
    if not response.get('ok'):
        raise AppUIError(
            str(response.get('domain') or 'native_module.photos'),
            str(response.get('code') or 'unknown'),
            str(response.get('error') or 'The Photos operation failed.'),
            recoverable=str(response.get('code')) in {
                'cancelled', 'timeout', 'unavailable', 'stale_cursor',
            },
        )
    return response.get('result')


def _asset_identifier(value):
    if isinstance(value, Asset):
        value = value.local_identifier
    if not isinstance(value, str) or not value.strip():
        raise TypeError('asset must be an Asset or non-empty local identifier')
    return value.strip()


def _asset_identifiers(values):
    if isinstance(values, (Asset, str)):
        values = [values]
    try:
        result = [_asset_identifier(value) for value in values]
    except TypeError as exc:
        raise TypeError('assets must be an iterable of Asset or identifier values') from exc
    if not result or len(result) > 200:
        raise ValueError('assets must contain between 1 and 200 values')
    if len(set(result)) != len(result):
        raise ValueError('assets must not contain duplicate identifiers')
    return result


class AssetPage:
    """One revision-qualified page of photo-library assets."""

    __slots__ = ('assets', 'next_cursor', 'total', 'revision')

    def __init__(self, assets, next_cursor=None, total=0, revision=''):
        self.assets = tuple(assets)
        self.next_cursor = next_cursor
        self.total = int(total)
        self.revision = str(revision)

    @property
    def has_more(self):
        return self.next_cursor is not None

    def __iter__(self):
        return iter(self.assets)

    def __len__(self):
        return len(self.assets)

    def __repr__(self):
        return f'<AssetPage: {len(self.assets)} of {self.total}, more={self.has_more}>'


def authorization_status(access='read_write'):
    """Return read/write or add-only Photos authorization state."""
    require('photos', operation='query photo library authorization')
    access = str(access).strip().lower().replace('-', '_')
    if access not in {'read_write', 'add_only'}:
        raise ValueError("access must be 'read_write' or 'add_only'")
    return str(_invoke_r7('authorization_status', {'access': access})['status'])


def request_authorization(access='read_write'):
    """Request Photos access and return the resulting explicit status."""
    require('photos', operation='request photo library authorization')
    access = str(access).strip().lower().replace('-', '_')
    if access not in {'read_write', 'add_only'}:
        raise ValueError("access must be 'read_write' or 'add_only'")
    return str(_invoke_r7('request_authorization', {'access': access})['status'])


def request_authorization_async(access='read_write', *, budget=None):
    """Request Photos authorization behind a bounded operation handle."""
    return _submit_operation(
        'photos', 'request_authorization',
        lambda report: request_authorization(access),
        budget=constrained_budget(
            budget, max_bytes=64 * 1024,
            timeout_seconds=60, max_concurrent=1,
        ),
    )


def get_assets_page(
    media_type='photo', *, limit=100, cursor=None, album=None
):
    """Query a bounded page; stale cursors fail instead of skipping assets."""
    require('photos', operation='query a page of photo library assets')
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError('limit must be an integer')
    if limit < 1 or limit > 200:
        raise ValueError('limit must be between 1 and 200')
    album_id = None
    if album is not None:
        album_id = (
            album.local_identifier if isinstance(album, AssetCollection)
            else str(album).strip()
        )
        if not album_id:
            raise ValueError('album identifier must not be empty')
    payload = _invoke_r7('assets_page', {
        'media_type': str(media_type),
        'limit': limit,
        'cursor': cursor,
        'album_id': album_id,
    })
    return AssetPage(
        [Asset(item) for item in payload.get('assets', ())],
        next_cursor=payload.get('next_cursor'),
        total=payload.get('total', 0),
        revision=payload.get('revision', ''),
    )


def get_assets_page_async(
    media_type='photo', *, limit=100, cursor=None, album=None, budget=None
):
    return _submit_operation(
        'photos', 'assets_page',
        lambda report: get_assets_page(
            media_type, limit=limit, cursor=cursor, album=album
        ),
        budget=constrained_budget(
            budget, max_bytes=8 * 1024 * 1024,
            timeout_seconds=60, max_concurrent=4,
        ),
    )


def get_asset_image(
    asset, *, original=False, target_size=(2048, 2048), raw_data=True
):
    """Load image bytes for any Asset, including assets returned by queries."""
    require('photos', operation='load a photo library asset image')
    if target_size is None:
        target_size = (2048, 2048)
    if (not isinstance(target_size, (tuple, list)) or len(target_size) != 2
            or any(isinstance(value, bool) or not isinstance(value, int)
                   for value in target_size)):
        raise TypeError('target_size must be a pair of integers')
    width, height = target_size
    if width <= 0 or height <= 0 or width > 4096 or height > 4096:
        raise ValueError('target_size values must be between 1 and 4096')
    result = _invoke_r7('asset_image', {
        'asset_id': _asset_identifier(asset),
        'original': bool(original),
        'width': width,
        'height': height,
    })
    data = base64.b64decode(result['data_base64'], validate=True)
    if len(data) != int(result.get('byte_count', -1)):
        raise AppUIError(
            'native_module.photos', 'invalid_byte_count',
            'The Photos image byte count did not match its payload.'
        )
    if raw_data or not Image:
        return data
    return Image.open(BytesIO(data))


def get_asset_image_async(
    asset, *, original=False, target_size=(2048, 2048), raw_data=True,
    budget=None
):
    return _submit_operation(
        'photos', 'asset_image',
        lambda report: get_asset_image(
            asset, original=original, target_size=target_size,
            raw_data=raw_data,
        ),
        budget=constrained_budget(
            budget, max_bytes=32 * 1024 * 1024,
            timeout_seconds=120, max_concurrent=2,
        ),
    )


def delete_assets(assets):
    """Request destructive deletion; iOS owns the confirmation UI."""
    require('photos', operation='delete photo library assets')
    return int(_invoke_r7(
        'delete_assets', {'asset_ids': _asset_identifiers(assets)}
    ).get('updated', 0))


def set_favorite(assets, value=True):
    require('photos', operation='update photo favorite state')
    return int(_invoke_r7('set_favorite', {
        'asset_ids': _asset_identifiers(assets), 'value': bool(value),
    }).get('updated', 0))


def set_hidden(assets, value=True):
    require('photos', operation='update photo hidden state')
    return int(_invoke_r7('set_hidden', {
        'asset_ids': _asset_identifiers(assets), 'value': bool(value),
    }).get('updated', 0))


def add_assets_to_album(album, assets):
    require('photos', operation='add assets to a photo album')
    album_id = album.local_identifier if isinstance(album, AssetCollection) else str(album)
    return int(_invoke_r7('album_add_assets', {
        'album_id': album_id, 'asset_ids': _asset_identifiers(assets),
    }).get('updated', 0))


def remove_assets_from_album(album, assets):
    """Remove membership without deleting the underlying photo assets."""
    require('photos', operation='remove assets from a photo album')
    album_id = album.local_identifier if isinstance(album, AssetCollection) else str(album)
    return int(_invoke_r7('album_remove_assets', {
        'album_id': album_id, 'asset_ids': _asset_identifiers(assets),
    }).get('updated', 0))


def _mutation_async(name, function, *args, budget=None, **kwargs):
    return _submit_operation(
        'photos', name, lambda report: function(*args, **kwargs),
        budget=constrained_budget(
            budget, max_bytes=256 * 1024,
            timeout_seconds=120, max_concurrent=4,
        ),
    )


def delete_assets_async(assets, *, budget=None):
    return _mutation_async('delete_assets', delete_assets, assets, budget=budget)


def set_favorite_async(assets, value=True, *, budget=None):
    return _mutation_async(
        'set_favorite', set_favorite, assets, value, budget=budget
    )


def set_hidden_async(assets, value=True, *, budget=None):
    return _mutation_async('set_hidden', set_hidden, assets, value, budget=budget)


def add_assets_to_album_async(album, assets, *, budget=None):
    return _mutation_async(
        'add_assets_to_album', add_assets_to_album, album, assets,
        budget=budget,
    )


def remove_assets_from_album_async(album, assets, *, budget=None):
    return _mutation_async(
        'remove_assets_from_album', remove_assets_from_album, album, assets,
        budget=budget,
    )


def change_token():
    require('photos', operation='read the photo library change token')
    return str(_invoke_r7('change_token').get('token'))


def changes_since(token):
    require('photos', operation='check photo library changes')
    if (
        not isinstance(token, str) or not token or '\x00' in token
        or len(token.encode('utf-8')) > 256
    ):
        raise TypeError('token must be a bounded non-empty string')
    return dict(_invoke_r7('changes_since', {'token': token}))


def observe_changes(
    callback=None, *, poll_interval=0.5, timeout=None, budget=None
):
    """Return a cancellable operation publishing library invalidations."""
    if callback is not None and not callable(callback):
        raise TypeError('callback must be callable or None')
    interval = float(poll_interval)
    if interval < 0.1 or interval > 60:
        raise ValueError('poll_interval must be between 0.1 and 60 seconds')
    stopped = threading.Event()
    effective_timeout = 600 if timeout is None else timeout

    def worker(report):
        token = change_token()
        while not stopped.wait(interval):
            value = changes_since(token)
            if value.get('changed'):
                token = value['token']
                report(value)
                if callback is not None:
                    callback(value)
        return {'token': token, 'changed': False}

    return _submit_operation(
        'photos', 'observe_changes', worker, cancel=stopped.set,
        budget=constrained_budget(
            budget, max_bytes=2 * 1024 * 1024,
            timeout_seconds=effective_timeout, max_concurrent=2,
        ),
    )


# MARK: - 公开API（兼容Pythonista）

def pick_image(show_albums=False, include_metadata=False, original=True, raw_data=False, multi=False, **kwargs):
    """
    从照片库选择一张图片
    
    参数:
        show_albums (bool): 是否显示相册选择器（参数被忽略）
        include_metadata (bool): 是否包含EXIF元数据（参数被忽略）
        original (bool): True 返回原始 provider 数据；False 返回最长边 2048px 的压缩图
        raw_data (bool): 是否返回原始数据而不是PIL.Image ✅ 支持
        multi (bool): 是否支持多选（参数被忽略）
        **kwargs: 其他参数（全部被忽略）
    
    返回:
        PIL.Image对象，如果用户取消则返回None
    
    注意:
        ``original`` 与 ``raw_data`` 已实现；``show_albums``、
        ``include_metadata`` 和 ``multi`` 仍作为兼容参数保留。
    """
    require('photos', operation='pick an image from the photo library')
    lib = _legacy_bridge('pick_image')
    
    if not Image and not raw_data:
        raise AppUIError(
            'native_module.photos', 'pillow_unavailable',
            'Pillow is unavailable; call pick_image(raw_data=True).',
            recoverable=True,
        )
    
    try:
        # 新 bridge 尊重 original；旧二进制保留兼容回退。
        options_picker = getattr(lib, 'photos_pick_image_data_options', None)
        ptr = (
            options_picker(bool(original)) if options_picker is not None
            else lib.photos_pick_image_data()
        )
        
        if not ptr:
            return None
        image_data = _read_data_packet(lib, ptr, 'pick_image')
        
        if raw_data:
            return image_data
        
        # 转换为PIL.Image
        if Image:
            return Image.open(BytesIO(image_data))
        
        return image_data
        
    except Exception as error:
        _legacy_failure('pick_image', error)


def capture_image(camera='back', show_preview=True, flash='auto', **kwargs):
    """
    使用相机拍照
    
    参数:
        camera (str): 'back'/'rear' 或 'front'
        show_preview (bool): 系统相机始终显示确认预览；该兼容参数保留
        flash (str): 'auto', 'on', 'off'
        **kwargs: 其他参数（全部被忽略）
    
    返回:
        PIL.Image对象，如果用户取消则返回None
    
    注意:
        iOS使用UIImagePickerController，相机设置由用户在拍照界面控制
        前后摄像头与闪光灯模式会传到系统相机。
    """
    camera = str(camera).strip().lower()
    if camera == 'rear':
        camera = 'back'
    if camera not in {'back', 'front'}:
        raise ValueError("camera must be 'back', 'rear', or 'front'")
    flash = str(flash).strip().lower()
    if flash not in {'auto', 'on', 'off'}:
        raise ValueError("flash must be 'auto', 'on', or 'off'")
    require('camera', operation='capture a photo')
    lib = _legacy_bridge('capture_image')
    
    if not Image:
        raise AppUIError(
            'native_module.photos', 'pillow_unavailable',
            'Pillow is unavailable for capture_image().', recoverable=True,
        )
    
    try:
        options_capture = getattr(lib, 'photos_capture_image_data_options', None)
        ptr = (
            options_capture(camera.encode('utf-8'), flash.encode('utf-8'))
            if options_capture is not None
            else lib.photos_capture_image_data()
        )
        
        if not ptr:
            return None
        image_data = _read_data_packet(lib, ptr, 'capture_image')
        
        # 转换为PIL.Image
        return Image.open(BytesIO(image_data))
        
    except Exception as error:
        _legacy_failure('capture_image', error)


def save_image(image, format='JPEG', quality=0.85, album_name=None, **kwargs):
    """
    保存图片到照片库
    
    参数:
        image: PIL.Image对象或图片数据
        format (str): 'JPEG' 或 'PNG' ✅ 支持
        quality (float): JPEG质量 (0.0-1.0) ✅ 支持
        album_name (str): 相册名称（参数被忽略，保存到"最近"）
        **kwargs: 其他参数（全部被忽略）
    
    返回:
        bool: 是否保存成功
    
    注意:
        所有可选参数都被接受但可能被忽略，确保与Pythonista兼容
    """
    require('photos', operation='save an image to the photo library')
    lib = _legacy_bridge('save_image')
    format = str(format).strip().upper()
    if format == 'JPG':
        format = 'JPEG'
    if format not in {'JPEG', 'PNG'}:
        raise ValueError("format must be 'JPEG', 'JPG', or 'PNG'")
    quality = float(quality)
    if not 0.0 <= quality <= 1.0:
        raise ValueError('quality must be between 0.0 and 1.0')
    
    try:
        # 转换PIL.Image为bytes
        if Image and isinstance(image, Image.Image):
            buffer = BytesIO()
            image.save(buffer, format=format.upper(), quality=int(quality * 100))
            image_data = buffer.getvalue()
        elif isinstance(image, bytes):
            image_data = image
        else:
            raise TypeError('image must be a Pillow Image or bytes')
        if not image_data or len(image_data) > 32 * 1024 * 1024:
            raise AppUIError(
                'native_module.photos', 'image_too_large',
                'The image is empty or exceeds the 32 MiB save budget.',
                recoverable=True,
            )
        
        # 转换为ctypes数组
        data_array = (ctypes.c_ubyte * len(image_data)).from_buffer_copy(image_data)
        
        # 调用Swift函数
        success = lib.photos_save_image(
            data_array,
            ctypes.c_int32(len(image_data)),
            format.encode('utf-8'),
            ctypes.c_float(quality)
        )
        
        return bool(success)
        
    except Exception as error:
        _legacy_failure('save_image', error)


def save_video(path, album_name=None, **kwargs):
    """
    保存本地视频文件到照片库

    参数:
        path (str): 本地视频文件路径 ✅ 支持
        album_name (str): 相册名称（参数被忽略，保存到"最近"）
        **kwargs: 其他参数（全部被忽略）

    返回:
        bool: 是否保存成功

    注意:
        视频按文件路径传给原生层，不会把整段视频读入Python内存。
    """
    require('photos', operation='save a video to the photo library')
    path = resolve_file_resource(
        path,
        operation='read video for photo library import',
        access='read',
        must_exist=True,
    )
    lib = _legacy_bridge('save_video')

    try:
        if not path:
            raise ValueError('video path must not be empty')

        video_path = os.fspath(path)
        if not os.path.isfile(video_path):
            raise FileNotFoundError(video_path)

        save_video_func = getattr(lib, 'photos_save_video', None)
        if save_video_func is None:
            raise AppUIError(
                'native_module.photos', 'bridge_unavailable',
                'The installed app does not include video saving.',
                recoverable=True,
            )

        absolute_path = os.path.abspath(video_path)
        success = save_video_func(absolute_path.encode('utf-8'))
        return bool(success)

    except Exception as error:
        _legacy_failure('save_video', error)


def get_assets(media_type='photo', limit=0, **kwargs):
    """
    获取照片库中的资源列表
    
    参数:
        media_type (str): 'photo', 'video', 或 'all' ✅ 支持
        limit (int): 限制数量，0表示不限制 ✅ 支持
        **kwargs: 其他参数（全部被忽略）
    
    返回:
        list of Asset对象
    """
    require('photos', operation='query photo library assets')
    lib = _legacy_bridge('get_assets')
    
    try:
        # 调用Swift函数
        json_ptr = lib.photos_get_assets_json(
            media_type.encode('utf-8'),
            ctypes.c_int32(limit)
        )
        
        if not json_ptr:
            raise AppUIError(
                'native_module.photos', 'empty_response',
                'The Photos asset query returned no response.',
                recoverable=True,
            )
        
        data = _read_owned_json(lib, json_ptr, 'get_assets')
        assets_info = data.get('assets', [])
        
        # 转换为Asset对象
        return [Asset(info) for info in assets_info]
        
    except Exception as error:
        _legacy_failure('get_assets', error)


def pick_asset(assets=None, title=None, multi=False, **kwargs):
    """
    选择一个照片资源（包含完整元数据）
    
    参数:
        assets: 预过滤的资源列表（参数被忽略）
        title (str): 选择器标题（参数被忽略）
        multi (bool): 是否多选（参数被忽略）
        **kwargs: 其他参数（全部被忽略）
    
    返回:
        Asset对象，如果用户取消则返回None
    """
    require('photos', operation='pick a photo library asset')
    lib = _legacy_bridge('pick_asset')
    
    try:
        # 调用Swift函数
        json_ptr = lib.photos_pick_asset_json()
        
        if not json_ptr:
            return None
        
        asset_info = _read_owned_json(lib, json_ptr, 'pick_asset')
        
        return Asset(asset_info)
        
    except Exception as error:
        _legacy_failure('pick_asset', error)


# MARK: - Asset类（兼容Pythonista）

class Asset:
    """照片资源对象，包含元数据"""
    
    def __init__(self, info_dict):
        self._info = info_dict
        self._image_cache = None
    
    @property
    def local_identifier(self):
        """本地唯一标识符"""
        return self._info.get('local_identifier', '')
    
    @property
    def media_type(self):
        """媒体类型：0=未知, 1=图片, 2=视频"""
        return self._info.get('media_type', 0)
    
    @property
    def pixel_width(self):
        """像素宽度"""
        return self._info.get('width', 0)
    
    @property
    def pixel_height(self):
        """像素高度"""
        return self._info.get('height', 0)
    
    @property
    def creation_date(self):
        """创建日期（时间戳）"""
        return self._info.get('creation_date')
    
    @property
    def modification_date(self):
        """修改日期（时间戳）"""
        return self._info.get('modification_date')
    
    @property
    def location(self):
        """位置信息（经纬度元组），如果没有则返回None"""
        lat = self._info.get('latitude')
        lon = self._info.get('longitude')
        if lat is not None and lon is not None:
            return (lat, lon)
        return None
    
    @property
    def duration(self):
        """视频时长（秒），图片为0"""
        return self._info.get('duration', 0)
    
    @property
    def is_favorite(self):
        """是否标记为喜欢"""
        return self._info.get('is_favorite', False)

    @property
    def is_hidden(self):
        """Whether the Photos asset is hidden."""
        return self._info.get('is_hidden', False)
    
    def get_image(self, original=True, raw_data=False):
        """
        获取图片数据
        
        参数:
            original (bool): 是否获取原始图片
            raw_data (bool): 是否返回原始bytes
        
        返回:
            PIL.Image对象或bytes
        """
        # 如果已有缓存的图片数据（来自pick_asset）
        image_data_b64 = self._info.get('image_data_base64')
        if image_data_b64:
            image_data = base64.b64decode(image_data_b64)
            
            if raw_data:
                return image_data
            
            if Image:
                return Image.open(BytesIO(image_data))
        
        return get_asset_image(
            self, original=original, raw_data=raw_data
        )

    def delete(self):
        return delete_assets([self]) == 1

    def set_favorite(self, value=True):
        updated = set_favorite([self], value)
        if updated:
            self._info['is_favorite'] = bool(value)
        return updated == 1

    def set_hidden(self, value=True):
        updated = set_hidden([self], value)
        if updated:
            self._info['is_hidden'] = bool(value)
        return updated == 1
    
    def get_ui_image(self, original=True):
        """
        获取UIImage对象（内部使用）
        注：在Python中我们返回PIL.Image
        """
        return self.get_image(original=original)
    
    def __repr__(self):
        media_type_str = {0: 'Unknown', 1: 'Image', 2: 'Video'}.get(self.media_type, 'Unknown')
        return f"<Asset: {media_type_str} {self.pixel_width}×{self.pixel_height}>"


# MARK: - AssetCollection类（兼容Pythonista）

class AssetCollection:
    """照片集合对象，表示相册或智能相册"""
    
    def __init__(self, title, identifier=None, count=0, collection_type='album'):
        self.title = title
        self.local_identifier = identifier or title
        self._count = count
        self.collection_type = collection_type  # 'album', 'smart_album', 'moment'
    
    @property
    def count(self):
        """集合中的资源数量"""
        return self._count
    
    def get_assets(self, limit=0):
        """
        获取此集合中的所有资源
        
        返回:
            list of Asset对象
        """
        page_limit = 200 if not limit else min(int(limit), 200)
        cursor = None
        values = []
        while True:
            page = get_assets_page(
                'all', limit=page_limit, cursor=cursor, album=self
            )
            values.extend(page.assets)
            if limit and len(values) >= limit:
                return values[:limit]
            cursor = page.next_cursor
            if cursor is None:
                return values

    def get_assets_page(self, *, limit=100, cursor=None, media_type='all'):
        return get_assets_page(
            media_type, limit=limit, cursor=cursor, album=self
        )

    def add_assets(self, assets):
        return add_assets_to_album(self, assets)

    def remove_assets(self, assets):
        return remove_assets_from_album(self, assets)

    def add_assets_async(self, assets, *, budget=None):
        return add_assets_to_album_async(self, assets, budget=budget)

    def remove_assets_async(self, assets, *, budget=None):
        return remove_assets_from_album_async(self, assets, budget=budget)
    
    def __repr__(self):
        return f"<AssetCollection: '{self.title}' ({self.count} items)>"


# MARK: - 便捷函数（扩展功能）

def pick_image_base64(format='JPEG', quality=0.85):
    """
    从相册选择图片并直接返回base64字符串
    
    参数:
        format (str): 图片格式 'JPEG' 或 'PNG'
        quality (float): JPEG质量 0.0-1.0
    
    返回:
        str: base64编码的图片数据，用户取消返回None
    """
    # 使用raw_data模式获取图片bytes
    img_bytes = pick_image(raw_data=True)
    
    if img_bytes:
        # 如果需要转换格式（PNG → JPEG）
        if format.upper() == 'JPEG' and Image:
            try:
                img = Image.open(BytesIO(img_bytes))
                buffer = BytesIO()
                img.convert('RGB').save(buffer, format='JPEG', quality=int(quality * 100))
                img_bytes = buffer.getvalue()
            except:
                pass  # 如果转换失败，使用原始数据
        
        # 转换为base64
        return base64.b64encode(img_bytes).decode('utf-8')
    
    return None


def capture_image_base64(format='JPEG', quality=0.85):
    """
    拍照并直接返回base64字符串
    
    参数:
        format (str): 图片格式 'JPEG' 或 'PNG'
        quality (float): JPEG质量 0.0-1.0
    
    返回:
        str: base64编码的图片数据，用户取消返回None
    """
    # 拍照
    img = capture_image()
    
    if img:
        # 如果是PIL.Image，转换为bytes
        if Image and isinstance(img, Image.Image):
            buffer = BytesIO()
            if format.upper() == 'JPEG':
                img.convert('RGB').save(buffer, format='JPEG', quality=int(quality * 100))
            else:
                img.save(buffer, format=format.upper())
            img_bytes = buffer.getvalue()
        else:
            # 如果已经是bytes
            img_bytes = img
        
        # 转换为base64
        return base64.b64encode(img_bytes).decode('utf-8')
    
    return None


def image_to_base64(image, format='JPEG', quality=0.85):
    """
    将PIL.Image或bytes转换为base64字符串
    
    参数:
        image: PIL.Image对象或bytes
        format (str): 图片格式 'JPEG' 或 'PNG'
        quality (float): JPEG质量 0.0-1.0
    
    返回:
        str: base64编码的图片数据
    """
    if Image and isinstance(image, Image.Image):
        buffer = BytesIO()
        if format.upper() == 'JPEG':
            image.convert('RGB').save(buffer, format='JPEG', quality=int(quality * 100))
        else:
            image.save(buffer, format=format.upper())
        img_bytes = buffer.getvalue()
    elif isinstance(image, bytes):
        img_bytes = image
    else:
        raise ValueError("Unsupported image type")
    
    return base64.b64encode(img_bytes).decode('utf-8')


def base64_to_image(b64_string):
    """
    将base64字符串转换为PIL.Image对象
    
    参数:
        b64_string (str): base64编码的图片数据
    
    返回:
        PIL.Image对象，如果PIL不可用则返回bytes
    """
    img_bytes = base64.b64decode(b64_string)
    
    if Image:
        return Image.open(BytesIO(img_bytes))
    
    return img_bytes


# MARK: - 辅助函数

def get_image_size(image):
    """
    获取PIL.Image的尺寸
    
    返回:
        (width, height) 元组
    """
    if Image and isinstance(image, Image.Image):
        return image.size
    return (0, 0)


def get_metadata(image):
    """
    获取图片的EXIF元数据
    
    返回:
        dict: 元数据字典
    """
    if not Image or not isinstance(image, Image.Image):
        return {}
    
    try:
        exif = image._getexif()
        if exif:
            return dict(exif)
    except:
        pass
    
    return {}


# MARK: - 相册管理函数（Pythonista兼容）

def _collection_from_info(info, default_title='', default_type='album'):
    return AssetCollection(
        title=info.get('title', default_title),
        identifier=info.get('identifier', ''),
        count=info.get('count', 0),
        collection_type=info.get('type', default_type),
    )


def _legacy_collection_list(symbol, key, operation):
    lib = _legacy_bridge(operation)
    try:
        data = _read_owned_json(lib, getattr(lib, symbol)(), operation)
        if data is None:
            raise AppUIError(
                'native_module.photos', 'empty_response',
                f'Photos {operation} returned no response.',
                recoverable=True,
                details={'operation': operation},
            )
        values = data.get(key, [])
        if not isinstance(values, list):
            raise AppUIError(
                'native_module.photos', 'invalid_response',
                f'Photos {operation} returned an invalid collection list.',
                details={'operation': operation},
            )
        return [_collection_from_info(value) for value in values]
    except Exception as error:
        _legacy_failure(operation, error)


def _legacy_single_collection(
    symbol, operation, default_title, default_type='smart_album'
):
    lib = _legacy_bridge(operation)
    try:
        data = _read_owned_json(lib, getattr(lib, symbol)(), operation)
        if data is None:
            return None
        return _collection_from_info(data, default_title, default_type)
    except Exception as error:
        _legacy_failure(operation, error)


def get_albums():
    """
    获取用户创建的相册列表
    
    返回:
        list of AssetCollection对象
    """
    require('photos', operation='query photo library albums')
    return _legacy_collection_list(
        'photos_get_albums_json', 'albums', 'get_albums'
    )


def get_smart_albums():
    """
    获取系统智能相册列表（如最近添加、收藏等）
    
    返回:
        list of AssetCollection对象
    """
    require('photos', operation='query smart photo albums')
    return _legacy_collection_list(
        'photos_get_smart_albums_json', 'albums', 'get_smart_albums'
    )


def get_moments():
    """Compatibility projection for the removed iOS Moments API.

    Modern iOS returns non-empty smart albums here. Do not interpret these
    values as genuine time/location Moments groupings.
    """
    require('photos', operation='query photo library moments')
    return _legacy_collection_list(
        'photos_get_moments_json', 'moments', 'get_moments'
    )


def create_album(title):
    """
    创建一个新的相册
    
    参数:
        title (str): 相册名称
    
    返回:
        AssetCollection对象，失败返回None
    """
    require('photos', operation='create a photo library album')
    if not isinstance(title, str) or not title.strip():
        raise TypeError('title must be a non-empty string')
    title = title.strip()
    if len(title.encode('utf-8')) > 255:
        raise ValueError('title exceeds 255 UTF-8 bytes')
    lib = _legacy_bridge('create_album')
    try:
        data = _read_owned_json(
            lib, lib.photos_create_album(title.encode('utf-8')),
            'create_album',
        )
        if data is None:
            raise AppUIError(
                'native_module.photos', 'operation_failed',
                'The photo album could not be created.',
                recoverable=True,
            )
        return AssetCollection(
            title=data.get('title', title),
            identifier=data.get('identifier', ''),
            count=0,
            collection_type='album'
        )
        
    except Exception as error:
        _legacy_failure('create_album', error)


def get_screenshots_album():
    """
    获取包含屏幕截图的智能相册
    
    返回:
        AssetCollection对象，失败返回None
    """
    require('photos', operation='query the screenshots album')
    return _legacy_single_collection(
        'photos_get_screenshots_album_json',
        'get_screenshots_album', '屏幕截图',
    )


def get_recently_added_album():
    """
    获取最近添加的智能相册
    
    返回:
        AssetCollection对象，失败返回None
    """
    require('photos', operation='query the recently added album')
    return _legacy_single_collection(
        'photos_get_recently_added_album_json',
        'get_recently_added_album', '最近添加',
    )


def get_selfies_album():
    """
    获取自拍照片的智能相册
    
    返回:
        AssetCollection对象，失败返回None
    """
    require('photos', operation='query the selfies album')
    return _legacy_single_collection(
        'photos_get_selfies_album_json', 'get_selfies_album', '自拍',
    )


def get_favorites():
    """
    获取所有标记为喜欢的照片
    
    返回:
        list of Asset对象
    """
    # Compatibility path; large libraries should page and filter incrementally.
    all_assets = get_assets(media_type='photo', limit=0)
    return [asset for asset in all_assets if asset.is_favorite]


def get_count(media_type='photo'):
    """
    获取照片库中的资源总数
    
    参数:
        media_type (str): 'photo', 'video', 或 'all'
    
    返回:
        int: 资源数量
    """
    # Prefer the bounded R7 total, but preserve old-binary compatibility.
    try:
        return get_assets_page(media_type, limit=1).total
    except AppUIError as error:
        if error.code != 'bridge_unavailable':
            raise
        return len(get_assets(media_type=media_type, limit=0))


def get_recent_images(count=10):
    """
    获取最近的照片（get_assets的快捷方式）
    
    参数:
        count (int): 要获取的数量
    
    返回:
        list of Asset对象
    """
    return get_assets(media_type='photo', limit=count)


def get_image(asset, original=True):
    """
    从Asset对象获取图片（Asset.get_image()的快捷函数）
    
    参数:
        asset: Asset对象
        original (bool): 是否获取原始图片
    
    返回:
        PIL.Image对象或None
    """
    if isinstance(asset, Asset):
        return asset.get_image(original=original)
    return None


# MARK: - 兼容性检查

def is_available():
    """检查photos模块是否可用"""
    return bool(_init_lib())


# 模块初始化时自动加载库
_init_lib()

# 导出所有公开API
__all__ = [
    # 核心API
    'pick_image',
    'capture_image', 
    'save_image',
    'save_video',
    'get_assets',
    'pick_asset',
    'get_image',
    'authorization_status',
    'request_authorization',
    'request_authorization_async',
    'get_assets_page',
    'get_assets_page_async',
    'get_asset_image',
    'get_asset_image_async',
    'delete_assets',
    'delete_assets_async',
    'set_favorite',
    'set_favorite_async',
    'set_hidden',
    'set_hidden_async',
    'add_assets_to_album',
    'add_assets_to_album_async',
    'remove_assets_from_album',
    'remove_assets_from_album_async',
    'change_token',
    'changes_since',
    'observe_changes',
    # 类
    'Asset',
    'AssetCollection',
    'AssetPage',
    # 相册管理
    'get_albums',
    'get_smart_albums',
    'get_moments',
    'create_album',
    'get_screenshots_album',
    'get_recently_added_album',
    'get_selfies_album',
    # 便捷函数
    'pick_image_base64',
    'capture_image_base64',
    'image_to_base64',
    'base64_to_image',
    'get_favorites',
    'get_count',
    'get_recent_images',
    # 辅助函数
    'get_image_size',
    'get_metadata',
    'is_available'
]
