"""
keyboard — 自定义键盘工具栏的 Python 接口

使用方法:
    import keyboard

    # 添加快捷键按钮到编辑器键盘工具栏
    keyboard.add_button("Tab", action=lambda: keyboard.insert_text("    "))
    keyboard.add_button("if", action=lambda: keyboard.insert_text("if :\\n    ", offset=-6))
    keyboard.add_button("def", action=lambda: keyboard.insert_snippet("def ${1:name}(${2:args}):\\n    ${0:pass}"))

    # 添加分组
    keyboard.add_group("常用", buttons=[
        keyboard.Button("print", action=lambda: keyboard.insert_text("print()")),
        keyboard.Button("import", action=lambda: keyboard.insert_text("import ")),
    ])

    # 移除按钮
    keyboard.remove_button("Tab")

    # 清空自定义按钮
    keyboard.clear()
"""
import ctypes
import contextvars
import json
import threading
import uuid

_lib = ctypes.CDLL(None)

__all__ = [
    'add_button', 'add_group', 'remove_button', 'clear',
    'insert_text', 'insert_snippet', 'move_cursor',
    'Button', 'set_buttons',
]

_callbacks = {}
_callbacks_lock = threading.Lock()
_editor = contextvars.ContextVar("keyboard_editor", default=None)


class Button:
    """键盘工具栏按钮"""

    def __init__(self, label, action=None, icon=None):
        self.label = label
        self.icon = icon
        self.action = action

    def to_dict(self):
        d = {"label": self.label}
        if self.icon:
            d["icon"] = self.icon
        return d


def _dispatch_callback(registration, editor):
    with _callbacks_lock:
        callback = next((fn for token, fn in _callbacks.values() if token == registration), None)
    if callback is not None:
        binding = _editor.set(editor)
        try:
            callback()
        finally:
            _editor.reset(binding)


def _register(button):
    button_id = f"btn_{button.label}"
    item = dict(button.to_dict(), id=button_id)
    if callable(button.action):
        token = str(uuid.uuid4())
        _callbacks[button_id] = (token, button.action)
        item["callback"] = token
    else:
        _callbacks.pop(button_id, None)
    return item


def _send(func_name, payload):
    try:
        if func_name == "keyboard_editor_action" and _editor.get() is not None:
            payload["editor"] = _editor.get()
        fn = getattr(_lib, func_name)
        fn.argtypes = [ctypes.c_char_p]
        fn.restype = ctypes.c_int
        data = json.dumps(payload).encode('utf-8')
        return fn(data)
    except Exception:
        return -1


def add_button(label, action=None, icon=None):
    """
    添加一个按钮到键盘工具栏。

    参数:
        label: str - 按钮文字
        action: callable - 点击时的回调函数
        icon: str - SF Symbol 图标名（可选）
    """
    with _callbacks_lock:
        return _send("keyboard_toolbar_update", dict(_register(Button(label, action, icon)), action="add"))


def add_group(name, buttons):
    """
    添加一组按钮。

    参数:
        name: str - 组名
        buttons: list[Button] - 按钮列表
    """
    with _callbacks_lock:
        items = [_register(btn) for btn in buttons]
        return _send("keyboard_toolbar_update", {"action": "add_group", "group": name, "buttons": items})


def set_buttons(buttons):
    """
    替换所有键盘工具栏按钮。

    参数:
        buttons: list[Button] - 新的按钮列表
    """
    with _callbacks_lock:
        _callbacks.clear()
        items = [_register(btn) for btn in buttons]
        return _send("keyboard_toolbar_update", {"action": "set_all", "buttons": items})


def remove_button(label):
    """移除指定按钮"""
    btn_id = f"btn_{label}"
    with _callbacks_lock:
        _callbacks.pop(btn_id, None)
        return _send("keyboard_toolbar_update", {"action": "remove", "id": btn_id})


def clear():
    """清空所有自定义键盘按钮"""
    with _callbacks_lock:
        _callbacks.clear()
        return _send("keyboard_toolbar_update", {"action": "clear"})


def insert_text(text, offset=0):
    """
    在编辑器当前光标位置插入文本。

    参数:
        text: str - 要插入的文本
        offset: int - 插入后光标偏移量（负数向左移动）
    """
    return _send("keyboard_editor_action", {"action": "insert", "text": text, "offset": offset})


def insert_snippet(template):
    """
    插入代码片段模板（支持 $1, $2, $0 占位符）。

    参数:
        template: str - 代码片段模板
    """
    return _send("keyboard_editor_action", {"action": "snippet", "template": template})


def move_cursor(offset):
    """
    移动光标位置。

    参数:
        offset: int - 移动距离（正数右移，负数左移）
    """
    return _send("keyboard_editor_action", {"action": "move", "offset": offset})
