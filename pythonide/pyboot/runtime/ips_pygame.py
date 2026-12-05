import binascii
import ctypes
import json
import os
import struct
import sys
import threading
import time
import zlib


_LIB = None
_LIB_ERROR = None
_MAIN_CALLBACK_TYPE = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_int64)
_PATCH_MARKER = "_pythonide_ios_cooperative_patched"
_MAIN_CALL_LOCK = threading.Lock()
_MAIN_CALLS = {}
_NEXT_MAIN_CALL_ID = 1
_LAST_REVEAL_AT = 0.0
_USE_FRAME_HOST = False
_LAST_FRAME_AT = 0.0
_FRAME_ERROR_REPORTED = False
_INPUT_ERROR_REPORTED = False
_AUDIO_ERROR_REPORTED = False
_LOGICAL_DISPLAY_SURFACE = None
_LOGICAL_DISPLAY_SIZE = None
_PRESENTED_RGBA = None
_ASSET_CASE_WARNINGS = set()
_ASSET_CASE_WARNINGS_LOCK = threading.Lock()
_INPUT_EVENT_FIELDS = 8
_INPUT_EVENT_CAPACITY = 512
_INPUT_KIND_KEYDOWN = 10
_INPUT_KIND_KEYUP = 11
_INPUT_BUFFER_TYPE = ctypes.c_int32 * (_INPUT_EVENT_FIELDS * _INPUT_EVENT_CAPACITY)
_MOUSE_POS = (0, 0)
_MOUSE_REL = (0, 0)
_MOUSE_BUTTONS = [0, 0, 0]
_PRIMARY_FINGER = None
_VIRTUAL_KEYS_DOWN = set()
_VIRTUAL_CONTROLS_DOWN = set()
_VIRTUAL_JOYSTICK = None
_GL_CONTEXT = None
_SDL = None
_PERFORMANCE_DIAGNOSTICS_ENABLED = None
_PERFORMANCE_EVENT_LOCK = threading.Lock()
_NEXT_PERFORMANCE_OPERATION_ID = 1
_NEXT_FRAME_SEQUENCE = 1

_PERFORMANCE_PHASE_INSTANT = 0
_PERFORMANCE_PHASE_BEGAN = 1
_PERFORMANCE_PHASE_ENDED = 2
_PERFORMANCE_DISPLAY_SET_MODE = 1
_PERFORMANCE_PRESENT = 2
_PERFORMANCE_FRAME_SERIALIZATION = 3
_PERFORMANCE_SURFACE_CREATE = 4
_PERFORMANCE_TRANSFORM_SCALE = 5
_PERFORMANCE_TRANSFORM_SMOOTHSCALE = 6
_PERFORMANCE_IMAGE_LOAD = 7
_PERFORMANCE_AUDIO_PREPARE = 8
_PERFORMANCE_MIXER_INIT = 9
_PERFORMANCE_SOUND_LOAD = 10
_PERFORMANCE_MUSIC_LOAD = 11
_PERFORMANCE_PYGAME_INIT = 12
_PERFORMANCE_FRAME_WAIT = 13
_PERFORMANCE_LARGE_SURFACE_BYTES = 1024 * 1024


def _enabled():
    return os.environ.get("PYTHONIDE_PYGAME_IOS_COOPERATIVE", "1") != "0"


def _safe_getattr(obj, name, default=None):
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def _safe_setattr(obj, name, value):
    try:
        setattr(obj, name, value)
        return True
    except Exception:
        return False


def _native_performance_diagnostics_enabled():
    global _PERFORMANCE_DIAGNOSTICS_ENABLED
    if _PERFORMANCE_DIAGNOSTICS_ENABLED is not None:
        return _PERFORMANCE_DIAGNOSTICS_ENABLED
    lib = _native_lib()
    getter = getattr(lib, "pygame_ios_performance_diagnostics_enabled", None) if lib else None
    if not callable(getter):
        _PERFORMANCE_DIAGNOSTICS_ENABLED = False
        return False
    try:
        _PERFORMANCE_DIAGNOSTICS_ENABLED = bool(getter())
    except Exception:
        _PERFORMANCE_DIAGNOSTICS_ENABLED = False
    return _PERFORMANCE_DIAGNOSTICS_ENABLED


def _next_performance_operation_id():
    global _NEXT_PERFORMANCE_OPERATION_ID
    with _PERFORMANCE_EVENT_LOCK:
        identifier = _NEXT_PERFORMANCE_OPERATION_ID
        _NEXT_PERFORMANCE_OPERATION_ID += 1
    return identifier


def _next_frame_sequence():
    global _NEXT_FRAME_SEQUENCE
    with _PERFORMANCE_EVENT_LOCK:
        sequence = _NEXT_FRAME_SEQUENCE
        _NEXT_FRAME_SEQUENCE += 1
    return sequence


def _reset_performance_trace_state():
    global _NEXT_PERFORMANCE_OPERATION_ID, _NEXT_FRAME_SEQUENCE
    with _PERFORMANCE_EVENT_LOCK:
        _NEXT_PERFORMANCE_OPERATION_ID = 1
        _NEXT_FRAME_SEQUENCE = 1


def _native_performance_event(kind, phase, identifier, width=0, height=0, byte_count=0):
    if not _native_performance_diagnostics_enabled():
        return 0
    lib = _native_lib()
    record = getattr(lib, "pygame_ios_performance_event", None) if lib else None
    if not callable(record):
        return 0
    try:
        return int(
            record(
                int(kind),
                int(phase),
                int(identifier),
                max(0, int(width or 0)),
                max(0, int(height or 0)),
                max(0, int(byte_count or 0)),
            )
        )
    except Exception:
        return 0


def _performance_begin(kind, *, identifier=None, width=0, height=0, byte_count=0):
    if not _native_performance_diagnostics_enabled():
        return 0
    if identifier is None:
        identifier = _next_performance_operation_id()
    _native_performance_event(
        kind,
        _PERFORMANCE_PHASE_BEGAN,
        identifier,
        width,
        height,
        byte_count,
    )
    return identifier


def _performance_end(kind, identifier, *, width=0, height=0, byte_count=0):
    if not identifier:
        return 0
    return _native_performance_event(
        kind,
        _PERFORMANCE_PHASE_ENDED,
        identifier,
        width,
        height,
        byte_count,
    )


def _performance_size(size):
    try:
        width, height = size
        width = max(0, int(width))
        height = max(0, int(height))
        return width, height, width * height * 4
    except Exception:
        return 0, 0, 0


def _performance_asset_byte_count(args, kwargs, keyword_names=()):
    candidate = args[0] if args else None
    if candidate is None:
        for name in keyword_names:
            if name in kwargs:
                candidate = kwargs[name]
                break
    path = _asset_path_text(candidate)
    if path is None:
        return 0
    try:
        return max(0, int(os.path.getsize(path)))
    except Exception:
        return 0


def _native_performance_snapshot():
    lib = _native_lib()
    getter = getattr(lib, "pygame_ios_performance_snapshot_json", None) if lib else None
    releaser = getattr(lib, "pygame_ios_performance_free_string", None) if lib else None
    if not callable(getter) or not callable(releaser):
        return {"enabled": False}
    pointer = None
    try:
        pointer = getter()
        if not pointer:
            return {"enabled": _native_performance_diagnostics_enabled()}
        payload = ctypes.string_at(pointer).decode("utf-8", errors="replace")
        value = json.loads(payload)
        return value if isinstance(value, dict) else {"enabled": False}
    except Exception:
        return {"enabled": _native_performance_diagnostics_enabled()}
    finally:
        if pointer:
            try:
                releaser(pointer)
            except Exception:
                pass


def _is_missing_pygame_module(module):
    return bool(_safe_getattr(module, "_NOT_IMPLEMENTED_", False))


def _safe_pygame_module(pygame, module_name):
    module = sys.modules.get(f"pygame.{module_name}")
    if module is not None and not _is_missing_pygame_module(module):
        return module
    module = _safe_getattr(pygame, module_name, None)
    if module is None or _is_missing_pygame_module(module):
        return None
    return module


def _force_frame_host_enabled():
    return os.environ.get("PYTHONIDE_PYGAME_FORCE_FRAME_HOST", "1") != "0"


def _configure_sdl_audio_environment():
    # CoreAudio's default playback category mixes with other apps.
    os.environ.setdefault("SDL_AUDIODRIVER", "coreaudio")


def _native_prepare_audio():
    lib = _native_lib()
    if not lib:
        return 0
    prepare = getattr(lib, "pygame_ios_prepare_audio", None)
    if prepare is None:
        return 0
    try:
        return int(prepare())
    except Exception:
        return 0


def _release_audio():
    release = getattr(_native_lib(), "pygame_ios_release_audio", None)
    if release:
        release()


def _prepare_audio_for_pygame():
    global _AUDIO_ERROR_REPORTED
    operation_id = _performance_begin(_PERFORMANCE_AUDIO_PREPARE)
    try:
        _configure_sdl_audio_environment()
        prepared = _native_prepare_audio()
        if prepared <= 0 and not _AUDIO_ERROR_REPORTED:
            _AUDIO_ERROR_REPORTED = True
            try:
                sys.stderr.write(
                    "[PythonIDE][pygame] iOS audio session could not be prepared; "
                    "pygame mixer playback may be silent.\n"
                )
            except Exception:
                pass
        return prepared
    finally:
        _performance_end(_PERFORMANCE_AUDIO_PREPARE, operation_id)


