"""Offline whole-document formatting used by the native editor.

The bridge passes source text directly to Black. It never imports or executes
the user's module, and it returns a small, stable JSON contract to Swift.
"""

from __future__ import annotations

import json
import re


_PARSE_LOCATION = re.compile(r"Cannot parse:\s*(\d+):(\d+)")


def _response(status: str, **payload: object) -> str:
    return json.dumps(
        {"status": status, **payload},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _restore_uniform_line_endings(source: str, formatted: str) -> str:
    if "\r\n" in source and "\n" not in source.replace("\r\n", ""):
        return formatted.replace("\r\n", "\n").replace("\n", "\r\n")
    if "\r" in source and "\n" not in source:
        return formatted.replace("\r\n", "\n").replace("\n", "\r")
    return formatted


def format_source(source: str, line_length: int = 88) -> str:
    """Format Python source safely and return the native bridge JSON payload."""

    if not isinstance(source, str):
        return _response("failed")

    try:
        import black
    except Exception:
        return _response("unavailable")

    try:
        mode = black.Mode(line_length=max(40, min(int(line_length), 200)))
        formatted = black.format_file_contents(source, fast=False, mode=mode)
        formatted = _restore_uniform_line_endings(source, formatted)
    except black.NothingChanged:
        return _response("unchanged")
    except black.InvalidInput as error:
        line = getattr(error, "lineno", None)
        if line is None:
            match = _PARSE_LOCATION.search(str(error))
            line = int(match.group(1)) if match else None
        return _response("invalid_syntax", line=line)
    except Exception:
        return _response("failed")

    return _response("formatted", text=formatted)
