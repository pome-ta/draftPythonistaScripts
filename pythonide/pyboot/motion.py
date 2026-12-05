"""
motion — Device motion, accelerometer, gyroscope, magnetometer, and altimeter.

Usage::

    import motion

    motion.start_updates()
    acc = motion.get_acceleration()
    if acc:
        print(f"x={acc['x']:.2f} y={acc['y']:.2f} z={acc['z']:.2f}")
    motion.stop_updates()
"""

import ctypes

__all__ = [
    'is_available',
    'start_updates', 'stop_updates',
    'start_accelerometer', 'stop_accelerometer',
    'start_gyroscope', 'stop_gyroscope',
    'start_magnetometer', 'stop_magnetometer',
    'start_altimeter', 'stop_altimeter',
    'get_acceleration', 'get_gravity',
    'get_rotation_rate', 'get_magnetic_field',
    'get_attitude', 'get_altitude',
]

_lib = None


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        _lib.motion_is_available.restype = ctypes.c_bool
        _lib.motion_is_available.argtypes = [ctypes.c_char_p]

        for name in ('motion_start_device_motion',
                      'motion_start_accelerometer',
                      'motion_start_gyroscope',
                      'motion_start_magnetometer'):
            fn = getattr(_lib, name)
            fn.restype = None
            fn.argtypes = [ctypes.c_double]

        for name in ('motion_stop_device_motion',
                      'motion_stop_accelerometer',
                      'motion_stop_gyroscope',
                      'motion_stop_magnetometer',
                      'motion_start_altimeter',
                      'motion_stop_altimeter'):
            fn = getattr(_lib, name)
            fn.restype = None
            fn.argtypes = []

        dbl3 = [ctypes.POINTER(ctypes.c_double)] * 3
        for name in ('motion_get_acceleration', 'motion_get_gravity',
                      'motion_get_rotation_rate', 'motion_get_magnetic_field',
                      'motion_get_attitude'):
            fn = getattr(_lib, name)
            fn.restype = ctypes.c_bool
            fn.argtypes = dbl3

        _lib.motion_get_altitude.restype = ctypes.c_bool
        _lib.motion_get_altitude.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
        ]

        return _lib
    except Exception as e:
        print(f"[motion] bridge init failed: {e}")
        return None


def _get_xyz(func_name):
    lib = _init_lib()
    if not lib:
        return None
    x, y, z = ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    ok = getattr(lib, func_name)(
        ctypes.byref(x), ctypes.byref(y), ctypes.byref(z))
    if not ok:
        return None
    return {'x': x.value, 'y': y.value, 'z': z.value}


def is_available():
    """Return True if device motion is available."""
    lib = _init_lib()
    return bool(lib.motion_is_available(b'device_motion')) if lib else False


def start_updates(interval=0):
    """Start device motion updates (combines accelerometer + gyroscope).
    interval: seconds between updates, 0 = default 60 Hz."""
    lib = _init_lib()
    if lib:
        lib.motion_start_device_motion(float(interval))


def stop_updates():
    """Stop device motion updates."""
    lib = _init_lib()
    if lib:
        lib.motion_stop_device_motion()


def start_accelerometer(interval=0):
    lib = _init_lib()
    if lib:
        lib.motion_start_accelerometer(float(interval))


def stop_accelerometer():
    lib = _init_lib()
    if lib:
        lib.motion_stop_accelerometer()


def start_gyroscope(interval=0):
    lib = _init_lib()
    if lib:
        lib.motion_start_gyroscope(float(interval))


def stop_gyroscope():
    lib = _init_lib()
    if lib:
        lib.motion_stop_gyroscope()


def start_magnetometer(interval=0):
    lib = _init_lib()
    if lib:
        lib.motion_start_magnetometer(float(interval))


def stop_magnetometer():
    lib = _init_lib()
    if lib:
        lib.motion_stop_magnetometer()


def start_altimeter():
    lib = _init_lib()
    if lib:
        lib.motion_start_altimeter()


def stop_altimeter():
    lib = _init_lib()
    if lib:
        lib.motion_stop_altimeter()


def get_acceleration():
    """Return acceleration dict {x, y, z} or None."""
    return _get_xyz('motion_get_acceleration')


def get_gravity():
    """Return gravity dict {x, y, z} or None."""
    return _get_xyz('motion_get_gravity')


def get_rotation_rate():
    """Return rotation rate dict {x, y, z} or None."""
    return _get_xyz('motion_get_rotation_rate')


def get_magnetic_field():
    """Return magnetic field dict {x, y, z} or None."""
    return _get_xyz('motion_get_magnetic_field')


def get_attitude():
    """Return device attitude dict {roll, pitch, yaw} or None."""
    lib = _init_lib()
    if not lib:
        return None
    r, p, y = ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    ok = lib.motion_get_attitude(
        ctypes.byref(r), ctypes.byref(p), ctypes.byref(y))
    if not ok:
        return None
    return {'roll': r.value, 'pitch': p.value, 'yaw': y.value}


def get_altitude():
    """Return altitude dict {pressure, relative_altitude} or None."""
    lib = _init_lib()
    if not lib:
        return None
    pressure = ctypes.c_double()
    rel_alt = ctypes.c_double()
    ok = lib.motion_get_altitude(
        ctypes.byref(pressure), ctypes.byref(rel_alt))
    if not ok:
        return None
    return {'pressure': pressure.value, 'relative_altitude': rel_alt.value}