def _native_pump(seconds=0.001):
    lib = _native_lib()
    if not lib:
        return False
    try:
        return bool(lib.pygame_ios_pump_run_loop(float(seconds)))
    except Exception:
        return False


def _native_reveal(force=False):
    global _LAST_REVEAL_AT
    lib = _native_lib()
    if not lib:
        return 0
    now = time.monotonic()
    if not force and now - _LAST_REVEAL_AT < 0.25:
        return 0
    _LAST_REVEAL_AT = now
    try:
        present = getattr(lib, "pygame_ios_present_sdl_window", None)
        if present is not None and sys.platform == "ios":
            # SDL supplies a borrowed UIWindow capsule even when it has no scene.
            capsule = sys.modules["pygame.display"].get_wm_info().get("window")
            if capsule is not None:
                get_window = ctypes.pythonapi.PyCapsule_GetPointer
                get_window.argtypes = [ctypes.py_object, ctypes.c_char_p]
                get_window.restype = ctypes.c_void_p
                return int(present(get_window(capsule, b"window")))
        revealed = int(lib.pygame_ios_reveal_sdl_windows())
    except Exception:
        return 0
    return revealed


def _native_hide_display():
    lib = _native_lib()
    if not lib:
        return 0
    try:
        return int(lib.pygame_ios_display_hide())
    except Exception:
        return 0


def _native_reset_display():
    _reset_performance_trace_state()
    lib = _native_lib()
    if not lib:
        return 0
    try:
        return int(lib.pygame_ios_display_reset())
    except Exception:
        return 0


def _display_size(pygame):
    try:
        surface = _LOGICAL_DISPLAY_SURFACE or pygame.display.get_surface()
        if surface is not None:
            width, height = surface.get_size()
            width = int(width)
            height = int(height)
            if width > 0 and height > 0:
                return width, height
    except Exception:
        pass
    return 1, 1


def _clamp_unit(value):
    try:
        value = float(value)
    except Exception:
        return 0.0
    return min(max(value, 0.0), 1.0)


def _key_unicode(key_code):
    try:
        key_code = int(key_code)
    except Exception:
        return ""
    if key_code == 13:
        return "\r"
    if 32 <= key_code <= 126:
        return chr(key_code)
    return ""


def _reset_input():
    global _MOUSE_POS, _MOUSE_REL, _PRIMARY_FINGER
    _PRIMARY_FINGER = None
    _MOUSE_POS = _MOUSE_REL = (0, 0)
    _MOUSE_BUTTONS[:] = [0, 0, 0]
    _VIRTUAL_KEYS_DOWN.clear()
    _VIRTUAL_CONTROLS_DOWN.clear()
    if _VIRTUAL_JOYSTICK is not None:
        _update_joystick_controls()


def _sdl():
    global _SDL
    if _SDL is None:
        from pathlib import Path
        app = next(path for path in Path(__file__).resolve().parents if path.suffix == ".app")
        lib = ctypes.CDLL(str(app / "Frameworks/SDL2.framework/SDL2"))
        ptr, integer = ctypes.c_void_p, ctypes.c_int
        for name, result, arguments in (
            ("SDL_GetHint", ctypes.c_char_p, [ctypes.c_char_p]),
            ("SDL_SetHint", integer, [ctypes.c_char_p, ctypes.c_char_p]),
            ("SDL_ResetHint", integer, [ctypes.c_char_p]),
            ("SDL_GetScancodeFromKey", integer, [integer]),
            ("SDL_GetKeyFromScancode", integer, [integer]),
            ("SDL_JoystickAttachVirtual", integer, [integer, integer, integer, integer]),
            ("SDL_JoystickDetachVirtual", integer, [integer]),
            ("SDL_JoystickOpen", ptr, [integer]),
            ("SDL_JoystickClose", None, [ptr]),
            ("SDL_JoystickInstanceID", integer, [ptr]),
            ("SDL_JoystickGetDeviceInstanceID", integer, [integer]),
            ("SDL_NumJoysticks", integer, []),
            ("SDL_JoystickSetVirtualAxis", integer, [ptr, integer, ctypes.c_int16]),
            ("SDL_JoystickSetVirtualButton", integer, [ptr, integer, ctypes.c_uint8]),
            ("SDL_JoystickUpdate", None, []),
            ("SDL_GL_GetCurrentContext", ptr, []),
            ("SDL_GL_GetDrawableSize", None, [ptr, ctypes.POINTER(integer), ctypes.POINTER(integer)]),
            ("SDL_GL_GetCurrentWindow", ptr, []),
            ("SDL_GL_MakeCurrent", integer, [ptr, ptr]),
            ("SDL_GetError", ctypes.c_char_p, []),
        ):
            function = getattr(lib, name)
            function.restype = result
            function.argtypes = arguments
        _SDL = lib
    return _SDL


def _sync_virtual_joystick(pygame):
    global _VIRTUAL_JOYSTICK
    bridge = _native_lib()
    requested = getattr(bridge, "pygame_ios_virtual_joystick_requested", None)
    if not requested or not requested() or not pygame.joystick.get_init():
        _close_virtual_joystick()
        return
    if _VIRTUAL_JOYSTICK is None:
        sdl = _sdl()
        index = sdl.SDL_JoystickAttachVirtual(1, 2, 3, 0)
        if index >= 0:
            handle = sdl.SDL_JoystickOpen(index)
            if handle:
                _VIRTUAL_JOYSTICK = (handle, sdl.SDL_JoystickInstanceID(handle))
            else:
                sdl.SDL_JoystickDetachVirtual(index)


def _close_virtual_joystick():
    global _VIRTUAL_JOYSTICK
    if _VIRTUAL_JOYSTICK is None:
        return
    handle, instance = _VIRTUAL_JOYSTICK
    _VIRTUAL_JOYSTICK = None
    _VIRTUAL_CONTROLS_DOWN.clear()
    sdl = _sdl()
    for index in range(sdl.SDL_NumJoysticks()):
        if sdl.SDL_JoystickGetDeviceInstanceID(index) == instance:
            sdl.SDL_JoystickClose(handle)
            sdl.SDL_JoystickDetachVirtual(index)
            break


def _update_joystick_controls():
    handle = _VIRTUAL_JOYSTICK[0]
    down = _VIRTUAL_CONTROLS_DOWN
    sdl = _sdl()
    # The UIKit game window receives the touch, while SDL's own window lacks focus.
    # Scope the SDL hint to dispatch of this foreground virtual control.
    hint = b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"
    previous = sdl.SDL_GetHint(hint)
    if previous != b"1":
        sdl.SDL_SetHint(hint, b"1")
    try:
        sdl.SDL_JoystickSetVirtualAxis(handle, 0, 32767 * ((1 in down) - (0 in down)))
        sdl.SDL_JoystickSetVirtualAxis(handle, 1, 32767 * ((3 in down) - (2 in down)))
        for button in range(3):
            sdl.SDL_JoystickSetVirtualButton(handle, button, int(4 + button in down))
        sdl.SDL_JoystickUpdate()
    finally:
        if previous is None:
            sdl.SDL_ResetHint(hint)
        elif previous != b"1":
            sdl.SDL_SetHint(hint, previous)


def _virtual_modifiers(pygame):
    modifiers = 0
    for name in ("LSHIFT", "RSHIFT", "LCTRL", "RCTRL", "LALT", "RALT", "LGUI", "RGUI"):
        if getattr(pygame, "K_" + name) in _VIRTUAL_KEYS_DOWN:
            modifiers |= getattr(pygame, "KMOD_" + name)
    return modifiers


def _refresh_gl_drawable():
    if _GL_CONTEXT is not None:
        _sdl().SDL_GL_GetDrawableSize(_GL_CONTEXT[0], None, None)


def _release_gl():
    global _GL_CONTEXT
    if _GL_CONTEXT is not None:
        window, context = _GL_CONTEXT
        _sdl().SDL_GL_MakeCurrent(window, None)
        _GL_CONTEXT = None


def _set_native_mode(pygame, original, args, kwargs, flags):
    global _GL_CONTEXT
    _release_gl()
    if not flags & pygame.OPENGL:
        return _call_on_main_thread(original, *args, **kwargs)
    sdl = _sdl()

    def create():
        screen = original(*args, **kwargs)
        window = sdl.SDL_GL_GetCurrentWindow()
        context = sdl.SDL_GL_GetCurrentContext()
        if not context or not window or sdl.SDL_GL_MakeCurrent(window, None) < 0:
            raise pygame.error("Could not release the new OpenGL ES context on the main thread")
        return screen, window, context

    screen, window, context = _call_on_main_thread(create)
    if sdl.SDL_GL_MakeCurrent(window, context) < 0:
        raise pygame.error(sdl.SDL_GetError().decode(errors="replace"))
    _GL_CONTEXT = (window, context)
    return screen


def _finger_event_attributes(pointer_id, x, y, dx, dy, width, height):
    safe_width = max(1, int(width))
    safe_height = max(1, int(height))
    return {
        "touch_id": 0,
        "finger_id": int(pointer_id),
        "x": _clamp_unit(float(x) / safe_width),
        "y": _clamp_unit(float(y) / safe_height),
        "dx": float(dx) / safe_width,
        "dy": float(dy) / safe_height,
    }


def _pillow_image_source(source):
    if isinstance(source, (str, bytes, os.PathLike)):
        return source
    seek = getattr(source, "seek", None)
    if callable(seek):
        try:
            seek(0)
        except Exception:
            pass
    return source


