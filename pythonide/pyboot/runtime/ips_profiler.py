"""Compact, user-facing formatting for PythonIDE cProfile results."""

import os
import pstats
import re
import unicodedata


_MAX_ROWS = 10
_CALLS_WIDTH = 8
_TIME_WIDTH = 12
_COLUMN_GAP = "  "
_PSEUDO_FILENAMES = {"~", "<string>", "<built-in>", "<unknown>"}
_RUNTIME_ROW_NAMES = {"flushed_print", "import_wrapper"}
_DEFAULT_LABELS = {
    "title": "性能分析",
    "function": "函数",
    "calls": "调用",
    "self_time": "自身耗时",
    "cumulative_time": "累计耗时",
    "script_suffix": "（脚本）",
    "module_suffix": "（模块）",
    "module_import": "模块导入",
}


def render_report(
    profiler,
    *,
    entry_filename,
    entry_file_path=None,
    project_roots=(),
    columns=None,
    labels=None,
):
    """Return the one canonical terminal report for a completed profile run."""
    stats = pstats.Stats(profiler)
    return render_stats(
        stats,
        entry_filename=entry_filename,
        entry_file_path=entry_file_path,
        project_roots=project_roots,
        columns=columns,
        labels=labels,
    )


def render_stats(
    stats,
    *,
    entry_filename,
    entry_file_path=None,
    project_roots=(),
    columns=None,
    labels=None,
):
    labels = _resolved_labels(labels)
    raw_stats = getattr(stats, "stats", {}) or {}
    total_time = max(0.0, float(getattr(stats, "total_tt", 0.0) or 0.0))
    roots = _normalized_roots(project_roots)
    user_keys = {
        key
        for key in raw_stats
        if _is_user_key(
            key,
            entry_filename=entry_filename,
            entry_file_path=entry_file_path,
            project_roots=roots,
        )
    }

    rows = []
    for key in user_keys:
        primitive_calls, call_count, self_time, cumulative_time, _ = raw_stats[key]
        if call_count <= 0 or cumulative_time < 0:
            continue
        is_entry = _is_entry_key(key, entry_filename, entry_file_path)
        rows.append({
            "key": key,
            "label": _user_label(
                key,
                entry_filename,
                roots,
                is_entry=is_entry,
                labels=labels,
            ),
            "calls": call_count,
            "primitive_calls": primitive_calls,
            "self_time": self_time,
            "cumulative_time": cumulative_time,
            "kind": "user",
            "is_entry_module": is_entry and key[2] == "<module>",
        })

    threshold = max(total_time * 0.005, 0.000001)
    synthetic_keys = set()
    for runtime_name, display_name in (
        ("flushed_print", "print"),
        ("import_wrapper", labels["module_import"]),
    ):
        matching = [
            (key, raw_stats[key])
            for key in raw_stats
            if key[2] == runtime_name
            and _is_runtime_key(key, user_keys)
            and _called_by_user(raw_stats[key][4], user_keys)
        ]
        if not matching:
            continue
        primitive_calls = sum(item[1][0] for item in matching)
        call_count = sum(item[1][1] for item in matching)
        self_time = sum(item[1][2] for item in matching)
        cumulative_time = sum(item[1][3] for item in matching)
        if cumulative_time < threshold:
            continue
        synthetic_keys.update(item[0] for item in matching)
        rows.append({
            "key": None,
            "label": display_name,
            "calls": call_count,
            "primitive_calls": primitive_calls,
            "self_time": self_time,
            "cumulative_time": cumulative_time,
            "kind": "boundary",
            "is_entry_module": False,
        })

    for key, values in raw_stats.items():
        if key in user_keys or key in synthetic_keys or _is_runtime_key(key, user_keys):
            continue
        primitive_calls, call_count, self_time, cumulative_time, callers = values
        if call_count <= 0 or cumulative_time < threshold:
            continue
        if not _called_by_user(callers, user_keys):
            continue
        rows.append({
            "key": key,
            "label": _external_label(key),
            "calls": call_count,
            "primitive_calls": primitive_calls,
            "self_time": self_time,
            "cumulative_time": cumulative_time,
            "kind": "boundary",
            "is_entry_module": False,
        })

    rows.sort(key=_row_sort_key)
    rows = rows[:_MAX_ROWS]

    lines = [f"{labels['title']} · {_format_duration(total_time)}"]
    if rows:
        lines.append("")
        lines.extend(_render_table(rows, columns=columns, labels=labels))
    return "\n".join(lines)


def _resolved_labels(labels):
    resolved = dict(_DEFAULT_LABELS)
    if isinstance(labels, dict):
        for key in resolved:
            value = labels.get(key)
            if isinstance(value, str) and value.strip():
                resolved[key] = value
    return resolved


