"""
pdf — create, read, render, and preview PDF documents (PDFKit / QuickLook).

Usage::

    import pdf

    # Create
    pdf.create_from_text('/tmp/note.pdf', 'Hello\\nWorld', title='Note')
    pdf.create_from_images('/tmp/album.pdf', ['/tmp/a.jpg', '/tmp/b.jpg'])
    pdf.from_html('<h1>Report</h1>', '/tmp/report.pdf')

    # Read
    text = pdf.extract_text('/tmp/note.pdf')
    meta = pdf.info('/tmp/note.pdf')        # {'page_count', 'title', ...}
    png  = pdf.page_image('/tmp/note.pdf', 0)

    # Preview (presents a native QuickLook viewer)
    pdf.preview('/tmp/note.pdf')
"""

import base64
import ctypes
import json
import math

from appui_resources import resolve_file_resource
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation

__all__ = [
    'create_from_text', 'create_from_images', 'from_html',
    'extract_text', 'info', 'page_image', 'preview',
    'create_from_text_async', 'create_from_images_async', 'from_html_async',
    'extract_text_async', 'info_async', 'page_image_async', 'preview_async',
    'PDFError',
]

_lib = None


class PDFError(RuntimeError):
    """Raised when a PDF operation fails."""

    def __init__(self, message, code=None, domain='PDFBridge'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.pdf_invoke_json.restype = ctypes.c_void_p
        _lib.pdf_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.pdf_free_string.restype = None
        _lib.pdf_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise PDFError('Native pdf bridge is unavailable.')

    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    ptr = lib.pdf_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise PDFError('Native pdf bridge returned no response.')

    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.pdf_free_string(ptr)

    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise PDFError(
        response.get('error') or 'PDF operation failed.',
        code=response.get('code'),
        domain=response.get('domain') or 'PDFBridge',
    )


def create_from_text(path, text, title=None):
    """Create a PDF file from plain text and return its path."""
    if not isinstance(text, str):
        raise TypeError('text must be a string')
    if len(text.encode('utf-8')) > 4 * 1024 * 1024:
        raise ValueError('text is limited to 4 MiB')
    if title is not None and not isinstance(title, str):
        raise TypeError('title must be a string or None')
    if title is not None and len(title.encode('utf-8')) > 2 * 1024:
        raise ValueError('title is limited to 2 KiB')
    path = resolve_file_resource(path, operation='write PDF', access='write')
    result = _invoke('create_from_text', {'path': path, 'text': text, 'title': title})
    return result.get('path', path) if isinstance(result, dict) else path


def create_from_images(path, image_paths):
    """Create a PDF (one image per page) from a list of image file paths."""
    path = resolve_file_resource(path, operation='write PDF', access='write')
    image_paths = list(image_paths)
    if not 1 <= len(image_paths) <= 256:
        raise ValueError('image_paths must contain between 1 and 256 files')
    image_paths = [
        resolve_file_resource(
            image_path,
            operation='read PDF source image',
            access='read',
            must_exist=True,
        )
        for image_path in image_paths
    ]
    result = _invoke('create_from_images', {'path': path, 'images': image_paths})
    return result.get('path', path) if isinstance(result, dict) else path


def from_html(html, path):
    """Render an HTML string to a PDF file and return its path."""
    if not isinstance(html, str):
        raise TypeError('html must be a string')
    if len(html.encode('utf-8')) > 2 * 1024 * 1024:
        raise ValueError('html is limited to 2 MiB')
    path = resolve_file_resource(path, operation='write PDF', access='write')
    result = _invoke('from_html', {'html': html, 'path': path})
    return result.get('path', path) if isinstance(result, dict) else path


def extract_text(path):
    """Return the full text content of a PDF as a string."""
    path = resolve_file_resource(
        path, operation='read PDF', access='read', must_exist=True,
    )
    result = _invoke('extract_text', {'path': path})
    return result.get('text', '') if isinstance(result, dict) else str(result or '')


def info(path):
    """Return PDF metadata: ``{'page_count', 'title', 'author', 'encrypted'}``."""
    path = resolve_file_resource(
        path, operation='read PDF', access='read', must_exist=True,
    )
    return _invoke('info', {'path': path})


def page_image(path, index=0, scale=2.0):
    """Render a single page to PNG and return the raw image ``bytes``."""
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError('index must be a nonnegative integer')
    scale = float(scale)
    if not math.isfinite(scale) or not 0.1 <= scale <= 4:
        raise ValueError('scale must be between 0.1 and 4')
    path = resolve_file_resource(
        path, operation='read PDF', access='read', must_exist=True,
    )
    result = _invoke('page_image', {'path': path, 'index': index, 'scale': scale})
    encoded = result.get('image_base64', '') if isinstance(result, dict) else ''
    if not encoded:
        raise PDFError('Failed to render PDF page.')
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise PDFError('Native PDF renderer returned invalid image data.', 'invalid_response') from exc


def preview(path):
    """Present a native QuickLook preview of the PDF. Returns ``True`` on success."""
    path = resolve_file_resource(
        path, operation='preview PDF', access='read', must_exist=True,
    )
    result = _invoke('preview', {'path': path})
    return bool(result.get('presented', True)) if isinstance(result, dict) else True


def _pdf_async(command, payload_factory, transform, *, budget=None, default_bytes=64 * 1024 * 1024):
    effective = constrained_budget(
        budget,
        max_bytes=default_bytes,
        timeout_seconds=35,
        max_concurrent=4,
    )
    operation_box = {'id': None}

    def cancel():
        if operation_box['id']:
            _invoke('cancel', {'operation_id': operation_box['id']})

    def worker(report):
        operation_box['id'] = report.operation_id
        payload = payload_factory()
        maximum = min(effective.max_bytes or default_bytes, 256 * 1024 * 1024)
        payload.update({
            'operation_id': report.operation_id,
            'max_input_bytes': maximum,
            'max_output_bytes': maximum,
            'max_result_bytes': min(maximum, 32 * 1024 * 1024),
        })
        return transform(_invoke(command, payload))

    return _submit_operation(
        'pdf', command, worker, cancel=cancel, budget=effective
    )


def create_from_text_async(path, text, title=None, *, budget=None):
    if not isinstance(text, str) or len(text.encode('utf-8')) > 4 * 1024 * 1024:
        raise ValueError('text must be a string limited to 4 MiB')
    if title is not None and not isinstance(title, str):
        raise TypeError('title must be a string or None')
    if title is not None and len(title.encode('utf-8')) > 2 * 1024:
        raise ValueError('title is limited to 2 KiB')
    return _pdf_async(
        'create_from_text',
        lambda: {
            'path': resolve_file_resource(path, operation='write PDF', access='write'),
            'text': text, 'title': title,
        },
        lambda result: result.get('path') if isinstance(result, dict) else result,
        budget=budget,
    )


def create_from_images_async(path, image_paths, *, budget=None):
    image_paths = list(image_paths)
    if not 1 <= len(image_paths) <= 256:
        raise ValueError('image_paths must contain between 1 and 256 files')
    return _pdf_async(
        'create_from_images',
        lambda: {
            'path': resolve_file_resource(path, operation='write PDF', access='write'),
            'images': [resolve_file_resource(
                item, operation='read PDF source image', access='read', must_exist=True,
            ) for item in image_paths],
        },
        lambda result: result.get('path') if isinstance(result, dict) else result,
        budget=budget,
    )


def from_html_async(html, path, *, budget=None):
    if not isinstance(html, str) or len(html.encode('utf-8')) > 2 * 1024 * 1024:
        raise ValueError('html must be a string limited to 2 MiB')
    return _pdf_async(
        'from_html',
        lambda: {
            'html': html,
            'path': resolve_file_resource(path, operation='write PDF', access='write'),
        },
        lambda result: result.get('path') if isinstance(result, dict) else result,
        budget=budget,
    )


def _read_payload(path):
    return {'path': resolve_file_resource(
        path, operation='read PDF', access='read', must_exist=True,
    )}


def extract_text_async(path, *, budget=None):
    return _pdf_async(
        'extract_text', lambda: _read_payload(path),
        lambda result: result.get('text', '') if isinstance(result, dict) else str(result or ''),
        budget=budget, default_bytes=256 * 1024 * 1024,
    )


def info_async(path, *, budget=None):
    return _pdf_async(
        'info', lambda: _read_payload(path), lambda result: result,
        budget=budget, default_bytes=256 * 1024 * 1024,
    )


def page_image_async(path, index=0, scale=2.0, *, budget=None):
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError('index must be a nonnegative integer')
    scale = float(scale)
    if not math.isfinite(scale) or not 0.1 <= scale <= 4:
        raise ValueError('scale must be between 0.1 and 4')

    def transform(result):
        encoded = result.get('image_base64', '') if isinstance(result, dict) else ''
        if not encoded:
            raise PDFError('Failed to render PDF page.', 'render_failed')
        return base64.b64decode(encoded, validate=True)

    return _pdf_async(
        'page_image',
        lambda: dict(_read_payload(path), index=index, scale=scale),
        transform, budget=budget, default_bytes=256 * 1024 * 1024,
    )


def preview_async(path, *, budget=None):
    return _pdf_async(
        'preview',
        lambda: {'path': resolve_file_resource(
            path, operation='preview PDF', access='read', must_exist=True,
        )},
        lambda result: bool(result.get('presented', False)) if isinstance(result, dict) else False,
        budget=budget, default_bytes=256 * 1024 * 1024,
    )
