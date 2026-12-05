"""
weather — current conditions and forecasts (Apple WeatherKit).

Requires the WeatherKit capability/entitlement on the app and an Apple Developer
account configured for WeatherKit. ``current_location()`` also needs location
permission (request it with the ``permission`` module).

Usage::

    import weather

    now = weather.current(37.33, -122.03)
    # {'temperature': 18.5, 'condition': 'Clear', 'symbol': 'sun.max',
    #  'humidity': 0.4, 'wind_speed': 3.2, 'feels_like': 18.0, 'uv_index': 5}

    today = weather.current_location()          # uses device location
    days  = weather.daily(37.33, -122.03, days=7)
    hours = weather.hourly(37.33, -122.03, hours=24)

Temperatures are in Celsius; wind speed in m/s; humidity is 0..1.
"""

import ctypes
import json

__all__ = ['current', 'current_location', 'daily', 'hourly', 'WeatherError']

_lib = None


class WeatherError(RuntimeError):
    """Raised when a weather request fails."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.weather_invoke_json.restype = ctypes.c_void_p
        _lib.weather_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.weather_free_string.restype = None
        _lib.weather_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib:
        raise WeatherError('Native weather bridge is unavailable.')

    payload_bytes = None
    if payload is not None:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    ptr = lib.weather_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise WeatherError('Native weather bridge returned no response.')

    try:
        text_value = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.weather_free_string(ptr)

    response = json.loads(text_value)
    if response.get('ok'):
        return response.get('result')
    raise WeatherError(response.get('error') or 'Weather request failed.', code=response.get('code'))


def current(latitude, longitude):
    """Return current conditions for a coordinate as a dict."""
    return _invoke('current', {'latitude': float(latitude), 'longitude': float(longitude)})


def current_location():
    """Return current conditions for the device's current location.

    Requires location permission. Raises :class:`WeatherError` if denied.
    """
    from miniapp_security import require
    require('location', operation='read device location for weather')
    return _invoke('current_location')


def daily(latitude, longitude, days=7):
    """Return a daily forecast (list of dicts) for a coordinate."""
    result = _invoke('daily', {
        'latitude': float(latitude), 'longitude': float(longitude), 'days': int(days),
    })
    if isinstance(result, dict):
        return list(result.get('days', []))
    return list(result or [])


def hourly(latitude, longitude, hours=24):
    """Return an hourly forecast (list of dicts) for a coordinate."""
    result = _invoke('hourly', {
        'latitude': float(latitude), 'longitude': float(longitude), 'hours': int(hours),
    })
    if isinstance(result, dict):
        return list(result.get('hours', []))
    return list(result or [])
