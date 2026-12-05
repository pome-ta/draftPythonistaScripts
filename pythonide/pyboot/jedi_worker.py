"""
Jedi-based code completion for Python IDE.

架构（参考 Pyto 的实现方式）：
- 所有 jedi 调用在 pyThread（持有 GIL 的主线程）上同步执行。
- Swift 通过 PyRun_SimpleStringFlags 执行 do_complete()/do_sig()，
  结果写入全局变量 _last_result，Swift 再通过 getString() 读取。
- 完全不需要 pipe、子线程、queue、import lock 等复杂机制。
"""

import os
import sys
import json
import traceback

# jedi 模块引用（在 pyThread 上 init_jedi() 后填充）
_jedi = None
_env = None
_ready = False
_runtime_version = ""

# 最近一次补全/签名结果（JSON 字符串），供 Swift 读取
_last_result: str = ""

# 原始 stderr fd，用于内部诊断日志
_ORIG_STDERR_FD: int = -1
try:
    _ORIG_STDERR_FD = os.dup(2)
except Exception:
    pass


def _log(msg: str) -> None:
    try:
        if _ORIG_STDERR_FD >= 0:
            os.write(_ORIG_STDERR_FD, (msg + "\n").encode("utf-8", errors="replace"))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 初始化（在 pyThread 上调用一次）
# ---------------------------------------------------------------------------

def init_jedi() -> bool:
    """
    在 pyThread 上完成 jedi/parso 的 import 和所有环境 patch。
    必须在使用 do_complete/do_sig 之前调用。
    """
    global _jedi, _env, _ready, _runtime_version

    try:
        _ensure_pyboot_first()

        import parso  # noqa: F401
        _patch_parso_cache()

        import jedi
        _patch_jedi_cache()
        _patch_jedi_typeshed()

        import logging
        logging.getLogger("jedi").setLevel(logging.CRITICAL)

        from jedi.api.environment import InterpreterEnvironment
        _jedi = jedi
        _env = InterpreterEnvironment()
        _runtime_version = ".".join(str(part) for part in sys.version_info[:3])
        _ready = True
        _log("[JediWorker] init_jedi OK python=" + _runtime_version)
        return True
    except Exception:
        _log("[JediWorker] init_jedi FAILED: " + traceback.format_exc())
        return False


def release_caches() -> bool:
    """Drop recreatable Jedi and Parso caches while keeping Jedi initialized."""
    global _last_result

    released = False
    _last_result = ""
    try:
        cache = sys.modules.get("jedi.cache")
        clear_time_caches = getattr(cache, "clear_time_caches", None)
        if callable(clear_time_caches):
            clear_time_caches(delete_all=True)
            released = True
    except Exception:
        pass

    try:
        parso_cache = sys.modules.get("parso.cache")
        parser_cache = getattr(parso_cache, "parser_cache", None)
        if isinstance(parser_cache, dict):
            parser_cache.clear()
            released = True
    except Exception:
        pass

    try:
        environment = sys.modules.get("jedi.api.environment")
        cached_default = getattr(environment, "_get_cached_default_environment", None)
        clear_cache = getattr(cached_default, "clear_cache", None)
        if callable(clear_cache):
            clear_cache()
            released = True
    except Exception:
        pass
    return released


# ---------------------------------------------------------------------------
# 同步执行接口（在 pyThread 上调用）
# ---------------------------------------------------------------------------

def do_complete(source: str, line: int, col: int) -> str:
    """
    同步执行 jedi 补全，返回 JSON 字符串。
    在 pyThread 上直接调用，不需要 pipe 或子线程。
    """
    global _last_result
    if not _ready:
        _last_result = json.dumps({"items": []})
        return _last_result
    try:
        import time
        t0 = time.monotonic()
        completions = _jedi.Script(source, environment=_env).complete(line, col)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        items = []
        for c in completions[:40]:
            try:
                description = c.description or ""
            except Exception:
                description = ""
            try:
                module_name = c.module_name or ""
            except Exception:
                module_name = ""
            items.append({
                "name": c.name,
                "complete": c.complete,
                "type": c.type,
                "description": description,
                "module": module_name,
                "python": _runtime_version,
            })
        _log(f"[JediWorker] complete hits={len(items)} ms={elapsed_ms}")
        _last_result = json.dumps({"items": items})
    except Exception:
        _log("[JediWorker] complete error: " + traceback.format_exc())
        _last_result = json.dumps({"items": []})
    return _last_result


