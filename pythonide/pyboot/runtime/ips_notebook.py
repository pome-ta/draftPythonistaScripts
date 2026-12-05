"""Embedded Notebook execution on the existing exclusive CPython thread.

IPython owns cell compilation and display semantics.  This adapter owns only
the native host boundary.  Sessions have separate modules, not separate
processes: imported modules and native services remain process-wide.
"""

import atexit
import base64
import builtins
import contextlib
import hashlib
import json
import linecache
import os
import re
import sys
import tempfile
import types
import uuid
from collections import OrderedDict
from runtime import ips_pro_libraries


RESULT_BEGIN = "\x1e__PYNOTEBOOK_RESULT_BEGIN__\x1e"
RESULT_END = "\x1e__PYNOTEBOOK_RESULT_END__\x1e"
MAX_EVENT_BYTES = 2 * 1024 * 1024
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_SOURCE_CELLS = 128
_HOST_MAIN = sys.modules["__main__"]
_MISSING = object()
_SHELL_CLASS = None
_IPYTHON_VERSION = "9.19.1"
_BUILTIN_HOOKS = ("display", "get_ipython", "__IPYTHON__", "exit", "quit")
_SYS_HOOKS = ("stdin", "stdout", "stderr", "displayhook", "excepthook", "ps1", "ps2", "ps3")


def namespaces():
    table = getattr(_HOST_MAIN, "__ips_notebook_namespaces__", None)
    if not isinstance(table, dict):
        table = {}
        _HOST_MAIN.__ips_notebook_namespaces__ = table
    return table


def _restore_attributes(owner, snapshot):
    for name, value in snapshot.items():
        if value is _MISSING:
            vars(owner).pop(name, None)
        else:
            setattr(owner, name, value)


@contextlib.contextmanager
def _host_boundary(shell=None, module=None):
    """Bind a real user module without leaking an IPython shell into .py runs.

The caller holds InteractiveRuntimeCoordinator's existing exclusive lease.
IPython display functions resolve the active shell through
InteractiveShell.instance(). The embedded adapter checks the pinned version.
"""
    from IPython.core.interactiveshell import InteractiveShell

    previous_shell = InteractiveShell._instance
    previous_main = sys.modules.get("__main__", _MISSING)
    previous_builtins = {name: getattr(builtins, name, _MISSING) for name in _BUILTIN_HOOKS}
    previous_sys = {name: getattr(sys, name, _MISSING) for name in _SYS_HOOKS}
    if shell is not None:
        InteractiveShell._instance = shell
    if module is not None:
        sys.modules["__main__"] = module
    try:
        yield
    finally:
        InteractiveShell._instance = previous_shell
        if previous_main is _MISSING:
            sys.modules.pop("__main__", None)
        else:
            sys.modules["__main__"] = previous_main
        _restore_attributes(builtins, previous_builtins)
        _restore_attributes(sys, previous_sys)


def _shell_class():
    global _SHELL_CLASS
    if _SHELL_CLASS is not None:
        return _SHELL_CLASS
    import IPython
    from IPython.core.compilerop import CachingCompiler
    from IPython.core.interactiveshell import InteractiveShell

    if IPython.__version__ != _IPYTHON_VERSION:
        raise RuntimeError(f"Notebook requires the bundled IPython {_IPYTHON_VERSION} runtime.")

    class CellCompiler(CachingCompiler):
        session_label = "notebook"
        cell_label = "cell"

        def get_code_name(self, raw_code, transformed_code, number):
            digest = hashlib.sha256(transformed_code.encode("utf-8")).hexdigest()[:10]
            return f"<{self.session_label} cell={self.cell_label} run={number} {digest}>"

        def format_code_name(self, name):
            if name in self._filename_map:
                cell = name.rsplit(" cell=", 1)[-1].split(" run=", 1)[0]
                return "Cell", f"In[{self._filename_map[name]}] (cell={cell})"

    class NotebookShell(InteractiveShell):
        compiler_class = CellCompiler
        _line_magics = frozenset(("time", "timeit", "who", "whos", "who_ls", "pwd", "precision", "pinfo", "pinfo2", "pdoc", "pdef", "psource", "colors"))
        _cell_magics = frozenset(("time", "timeit"))

        def init_prompts(self):
            # The native Notebook owns prompts; do not change shared sys.ps*.
            pass

        def init_virtualenv(self):
            # Use PythonRuntimeLayout, never a desktop virtualenv search path.
            pass

        def _tee(self, channel):
            # The native output owner already captures and budgets stdout.  The
            # desktop shell's replay history would retain a second, unbounded
            # copy of every stream chunk in Python memory.
            return contextlib.nullcontext()

        def _showtraceback(self, etype, evalue, stb):
            print("\n".join(stb), file=sys.stderr)
            from runtime import ips_traceback

            # IPython retains its rich traceback/source-cache presentation;
            # only the typed explanation is shared with ordinary script runs.
            hint = ips_traceback.format_network_hint(evalue, getattr(self, "_pythonide_diagnostic_labels", None))
            if hint:
                print(hint, end="", file=sys.stderr)

        def showtraceback(self, exc_tuple=None, *args, **kwargs):
            exc_type, error, _ = exc_tuple or sys.exc_info()
            if ips_pro_libraries.blocked_library(error):
                ips_pro_libraries.prepare_traceback(error)
                exc_tuple = (exc_type, error, error.__traceback__)
            return super().showtraceback(exc_tuple, *args, **kwargs)

        def system(self, command):
            raise RuntimeError("System shell commands are unavailable in the embedded Notebook. Use the App's terminal or package manager.")

        def getoutput(self, command, split=True, depth=0):
            return self.system(command)

        def run_line_magic(self, magic_name, line, _stack_depth=1):
            if magic_name not in self._line_magics:
                raise RuntimeError(f"%{magic_name} is unavailable in the embedded Notebook.")
            return super().run_line_magic(magic_name, line, _stack_depth=_stack_depth)

        def run_cell_magic(self, magic_name, line, cell):
            if magic_name not in self._cell_magics:
                raise RuntimeError(f"%%{magic_name} is unavailable in the embedded Notebook.")
            return super().run_cell_magic(magic_name, line, cell)

    _SHELL_CLASS = NotebookShell
    return NotebookShell


