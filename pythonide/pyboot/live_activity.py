"""
live_activity — 控制 Dynamic Island 和 Live Activity 的 Python 接口

使用方法:
    import live_activity

    # 开始一个 Live Activity
    live_activity.start(
        title="下载中",
        message="正在下载文件...",
        progress=0.0,
        icon="arrow.down.circle.fill"
    )

    # 更新
    live_activity.update(progress=0.5, message="50% 完成")

    # 结束
    live_activity.end(message="下载完成")
"""
import ctypes, json

_lib = ctypes.CDLL(None)

__all__ = ['start', 'update', 'end', 'is_supported']


def _call(func_name, payload):
    try:
        fn = getattr(_lib, func_name)
        fn.argtypes = [ctypes.c_char_p]
        fn.restype = ctypes.c_int
        data = json.dumps(payload).encode('utf-8')
        return fn(data)
    except Exception:
        return -1


def is_supported():
    """检查当前设备是否支持 Live Activity"""
    try:
        fn = _lib.live_activity_is_supported
        fn.restype = ctypes.c_int
        return fn() == 1
    except Exception:
        return False


def start(title="", message="", progress=None, icon=None, compact_text=None):
    """
    开始一个 Live Activity，在 Dynamic Island / 锁屏显示。

    参数:
        title: str - 标题文本
        message: str - 详细消息
        progress: float (0.0-1.0) - 进度值（可选）
        icon: str - SF Symbol 名称（可选）
        compact_text: str - Dynamic Island 紧凑模式显示的简短文本（可选）
    """
    payload = {"title": title, "message": message}
    if progress is not None:
        payload["progress"] = max(0.0, min(1.0, float(progress)))
    if icon:
        payload["icon"] = icon
    if compact_text:
        payload["compact_text"] = compact_text
    return _call("live_activity_start", payload)


def update(title=None, message=None, progress=None, icon=None, compact_text=None):
    """
    更新当前 Live Activity 的内容。

    只传需要更新的字段，未传的字段保持不变。
    """
    payload = {}
    if title is not None:
        payload["title"] = title
    if message is not None:
        payload["message"] = message
    if progress is not None:
        payload["progress"] = max(0.0, min(1.0, float(progress)))
    if icon is not None:
        payload["icon"] = icon
    if compact_text is not None:
        payload["compact_text"] = compact_text
    return _call("live_activity_update", payload)


def end(message=None, dismiss_delay=None):
    """
    结束当前 Live Activity。

    参数:
        message: str - 结束时显示的消息（可选）
        dismiss_delay: float - 结束后多少秒自动消失（可选，默认立即消失）
    """
    payload = {}
    if message is not None:
        payload["message"] = message
    if dismiss_delay is not None:
        payload["dismiss_delay"] = float(dismiss_delay)
    return _call("live_activity_end", payload)
