"""media_composer — merge clips and export composed video (AVFoundation)."""

import ctypes
import json

from appui_resources import resolve_file_resource
from miniapp_security import require
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'merge_videos', 'merge_audio', 'export', 'merge_videos_async',
    'merge_audio_async', 'export_async', 'MediaComposerError',
]

_lib = None


class MediaComposerError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.media_composer_invoke_json.restype = ctypes.c_void_p
        _lib.media_composer_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.media_composer_free_string.restype = None
        _lib.media_composer_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise MediaComposerError('Native media_composer bridge is unavailable.')
    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ptr = lib.media_composer_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise MediaComposerError('Native media_composer bridge returned no response.')
    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.media_composer_free_string(ptr)
    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise MediaComposerError(response.get('error') or 'Media composer operation failed.', code=response.get('code'))


def merge_videos(paths, output_path):
    """Concatenate video files in order and write to ``output_path``."""
    require('media', operation='compose video')
    paths = list(paths)
    if not 1 <= len(paths) <= 64:
        raise ValueError('paths must contain between 1 and 64 files')
    paths = [
        resolve_file_resource(
            path,
            operation='read media composer input',
            access='read',
            must_exist=True,
        )
        for path in paths
    ]
    output_path = resolve_file_resource(
        output_path,
        operation='write media composer output',
        access='write',
    )
    result = _invoke('merge_videos', {'paths': paths, 'output_path': output_path})
    return result.get('path', output_path) if isinstance(result, dict) else output_path


def merge_audio(video_path, audio_path, output_path):
    """Replace or add an audio track on a video."""
    require('media', operation='compose audio and video')
    video_path = resolve_file_resource(
        video_path, operation='read video input', access='read', must_exist=True,
    )
    audio_path = resolve_file_resource(
        audio_path, operation='read audio input', access='read', must_exist=True,
    )
    output_path = resolve_file_resource(
        output_path,
        operation='write media composer output',
        access='write',
    )
    result = _invoke('merge_audio', {
        'video_path': video_path, 'audio_path': audio_path, 'output_path': output_path,
    })
    return result.get('path', output_path) if isinstance(result, dict) else output_path


def export(input_path, output_path, format='mp4'):
    """Transcode/export a media file to another format."""
    require('media', operation='export media')
    input_path = resolve_file_resource(
        input_path, operation='read media input', access='read', must_exist=True,
    )
    output_path = resolve_file_resource(
        output_path,
        operation='write media composer output',
        access='write',
    )
    format = str(format).strip().lower()
    if format not in {'mp4', 'mov', 'm4v'}:
        raise ValueError("format must be 'mp4', 'mov', or 'm4v'")
    result = _invoke('export', {'input_path': input_path, 'output_path': output_path, 'format': format})
    return result.get('path', output_path) if isinstance(result, dict) else output_path


def _async_export(operation, prepare, *, budget=None):
    effective = constrained_budget(
        budget,
        max_bytes=256 * 1024 * 1024,
        timeout_seconds=120,
        max_concurrent=2,
    )
    operation_box = {'id': None}

    def cancel():
        operation_id = operation_box.get('id')
        if operation_id:
            _invoke('cancel', {'operation_id': operation_id})

    def worker(report):
        operation_box['id'] = report.operation_id
        payload = prepare()
        payload.update({
            'operation_id': report.operation_id,
            'max_output_bytes': effective.max_bytes or 256 * 1024 * 1024,
            'timeout_seconds': effective.timeout_seconds or 120,
        })
        result = _invoke(operation, payload)
        return result.get('path') if isinstance(result, dict) else result

    return _submit_operation(
        'media_composer', operation, worker, cancel=cancel, budget=effective
    )


def merge_videos_async(paths, output_path, *, budget=None):
    paths = list(paths)
    if not 1 <= len(paths) <= 64:
        raise ValueError('paths must contain between 1 and 64 files')

    def prepare():
        require('media', operation='compose video')
        return {
            'paths': [resolve_file_resource(
                path, operation='read media composer input', access='read',
                must_exist=True,
            ) for path in paths],
            'output_path': resolve_file_resource(
                output_path, operation='write media composer output', access='write',
            ),
        }
    return _async_export('merge_videos', prepare, budget=budget)


def merge_audio_async(video_path, audio_path, output_path, *, budget=None):
    def prepare():
        require('media', operation='compose audio and video')
        return {
            'video_path': resolve_file_resource(
                video_path, operation='read video input', access='read', must_exist=True,
            ),
            'audio_path': resolve_file_resource(
                audio_path, operation='read audio input', access='read', must_exist=True,
            ),
            'output_path': resolve_file_resource(
                output_path, operation='write media composer output', access='write',
            ),
        }
    return _async_export('merge_audio', prepare, budget=budget)


def export_async(input_path, output_path, format='mp4', *, budget=None):
    format = str(format).strip().lower()
    if format not in {'mp4', 'mov', 'm4v'}:
        raise ValueError("format must be 'mp4', 'mov', or 'm4v'")

    def prepare():
        require('media', operation='export media')
        return {
            'input_path': resolve_file_resource(
                input_path, operation='read media input', access='read', must_exist=True,
            ),
            'output_path': resolve_file_resource(
                output_path, operation='write media composer output', access='write',
            ),
            'format': format,
        }
    return _async_export('export', prepare, budget=budget)