def _normalized_roots(project_roots):
    roots = []
    for root in project_roots or ():
        normalized = _normalized_path(root)
        if normalized and normalized not in roots:
            roots.append(normalized)
    return tuple(roots)


def _normalized_path(path):
    if not isinstance(path, str) or not path or path in _PSEUDO_FILENAMES:
        return None
    if path.startswith("<") and path.endswith(">"):
        return None
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))
    except (OSError, TypeError, ValueError):
        return None


def _path_is_within(path, root):
    try:
        return os.path.commonpath((path, root)) == root
    except (OSError, TypeError, ValueError):
        return False


def _is_user_key(key, *, entry_filename, entry_file_path, project_roots):
    filename = key[0]
    if filename == entry_filename:
        return True

    normalized = _normalized_path(filename)
    entry_path = _normalized_path(entry_file_path)
    if normalized and entry_path and normalized == entry_path:
        return True
    if normalized and any(_path_is_within(normalized, root) for root in project_roots):
        return True
    return False


def _is_entry_key(key, entry_filename, entry_file_path):
    filename = key[0]
    if filename == entry_filename:
        return True
    normalized = _normalized_path(filename)
    entry_path = _normalized_path(entry_file_path)
    return bool(normalized and entry_path and normalized == entry_path)


def _is_runtime_key(key, user_keys):
    if key in user_keys:
        return False
    filename, _, name = key
    basename = os.path.basename(filename)
    if basename.startswith("ips_"):
        return True
    if name in _RUNTIME_ROW_NAMES:
        return True
    if "_lsprof.Profiler" in name:
        return True
    if name == "<built-in method builtins.exec>":
        return True
    return False


def _called_by_user(callers, user_keys):
    return bool(callers) and any(caller in user_keys for caller in callers)


def _user_label(key, entry_filename, project_roots, *, is_entry, labels):
    filename, line_number, function_name = key
    location = _project_location(filename, line_number, entry_filename, project_roots)
    if function_name == "<module>":
        suffix_key = "script_suffix" if is_entry else "module_suffix"
        return f"{os.path.basename(filename or entry_filename)}{labels[suffix_key]}"
    return f"{_clean_function_name(function_name)} · {location}"


def _project_location(filename, line_number, entry_filename, project_roots):
    if filename == entry_filename:
        relative = os.path.basename(filename)
    else:
        normalized = _normalized_path(filename)
        relative = None
        if normalized:
            matching_roots = [root for root in project_roots if _path_is_within(normalized, root)]
            if matching_roots:
                relative = os.path.relpath(normalized, max(matching_roots, key=len))
        if not relative:
            relative = os.path.basename(filename) or os.path.basename(entry_filename)
    return f"{relative}:{line_number}"


def _external_label(key):
    filename, _, function_name = key
    name = _clean_function_name(function_name)
    package = _package_label(filename)
    if package and package.lower() not in name.lower():
        return f"{name} · {package}"
    return name


def _clean_function_name(name):
    match = re.fullmatch(r"<built-in method ([^>]+)>", name)
    if match:
        qualified = match.group(1)
        return qualified.removeprefix("builtins.")

    match = re.fullmatch(r"<method '([^']+)' of '([^']+)' objects>", name)
    if match:
        method, owner = match.groups()
        return f"{owner}.{method}"

    match = re.fullmatch(r"<method '([^']+)' of '([^']+)' object at .+>", name)
    if match:
        method, owner = match.groups()
        return f"{owner}.{method}"
    return name


def _package_label(filename):
    if not filename or filename in _PSEUDO_FILENAMES:
        return ""
    if filename.startswith("<frozen "):
        return "Python"

    normalized = filename.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part]
    for marker in ("site-packages", "PythonSitePackages", "pyzbar_lib", "pyboot"):
        if marker in parts:
            index = parts.index(marker)
            if index + 1 < len(parts):
                return parts[index + 1].split(".")[0]

    for index, part in enumerate(parts):
        if part.startswith("python3.") and index + 1 < len(parts):
            module = parts[index + 1]
            return os.path.splitext(module)[0]

    basename = os.path.basename(filename)
    return os.path.splitext(basename)[0] if basename else ""


def _row_sort_key(row):
    return (
        0 if row["is_entry_module"] else 1,
        -float(row["cumulative_time"]),
        -float(row["self_time"]),
        row["label"],
    )