def _active_signature_keyword(source, line, col, bracket_start):
    """Read the current top-level keyword using Python's tokenizer, not eval."""
    import io
    import token
    import tokenize

    lines = source.splitlines(keepends=True)
    start_line, start_col = bracket_start
    if not (1 <= start_line <= line <= len(lines)):
        return None
    fragment = "".join(lines[start_line - 1:line])
    end = sum(len(value) for value in lines[start_line - 1:line - 1]) + col
    fragment = fragment[start_col:end]
    depth = 0
    argument = []
    try:
        for item in tokenize.generate_tokens(io.StringIO(fragment).readline):
            if item.type == token.OP:
                if item.string in "([{":
                    depth += 1
                elif item.string in ")]}":
                    depth -= 1
                elif item.string == "," and depth == 1:
                    argument = []
                    continue
            if depth == 1 and item.type not in (
                token.NL, token.NEWLINE, token.INDENT, token.DEDENT,
                token.ENDMARKER, token.COMMENT,
            ):
                argument.append(item)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # Incomplete input is normal while editing.
    # The opening parenthesis is structural, not part of the first argument.
    if argument and argument[0].string == "(":
        argument = argument[1:]
    if len(argument) >= 2 and argument[0].type == token.NAME and argument[1].string == "=":
        return argument[0].string
    return None


def _signature_item(signature, source, line, col):
    import builtins
    import inspect

    name = signature.name
    parameters = [parameter.to_string().strip() for parameter in signature.params]
    index = signature.index
    # Only the App's known console wrapper may use the original builtin's
    # metadata. User-defined functions named print/flushed_print stay untouched.
    wrapper = builtins.print
    if (name == "flushed_print"
            and signature.module_name in ("runtime.ips_bootstrap", "builtins")
            and getattr(wrapper, "__module__", None) == "runtime.ips_bootstrap"
            and getattr(wrapper, "__name__", None) == "flushed_print"):
        original = getattr(builtins, "_real_print", None)
        if not (inspect.isbuiltin(original) and original.__name__ == "print"
                and original.__module__ == "builtins"):
            return None
        try:
            public_parameters = list(inspect.signature(original).parameters.values())
            parameters = [str(parameter) for parameter in public_parameters]
            parameter_names = [parameter.name for parameter in public_parameters]
        except (TypeError, ValueError):
            # Some CPython builds omit print.__text_signature__. This is the
            # documented builtin contract, only after the strict identity gate:
            # https://docs.python.org/3.14/library/functions.html#print
            parameters = ["*objects", "sep=' '", "end='\\n'", "file=None", "flush=False"]
            parameter_names = ["objects", "sep", "end", "file", "flush"]
        name = "print"
        keyword = _active_signature_keyword(source, line, col, signature.bracket_start)
        index = parameter_names.index(keyword) if keyword in parameter_names else 0
    return {"name": name, "params": parameters, "index": index}


def do_sig(source: str, line: int, col: int) -> str:
    """
    同步执行 jedi 签名查询，返回 JSON 字符串。
    """
    global _last_result
    if not _ready:
        _last_result = json.dumps({"items": []})
        return _last_result
    try:
        sigs = _jedi.Script(source, environment=_env).get_signatures(line, col)
        items = []
        for signature in sigs[:3]:
            item = _signature_item(signature, source, line, col)
            if item is not None:
                items.append(item)
        _last_result = json.dumps({"items": items})
    except Exception:
        _log("[JediWorker] sig error: " + traceback.format_exc())
        _last_result = json.dumps({"items": []})
    return _last_result


def do_goto(source: str, line: int, col: int, path=None, project_root=None) -> str:
    """
    跳转定义：返回定义位置列表。
    每个条目包含 module_path, line, column, description, module_name。
    """
    global _last_result
    if not _ready:
        _last_result = json.dumps({"items": []})
        return _last_result
    try:
        project = None
        if path and project_root:
            root = os.path.realpath(project_root)
            path = os.path.realpath(path)
            if os.path.commonpath((root, path)) != root:
                return json.dumps({"items": []})
            project = _jedi.Project(root, added_sys_path=[root])
        else:
            path = None
        names = _jedi.Script(source, path=path, project=project, environment=_env).goto(line, col, follow_imports=True)
        items = []
        for n in names[:5]:
            item = {
                "name": n.name,
                "desc": n.description,
                "module": n.module_name or "",
                "line": n.line if n.line else 0,
                "col": n.column if n.column else 0,
                "path": str(n.module_path) if n.module_path else "",
            }
            items.append(item)
        _last_result = json.dumps({"items": items})
    except Exception:
        _log("[JediWorker] goto error: " + traceback.format_exc())
        _last_result = json.dumps({"items": []})
    return _last_result