def _asset_path_text(value):
    if not isinstance(value, (str, bytes, os.PathLike)):
        return None
    try:
        text = os.fsdecode(value)
    except Exception:
        return None
    if not text or "\x00" in text or "://" in text:
        return None
    return text


def _resolve_case_insensitive_asset_path(value):
    requested = _asset_path_text(value)
    if requested is None:
        return None
    if os.path.exists(requested):
        return None

    if os.path.isabs(requested):
        base = os.path.sep
        relative = requested.lstrip(os.path.sep)
    else:
        base = os.getcwd()
        relative = requested

    parts = []
    for part in os.path.normpath(relative).split(os.path.sep):
        if not part or part == ".":
            continue
        parts.append(part)
    if not parts:
        return None

    current = base
    for part in parts:
        if part == "..":
            current = os.path.dirname(current)
            continue

        exact = os.path.join(current, part)
        if os.path.exists(exact):
            current = exact
            continue

        try:
            entries = os.listdir(current)
        except Exception:
            return None

        folded = part.casefold()
        matches = [entry for entry in entries if entry.casefold() == folded]
        if len(matches) != 1:
            return None
        current = os.path.join(current, matches[0])

    if os.path.exists(current):
        return current
    return None


def _resolve_call_asset_path(args, kwargs, positional_indexes=(0,), keyword_names=()):
    for index in positional_indexes:
        if len(args) <= index:
            continue
        resolved = _resolve_case_insensitive_asset_path(args[index])
        if resolved is None:
            continue
        new_args = list(args)
        new_args[index] = resolved
        return tuple(new_args), kwargs, args[index], resolved

    for name in keyword_names:
        if name not in kwargs:
            continue
        resolved = _resolve_case_insensitive_asset_path(kwargs[name])
        if resolved is None:
            continue
        new_kwargs = dict(kwargs)
        requested = new_kwargs[name]
        new_kwargs[name] = resolved
        return args, new_kwargs, requested, resolved

    return args, kwargs, None, None


def _warn_asset_case_mismatch(requested, resolved):
    requested_text = _asset_path_text(requested)
    if requested_text is None:
        try:
            requested_text = str(requested)
        except Exception:
            requested_text = "<unknown>"
    try:
        resolved_text = os.fsdecode(resolved)
    except Exception:
        resolved_text = str(resolved)

    key = (requested_text, resolved_text)
    with _ASSET_CASE_WARNINGS_LOCK:
        if key in _ASSET_CASE_WARNINGS:
            return
        _ASSET_CASE_WARNINGS.add(key)

    try:
        sys.stderr.write(
            "[PythonIDE][pygame] Asset path case mismatch; "
            f"requested {requested_text!r}, using {resolved_text!r}.\n"
        )
    except Exception:
        pass


def _call_with_asset_path_retry(callable_obj, args, kwargs, positional_indexes=(0,), keyword_names=()):
    resolved_args, resolved_kwargs, requested, resolved = _resolve_call_asset_path(
        args,
        kwargs,
        positional_indexes=positional_indexes,
        keyword_names=keyword_names,
    )
    if resolved is None:
        return None, False, None
    result = callable_obj(*resolved_args, **resolved_kwargs)
    _warn_asset_case_mismatch(requested, resolved)
    return result, True, resolved


def _asset_type(original, positional_indexes, keyword_names, performance_kind=0):
    if not isinstance(original, type) or original.__dict__.get("_pythonide_ios_wrapped"):
        return original

    class AssetMeta(type(original)):
        def __instancecheck__(cls, obj):
            return isinstance(obj, original) if cls is Asset else super().__instancecheck__(obj)

        def __subclasscheck__(cls, subclass):
            return issubclass(subclass, original) if cls is Asset else super().__subclasscheck__(subclass)

    class Asset(original, metaclass=AssetMeta):
        _pythonide_ios_wrapped = True
        _pythonide_original = original

        def __init__(self, *args, **kwargs):
            # Resolve only file arguments. Sound(buffer=...) retains the native buffer contract.
            resolved_args, resolved_kwargs, requested, resolved = _resolve_call_asset_path(
                args, kwargs, positional_indexes, keyword_names)
            size = _performance_asset_byte_count(args, kwargs, keyword_names) if performance_kind else 0
            operation = _performance_begin(performance_kind, byte_count=size) if performance_kind else 0
            try:
                super().__init__(*resolved_args, **resolved_kwargs)
                if resolved is not None:
                    _warn_asset_case_mismatch(requested, resolved)
            finally:
                if performance_kind:
                    _performance_end(performance_kind, operation, byte_count=size)

    Asset.__name__ = original.__name__
    Asset.__qualname__ = original.__qualname__
    Asset.__module__ = original.__module__
    Asset.__doc__ = original.__doc__
    return Asset


def _load_image_with_pillow(image_module, source, namehint=""):
    try:
        from PIL import Image, ImageOps
    except Exception as exc:
        raise RuntimeError("Pillow image fallback is unavailable") from exc

    with Image.open(_pillow_image_source(source)) as image:
        try:
            image = ImageOps.exif_transpose(image)
        except Exception:
            pass
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        else:
            image = image.copy()
        size = image.size
        data = image.tobytes()

    for factory_name in ("frombytes", "fromstring", "frombuffer"):
        factory = _safe_getattr(image_module, factory_name, None)
        if not callable(factory):
            continue
        surface = factory(data, size, "RGBA")
        if factory_name == "frombuffer":
            try:
                surface = surface.copy()
            except Exception:
                pass
        return surface
    raise RuntimeError("pygame image byte-surface factory is unavailable")


def _image_pillow_fallback_available(image_module):
    try:
        import PIL.Image  # noqa: F401
    except Exception:
        return False
    return any(callable(_safe_getattr(image_module, name, None)) for name in ("frombytes", "fromstring", "frombuffer"))


def _image_output_format(target, namehint=""):
    candidates = []
    if namehint:
        candidates.append(namehint)
    name = getattr(target, "name", None)
    if name:
        candidates.append(name)
    if isinstance(target, (str, bytes, os.PathLike)):
        candidates.append(target)

    for candidate in candidates:
        try:
            path = os.fsdecode(candidate)
        except Exception:
            try:
                path = str(candidate)
            except Exception:
                continue
        ext = os.path.splitext(path)[1].lower()
        if not ext and candidate == namehint:
            ext = "." + path.lower()
        if ext in (".jpg", ".jpeg"):
            return "JPEG"
        if ext == ".png":
            return "PNG"
        if ext == ".webp":
            return "WEBP"
    return None


def _png_chunk(name, data):
    crc = binascii.crc32(name)
    crc = binascii.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", crc)


def _encode_rgba_png_bytes(width, height, rgba_data):
    width = int(width)
    height = int(height)
    expected = width * height * 4
    if width <= 0 or height <= 0:
        raise ValueError("invalid image size")
    if len(rgba_data) != expected:
        raise ValueError("RGBA byte length does not match surface size")
    stride = width * 4
    rows = []
    for y in range(height):
        start = y * stride
        rows.append(b"\x00" + rgba_data[start:start + stride])
    raw = b"".join(rows)
    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)),
            _png_chunk(b"IDAT", zlib.compress(raw, 6)),
            _png_chunk(b"IEND", b""),
        )
    )


def _write_bytes_to_target(target, data):
    write = getattr(target, "write", None)
    if callable(write):
        write(data)
        return
    with open(target, "wb") as handle:
        handle.write(data)


def _jpeg_bytes_with_uikit(png_bytes, quality=0.95):
    try:
        from objc_util import NSData, UIImage, ObjCInstance, c, nsdata_to_bytes
    except Exception as exc:
        raise RuntimeError("UIKit JPEG fallback is unavailable") from exc

    try:
        ns_data = NSData.dataWithBytes_length_(png_bytes, len(png_bytes))
        image = UIImage.imageWithData_(ns_data)
        if not image:
            raise RuntimeError("UIImage could not decode intermediate PNG")
        uiimage_jpeg_representation = c.UIImageJPEGRepresentation
        uiimage_jpeg_representation.restype = ctypes.c_void_p
        uiimage_jpeg_representation.argtypes = [ctypes.c_void_p, ctypes.c_double]
        jpeg_data_ptr = uiimage_jpeg_representation(image.ptr, float(quality))
        if not jpeg_data_ptr:
            raise RuntimeError("UIImageJPEGRepresentation returned nil")
        return nsdata_to_bytes(ObjCInstance(jpeg_data_ptr))
    except Exception as exc:
        raise RuntimeError("UIKit JPEG fallback failed") from exc


def _save_image_with_pillow(image_module, surface, target, namehint=""):
    image_format = _image_output_format(target, namehint)
    if image_format is None:
        raise RuntimeError("Pillow image save fallback needs a PNG, JPEG, or WebP filename/namehint")

    try:
        width, height = surface.get_size()
        data = image_module.tobytes(surface, "RGBA")
    except Exception as exc:
        raise RuntimeError("pygame image byte extraction failed") from exc

    if image_format == "PNG":
        _write_bytes_to_target(target, _encode_rgba_png_bytes(width, height, data))
        return

    try:
        from PIL import Image
    except Exception as pillow_import_error:
        if image_format == "JPEG":
            png_bytes = _encode_rgba_png_bytes(width, height, data)
            _write_bytes_to_target(target, _jpeg_bytes_with_uikit(png_bytes))
            return
        raise RuntimeError("Pillow image save fallback is unavailable") from pillow_import_error

    image = Image.frombytes("RGBA", (int(width), int(height)), data)
    if image_format == "JPEG":
        background = Image.new("RGB", image.size, (255, 255, 255))
        alpha = image.getchannel("A")
        background.paste(image.convert("RGB"), mask=alpha)
        image = background

    save_kwargs = {}
    if image_format == "JPEG":
        save_kwargs["quality"] = 95
    try:
        image.save(target, format=image_format, **save_kwargs)
    except Exception as pillow_save_error:
        if image_format == "JPEG":
            png_bytes = _encode_rgba_png_bytes(width, height, data)
            _write_bytes_to_target(target, _jpeg_bytes_with_uikit(png_bytes))
            return
        raise pillow_save_error


