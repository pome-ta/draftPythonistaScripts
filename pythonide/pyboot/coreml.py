"""
coreml — Core ML model inference.

Usage::

    import coreml

    models = coreml.list_models()
    model = coreml.load_model("MobileNetV2")
    result = coreml.predict_image(model, "photo.jpg")
"""

import ctypes
import json
import os
from appui_resources import FileResource, resolve_file_resource
from native_module_runtime import constrained_budget
from native_module_runtime import submit as _submit_operation
from native_bridge_string import configure_owned_results

__all__ = [
    'list_models', 'load_model', 'predict_image', 'model_info',
    'unload_model', 'list_models_async', 'load_model_async',
    'predict_image_async', 'model_info_async', 'ModelHandle', 'CoreMLError',
]

_lib = None


class CoreMLError(RuntimeError):
    def __init__(self, message, code='operation_failed', domain='CoreML'):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        configure_owned_results(
            _lib,
            'coreml_list_models',
            'coreml_predict_image',
            'coreml_predict_image_r7',
            'coreml_model_info',
        )
        _lib.coreml_list_models.argtypes = []
        _lib.coreml_load_model.restype = ctypes.c_bool
        _lib.coreml_load_model.argtypes = [ctypes.c_char_p]
        _lib.coreml_load_model_r7.restype = ctypes.c_bool
        _lib.coreml_load_model_r7.argtypes = [ctypes.c_char_p, ctypes.c_int64]
        _lib.coreml_predict_image.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.coreml_predict_image_r7.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int64,
        ]
        _lib.coreml_unload_model.restype = ctypes.c_bool
        _lib.coreml_unload_model.argtypes = [ctypes.c_char_p]
        _lib.coreml_cancel_operation.restype = ctypes.c_bool
        _lib.coreml_cancel_operation.argtypes = [ctypes.c_char_p]
        _lib.coreml_model_info.argtypes = [ctypes.c_char_p]
    except Exception:
        _lib = None
    return _lib


def _enc(s):
    return s.encode('utf-8') if isinstance(s, str) else s


def _require_bridge():
    lib = _init_lib()
    if not lib:
        raise CoreMLError('Core ML bridge not available', 'bridge_unavailable')
    return lib


def list_models():
    """Return list of available model names."""
    lib = _init_lib()
    if lib is None:
        return []
    raw = lib.coreml_list_models()
    if raw:
        return json.loads(raw.decode('utf-8'))
    return []


class ModelHandle:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return f"<CoreMLModel '{self.name}'>"

    def to_dict(self):
        return {'name': self.name, 'kind': 'coreml_model'}

    def close(self):
        return unload_model(self)


_ModelHandle = ModelHandle


def _model_name(name):
    if isinstance(name, FileResource) or os.path.isabs(os.fspath(name)):
        return resolve_file_resource(
            name,
            operation='read Core ML model bundle',
            access='read',
            must_exist=True,
            allow_directory=True,
        )
    if not isinstance(name, str) or not name.strip():
        raise ValueError('model name must be a non-empty string or FileResource')
    return name.strip()


def load_model(name):
    """Load a Core ML model by name. Returns a model handle."""
    name = _model_name(name)
    lib = _init_lib()
    if lib is None:
        raise CoreMLError("Core ML bridge not available", 'bridge_unavailable')
    ok = lib.coreml_load_model(_enc(name))
    if not ok:
        raise CoreMLError(f"Model '{name}' was not found or exceeded host limits", 'model_load_failed')
    return ModelHandle(name)


def predict_image(model, image_path):
    """Run image classification on the given model. Returns top-5 results as list of dicts."""
    image_path = resolve_file_resource(
        image_path,
        operation='read Core ML prediction image',
        access='read',
        must_exist=True,
    )
    lib = _init_lib()
    if lib is None:
        raise CoreMLError("Core ML bridge not available", 'bridge_unavailable')
    name = model.name if hasattr(model, 'name') else str(model)
    raw = lib.coreml_predict_image(_enc(name), _enc(image_path))
    if raw:
        resp = json.loads(raw.decode('utf-8'))
        if isinstance(resp, dict):
            if not resp.get('success', True):
                raise CoreMLError(resp.get('error', 'Prediction failed'), resp.get('code') or 'prediction_failed')
            rows = list(resp.get('predictions', []))
            for row in rows:
                if isinstance(row, dict):
                    identifier = row.get('identifier', row.get('label'))
                    if identifier is not None:
                        row.setdefault('identifier', identifier)
                        row.setdefault('label', identifier)
            return rows
        return resp
    return []


