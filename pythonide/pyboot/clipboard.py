"""
clipboard — Pythonista 兼容的剪贴板模块

直接通过 ctypes 调用 UIPasteboard，无需额外安装，与 Pythonista 的 clipboard 模块 API 完全兼容。

用法：
    import clipboard
    clipboard.set('复制的内容')
    text = clipboard.get()
    clipboard.clear()
"""

import ctypes

_lib = None

def _init():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        # objc_msgSend
        _lib.objc_msgSend.restype = ctypes.c_void_p
        _lib.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        _lib.objc_getClass.restype = ctypes.c_void_p
        _lib.objc_getClass.argtypes = [ctypes.c_char_p]
        _lib.sel_registerName.restype = ctypes.c_void_p
        _lib.sel_registerName.argtypes = [ctypes.c_char_p]
    except Exception:
        _lib = None
    return _lib


def _nsstring(s: str):
    """Python str → NSString*"""
    lib = _init()
    if lib is None:
        return None
    try:
        cls = lib.objc_getClass(b'NSString')
        sel = lib.sel_registerName(b'stringWithUTF8String:')
        lib.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p]
        lib.objc_msgSend.restype = ctypes.c_void_p
        return lib.objc_msgSend(cls, sel, s.encode('utf-8'))
    except Exception:
        return None


def _nsstring_to_str(ns_ptr) -> str:
    """NSString* → Python str"""
    if ns_ptr is None or ns_ptr == 0:
        return ''
    lib = _init()
    if lib is None:
        return ''
    try:
        sel = lib.sel_registerName(b'UTF8String')
        lib.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.objc_msgSend.restype = ctypes.c_char_p
        result = lib.objc_msgSend(ns_ptr, sel)
        if result:
            return result.decode('utf-8', errors='replace')
    except Exception:
        pass
    return ''


def _get_pasteboard():
    lib = _init()
    if lib is None:
        return None
    try:
        cls = lib.objc_getClass(b'UIPasteboard')
        sel = lib.sel_registerName(b'generalPasteboard')
        lib.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.objc_msgSend.restype = ctypes.c_void_p
        return lib.objc_msgSend(cls, sel)
    except Exception:
        return None


def get() -> str:
    """获取剪贴板中的文字内容。没有内容时返回空字符串。"""
    from miniapp_security import require
    require('clipboard_read', operation='clipboard.get')
    try:
        pb = _get_pasteboard()
        if pb is None:
            return ''
        lib = _init()
        sel = lib.sel_registerName(b'string')
        lib.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.objc_msgSend.restype = ctypes.c_void_p
        ns_str = lib.objc_msgSend(pb, sel)
        return _nsstring_to_str(ns_str)
    except Exception:
        return ''


def set(text: str) -> None:
    """将字符串写入剪贴板。"""
    from miniapp_security import require
    require('clipboard_write', operation='clipboard.set')
    try:
        pb = _get_pasteboard()
        if pb is None:
            return
        lib = _init()
        ns_str = _nsstring(str(text))
        sel = lib.sel_registerName(b'setString:')
        lib.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        lib.objc_msgSend.restype = None
        lib.objc_msgSend(pb, sel, ns_str)
    except Exception:
        pass


def clear() -> None:
    """清空剪贴板。"""
    from miniapp_security import require
    require('clipboard_write', operation='clipboard.clear')
    try:
        pb = _get_pasteboard()
        if pb is None:
            return
        lib = _init()
        ns_str = _nsstring('')
        sel = lib.sel_registerName(b'setString:')
        lib.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        lib.objc_msgSend.restype = None
        lib.objc_msgSend(pb, sel, ns_str)
    except Exception:
        pass


# Pythonista 兼容别名：clipboard.get_text() / clipboard.set_text()
get_text = get
set_text = set

__all__ = ['get', 'set', 'clear', 'get_text', 'set_text']