def _native_display_rgba(lib, buffer, width, height, length, sequence):
    display_with_sequence = getattr(
        lib,
        "pygame_ios_display_rgba_with_sequence",
        None,
    )
    if sequence is not None and callable(display_with_sequence):
        return int(
            display_with_sequence(
                buffer,
                width,
                height,
                length,
                sequence,
            )
        )
    return int(lib.pygame_ios_display_rgba(buffer, width, height, length))


def _publish_display_surface(force=False, frame_sequence=None, rectangles=None):
    global _LAST_FRAME_AT, _FRAME_ERROR_REPORTED
    if not _USE_FRAME_HOST:
        return 0
    _LAST_FRAME_AT = time.monotonic()

    lib = _native_lib()
    if not lib:
        return 0
    try:
        pygame = sys.modules.get("pygame")
        if pygame is None:
            return 0
        display_module = _safe_pygame_module(pygame, "display")
        image_module = _safe_pygame_module(pygame, "image")
        if display_module is None or image_module is None:
            return 0
        surface = _LOGICAL_DISPLAY_SURFACE
        if surface is None:
            return 0
        width, height = surface.get_size()
        width = int(width)
        height = int(height)
        byte_count = max(0, width * height * 4)
        diagnostics_enabled = _native_performance_diagnostics_enabled()
        if diagnostics_enabled:
            sequence = (
                int(frame_sequence)
                if frame_sequence is not None
                else _next_frame_sequence()
            )
            serialization_id = _performance_begin(
                _PERFORMANCE_FRAME_SERIALIZATION,
                identifier=sequence,
                width=width,
                height=height,
                byte_count=byte_count,
            )
        else:
            sequence = None
            serialization_id = 0
        try:
            data = _frame_pixels(pygame, surface, rectangles)
            if data is None:
                return 0
            buffer = ((ctypes.c_ubyte * len(data)).from_buffer(data)
                      if isinstance(data, bytearray) else ctypes.c_char_p(data))
        finally:
            if diagnostics_enabled:
                _performance_end(
                    _PERFORMANCE_FRAME_SERIALIZATION,
                    serialization_id,
                    width=width,
                    height=height,
                    byte_count=byte_count,
                )
        return _native_display_rgba(
            lib,
            buffer,
            width,
            height,
            len(data),
            sequence,
        )
    except Exception as exc:
        if not _FRAME_ERROR_REPORTED:
            _FRAME_ERROR_REPORTED = True
            try:
                sys.stderr.write(f"[PythonIDE][pygame] surface renderer failed: {exc!r}\n")
            except Exception:
                pass
        return 0


def _post_native_input_events(pygame):
    global _INPUT_ERROR_REPORTED, _MOUSE_POS, _MOUSE_REL, _PRIMARY_FINGER
    if not _USE_FRAME_HOST:
        return 0

    _sync_virtual_joystick(pygame)
    lib = _native_lib()
    if not lib:
        return 0

    event_module = _safe_pygame_module(pygame, "event")
    if event_module is None:
        return 0
    event_factory = _safe_getattr(event_module, "Event", None)
    post_event = _safe_getattr(event_module, "post", None)
    if not callable(event_factory) or not callable(post_event):
        return 0

    try:
        buffer = _INPUT_BUFFER_TYPE()
        count = int(lib.pygame_ios_drain_input_events(buffer, _INPUT_EVENT_CAPACITY))
    except Exception as exc:
        if not _INPUT_ERROR_REPORTED:
            _INPUT_ERROR_REPORTED = True
            try:
                sys.stderr.write(f"[PythonIDE][pygame] input bridge failed: {exc!r}\n")
            except Exception:
                pass
        return 0

    display_width, display_height = _display_size(pygame)
    posted = 0

    def safe_post(event_type, attributes):
        nonlocal posted
        try:
            post_event(event_factory(event_type, attributes))
            posted += 1
        except Exception:
            pass

    for index in range(max(0, min(count, _INPUT_EVENT_CAPACITY))):
        base = index * _INPUT_EVENT_FIELDS
        kind = int(buffer[base])
        pointer_id = int(buffer[base + 1])
        x = int(buffer[base + 2])
        y = int(buffer[base + 3])
        dx = int(buffer[base + 4])
        dy = int(buffer[base + 5])
        buttons = int(buffer[base + 6])
        pos = (x, y)
        rel = (dx, dy)
        if kind in (12, 13):
            if kind == 12:
                _VIRTUAL_CONTROLS_DOWN.add(x)
            else:
                _VIRTUAL_CONTROLS_DOWN.discard(x)
            if _VIRTUAL_JOYSTICK is not None:
                _update_joystick_controls()
            continue
        if kind == _INPUT_KIND_KEYDOWN or kind == _INPUT_KIND_KEYUP:
            key_code = x
            down = kind == _INPUT_KIND_KEYDOWN
            if (key_code in _VIRTUAL_KEYS_DOWN) == down:
                continue
            if down:
                _VIRTUAL_KEYS_DOWN.add(key_code)
            else:
                _VIRTUAL_KEYS_DOWN.discard(key_code)
            mods = pygame.key.get_mods()
            character = _key_unicode(key_code)
            if mods & pygame.KMOD_SHIFT:
                character = character.upper()
            safe_post(pygame.KEYDOWN if down else pygame.KEYUP, {
                "key": key_code, "mod": mods, "unicode": character,
                "scancode": _sdl().SDL_GetScancodeFromKey(key_code),
            })
            continue

        finger_attributes = _finger_event_attributes(
            pointer_id,
            x,
            y,
            dx,
            dy,
            display_width,
            display_height,
        )

        if kind in (1, 2, 3):
            finger_type = {1: pygame.FINGERDOWN, 2: pygame.FINGERUP, 3: pygame.FINGERMOTION}[kind]
            safe_post(finger_type, finger_attributes)
            if kind == 1 and _PRIMARY_FINGER is None:
                _PRIMARY_FINGER = pointer_id
            if _PRIMARY_FINGER != pointer_id:
                continue
            _MOUSE_POS = pos
            if kind == 3:
                _MOUSE_REL = (_MOUSE_REL[0] + dx, _MOUSE_REL[1] + dy)
                _MOUSE_BUTTONS[0] = int(bool(buttons & 1))
                safe_post(pygame.MOUSEMOTION, {
                    "pos": pos, "rel": rel, "buttons": tuple(_MOUSE_BUTTONS), "touch": True})
            else:
                _MOUSE_BUTTONS[0] = int(kind == 1)
                if kind == 2:
                    _PRIMARY_FINGER = None
                safe_post(pygame.MOUSEBUTTONDOWN if kind == 1 else pygame.MOUSEBUTTONUP,
                          {"pos": pos, "button": 1, "touch": True})
        elif kind == 9:
            _reset_input()
            safe_post(_safe_getattr(pygame, "QUIT", 256), {})
    return posted


