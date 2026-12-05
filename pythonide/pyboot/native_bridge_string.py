"""Ownership-safe adapters for strdup-backed native bridge strings."""

from __future__ import annotations

import ctypes


def configure_owned_results(library, *function_names):
    """Make named ctypes calls return ``bytes`` and free their C allocation.

    Swift bridge string exports return ``strdup`` memory.  Declaring them as
    ``c_char_p`` copies the bytes but discards the address, making the required
    free impossible.  The errcheck conversion retains the pointer long enough
    to copy and release it while preserving the historic bytes-facing API.
    """
    free = library.bridge_free_cstring
    free.argtypes = [ctypes.c_void_p]
    free.restype = None

    def take(pointer, _function, _arguments):
        if not pointer:
            return None
        try:
            return ctypes.string_at(pointer)
        finally:
            free(pointer)

    for name in function_names:
        function = getattr(library, name)
        function.restype = ctypes.c_void_p
        function.errcheck = take
    return library


__all__ = ["configure_owned_results"]