def _emit_event(payload):
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_EVENT_BYTES:
        raise ValueError("Notebook display output exceeds the 2 MiB event limit.")
    frame = base64.b64encode(encoded).decode("ascii")
    print(RESULT_BEGIN + frame + RESULT_END, end="", flush=True)


class NotebookSession:
    def __init__(self, namespace_id):
        from traitlets.config import Config

        self.namespace_id = namespace_id
        self.session_id = uuid.uuid4().hex
        self.user_module = types.ModuleType("__main__")
        self.source_cache = OrderedDict()
        self._released_input_count = 0
        self.loop = None
        self.closed = False
        self.used_pro_library = None
        self._runtime_directory = tempfile.TemporaryDirectory(prefix="pythonide-notebook-")
        config = Config()
        config.HistoryManager.enabled = False
        config.HistoryManager.hist_file = ":memory:"
        config.InteractiveShell.cache_size = 32
        config.InteractiveShell.colors = "nocolor"
        config.InteractiveShell.xmode = "Plain"
        try:
            with _host_boundary(module=self.user_module):
                self.shell = _shell_class()(user_module=self.user_module, user_ns=vars(self.user_module),
                    config=config, ipython_dir=self._runtime_directory.name)
                # The session owner, not process atexit, owns release/reset.
                atexit.unregister(self.shell.atexit_operations)
        except BaseException:
            self._runtime_directory.cleanup()
            raise
        self.shell.loop_runner = self._run_coroutine
        self.shell.displayhook.write_output_prompt = lambda: None
        self.shell.displayhook.write_format_data = self._execute_result
        self.shell.display_pub.publish = self._publish
        self.shell.display_pub.clear_output = self._clear_output

    def _run_coroutine(self, coroutine):
        import asyncio

        if self.loop is None or self.loop.is_closed():
            self.loop = asyncio.new_event_loop()
        if self.loop.is_running():
            coroutine.close()
            raise RuntimeError("Notebook cannot enter an already-running asyncio loop.")
        task = self.loop.create_task(coroutine)
        try:
            return self.loop.run_until_complete(task)
        finally:
            # Do not let an interrupted cell resume under a successor's I/O.
            # Uncooperative user cleanup still owns this execution until it
            # really exits; this is not a promise to kill arbitrary C code.
            pending = asyncio.all_tasks(self.loop)
            for pending_task in pending:
                pending_task.cancel()
            if pending:
                self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))

    def _execute_result(self, data, metadata=None):
        _emit_event({"output_type": "execute_result", "execution_count": self.shell.displayhook.prompt_count,
                     "data": data, "metadata": metadata or {}})

    def _publish(self, data, metadata=None, source=None, *, transient=None, update=False, **kwargs):
        self.shell.display_pub._validate_data(data, metadata)
        payload = {"output_type": "update_display_data" if update else "display_data", "data": data,
                   "metadata": metadata or {}}
        if transient:
            payload["transient"] = transient
        _emit_event(payload)

    def _clear_output(self, wait=False):
        _emit_event({"output_type": "clear_output", "wait": bool(wait)})

    def execute(self, code, filename, file_path, cell_id=None, diagnostic_labels=None):
        if self.closed:
            raise RuntimeError("The Notebook session has been reset.")
        self.user_module.__file__ = file_path or filename or "<notebook>"
        self.user_module.__builtins__ = builtins.__dict__
        label = os.path.basename(filename or "notebook")[:120]
        self.shell.compile.session_label = label + ":" + self.session_id[:8]
        self.shell.compile.cell_label = re.sub(r"[^\w.-]", "_", str(cell_id or "cell"))[:64]
        for name, (entry, _) in self.source_cache.items():
            linecache.cache[name] = entry
        previous_labels = getattr(self.shell, "_pythonide_diagnostic_labels", None)
        self.shell._pythonide_diagnostic_labels = diagnostic_labels
        try:
            with ips_pro_libraries.notebook_imports(self), _host_boundary(shell=self.shell, module=self.user_module):
                result = self.shell.run_cell(code, store_history=True, shell_futures=True, cell_id=cell_id)
        finally:
            self.shell._pythonide_diagnostic_labels = previous_labels
        self._retain_recent_sources()
        error = result.error_before_exec or result.error_in_exec
        if isinstance(error, KeyboardInterrupt):
            return "interrupted"
        if isinstance(error, SystemExit):
            value = error.code
            if value is None:
                return "exit:0"
            return "exit:" + str(value) if isinstance(value, int) else "exit:1:" + str(value)
        return ips_pro_libraries.failure_status(error) if error is not None else "ok"

    def _retain_recent_sources(self):
        names = self.shell.compile._filename_map
        prefix = "<" + self.shell.compile.session_label + " "
        for name in list(names):
            if name.startswith(prefix) and name in linecache.cache:
                entry = linecache.cache[name]
                cached = self.source_cache.get(name)
                if cached is None or cached[0] is not entry:
                    self.source_cache[name] = (entry, sum(len(line.encode("utf-8")) for line in entry[2]))
        size = sum(entry_size for _, entry_size in self.source_cache.values())
        while self.source_cache and (len(self.source_cache) > MAX_SOURCE_CELLS or size > MAX_SOURCE_BYTES):
            name, (_, entry_size) = self.source_cache.popitem(last=False)
            size -= entry_size
            linecache.cache.pop(name, None)
            names.pop(name, None)
        # Bound IPython's in-memory input history independently of result cache.
        manager = self.shell.history_manager
        for history in (manager.input_hist_raw, manager.input_hist_parsed):
            # Preserve In[n]'s execution numbering. Released entries become
            # empty; shifting the list would silently make In[1] another cell.
            cutoff = max(1, len(history) - MAX_SOURCE_CELLS)
            for index in range(max(1, self._released_input_count), cutoff):
                history[index] = ""
        self._released_input_count = cutoff
        with manager.db_input_cache_lock:
            manager.db_input_cache.clear()
        with manager.db_output_cache_lock:
            manager.db_output_cache.clear()
        manager.outputs.clear()
        for number in list(manager.output_hist_reprs):
            if number < self.shell.execution_count - 32:
                manager.output_hist_reprs.pop(number, None)
        oldest = self.shell.execution_count - MAX_SOURCE_CELLS
        for index in range(max(1, oldest - 1), oldest + 1):
            self.shell.user_ns.pop("_i" + str(index), None)
            self.shell.user_ns_hidden.pop("_i" + str(index), None)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.loop is not None:
            import asyncio
            pending = asyncio.all_tasks(self.loop)
            for task in pending:
                task.cancel()
            if pending:
                self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self.loop.close()
        with _host_boundary(shell=self.shell, module=self.user_module):
            self.shell.atexit_operations()
        for name in self.source_cache:
            linecache.cache.pop(name, None)
        self.source_cache.clear()
        self._runtime_directory.cleanup()