def _native_lib():
    global _LIB, _LIB_ERROR
    if not _enabled():
        return False
    if _LIB is None:
        errors = []
        candidates = [None]
        for env_name in ("PYTHONIDE_NATIVE_DYLIB_PATH", "PYTHONIDE_EXECUTABLE_PATH"):
            path = os.environ.get(env_name)
            if path and path not in candidates:
                candidates.append(path)

        for candidate in candidates:
            try:
                kwargs = {}
                if hasattr(ctypes, "RTLD_GLOBAL"):
                    kwargs["mode"] = ctypes.RTLD_GLOBAL
                lib = ctypes.CDLL(candidate, **kwargs) if candidate else ctypes.CDLL(None, **kwargs)
                getattr(lib, "pygame_ios_run_on_main_thread")
                getattr(lib, "pygame_ios_pump_run_loop")
                getattr(lib, "pygame_ios_reveal_sdl_windows")
                getattr(lib, "pygame_ios_display_rgba")
                getattr(lib, "pygame_ios_display_hide")
                getattr(lib, "pygame_ios_display_reset")
                getattr(lib, "pygame_ios_drain_input_events")
                display_with_sequence = getattr(
                    lib,
                    "pygame_ios_display_rgba_with_sequence",
                    None,
                )
                prepare_audio = getattr(lib, "pygame_ios_prepare_audio", None)
                performance_enabled = getattr(
                    lib,
                    "pygame_ios_performance_diagnostics_enabled",
                    None,
                )
                performance_event = getattr(lib, "pygame_ios_performance_event", None)
                performance_snapshot = getattr(
                    lib,
                    "pygame_ios_performance_snapshot_json",
                    None,
                )
                performance_free = getattr(
                    lib,
                    "pygame_ios_performance_free_string",
                    None,
                )
                lib.pygame_ios_pump_run_loop.argtypes = [ctypes.c_double]
                lib.pygame_ios_pump_run_loop.restype = ctypes.c_int32
                lib.pygame_ios_reveal_sdl_windows.argtypes = []
                lib.pygame_ios_reveal_sdl_windows.restype = ctypes.c_int32
                lib.pygame_ios_display_rgba.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_int32,
                    ctypes.c_int32,
                    ctypes.c_int32,
                ]
                lib.pygame_ios_display_rgba.restype = ctypes.c_int32
                if display_with_sequence is not None:
                    display_with_sequence.argtypes = [
                        ctypes.c_void_p,
                        ctypes.c_int32,
                        ctypes.c_int32,
                        ctypes.c_int32,
                        ctypes.c_int64,
                    ]
                    display_with_sequence.restype = ctypes.c_int32
                lib.pygame_ios_display_hide.argtypes = []
                lib.pygame_ios_display_hide.restype = ctypes.c_int32
                lib.pygame_ios_display_reset.argtypes = []
                lib.pygame_ios_display_reset.restype = ctypes.c_int32
                lib.pygame_ios_drain_input_events.argtypes = [
                    ctypes.POINTER(ctypes.c_int32),
                    ctypes.c_int32,
                ]
                lib.pygame_ios_drain_input_events.restype = ctypes.c_int32
                lib.pygame_ios_run_on_main_thread.argtypes = [
                    _MAIN_CALLBACK_TYPE,
                    ctypes.c_int64,
                ]
                lib.pygame_ios_run_on_main_thread.restype = ctypes.c_int32
                if prepare_audio is not None:
                    prepare_audio.argtypes = []
                    prepare_audio.restype = ctypes.c_int32
                if performance_enabled is not None:
                    performance_enabled.argtypes = []
                    performance_enabled.restype = ctypes.c_int32
                if performance_event is not None:
                    performance_event.argtypes = [
                        ctypes.c_int32,
                        ctypes.c_int32,
                        ctypes.c_int64,
                        ctypes.c_int32,
                        ctypes.c_int32,
                        ctypes.c_int64,
                    ]
                    performance_event.restype = ctypes.c_int32
                if performance_snapshot is not None:
                    performance_snapshot.argtypes = []
                    performance_snapshot.restype = ctypes.c_void_p
                if performance_free is not None:
                    performance_free.argtypes = [ctypes.c_void_p]
                    performance_free.restype = None
                present_window = getattr(lib, "pygame_ios_present_sdl_window", None)
                if present_window is not None:
                    present_window.argtypes = [ctypes.c_void_p]
                    present_window.restype = ctypes.c_int32
                for symbol, result in (("pygame_ios_release_audio", ctypes.c_int32),
                                       ("pygame_ios_virtual_joystick_requested", ctypes.c_int32),
                                       ("pygame_ios_query_virtual_joystick", None)):
                    function = getattr(lib, symbol, None)
                    if function:
                        function.argtypes, function.restype = [], result
                _LIB = lib
                _LIB_ERROR = None
                break
            except Exception as exc:
                label = candidate or "<process>"
                errors.append(f"{label}: {exc!r}")
        else:
            _LIB = False
            _LIB_ERROR = "; ".join(errors) or "unknown error"
    return _LIB


def _require_native_lib():
    lib = _native_lib()
    if lib:
        return lib
    detail = f" ({_LIB_ERROR})" if _LIB_ERROR else ""
    raise RuntimeError(f"pygame iOS main-thread bridge is unavailable{detail}")


def diagnostics():
    """Return a small, serializable snapshot of the pygame iOS bridge state."""
    pygame = sys.modules.get("pygame")
    display_surface = None
    if pygame is not None:
        try:
            surface = _LOGICAL_DISPLAY_SURFACE or pygame.display.get_surface()
            if surface is not None:
                display_surface = tuple(int(v) for v in surface.get_size())
        except Exception:
            display_surface = None

    native_available = bool(_native_lib())
    return {
        "enabled": _enabled(),
        "native_bridge_available": native_available,
        "native_bridge_error": _LIB_ERROR,
        "force_frame_host": _force_frame_host_enabled(),
        "using_frame_host": bool(_USE_FRAME_HOST),
        "logical_display_size": tuple(_LOGICAL_DISPLAY_SIZE) if _LOGICAL_DISPLAY_SIZE else None,
        "display_surface_size": display_surface,
        "last_frame_age_seconds": (
            round(time.monotonic() - _LAST_FRAME_AT, 3) if _LAST_FRAME_AT else None
        ),
        "virtual_keys_down": sorted(int(key) for key in _VIRTUAL_KEYS_DOWN),
        "mouse_pos": tuple(int(v) for v in _MOUSE_POS),
        "asset_case_warning_count": len(_ASSET_CASE_WARNINGS),
        "performance": _native_performance_snapshot(),
    }


def print_diagnostics(prefix="[PythonIDE][pygame]"):
    for key, value in diagnostics().items():
        print(f"{prefix} {key}: {value}")


def _main_thread_callback(token):
    entry = _MAIN_CALLS.get(int(token))
    if entry is None:
        return -1
    func, args, kwargs = entry
    try:
        _MAIN_CALLS[int(token)] = (True, func(*args, **kwargs))
        return 0
    except BaseException as exc:
        _MAIN_CALLS[int(token)] = (False, exc)
        return -2


_MAIN_CALLBACK = _MAIN_CALLBACK_TYPE(_main_thread_callback)


def _call_on_main_thread(func, *args, **kwargs):
    global _NEXT_MAIN_CALL_ID
    lib = _require_native_lib()

    with _MAIN_CALL_LOCK:
        token = _NEXT_MAIN_CALL_ID
        _NEXT_MAIN_CALL_ID += 1
    _MAIN_CALLS[token] = (func, args, kwargs)

    rc = lib.pygame_ios_run_on_main_thread(_MAIN_CALLBACK, token)
    ok, value = _MAIN_CALLS.pop(token, (False, RuntimeError("pygame main-thread call lost")))
    if rc != 0 and ok is not True:
        if isinstance(value, BaseException):
            raise value
        raise RuntimeError("pygame main-thread call failed")
    if ok is True:
        return value
    raise value


def _cooperative_wait(seconds):
    end = time.monotonic() + max(0.0, float(seconds))
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            return
        step = min(remaining, 0.012)
        if not _native_pump(step):
            time.sleep(step)


def _wrap_main_function(
    owner,
    name,
    *,
    before=0.0,
    after=0.001,
    hide_display=False,
    drain_input=False,
    prepare_audio=False,
    performance_kind=0,
):
    original = _safe_getattr(owner, name, None)
    if not callable(original) or _safe_getattr(original, "_pythonide_ios_wrapped", False):
        return

    def wrapper(*args, **kwargs):
        if before:
            _native_pump(before)
        operation_id = _performance_begin(performance_kind) if performance_kind else 0
        try:
            if prepare_audio:
                _prepare_audio_for_pygame()
            if hide_display:
                _release_gl()
                _close_virtual_joystick()
            should_pump = kwargs.get("pump", True)
            if name in ("get", "clear", "peek") and len(args) > 1:
                should_pump = args[1]
            if drain_input and should_pump:
                pygame = sys.modules.get("pygame")
                if pygame is not None:
                    _post_native_input_events(pygame)
            if name == "gl_get_attribute" and _GL_CONTEXT is not None:
                return original(*args, **kwargs)
            result = _call_on_main_thread(original, *args, **kwargs)
            if drain_input and should_pump:
                _refresh_gl_drawable()
            if prepare_audio:
                _sync_virtual_joystick(owner)
            if hide_display:
                _reset_input()
                _clear_logical_display_surface()
                _native_hide_display()
            return result
        finally:
            mixer = _safe_pygame_module(owner, "mixer") if prepare_audio else None
            if hide_display or (prepare_audio and (mixer is None or not mixer.get_init())):
                _release_audio()
            if performance_kind:
                _performance_end(performance_kind, operation_id)
            if after:
                _native_pump(after)

    wrapper._pythonide_ios_wrapped = True
    wrapper._pythonide_original = original
    try:
        wrapper.__name__ = getattr(original, "__name__", name)
    except Exception:
        pass
    setattr(owner, name, wrapper)


def _requested_set_mode_size(args, kwargs):
    size = None
    if args:
        size = args[0]
    elif isinstance(kwargs, dict):
        size = kwargs.get("size")
    if size is None:
        return None
    try:
        width, height = size
        width = int(width)
        height = int(height)
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def _surface_size(surface):
    try:
        width, height = surface.get_size()
        return int(width), int(height)
    except Exception:
        return None


def _clear_logical_display_surface():
    global _LOGICAL_DISPLAY_SURFACE, _LOGICAL_DISPLAY_SIZE, _PRESENTED_RGBA, _USE_FRAME_HOST
    _LOGICAL_DISPLAY_SURFACE = None
    _LOGICAL_DISPLAY_SIZE = None
    _PRESENTED_RGBA = None
    _USE_FRAME_HOST = False


def _update_rectangles(pygame, args):
    if not args:
        return None
    if args[0] is None:
        return []
    try:
        return [pygame.Rect(*args)]
    except (TypeError, ValueError):
        if len(args) != 1:
            raise ValueError("update requires a rectstyle or sequence of rectstyles")
    if not hasattr(args[0], "__getitem__"):
        raise ValueError("update requires a rectstyle or sequence of rectstyles")
    try:
        return [pygame.Rect(item) for item in args[0] if item is not None]
    except (TypeError, ValueError):
        raise ValueError("update_rects requires a single list of rects") from None


