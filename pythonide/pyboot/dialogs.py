"""
dialogs — Pythonista 兼容的对话框模块
通过 stdin/stdout RPC 通道与 Swift 侧 DialogsBridge 通信。

支持的函数：
    alert(title, message='', *button_titles, hide_cancel_button=False)
    input_alert(title, message='', placeholder='', secure=False, default='')
    list_dialog(title, items, multiple=False)
    form_dialog(title, fields)
    date_dialog(title, mode='date')
    hud_alert(message, duration=1.0)
    editor  (stub, 兼容性)
"""

import sys
import base64
import json

__all__ = [
    'alert', 'input_alert', 'list_dialog', 'form_dialog',
    'date_dialog', 'hud_alert', 'editor',
]

# ── RPC 通道常量（与 InteractivePythonService.swift 保持一致）──────────────
_RPC_PREFIX  = "__DIALOGS__"
_OK_PREFIX   = "__DIALOGS_OK__"
_ERR_PREFIX  = "__DIALOGS_ERR__"


def _b64enc(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


def _b64dec(s: str) -> str:
    return base64.b64decode(s).decode("utf-8")


def _rpc(cmd: str, payload: dict) -> str:
    """
    向 Swift 发出 RPC 请求，阻塞等待响应。
    返回响应 payload 字符串（已 base64 解码）。
    取消时抛出 KeyboardInterrupt，其他错误抛出 RuntimeError。
    """
    payload_b64 = _b64enc(json.dumps(payload, ensure_ascii=False))
    line = f"{_RPC_PREFIX} {cmd} {payload_b64}\n"

    # 写到 stdout（Swift 的 stdout reader 会拦截 __DIALOGS__ 行）
    sys.stdout.write(line)
    sys.stdout.flush()

    # 从 stdin 读取 Swift 的响应
    resp = sys.stdin.readline()
    if not resp:
        raise KeyboardInterrupt()

    resp = resp.rstrip("\n")

    if resp.startswith(_OK_PREFIX):
        rest = resp[len(_OK_PREFIX):].strip()
        return _b64dec(rest) if rest else ""
    elif resp.startswith(_ERR_PREFIX):
        msg = resp[len(_ERR_PREFIX):].strip()
        if msg == "cancelled":
            raise KeyboardInterrupt()
        raise RuntimeError(msg)
    else:
        # 未知格式：保守地当作取消
        raise KeyboardInterrupt()


# ── 公共 API ──────────────────────────────────────────────────────────────────

def alert(title: str, message: str = "", *button_titles, hide_cancel_button: bool = False) -> int:
    """
    弹出原生确认对话框。

    参数：
        title              — 对话框标题
        message            — 可选正文
        *button_titles     — 按钮标题（默认 ['OK']）
        hide_cancel_button — True 时所有按钮均为普通样式

    返回：
        按下的按钮索引（1-based，与 Pythonista 兼容）
    取消时抛出 KeyboardInterrupt。

    示例：
        if dialogs.alert('确认删除？', '此操作不可撤销', '删除', '取消') == 1:
            do_delete()
    """
    buttons = list(button_titles) if button_titles else ["OK"]
    payload = {
        "title":              title,
        "message":            message,
        "buttons":            buttons,
        "hide_cancel_button": hide_cancel_button,
    }
    result = _rpc("ALERT", payload)
    return int(result) if result.isdigit() else 1


def input_alert(title: str, message: str = "", placeholder: str = "",
                secure: bool = False, default_text: str = "") -> str:
    """
    弹出文本输入对话框。

    参数：
        title        — 标题
        message      — 可选提示文字
        placeholder  — 输入框占位符
        secure       — True 时为密码输入（字符遮蔽）
        default_text — 输入框默认值

    返回：用户输入的字符串
    取消时抛出 KeyboardInterrupt。

    示例：
        name = dialogs.input_alert('请输入你的名字', placeholder='例如：张三')
        print(f'你好，{name}！')
    """
    payload = {
        "title":       title,
        "message":     message,
        "placeholder": placeholder,
        "secure":      secure,
        "default":     default_text,
    }
    return _rpc("INPUT_ALERT", payload)


def list_dialog(title: str, items: list, multiple: bool = False):
    """
    弹出列表选择对话框。

    参数：
        title    — 标题
        items    — 字符串列表
        multiple — True 时允许多选（返回列表），False 时单选（返回字符串）

    返回：
        single: 选中的字符串
        multiple: 选中的字符串列表
    取消时抛出 KeyboardInterrupt。

    示例：
        color = dialogs.list_dialog('选择颜色', ['红色', '绿色', '蓝色'])
        print(f'你选了：{color}')
    """
    payload = {
        "title":    title,
        "items":    [str(i) for i in items],
        "multiple": multiple,
    }
    result = _rpc("LIST_DIALOG", payload)
    if multiple:
        try:
            return json.loads(result)
        except Exception:
            return []
    return result


def form_dialog(title: str, fields: list) -> dict:
    """
    弹出表单对话框，一次性收集多个字段。

    字段格式（与 Pythonista 兼容）：
        {
            'type':        'text' | 'password' | 'number' | 'email' | 'url' | 'switch',
            'key':         'field_key',         # 结果字典中的 key
            'title':       '字段标签',
            'value':       '默认值',            # 可选
            'placeholder': '占位符',            # 可选
        }

    返回：{key: value} 字典（switch 字段值为 bool，其余为 str）
    取消时抛出 KeyboardInterrupt。

    示例：
        result = dialogs.form_dialog('登录', [
            {'type': 'text',     'key': 'user', 'title': '用户名'},
            {'type': 'password', 'key': 'pwd',  'title': '密码'},
        ])
        print(result['user'], result['pwd'])
    """
    payload = {
        "title":  title,
        "fields": fields,
    }
    result = _rpc("FORM_DIALOG", payload)
    try:
        return json.loads(result)
    except Exception:
        return {}


def date_dialog(title: str = "选择日期", mode: str = "date") -> str:
    """
    弹出日期/时间选择器。

    参数：
        title — 标题
        mode  — 'date' | 'time' | 'datetime'

    返回：ISO 8601 格式的时间字符串，例如 '2025-03-01T12:00:00+08:00'
    取消时抛出 KeyboardInterrupt。

    示例：
        dt = dialogs.date_dialog('选择生日', mode='date')
        print(f'生日：{dt}')
    """
    payload = {
        "title": title,
        "mode":  mode,
    }
    return _rpc("DATE_DIALOG", payload)


def hud_alert(message: str, duration: float = 1.0) -> None:
    """
    显示短暂的 HUD 提示，自动消失，无需用户操作。

    参数：
        message  — 提示文字
        duration — 显示秒数（默认 1.0）

    示例：
        dialogs.hud_alert('已保存！')
        dialogs.hud_alert('操作成功', duration=2.0)
    """
    payload = {
        "message":  message,
        "duration": float(duration),
    }
    _rpc("HUD_ALERT", payload)


# ── 兼容性 stub ───────────────────────────────────────────────────────────────

class editor:  # noqa: N801
    """Pythonista editor 模块 stub（部分兼容，避免 ImportError）"""
    @staticmethod
    def get_path() -> str:
        return ""

    @staticmethod
    def get_text() -> str:
        return ""

    @staticmethod
    def replace_text(start: int, end: int, replacement: str) -> None:
        raise NotImplementedError("TextFieldProxy.replace_text is not yet implemented")

    @staticmethod
    def get_selection() -> tuple:
        return (0, 0)

    @staticmethod
    def set_selection(start: int, end: int = -1) -> None:
        raise NotImplementedError("TextFieldProxy.set_selection is not yet implemented")

    @staticmethod
    def make_new_file(name: str = "", text: str = "") -> None:
        raise NotImplementedError("TextFieldProxy.make_new_file is not yet implemented")
