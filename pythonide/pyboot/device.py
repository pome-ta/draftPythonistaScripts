"""
device — iOS device information.

Usage::

    import device

    print(device.name())              # 'iPhone 16 Pro'
    print(device.system_version())    # '18.0'
    print(device.battery_level())     # 0.85
    print(device.screen_size())       # (393.0, 852.0)
    print(device.total_memory())      # 6442450944
"""

import ctypes
from native_bridge_string import configure_owned_results

__all__ = [
    'name', 'model', 'system_name', 'system_version',
    'identifier_for_vendor',
    'battery_level', 'battery_state',
    'orientation',
    'screen_width', 'screen_height', 'screen_size', 'screen_scale',
    'screen_brightness', 'set_screen_brightness',
    'total_memory', 'processor_count', 'system_uptime',
    'thermal_state', 'is_low_power_mode',
    'locale', 'timezone', 'preferred_languages',
]

_lib = None

def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        configure_owned_results(
            _lib,
            'device_name', 'device_model', 'device_system_name',
            'device_system_version', 'device_identifier_for_vendor',
            'device_battery_state', 'device_orientation',
            'device_thermal_state', 'device_locale', 'device_timezone',
            'device_preferred_languages',
        )

        _lib.device_battery_level.restype = ctypes.c_float
        _lib.device_screen_width.restype = ctypes.c_double
        _lib.device_screen_height.restype = ctypes.c_double
        _lib.device_screen_scale.restype = ctypes.c_double
        _lib.device_screen_brightness.restype = ctypes.c_double
        _lib.device_set_screen_brightness.restype = None
        _lib.device_set_screen_brightness.argtypes = [ctypes.c_double]
        _lib.device_total_memory.restype = ctypes.c_uint64
        _lib.device_processor_count.restype = ctypes.c_int
        _lib.device_system_uptime.restype = ctypes.c_double
        _lib.device_is_multitasking_supported.restype = ctypes.c_bool
        _lib.device_is_low_power_mode.restype = ctypes.c_bool
        return _lib
    except Exception as e:
        print(f"[device] bridge init failed: {e}")
        return None

def _s(fn_name):
    lib = _init_lib()
    if not lib: return ''
    r = getattr(lib, fn_name)()
    return r.decode('utf-8') if r else ''

def name():
    return _s('device_name')

def model():
    return _s('device_model')

def system_name():
    return _s('device_system_name')

def system_version():
    return _s('device_system_version')

def identifier_for_vendor():
    return _s('device_identifier_for_vendor')

def battery_level():
    """Battery level 0.0-1.0, -1.0 if monitoring unavailable."""
    lib = _init_lib()
    return float(lib.device_battery_level()) if lib else -1.0

def battery_state():
    """'unknown', 'unplugged', 'charging', 'full'."""
    return _s('device_battery_state')

def orientation():
    return _s('device_orientation')

def screen_width():
    lib = _init_lib()
    return lib.device_screen_width() if lib else 0

def screen_height():
    lib = _init_lib()
    return lib.device_screen_height() if lib else 0

def screen_size():
    """Returns (width, height) tuple."""
    return (screen_width(), screen_height())

def screen_scale():
    lib = _init_lib()
    return lib.device_screen_scale() if lib else 1.0

def screen_brightness():
    lib = _init_lib()
    return lib.device_screen_brightness() if lib else 0.5

def set_screen_brightness(value):
    """Set brightness 0.0-1.0."""
    lib = _init_lib()
    if lib: lib.device_set_screen_brightness(float(value))

def total_memory():
    """Physical RAM in bytes."""
    lib = _init_lib()
    return int(lib.device_total_memory()) if lib else 0

def processor_count():
    lib = _init_lib()
    return int(lib.device_processor_count()) if lib else 1

def system_uptime():
    """Seconds since last boot."""
    lib = _init_lib()
    return lib.device_system_uptime() if lib else 0

def thermal_state():
    """'nominal', 'fair', 'serious', 'critical'."""
    return _s('device_thermal_state')

def is_low_power_mode():
    lib = _init_lib()
    return bool(lib.device_is_low_power_mode()) if lib else False

def locale():
    return _s('device_locale')

def timezone():
    return _s('device_timezone')

def preferred_languages():
    """List of preferred language codes."""
    s = _s('device_preferred_languages')
    return s.split(',') if s else []
