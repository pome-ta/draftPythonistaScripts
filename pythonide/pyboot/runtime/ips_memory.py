"""Low-risk cache release for iOS memory-pressure notifications."""

import gc
import importlib
import linecache
import re
import sys


def _clear_callable_cache(owner, name):
    callback = getattr(getattr(owner, name, None), "cache_clear", None)
    if not callable(callback):
        return False
    try:
        callback()
        return True
    except Exception:
        return False


def release_caches():
    """Release recreatable caches without importing optional heavy packages."""
    result = {
        "inactive_notebooks": 0,
        "project_cache_entries": 0,
        "jedi": False,
        "pillow": False,
        "matplotlib": False,
        "font_caches": 0,
        "collected": 0,
    }

    ips_exec = sys.modules.get("runtime.ips_exec")
    if ips_exec is not None:
        release_runtime = getattr(ips_exec, "release_runtime_caches", None)
        if callable(release_runtime):
            try:
                runtime_result = release_runtime(preserve_active_notebooks=True)
                if isinstance(runtime_result, dict):
                    result["inactive_notebooks"] = runtime_result.get("inactive_notebooks", 0)
                    result["project_cache_entries"] = runtime_result.get("project_cache_entries", 0)
            except Exception:
                pass

    jedi_worker = sys.modules.get("jedi_worker")
    if jedi_worker is not None:
        release_jedi = getattr(jedi_worker, "release_caches", None)
        if callable(release_jedi):
            try:
                result["jedi"] = bool(release_jedi())
            except Exception:
                pass

    pil_image = sys.modules.get("PIL.Image")
    if pil_image is not None:
        clear_cache = getattr(getattr(pil_image, "core", None), "clear_cache", None)
        if callable(clear_cache):
            try:
                clear_cache()
                result["pillow"] = True
            except Exception:
                pass

    pyplot = sys.modules.get("matplotlib.pyplot")
    if pyplot is not None:
        close = getattr(pyplot, "close", None)
        if callable(close):
            try:
                close("all")
                result["matplotlib"] = True
            except Exception:
                pass

    font_manager = sys.modules.get("matplotlib.font_manager")
    if font_manager is not None:
        if _clear_callable_cache(font_manager, "_get_font"):
            result["font_caches"] += 1
        manager = getattr(font_manager, "fontManager", None)
        if manager is not None and _clear_callable_cache(manager, "_findfont_cached"):
            result["font_caches"] += 1

    linecache.clearcache()
    re.purge()
    sys.path_importer_cache.clear()
    importlib.invalidate_caches()
    result["collected"] = gc.collect()
    return result