def _frame_pixels(pygame, screen, rectangles):
    global _PRESENTED_RGBA
    width, height = screen.get_size()
    if rectangles is None:
        _PRESENTED_RGBA = pygame.image.tobytes(screen, "RGBA")
    else:
        bounds = screen.get_rect()
        dirty = [rect.clip(bounds) for rect in rectangles]
        dirty = [rect for rect in dirty if rect.width and rect.height]
        if not dirty:
            return None
        if _PRESENTED_RGBA is None:
            _PRESENTED_RGBA = bytearray(width * height * 4)
        elif isinstance(_PRESENTED_RGBA, bytes):
            _PRESENTED_RGBA = bytearray(_PRESENTED_RGBA)
        for rect in dirty:
            pixels = memoryview(pygame.image.tobytes(screen.subsurface(rect), "RGBA"))
            stride = rect.w * 4
            for row in range(rect.h):
                offset = ((rect.y + row) * width + rect.x) * 4
                _PRESENTED_RGBA[offset:offset + stride] = pixels[row * stride:(row + 1) * stride]
    return _PRESENTED_RGBA


def _patch_transform_module(pygame):
    if not _native_performance_diagnostics_enabled():
        return
    for name, kind in (("scale", _PERFORMANCE_TRANSFORM_SCALE),
                       ("smoothscale", _PERFORMANCE_TRANSFORM_SMOOTHSCALE)):
        original = getattr(pygame.transform, name)
        if getattr(original, "_pythonide_ios_wrapped", False):
            continue

        def trace_scale(*args, _original=original, _kind=kind, **kwargs):
            size = args[1] if len(args) > 1 else kwargs.get("size", (0, 0))
            width, height, count = _performance_size(size)
            token = _performance_begin(_kind, width=width, height=height, byte_count=count)
            try:
                return _original(*args, **kwargs)
            finally:
                _performance_end(_kind, token, width=width, height=height, byte_count=count)
        trace_scale._pythonide_ios_wrapped = True
        setattr(pygame.transform, name, trace_scale)


def _patch_display_module(pygame, display_module):
    global _LOGICAL_DISPLAY_SURFACE, _LOGICAL_DISPLAY_SIZE, _USE_FRAME_HOST
    performance_enabled = _native_performance_diagnostics_enabled()

    set_mode_original = _safe_getattr(display_module, "set_mode", None)
    if callable(set_mode_original) and not _safe_getattr(set_mode_original, "_pythonide_ios_wrapped", False):
        def set_mode_wrapper(*args, **kwargs):
            global _LOGICAL_DISPLAY_SURFACE, _LOGICAL_DISPLAY_SIZE, _USE_FRAME_HOST
            _native_reset_display()
            _reset_input()
            requested_size = _requested_set_mode_size(args, kwargs)
            width = height = byte_count = operation_id = 0
            if performance_enabled:
                width, height, byte_count = _performance_size(requested_size or (0, 0))
                operation_id = _performance_begin(
                    _PERFORMANCE_DISPLAY_SET_MODE,
                    width=width,
                    height=height,
                    byte_count=byte_count,
                )
            try:
                flags = args[1] if len(args) > 1 else kwargs.get("flags", 0)
                if flags & (pygame.OPENGL | pygame.HIDDEN) and _USE_FRAME_HOST:
                    _native_hide_display()
                native_surface = _set_native_mode(pygame, set_mode_original, args, kwargs, flags)
                _clear_logical_display_surface()
                native_size = native_surface.get_size()
                if flags & pygame.HIDDEN:
                    return native_surface
                if flags & pygame.OPENGL:
                    _native_reveal(force=True)
                    return native_surface
                logical_size = requested_size or native_size
                if _force_frame_host_enabled() or logical_size != native_size or _native_reveal(force=True) <= 0:
                    _USE_FRAME_HOST = True
                    _LOGICAL_DISPLAY_SIZE = logical_size
                    masks = native_surface.get_masks()
                    if masks[3]:
                        # The UIKit display is opaque. SDL's native backbuffer can
                        # leave the alpha byte unspecified when blending onto it.
                        _LOGICAL_DISPLAY_SURFACE = pygame.Surface(
                            logical_size, depth=native_surface.get_bitsize(), masks=(*masks[:3], 0)
                        )
                    elif logical_size == native_size:
                        _LOGICAL_DISPLAY_SURFACE = native_surface
                    else:
                        _LOGICAL_DISPLAY_SURFACE = pygame.Surface(logical_size, depth=native_surface)
                    _publish_display_surface()
                    return _LOGICAL_DISPLAY_SURFACE
                return native_surface
            finally:
                if performance_enabled:
                    _performance_end(
                        _PERFORMANCE_DISPLAY_SET_MODE,
                        operation_id,
                        width=width,
                        height=height,
                        byte_count=byte_count,
                    )

        set_mode_wrapper._pythonide_ios_wrapped = True
        set_mode_wrapper._pythonide_original = set_mode_original
        set_mode_wrapper.__name__ = getattr(set_mode_original, "__name__", "set_mode")
        display_module.set_mode = set_mode_wrapper

    get_surface_original = _safe_getattr(display_module, "get_surface", None)
    if callable(get_surface_original) and not _safe_getattr(get_surface_original, "_pythonide_ios_wrapped", False):
        def get_surface_wrapper(*args, **kwargs):
            if _LOGICAL_DISPLAY_SURFACE is not None and not args and not kwargs:
                return _LOGICAL_DISPLAY_SURFACE
            return _call_on_main_thread(get_surface_original, *args, **kwargs)

        get_surface_wrapper._pythonide_ios_wrapped = True
        get_surface_wrapper._pythonide_original = get_surface_original
        get_surface_wrapper.__name__ = getattr(get_surface_original, "__name__", "get_surface")
        display_module.get_surface = get_surface_wrapper

    for name in ("flip", "update"):
        original = _safe_getattr(display_module, name, None)
        if not callable(original) or _safe_getattr(original, "_pythonide_ios_wrapped", False):
            continue

        def make_present_wrapper(func, func_name):
            def present_wrapper(*args, **kwargs):
                sequence = None
                width = height = byte_count = operation_id = 0
                if performance_enabled:
                    sequence = _next_frame_sequence()
                    display_size = _LOGICAL_DISPLAY_SIZE or _surface_size(
                        _LOGICAL_DISPLAY_SURFACE
                    )
                    width, height, byte_count = _performance_size(display_size or (0, 0))
                    operation_id = _performance_begin(
                        _PERFORMANCE_PRESENT,
                        identifier=sequence,
                        width=width,
                        height=height,
                        byte_count=byte_count,
                    )
                published = 0
                try:
                    if _LOGICAL_DISPLAY_SURFACE is not None:
                        rectangles = _update_rectangles(pygame, args) if func_name == "update" else None
                        if kwargs or (func_name == "flip" and args):
                            return _call_on_main_thread(func, *args, **kwargs)
                        published = _publish_display_surface(frame_sequence=sequence, rectangles=rectangles)
                        return None
                    if _GL_CONTEXT is not None and func_name == "flip":
                        return func(*args, **kwargs)
                    return _call_on_main_thread(func, *args, **kwargs)
                finally:
                    if performance_enabled:
                        _performance_end(
                            _PERFORMANCE_PRESENT,
                            operation_id,
                            width=width,
                            height=height,
                            byte_count=1 if published > 0 else 0,
                        )

            present_wrapper._pythonide_ios_wrapped = True
            present_wrapper._pythonide_original = func
            present_wrapper.__name__ = getattr(func, "__name__", func_name)
            return present_wrapper

        setattr(display_module, name, make_present_wrapper(original, name))

    quit_original = _safe_getattr(display_module, "quit", None)
    if callable(quit_original) and not _safe_getattr(quit_original, "_pythonide_ios_wrapped", False):
        def quit_wrapper(*args, **kwargs):
            _release_gl()
            _reset_input()
            _clear_logical_display_surface()
            try:
                return _call_on_main_thread(quit_original, *args, **kwargs)
            finally:
                _native_hide_display()
                _native_pump(0.001)

        quit_wrapper._pythonide_ios_wrapped = True
        quit_wrapper._pythonide_original = quit_original
        quit_wrapper.__name__ = getattr(quit_original, "__name__", "quit")
        display_module.quit = quit_wrapper

    get_window_size_original = _safe_getattr(display_module, "get_window_size", None)
    if callable(get_window_size_original) and not _safe_getattr(get_window_size_original, "_pythonide_ios_wrapped", False):
        def get_window_size_wrapper(*args, **kwargs):
            if _LOGICAL_DISPLAY_SIZE is not None:
                return _LOGICAL_DISPLAY_SIZE
            return _call_on_main_thread(get_window_size_original, *args, **kwargs)

        get_window_size_wrapper._pythonide_ios_wrapped = True
        get_window_size_wrapper._pythonide_original = get_window_size_original
        get_window_size_wrapper.__name__ = getattr(get_window_size_original, "__name__", "get_window_size")
        display_module.get_window_size = get_window_size_wrapper


