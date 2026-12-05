#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
console — Pythonista-compatible console module.

Provides native iOS alert dialogs (alert, input_alert, login_alert,
password_alert, hud_alert) and console formatting (set_color, set_font,
clear, write_link).

Alert dialogs use native UIAlertController via Swift bridge and block
the calling thread until the user responds, matching Pythonista's
synchronous API behavior.
"""

import sys
import ctypes
from native_bridge_string import configure_owned_results

__all__ = [
    'alert', 'hud_alert', 'input_alert', 'login_alert', 'password_alert',
    'set_color', 'set_font', 'clear', 'write_link',
]

_lib = None


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)

        _lib.console_alert.restype = ctypes.c_int32
        _lib.console_alert.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_bool,
        ]

        _lib.console_hud_alert.restype = None
        _lib.console_hud_alert.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double,
        ]

        configure_owned_results(
            _lib,
            'console_input_alert',
            'console_login_alert',
            'console_password_alert',
        )
        _lib.console_input_alert.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_bool,
        ]

        _lib.console_login_alert.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_char_p,
        ]

        _lib.console_password_alert.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_char_p,
        ]

        _lib.console_set_color.restype = None
        _lib.console_set_color.argtypes = [ctypes.c_float, ctypes.c_float, ctypes.c_float]

        _lib.console_reset_style.restype = None
        _lib.console_reset_style.argtypes = []

        _lib.console_set_font.restype = None
        _lib.console_set_font.argtypes = [ctypes.c_char_p, ctypes.c_float]

        _lib.console_clear.restype = None
        _lib.console_clear.argtypes = []

        _lib.console_write_link.restype = None
        _lib.console_write_link.argtypes = [ctypes.c_char_p, ctypes.c_char_p]

    except Exception:
        _lib = False
    return _lib


def _encode(s):
    """Encode a string to UTF-8 bytes for ctypes, or None."""
    if s is None:
        return None
    return str(s).encode('utf-8')


def alert(title: str, message: str = '', *, button1: str = 'OK', button2: str = '',
          button3: str = '', hide_cancel_button: bool = False) -> int:
    """Show a native modal alert dialog.

    Returns the 1-based index of the button pressed.
    Raises KeyboardInterrupt if the user taps Cancel.

    Args:
        title: Alert title
        message: Alert message body
        button1, button2, button3: Up to three button labels
        hide_cancel_button: If True, no Cancel button is shown
    """
    lib = _init_lib()
    if lib and lib is not False:
        try:
            result = lib.console_alert(
                _encode(title), _encode(message),
                _encode(button1), _encode(button2), _encode(button3),
                bool(hide_cancel_button),
            )
            if result == 0:
                raise KeyboardInterrupt('User cancelled')
            return int(result)
        except KeyboardInterrupt:
            raise
        except Exception:
            pass

    # Fallback: text-based
    print(f'\n=== {title} ===')
    if message:
        print(message)
    buttons = [b for b in [button1, button2, button3] if b]
    for i, b in enumerate(buttons, 1):
        print(f'  [{i}] {b}')
    if not hide_cancel_button:
        print('  [0] Cancel')
    try:
        choice = input('Choose: ').strip()
        if choice == '0' and not hide_cancel_button:
            raise KeyboardInterrupt('User cancelled')
        idx = int(choice) if choice.isdigit() else 1
        return max(1, min(idx, len(buttons)))
    except (EOFError, ValueError):
        return 1


def hud_alert(message: str, icon: str = '', duration: float = 1.5) -> None:
    """Show a brief HUD-style notification overlay.

    Args:
        message: Text to display
        icon: Optional emoji or SF Symbol name
        duration: Display duration in seconds (default 1.5)
    """
    lib = _init_lib()
    if lib and lib is not False:
        try:
            lib.console_hud_alert(
                _encode(message), _encode(icon), float(duration))
            return
        except Exception:
            pass
    print(f'[HUD] {message}')


def input_alert(title: str, message: str = '', input_text: str = '',
                ok_button_title: str = 'OK', hide_cancel_button: bool = False) -> str:
    """Show a native alert with a text input field.

    Returns the entered text.
    Raises KeyboardInterrupt if cancelled.

    Args:
        title: Alert title
        message: Alert message
        input_text: Default text in the input field
        ok_button_title: Label for the confirm button
        hide_cancel_button: If True, no Cancel button is shown
    """
    lib = _init_lib()
    if lib and lib is not False:
        try:
            result = lib.console_input_alert(
                _encode(title), _encode(message), _encode(input_text),
                _encode(ok_button_title), bool(hide_cancel_button),
            )
            if result is None:
                raise KeyboardInterrupt('User cancelled')
            return result.decode('utf-8')
        except KeyboardInterrupt:
            raise
        except Exception:
            pass

    # Fallback
    print(f'\n=== {title} ===')
    if message:
        print(message)
    try:
        result = input(f'[{ok_button_title}] ({input_text}): ').strip()
        return result if result else input_text
    except (EOFError, KeyboardInterrupt):
        if hide_cancel_button:
            return input_text
        raise KeyboardInterrupt('User cancelled')


def login_alert(title: str, message: str = '', login: str = '', password: str = '',
                ok_button_title: str = 'OK') -> tuple:
    """Show a native login dialog with username and password fields.

    Returns a (username, password) tuple.
    Raises KeyboardInterrupt if cancelled.
    """
    lib = _init_lib()
    if lib and lib is not False:
        try:
            result = lib.console_login_alert(
                _encode(title), _encode(message), _encode(login),
                _encode(password), _encode(ok_button_title),
            )
            if result is None:
                raise KeyboardInterrupt('User cancelled')
            parts = result.decode('utf-8').split('\n', 1)
            return (parts[0], parts[1] if len(parts) > 1 else '')
        except KeyboardInterrupt:
            raise
        except Exception:
            pass

    # Fallback
    print(f'\n=== {title} ===')
    if message:
        print(message)
    try:
        user = input(f'Username ({login}): ').strip() or login
        pw = input('Password: ').strip() or password
        return (user, pw)
    except (EOFError, KeyboardInterrupt):
        raise KeyboardInterrupt('User cancelled')


def password_alert(title: str, message: str = '', password: str = '',
                   ok_button_title: str = 'OK') -> str:
    """Show a native password input dialog (secure text field).

    Returns the entered password.
    Raises KeyboardInterrupt if cancelled.
    """
    lib = _init_lib()
    if lib and lib is not False:
        try:
            result = lib.console_password_alert(
                _encode(title), _encode(message),
                _encode(password), _encode(ok_button_title),
            )
            if result is None:
                raise KeyboardInterrupt('User cancelled')
            return result.decode('utf-8')
        except KeyboardInterrupt:
            raise
        except Exception:
            pass

    # Fallback
    print(f'\n=== {title} ===')
    if message:
        print(message)
    try:
        pw = input('Password: ').strip() or password
        return pw
    except (EOFError, KeyboardInterrupt):
        raise KeyboardInterrupt('User cancelled')


def set_color(r: float = None, g: float = None, b: float = None):
    """Set console text color using RGB values (0.0–1.0 each).

    Call with no arguments or None to reset to default color.
    """
    if r is None and g is None and b is None:
        lib = _init_lib()
        if lib and lib is not False:
            try:
                lib.console_reset_style()
                return
            except Exception:
                pass
        sys.stdout.write('\033[0m')
        sys.stdout.flush()
        return

    r = float(r) if r is not None else 1.0
    g = float(g) if g is not None else 1.0
    b = float(b) if b is not None else 1.0

    lib = _init_lib()
    if lib and lib is not False:
        try:
            lib.console_set_color(r, g, b)
            return
        except Exception:
            pass

    ri = int(max(0, min(r, 1)) * 255)
    gi = int(max(0, min(g, 1)) * 255)
    bi = int(max(0, min(b, 1)) * 255)
    sys.stdout.write(f'\033[38;2;{ri};{gi};{bi}m')
    sys.stdout.flush()


def set_font(name: str = None, size: float = None):
    """Set console font name and/or size.

    On iOS, actual font changes are limited; this primarily controls
    text weight (bold for large sizes) via ANSI codes. Call with
    no arguments to reset.

    Args:
        name: Font name (informational on iOS)
        size: Font size; > 16 uses bold
    """
    if name is None and size is None:
        lib = _init_lib()
        if lib and lib is not False:
            try:
                lib.console_reset_style()
                return
            except Exception:
                pass
        sys.stdout.write('\033[22m')
        sys.stdout.flush()
        return

    lib = _init_lib()
    if lib and lib is not False:
        try:
            lib.console_set_font(
                _encode(name or ''),
                float(size or 14),
            )
            return
        except Exception:
            pass

    if size and size > 16:
        sys.stdout.write('\033[1m')
    else:
        sys.stdout.write('\033[22m')
    sys.stdout.flush()


def clear():
    """Clear the console output."""
    lib = _init_lib()
    if lib and lib is not False:
        try:
            lib.console_clear()
            return
        except Exception:
            pass
    print('\033[2J\033[H', end='', flush=True)


def write_link(title: str, url: str = '', font: tuple = None):
    """Write a clickable hyperlink to the console.

    Uses OSC 8 escape sequence for terminal hyperlinks.

    Args:
        title: Visible link text
        url: Target URL
        font: Optional (font_name, size) tuple (informational)
    """
    lib = _init_lib()
    if lib and lib is not False:
        try:
            lib.console_write_link(_encode(title), _encode(url or ''))
            return
        except Exception:
            pass

    if url:
        print(f'{title} ({url})')
    else:
        print(title)