def model_info(model):
    """Return metadata dict for a loaded model."""
    lib = _init_lib()
    if lib is None:
        raise CoreMLError("Core ML bridge not available", 'bridge_unavailable')
    name = model.name if hasattr(model, 'name') else str(model)
    raw = lib.coreml_model_info(_enc(name))
    if raw:
        return json.loads(raw.decode('utf-8'))
    return {}


def unload_model(model):
    """Release one model from the current MiniApp owner's native cache."""
    lib = _init_lib()
    if lib is None:
        return False
    name = model.name if hasattr(model, 'name') else str(model)
    return bool(lib.coreml_unload_model(_enc(name)))


def list_models_async(*, budget=None):
    def worker(report):
        _require_bridge()
        return list_models()
    return _submit_operation(
        'coreml', 'list_models', worker,
        budget=constrained_budget(
            budget,
            max_bytes=256 * 1024,
            timeout_seconds=10,
            max_concurrent=2,
        ),
    )


def load_model_async(name, *, budget=None):
    effective = constrained_budget(
        budget,
        max_bytes=256 * 1024 * 1024,
        timeout_seconds=60,
        max_concurrent=2,
    )

    def worker(report):
        resolved = _model_name(name)
        lib = _init_lib()
        if lib is None:
            raise CoreMLError('Core ML bridge not available', 'bridge_unavailable')
        if not lib.coreml_load_model_r7(
            _enc(resolved), effective.max_bytes or 256 * 1024 * 1024
        ):
            raise CoreMLError(
                'The model could not be loaded within the owner and byte budgets.',
                'model_load_failed',
            )
        return ModelHandle(resolved)

    return _submit_operation('coreml', 'load_model', worker, budget=effective)


def predict_image_async(model, image_path, *, budget=None):
    effective = constrained_budget(
        budget,
        max_bytes=64 * 1024 * 1024,
        timeout_seconds=35,
        max_concurrent=2,
    )
    operation_box = {'id': None}

    def cancel():
        if operation_box['id']:
            lib = _init_lib()
            if lib is not None:
                lib.coreml_cancel_operation(_enc(operation_box['id']))

    def worker(report):
        operation_box['id'] = report.operation_id
        resolved = resolve_file_resource(
            image_path,
            operation='read Core ML prediction image',
            access='read',
            must_exist=True,
        )
        lib = _init_lib()
        if lib is None:
            raise CoreMLError('Core ML bridge not available', 'bridge_unavailable')
        name = model.name if hasattr(model, 'name') else str(model)
        raw = lib.coreml_predict_image_r7(
            _enc(name), _enc(resolved), _enc(report.operation_id),
            effective.max_bytes or 64 * 1024 * 1024,
        )
        if not raw:
            raise CoreMLError('Core ML returned no response', 'empty_response')
        response = json.loads(raw.decode('utf-8'))
        if not response.get('success', True):
            raise CoreMLError(
                response.get('error') or 'Prediction failed',
                response.get('code') or 'prediction_failed',
            )
        rows = list(response.get('predictions', []))
        for row in rows:
            if isinstance(row, dict):
                identifier = row.get('identifier', row.get('label'))
                row.setdefault('identifier', identifier)
                row.setdefault('label', identifier)
        return rows

    return _submit_operation(
        'coreml', 'predict_image', worker, cancel=cancel, budget=effective
    )


def model_info_async(model, *, budget=None):
    return _submit_operation(
        'coreml', 'model_info', lambda report: model_info(model),
        budget=constrained_budget(
            budget,
            max_bytes=512 * 1024,
            timeout_seconds=10,
            max_concurrent=2,
        ),
    )