def _patch_key_module(pygame, key_module):
    original_mods = getattr(key_module, "get_mods", None)
    if callable(original_mods) and not getattr(original_mods, "_pythonide_ios_wrapped", False):
        def get_mods(*args, **kwargs):
            return _call_on_main_thread(original_mods, *args, **kwargs) | (
                _virtual_modifiers(pygame))

        get_mods._pythonide_ios_wrapped = True
        key_module.get_mods = get_mods

    original_get_pressed = _safe_getattr(key_module, "get_pressed", None)
    if callable(original_get_pressed) and not _safe_getattr(original_get_pressed, "_pythonide_ios_wrapped", False):
        def get_pressed_wrapper(*args, **kwargs):
            _post_native_input_events(pygame)
            base = _call_on_main_thread(original_get_pressed, *args, **kwargs)
            if _VIRTUAL_KEYS_DOWN:
                values = list(base)
                for key in _VIRTUAL_KEYS_DOWN:
                    scan = _sdl().SDL_GetScancodeFromKey(key)
                    if 0 < scan < len(values):
                        values[scan] = True
                return type(base)(values)
            return base

        get_pressed_wrapper._pythonide_ios_wrapped = True
        get_pressed_wrapper._pythonide_original = original_get_pressed
        get_pressed_wrapper.__name__ = getattr(original_get_pressed, "__name__", "get_pressed")
        key_module.get_pressed = get_pressed_wrapper


def _patch_time_module(pygame):
    time_module = _safe_pygame_module(pygame, "time")
    if time_module is None:
        return
    if not _native_performance_diagnostics_enabled():
        return
    for name in ("wait", "delay"):
        original = getattr(time_module, name)
        if getattr(original, "_pythonide_ios_wrapped", False):
            continue

        def trace_wait(*args, _original=original, **kwargs):
            token = _performance_begin(_PERFORMANCE_FRAME_WAIT)
            try:
                return _original(*args, **kwargs)
            finally:
                _performance_end(_PERFORMANCE_FRAME_WAIT, token)

        trace_wait._pythonide_ios_wrapped = True
        trace_wait._pythonide_original = original
        setattr(time_module, name, trace_wait)


def _patch_mouse_state_functions(pygame, mouse_module):
    original_set_pos = getattr(mouse_module, "set_pos", None)
    if callable(original_set_pos) and not getattr(original_set_pos, "_pythonide_ios_wrapped", False):
        def set_pos(*args, **kwargs):
            global _MOUSE_POS
            result = _call_on_main_thread(original_set_pos, *args, **kwargs)
            if _USE_FRAME_HOST:
                _post_native_input_events(pygame)
                x, y = args[0] if len(args) == 1 else args
                width, height = _display_size(pygame)
                _MOUSE_POS = (min(max(int(x), 0), width - 1), min(max(int(y), 0), height - 1))
            return result

        set_pos._pythonide_ios_wrapped = True
        mouse_module.set_pos = set_pos

    original_get_pos = _safe_getattr(mouse_module, "get_pos", None)
    if callable(original_get_pos) and not _safe_getattr(original_get_pos, "_pythonide_ios_wrapped", False):
        def get_pos_wrapper(*args, **kwargs):
            _post_native_input_events(pygame)
            if _USE_FRAME_HOST:
                return tuple(_MOUSE_POS)
            return _call_on_main_thread(original_get_pos, *args, **kwargs)

        get_pos_wrapper._pythonide_ios_wrapped = True
        get_pos_wrapper._pythonide_original = original_get_pos
        mouse_module.get_pos = get_pos_wrapper

    original_get_pressed = _safe_getattr(mouse_module, "get_pressed", None)
    if callable(original_get_pressed) and not _safe_getattr(original_get_pressed, "_pythonide_ios_wrapped", False):
        def get_pressed_wrapper(*args, **kwargs):
            _post_native_input_events(pygame)
            if _USE_FRAME_HOST:
                # SDL validates the argument and supplies the physical button state.
                buttons = list(_call_on_main_thread(original_get_pressed, *args, **kwargs))
                for index in range(3):
                    buttons[index] = bool(buttons[index] or _MOUSE_BUTTONS[index])
                return tuple(buttons)
            return _call_on_main_thread(original_get_pressed, *args, **kwargs)

        get_pressed_wrapper._pythonide_ios_wrapped = True
        get_pressed_wrapper._pythonide_original = original_get_pressed
        mouse_module.get_pressed = get_pressed_wrapper

    original_get_rel = _safe_getattr(mouse_module, "get_rel", None)
    if callable(original_get_rel) and not _safe_getattr(original_get_rel, "_pythonide_ios_wrapped", False):
        def get_rel_wrapper(*args, **kwargs):
            global _MOUSE_REL
            _post_native_input_events(pygame)
            if _USE_FRAME_HOST:
                rel = tuple(_MOUSE_REL)
                _MOUSE_REL = (0, 0)
                return rel
            return _call_on_main_thread(original_get_rel, *args, **kwargs)

        get_rel_wrapper._pythonide_ios_wrapped = True
        get_rel_wrapper._pythonide_original = original_get_rel
        mouse_module.get_rel = get_rel_wrapper


def _patch_image_module(image_module):
    for load_name in ("load", "load_extended"):
        original_load = _safe_getattr(image_module, load_name, None)
        if not callable(original_load) or _safe_getattr(original_load, "_pythonide_ios_wrapped", False):
            continue

        def make_load_wrapper(original):
            def perform_load(args, kwargs):
                # Native load accepts positional arguments and takes ownership of a file object.
                if kwargs or len(args) not in (1, 2):
                    return original(*args, **kwargs)
                source = args[0]
                hint = args[1] if len(args) == 2 else ""
                if len(args) == 2 and not isinstance(hint, str):
                    return original(*args)
                if callable(getattr(source, "read", None)) and callable(getattr(source, "seek", None)):
                    class BorrowedStream:
                        def __getattr__(self, name):
                            return getattr(source, name)

                        def close(self):
                            pass

                    try:
                        return original(BorrowedStream(), *args[1:])
                    except Exception as native_error:
                        try:
                            return _load_image_with_pillow(image_module, source, hint)
                        except Exception:
                            raise native_error
                    finally:
                        close = getattr(source, "close", None)
                        if callable(close):
                            close()
                try:
                    return original(*args)
                except Exception as native_error:
                    resolved = _resolve_case_insensitive_asset_path(source)
                    if resolved:
                        requested, path = source, resolved
                        try:
                            image = original(path, *args[1:])
                        except Exception as resolved_error:
                            try:
                                image = _load_image_with_pillow(image_module, path, hint)
                            except Exception:
                                raise resolved_error
                        _warn_asset_case_mismatch(requested, path)
                        return image
                    if not isinstance(source, (str, bytes, os.PathLike)) or not os.path.isfile(source):
                        raise
                    try:
                        return _load_image_with_pillow(image_module, source, hint)
                    except Exception:
                        raise native_error

            def load_wrapper(*args, **kwargs):
                byte_count = _performance_asset_byte_count(args, kwargs)
                operation_id = _performance_begin(
                    _PERFORMANCE_IMAGE_LOAD,
                    byte_count=byte_count,
                )
                try:
                    return perform_load(args, kwargs)
                finally:
                    _performance_end(
                        _PERFORMANCE_IMAGE_LOAD,
                        operation_id,
                        byte_count=byte_count,
                    )

            load_wrapper._pythonide_ios_wrapped = True
            load_wrapper._pythonide_original = original
            try:
                load_wrapper.__name__ = getattr(original, "__name__", "load")
            except Exception:
                pass
            return load_wrapper

        setattr(image_module, load_name, make_load_wrapper(original_load))

    for save_name in ("save", "save_extended"):
        original_save = _safe_getattr(image_module, save_name, None)
        if not callable(original_save) or _safe_getattr(original_save, "_pythonide_ios_wrapped", False):
            continue

        def make_save_wrapper(original):
            def save_wrapper(*args, **kwargs):
                try:
                    return original(*args, **kwargs)
                except Exception as original_error:
                    if len(args) < 2:
                        raise
                    surface = args[0]
                    target = args[1]
                    if len(args) >= 3:
                        namehint = args[2]
                    else:
                        namehint = kwargs.get("namehint", "")
                    try:
                        _save_image_with_pillow(image_module, surface, target, namehint)
                        return None
                    except Exception:
                        raise original_error

            save_wrapper._pythonide_ios_wrapped = True
            save_wrapper._pythonide_original = original
            try:
                save_wrapper.__name__ = getattr(original, "__name__", "save")
            except Exception:
                pass
            return save_wrapper

        setattr(image_module, save_name, make_save_wrapper(original_save))

    original_get_extended = _safe_getattr(image_module, "get_extended", None)
    if callable(original_get_extended) and not _safe_getattr(original_get_extended, "_pythonide_ios_wrapped", False):
        def get_extended_wrapper(*args, **kwargs):
            try:
                if original_get_extended(*args, **kwargs):
                    return True
            except Exception:
                pass
            return _image_pillow_fallback_available(image_module)

        get_extended_wrapper._pythonide_ios_wrapped = True
        get_extended_wrapper._pythonide_original = original_get_extended
        image_module.get_extended = get_extended_wrapper