def _render_table(rows, columns=None, labels=None):
    labels = _resolved_labels(labels)
    terminal_columns = _terminal_columns(columns)
    compact = terminal_columns < 64
    column_gap = " " if compact else _COLUMN_GAP
    minimum_calls_width = 0 if compact else _CALLS_WIDTH
    minimum_time_width = 0 if compact else _TIME_WIDTH
    formatted_calls = [_format_calls(row) for row in rows]
    formatted_self_times = [_format_duration(row["self_time"]) for row in rows]
    formatted_cumulative_times = [
        _format_duration(row["cumulative_time"])
        for row in rows
    ]
    calls_width = max(
        minimum_calls_width,
        _display_width(labels["calls"]),
        *map(_display_width, formatted_calls),
    )
    self_time_width = max(
        minimum_time_width,
        _display_width(labels["self_time"]),
        *map(_display_width, formatted_self_times),
    )
    cumulative_time_width = max(
        minimum_time_width,
        _display_width(labels["cumulative_time"]),
        *map(_display_width, formatted_cumulative_times),
    )
    fixed_width = (
        len(column_gap) * 3
        + calls_width
        + self_time_width
        + cumulative_time_width
    )
    available_name_width = terminal_columns - fixed_width
    if available_name_width < 10:
        return _render_stacked_table(rows, terminal_columns, labels)
    name_width = min(42, available_name_width)
    lines = [
        _left_cell(labels["function"], name_width)
        + column_gap
        + _right_cell(labels["calls"], calls_width)
        + column_gap
        + _right_cell(labels["self_time"], self_time_width)
        + column_gap
        + _right_cell(labels["cumulative_time"], cumulative_time_width)
    ]
    for row, calls, self_time, cumulative_time in zip(
        rows,
        formatted_calls,
        formatted_self_times,
        formatted_cumulative_times,
    ):
        lines.append(
            _left_cell(row["label"], name_width)
            + column_gap
            + _right_cell(calls, calls_width)
            + column_gap
            + _right_cell(self_time, self_time_width)
            + column_gap
            + _right_cell(cumulative_time, cumulative_time_width)
        )
    return lines


def _render_stacked_table(rows, terminal_columns, labels):
    lines = [_truncate_display(labels["function"], terminal_columns)]
    for row in rows:
        lines.append(_truncate_display(row["label"], terminal_columns))
        calls = f"{labels['calls']} {_format_calls(row)}"
        self_time = (
            f"{labels['self_time']} "
            f"{_format_compact_duration(row['self_time'])}"
        )
        primary_metrics = f"  {calls}  {self_time}"
        if _display_width(primary_metrics) <= terminal_columns:
            lines.append(primary_metrics)
        else:
            lines.append(_truncate_display(f"  {calls}", terminal_columns))
            lines.append(_truncate_display(f"  {self_time}", terminal_columns))
        cumulative_time = (
            f"  {labels['cumulative_time']} "
            f"{_format_compact_duration(row['cumulative_time'])}"
        )
        lines.append(_truncate_display(cumulative_time, terminal_columns))
    return lines


def _terminal_columns(columns):
    if columns is None:
        columns = os.environ.get("COLUMNS", "80")
    try:
        return max(20, min(120, int(columns)))
    except (TypeError, ValueError):
        return 80


def _format_calls(row):
    calls = int(row["calls"])
    primitive = int(row["primitive_calls"])
    return f"{calls}/{primitive}" if primitive != calls else str(calls)


def _format_duration(seconds):
    value = max(0.0, float(seconds or 0.0))
    if value < 0.001:
        microseconds = value * 1_000_000
        if 0 < microseconds < 0.01:
            return "<0.01 µs"
        return f"{microseconds:.2f} µs"
    if value < 1:
        return f"{value * 1_000:.2f} ms"
    return f"{value:.2f} s"


def _format_compact_duration(seconds):
    value = max(0.0, float(seconds or 0.0))
    if value < 0.001:
        number = value * 1_000_000
        if 0 < number < 0.01:
            return "<.01µs"
        unit = "µs"
    elif value < 1:
        number = value * 1_000
        unit = "ms"
    else:
        number = value
        unit = "s"
    precision = 0 if number >= 100 else 1
    return f"{number:.{precision}f}{unit}"


def _display_width(text):
    width = 0
    for character in str(text):
        if unicodedata.combining(character):
            continue
        width += 2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
    return width


def _truncate_display(text, width):
    text = str(text)
    if _display_width(text) <= width:
        return text
    target = max(0, width - 1)
    output = []
    current_width = 0
    for character in text:
        character_width = 0 if unicodedata.combining(character) else (
            2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
        )
        if current_width + character_width > target:
            break
        output.append(character)
        current_width += character_width
    return "".join(output) + "…"


def _left_cell(text, width):
    value = _truncate_display(text, width)
    return value + " " * max(0, width - _display_width(value))


def _right_cell(text, width):
    value = _truncate_display(text, width)
    return " " * max(0, width - _display_width(value)) + value


__all__ = ["render_report", "render_stats"]