def run_cell(namespace_id, code, filename, file_path, cell_id=None, diagnostic_labels=None):
    key = str(namespace_id or "default")
    table = namespaces()
    session = table.get(key)
    if isinstance(session, NotebookSession):
        access = ips_pro_libraries.namespace_access(session)
        if access < 0:
            # The session may hold live native objects. Keep it intact until StoreKit resolves.
            print(ips_pro_libraries.verification_message(session.used_pro_library), file=sys.stderr)
            return "error"
        if access == 0:
            reset_session(key)
            session = None
    if not isinstance(session, NotebookSession) or session.closed:
        session = NotebookSession(key)
        table[key] = session
    return session.execute(code, filename, file_path, cell_id, diagnostic_labels)


def reset_session(namespace_id):
    session = namespaces().pop(str(namespace_id or "default"), None)
    if isinstance(session, NotebookSession):
        session.close()


def session_status(namespace_id):
    session = namespaces().get(str(namespace_id or "default"))
    exists = isinstance(session, NotebookSession) and not session.closed
    return {"exists": exists, "sessionID": session.session_id if exists else None,
            "executionCount": max(0, session.shell.execution_count - 1) if exists else 0}


def owns_module(module):
    return any(isinstance(session, NotebookSession) and session.user_module is module
               for session in namespaces().values())