def _patch_mixer_module(pygame):
    mixer_module = _safe_pygame_module(pygame, "mixer")
    if mixer_module is None:
        return

    original_pre_init = _safe_getattr(mixer_module, "pre_init", None)
    if callable(original_pre_init) and not _safe_getattr(original_pre_init, "_pythonide_ios_wrapped", False):
        def pre_init_wrapper(*args, **kwargs):
            _configure_sdl_audio_environment()
            return original_pre_init(*args, **kwargs)

        pre_init_wrapper._pythonide_ios_wrapped = True
        pre_init_wrapper._pythonide_original = original_pre_init
        mixer_module.pre_init = pre_init_wrapper

    original_init = _safe_getattr(mixer_module, "init", None)
    if callable(original_init) and not _safe_getattr(original_init, "_pythonide_ios_wrapped", False):
        def init_wrapper(*args, **kwargs):
            operation_id = _performance_begin(_PERFORMANCE_MIXER_INIT)
            try:
                _prepare_audio_for_pygame()
                return _call_on_main_thread(original_init, *args, **kwargs)
            finally:
                if not mixer_module.get_init():
                    _release_audio()
                _performance_end(_PERFORMANCE_MIXER_INIT, operation_id)

        init_wrapper._pythonide_ios_wrapped = True
        init_wrapper._pythonide_original = original_init
        mixer_module.init = init_wrapper

    original_quit = _safe_getattr(mixer_module, "quit", None)
    if callable(original_quit) and not _safe_getattr(original_quit, "_pythonide_ios_wrapped", False):
        def quit_wrapper(*args, **kwargs):
            try:
                return _call_on_main_thread(original_quit, *args, **kwargs)
            finally:
                if not mixer_module.get_init():
                    _release_audio()

        quit_wrapper._pythonide_ios_wrapped = True
        quit_wrapper._pythonide_original = original_quit
        mixer_module.quit = quit_wrapper

    original_sound = _safe_getattr(mixer_module, "Sound", None)
    patched_sound = _asset_type(
        original_sound,
        positional_indexes=(0,),
        keyword_names=("file",),
        performance_kind=_PERFORMANCE_SOUND_LOAD,
    )
    if patched_sound is not original_sound:
        mixer_module.Sound = patched_sound
        if getattr(mixer_module, "SoundType", None) is original_sound:
            mixer_module.SoundType = patched_sound

    music_module = _safe_getattr(mixer_module, "music", None)
    if music_module is None:
        return

    for name in ("load", "play", "rewind", "pause", "unpause", "stop", "fadeout", "set_volume"):
        original = _safe_getattr(music_module, name, None)
        if not callable(original) or _safe_getattr(original, "_pythonide_ios_wrapped", False):
            continue

        def make_music_wrapper(original_func, function_name):
            def music_wrapper(*args, **kwargs):
                byte_count = (
                    _performance_asset_byte_count(
                        args,
                        kwargs,
                        keyword_names=("filename", "file"),
                    )
                    if function_name == "load"
                    else 0
                )
                operation_id = (
                    _performance_begin(
                        _PERFORMANCE_MUSIC_LOAD,
                        byte_count=byte_count,
                    )
                    if function_name == "load"
                    else 0
                )
                try:
                    return original_func(*args, **kwargs)
                except Exception as original_error:
                    if function_name != "load":
                        raise
                    try:
                        result, used_resolved_path, _ = _call_with_asset_path_retry(
                            original_func,
                            args,
                            kwargs,
                            positional_indexes=(0,),
                            keyword_names=("filename", "file"),
                        )
                    except Exception as resolved_error:
                        raise resolved_error from original_error
                    if used_resolved_path:
                        return result
                    raise original_error
                finally:
                    if function_name == "load":
                        _performance_end(
                            _PERFORMANCE_MUSIC_LOAD,
                            operation_id,
                            byte_count=byte_count,
                        )

            music_wrapper._pythonide_ios_wrapped = True
            music_wrapper._pythonide_original = original_func
            try:
                music_wrapper.__name__ = getattr(original_func, "__name__", function_name)
            except Exception:
                pass
            return music_wrapper

        setattr(music_module, name, make_music_wrapper(original, name))


def _patch_font_module(pygame):
    for module_name in ("font", "freetype", "ftfont"):
        font_module = _safe_pygame_module(pygame, module_name)
        if font_module is None:
            continue

        original_font = _safe_getattr(font_module, "Font", None)
        patched_font = _asset_type(
            original_font,
            positional_indexes=(0,),
            keyword_names=("font", "file"),
        )
        if patched_font is not original_font:
            font_module.Font = patched_font
            if getattr(font_module, "FontType", None) is original_font:
                font_module.FontType = patched_font
            sysfont = sys.modules.get("pygame.sysfont")
            if sysfont and getattr(sysfont, "Font", None) is original_font:
                sysfont.Font = patched_font


def _patch_pygame(pygame, *, force=False):
    if pygame is None:
        return
    if _safe_getattr(pygame, _PATCH_MARKER, False) and not force:
        return
    if not _safe_setattr(pygame, _PATCH_MARKER, True):
        return

    _wrap_main_function(
        pygame,
        "init",
        after=0.003,
        prepare_audio=True,
        performance_kind=_PERFORMANCE_PYGAME_INIT,
    )
    _wrap_main_function(pygame, "quit", before=0.001, after=0.003, hide_display=True)

    event_module = _safe_pygame_module(pygame, "event")
    if event_module is not None:
        for name in (
            "pump",
            "get",
            "poll",
            "peek",
            "clear",
            "event_name",
            "set_blocked",
            "set_allowed",
            "get_blocked",
            "set_grab",
            "get_grab",
            "set_keyboard_grab",
            "get_keyboard_grab",
            "post",
            "custom_type",
        ):
            _wrap_main_function(
                event_module,
                name,
                after=0.001,
                drain_input=name in ("pump", "get", "poll", "peek", "clear"),
            )
        _patch_event_wait(pygame, event_module)

    display_module = _safe_pygame_module(pygame, "display")
    if display_module is not None:
        _patch_display_module(pygame, display_module)
        for name in (
            "init",
            "get_init",
            "get_driver",
            "Info",
            "get_wm_info",
            "list_modes",
            "mode_ok",
            "gl_get_attribute",
            "gl_set_attribute",
            "get_active",
            "iconify",
            "toggle_fullscreen",
            "set_gamma",
            "set_gamma_ramp",
            "set_icon",
            "set_caption",
            "get_caption",
            "set_palette",
            "get_num_displays",
            "get_allow_screensaver",
            "set_allow_screensaver",
            "get_desktop_sizes",
            "is_fullscreen",
        ):
            _wrap_main_function(
                display_module,
                name,
                after=0.002,
            )

    key_module = _safe_pygame_module(pygame, "key")
    if key_module is not None:
        _patch_key_module(pygame, key_module)
        for name in (
            "get_focused",
            "get_mods",
            "name",
            "key_code",
            "set_mods",
            "start_text_input",
            "stop_text_input",
            "set_text_input_rect",
        ):
            _wrap_main_function(key_module, name, after=0.001)

    mouse_module = _safe_pygame_module(pygame, "mouse")
    if mouse_module is not None:
        for name in (
            "get_focused",
            "set_visible",
            "get_visible",
            "set_cursor",
            "get_cursor",
        ):
            _wrap_main_function(mouse_module, name, after=0.001)
        _patch_mouse_state_functions(pygame, mouse_module)

    image_module = _safe_pygame_module(pygame, "image")
    if image_module is not None:
        _patch_image_module(image_module)

    joystick = _safe_pygame_module(pygame, "joystick")
    if joystick:
        for name in ("init", "get_count", "quit"):
            native = getattr(joystick, name)
            if getattr(native, "_pythonide_ios_wrapped", False):
                continue

            def joystick_call(*args, _name=name, _native=native, **kwargs):
                if _name == "quit":
                    _close_virtual_joystick()
                elif _name == "get_count":
                    if _USE_FRAME_HOST and _VIRTUAL_JOYSTICK is None:
                        query = getattr(_native_lib(), "pygame_ios_query_virtual_joystick", None)
                        if query:
                            query()
                    _sync_virtual_joystick(pygame)
                result = _native(*args, **kwargs)
                if _name == "init":
                    _sync_virtual_joystick(pygame)
                return result

            joystick_call._pythonide_ios_wrapped = True
            setattr(joystick, name, joystick_call)

    _patch_mixer_module(pygame)
    _patch_font_module(pygame)
    _patch_time_module(pygame)
    _patch_transform_module(pygame)


def _patch_event_wait(pygame, event_module):
    original_poll = _safe_getattr(event_module, "poll", None)
    if not callable(original_poll):
        return
    original_wait = _safe_getattr(event_module, "wait", None)
    if not callable(original_wait) or _safe_getattr(original_wait, "_pythonide_ios_wrapped", False):
        return
    noevent = _safe_getattr(pygame, "NOEVENT", 0)

    def wait_wrapper(timeout=0):
        try:
            timeout_ms = int(timeout or 0)
        except Exception:
            timeout_ms = 0
        deadline = None if timeout_ms <= 0 else time.monotonic() + timeout_ms / 1000.0
        while True:
            event = original_poll()
            if getattr(event, "type", None) != noevent:
                _native_pump(0.001)
                return event
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return event
                _cooperative_wait(min(remaining, 0.012))
            else:
                _cooperative_wait(0.012)

    wait_wrapper._pythonide_ios_wrapped = True
    wait_wrapper._pythonide_original = original_wait
    event_module.wait = wait_wrapper


def _patch_if_loaded():
    _patch_pygame(sys.modules.get("pygame"), force=True)


def install(force=False):
    if not _enabled():
        return
    _configure_sdl_audio_environment()
    _patch_if_loaded()
    try:
        from runtime import ips_lazy_imports

        ips_lazy_imports.register("pygame", _patch_if_loaded)
    except Exception:
        pass