def do_hover(source: str, line: int, col: int) -> str:
    """
    悬浮文档：返回光标处符号的类型描述和 docstring。
    """
    global _last_result
    if not _ready:
        _last_result = json.dumps({"items": []})
        return _last_result
    try:
        names = _jedi.Script(source, environment=_env).help(line, col)
        items = []
        for n in names[:3]:
            docstring = n.docstring(raw=False) or ""
            if len(docstring) > 800:
                docstring = docstring[:800] + "…"
            items.append({
                "name": n.name,
                "type": n.type,
                "desc": n.description,
                "doc": docstring,
            })
        _last_result = json.dumps({"items": items})
    except Exception:
        _log("[JediWorker] hover error: " + traceback.format_exc())
        _last_result = json.dumps({"items": []})
    return _last_result


# ---------------------------------------------------------------------------
# 内部辅助函数
# ---------------------------------------------------------------------------

def _ensure_pyboot_first() -> None:
    """确保 pyboot 目录优先于 jedi/parso whl 文件。"""
    worker_dir = os.path.dirname(os.path.abspath(__file__))
    # 把 jedi/parso whl 移到末尾
    whl_entries = [p for p in sys.path if p.endswith('.whl') and
                   ('jedi' in p.lower() or 'parso' in p.lower())]
    for p in whl_entries:
        try:
            sys.path.remove(p)
            sys.path.append(p)
        except ValueError:
            pass
    # pyboot 放到最前
    if worker_dir not in sys.path:
        sys.path.insert(0, worker_dir)
    elif sys.path[0] != worker_dir:
        try:
            sys.path.remove(worker_dir)
        except ValueError:
            pass
        sys.path.insert(0, worker_dir)


def _patch_parso_cache() -> None:
    """把 parso 缓存重定向到 TMPDIR（iOS 沙盒可写）。"""
    try:
        import parso.cache as _pc
        from pathlib import Path
        _tmp = os.environ.get('TMPDIR') or os.path.join(os.path.expanduser('~'), 'tmp')
        _pc._default_cache_path = Path(_tmp) / 'parso_cache'

        def _safe_cache_dir(cache_path=None):
            if cache_path is None:
                cache_path = _pc._default_cache_path
            directory = cache_path.joinpath(_pc._VERSION_TAG)
            if not directory.exists():
                try:
                    os.makedirs(str(directory), exist_ok=True)
                except OSError:
                    pass
            return directory

        _pc._get_cache_directory_path = _safe_cache_dir
    except Exception:
        pass


def _patch_jedi_cache() -> None:
    """把 jedi 缓存重定向到 TMPDIR。"""
    try:
        import jedi.settings as _js
        _tmp = os.environ.get('TMPDIR') or os.path.join(os.path.expanduser('~'), 'tmp')
        _jedi_cache = os.path.join(_tmp, 'jedi_cache')
        _js.cache_directory = _jedi_cache
        try:
            os.makedirs(_jedi_cache, exist_ok=True)
        except OSError:
            pass
        try:
            import jedi.cache as _jc
            _orig = _jc._get_cache_path

            def _safe_cache_path(*a, **kw):
                try:
                    return _orig(*a, **kw)
                except (OSError, FileNotFoundError, PermissionError):
                    return None

            _jc._get_cache_path = _safe_cache_path
        except Exception:
            pass
    except Exception:
        pass


def _patch_jedi_typeshed() -> None:
    """让 typeshed 缺失时优雅降级，不崩溃。"""
    try:
        import jedi.inference.gradual.typeshed as _ts
        _orig = _ts._get_typeshed_directories

        def _safe_typeshed(version_info):
            try:
                return list(_orig(version_info))
            except (FileNotFoundError, OSError, NotADirectoryError):
                return []

        _ts._get_typeshed_directories = _safe_typeshed
    except Exception:
        pass
