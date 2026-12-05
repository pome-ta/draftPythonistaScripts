import atexit
import builtins
import contextlib
import io
import importlib.util
import os
import runpy
import shlex
import sys
import threading
import time
import traceback
import types
import warnings
import weakref


def _env_int(name, default, minimum=None, maximum=None):
    try:
        value = int(os.environ.get(name, ""))
    except Exception:
        value = default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _env_float(name, default, minimum=None, maximum=None):
    try:
        value = float(os.environ.get(name, ""))
    except Exception:
        value = default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


_PYTHONIDE_MAX_THREADS = _env_int("PYTHONIDE_MAX_THREADS", 160, minimum=16, maximum=512)
_PYTHONIDE_MAX_THREADPOOL_WORKERS = _env_int("PYTHONIDE_MAX_THREADPOOL_WORKERS", 64, minimum=1, maximum=256)
_PYTHONIDE_MAX_TLS_CONCURRENCY = _env_int("PYTHONIDE_MAX_TLS_CONCURRENCY", 16, minimum=1, maximum=128)
_PYTHONIDE_MAX_SOCKET_CONCURRENCY = _env_int("PYTHONIDE_MAX_SOCKET_CONCURRENCY", 64, minimum=1, maximum=256)
_PYTHONIDE_SOCKET_CONNECT_TIMEOUT = _env_float("PYTHONIDE_SOCKET_CONNECT_TIMEOUT", 15.0, minimum=1.0, maximum=120.0)
_PYTHONIDE_SOCKET_READ_TIMEOUT = _env_float("PYTHONIDE_SOCKET_READ_TIMEOUT", 30.0, minimum=1.0, maximum=300.0)
_PYTHONIDE_THREAD_STACK_SIZE = _env_int("PYTHONIDE_THREAD_STACK_SIZE", 1024 * 1024, minimum=64 * 1024, maximum=8 * 1024 * 1024)
_pythonide_warnings = set()
_pythonide_socket_lock = threading.RLock()
_pythonide_active_sockets = weakref.WeakSet()
_pythonide_executor_lock = threading.RLock()
_pythonide_active_executors = weakref.WeakSet()
_pythonide_run_generation = 0


def _warn_once(key, message):
    if key in _pythonide_warnings:
        return
    _pythonide_warnings.add(key)
    try:
        print(message, file=sys.stderr, flush=True)
    except Exception:
        pass


def _track_socket(sock):
    try:
        with _pythonide_socket_lock:
            _pythonide_active_sockets.add(sock)
    except Exception:
        pass


def _untrack_socket(sock):
    try:
        with _pythonide_socket_lock:
            _pythonide_active_sockets.discard(sock)
    except Exception:
        pass


def begin_run_generation(generation):
    global _pythonide_run_generation
    try:
        _pythonide_run_generation = int(generation)
        threading.current_thread()._pythonide_run_generation = _pythonide_run_generation
    except Exception:
        _pythonide_run_generation = generation


def current_run_generation():
    return _pythonide_run_generation


def is_output_allowed(writer_generation):
    if writer_generation is None:
        return True
    try:
        thread_generation = getattr(threading.current_thread(), "_pythonide_run_generation", None)
        if thread_generation is None:
            return False
        return int(thread_generation) == int(writer_generation) == int(_pythonide_run_generation)
    except Exception:
        return False


def _track_executor(executor):
    try:
        with _pythonide_executor_lock:
            _pythonide_active_executors.add(executor)
    except Exception:
        pass


def _untrack_executor(executor):
    try:
        with _pythonide_executor_lock:
            _pythonide_active_executors.discard(executor)
    except Exception:
        pass


def _shutdown_active_executors(expected_generation=None):
    try:
        with _pythonide_executor_lock:
            if expected_generation is not None and expected_generation != _pythonide_run_generation:
                return
            executors = list(_pythonide_active_executors)
    except Exception:
        executors = []

    for executor in executors:
        try:
            executor.shutdown(wait=False, cancel_futures=True)
        except TypeError:
            try:
                executor.shutdown(wait=False)
            except Exception:
                pass
        except Exception:
            pass


def request_cancel(expected_generation=None):
    if expected_generation is not None and expected_generation != _pythonide_run_generation:
        return
    _shutdown_active_executors(expected_generation)

    try:
        import socket
    except Exception:
        socket = None

    try:
        with _pythonide_socket_lock:
            if expected_generation is not None and expected_generation != _pythonide_run_generation:
                return
            sockets = list(_pythonide_active_sockets)
    except Exception:
        sockets = []

    for sock in sockets:
        try:
            if socket is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass


class _MockCompletedProcess:
    def __init__(self, args, returncode=0, stdout=None, stderr=None):
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    def check_returncode(self):
        if self.returncode:
            raise _MockSubprocess.CalledProcessError(
                self.returncode,
                self.args,
                output=self.stdout,
                stderr=self.stderr,
            )


class _SandboxedPopen:
    """API-shaped subprocess.Popen replacement for the iOS sandbox.

    A number of pure-Python packages subclass ``subprocess.Popen`` while being
    imported, even when they never launch a child process on iOS.  Keeping this
    as a real class preserves that standard-library contract; construction is
    still rejected so the compatibility layer cannot bypass the sandbox.
    """

    def __init__(self, *args, **kwargs):
        raise OSError("iOS 沙盒环境不支持创建子进程")

    __class_getitem__ = classmethod(types.GenericAlias)


class _MockSubprocess:
    _pythonide_is_compat = True
    __name__ = "subprocess"
    __package__ = ""
    PIPE = -1
    STDOUT = -2
    DEVNULL = -3
    TimeoutExpired = None
    CompletedProcess = _MockCompletedProcess

    class CalledProcessError(Exception):
        def __init__(self, returncode, cmd, output=None, stderr=None):
            super().__init__(returncode, cmd, output, stderr)
            self.returncode = returncode
            self.cmd = cmd
            self.output = output
            self.stdout = output
            self.stderr = stderr

        def __str__(self):
            return "Command '%s' returned non-zero exit status %s." % (self.cmd, self.returncode)

    class SubprocessError(Exception):
        pass

    class TimeoutExpired(SubprocessError):
        def __init__(self, cmd, timeout, output=None, stderr=None):
            super().__init__(cmd, timeout, output, stderr)
            self.cmd = cmd
            self.timeout = timeout
            self.output = output
            self.stdout = output
            self.stderr = stderr

    @staticmethod
    def run(args, **kwargs):
        return _MockSubprocess._run(args, **kwargs)

    @staticmethod
    def call(args, **kwargs):
        return _MockSubprocess._run(args, **kwargs).returncode

    @staticmethod
    def check_call(args, **kwargs):
        result = _MockSubprocess._run(args, **kwargs)
        result.check_returncode()

    @staticmethod
    def _optim_args_from_interpreter_flags():
        return []

    @staticmethod
    def _args_from_interpreter_flags():
        return []
        return 0

    @staticmethod
    def check_output(args, **kwargs):
        if "stdout" in kwargs:
            raise ValueError("stdout argument not allowed, it will be overridden.")
        kwargs["stdout"] = _MockSubprocess.PIPE
        result = _MockSubprocess._run(args, check=True, **kwargs)
        return result.stdout

    Popen = _SandboxedPopen

    @staticmethod
    def getoutput(cmd):
        return _MockSubprocess.getstatusoutput(cmd)[1]

    @staticmethod
    def getstatusoutput(cmd):
        result = _MockSubprocess._run(
            cmd,
            shell=True,
            stdout=_MockSubprocess.PIPE,
            stderr=_MockSubprocess.STDOUT,
            text=True,
        )
        return (result.returncode, result.stdout or "")

    @staticmethod
    def _wants_text(kwargs):
        return bool(
            kwargs.get("text")
            or kwargs.get("universal_newlines")
            or kwargs.get("encoding")
            or kwargs.get("errors")
        )

    @staticmethod
    def _encoding(kwargs):
        return kwargs.get("encoding") or "utf-8"

    @staticmethod
    def _errors(kwargs):
        return kwargs.get("errors") or "replace"

    @staticmethod
    def _coerce_output(value, wants_text, kwargs):
        if wants_text:
            if isinstance(value, bytes):
                return value.decode(_MockSubprocess._encoding(kwargs), _MockSubprocess._errors(kwargs))
            return str(value)
        if isinstance(value, bytes):
            return value
        return str(value).encode(_MockSubprocess._encoding(kwargs), _MockSubprocess._errors(kwargs))

    @staticmethod
    def _decode_input(value, kwargs):
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode(_MockSubprocess._encoding(kwargs), _MockSubprocess._errors(kwargs))
        return str(value)

    @staticmethod
    def _split_args(args, shell):
        if isinstance(args, (str, bytes)):
            text = args.decode("utf-8", "replace") if isinstance(args, bytes) else args
            return shlex.split(text) if shell else [text]
        return [str(part) for part in args]

    @staticmethod
    def _is_python_command(command):
        name = os.path.basename(command)
        return name in ("python", "python3", "python.exe", "python3.exe") or command == sys.executable

    @staticmethod
    def _unsupported(args, kwargs):
        command = args[0] if args else ""
        message = "subprocess command not supported in PythonIDE iOS sandbox: %s\n" % (
            " ".join(shlex.quote(part) for part in args) or command
        )
        return 127, "", message

    @staticmethod
    def _run(args, **kwargs):
        shell = bool(kwargs.get("shell", False))
        check = bool(kwargs.get("check", False))
        capture_output = bool(kwargs.get("capture_output", False))
        wants_text = _MockSubprocess._wants_text(kwargs)
        stdout_mode = kwargs.get("stdout")
        stderr_mode = kwargs.get("stderr")

        if capture_output:
            if stdout_mode is not None or stderr_mode is not None:
                raise ValueError("stdout and stderr arguments may not be used with capture_output.")
            stdout_mode = _MockSubprocess.PIPE
            stderr_mode = _MockSubprocess.PIPE

        argv = _MockSubprocess._split_args(args, shell)
        returncode, stdout_text, stderr_text = _MockSubprocess._execute(argv, kwargs)

        stdout_value = None
        stderr_value = None
        if stderr_mode == _MockSubprocess.STDOUT:
            stdout_text += stderr_text
            stderr_text = ""

        if stdout_mode == _MockSubprocess.PIPE:
            stdout_value = _MockSubprocess._coerce_output(stdout_text, wants_text, kwargs)
        elif stdout_mode == _MockSubprocess.DEVNULL:
            pass
        elif stdout_text:
            try:
                sys.stdout.write(stdout_text)
                sys.stdout.flush()
            except Exception:
                pass

        if stderr_mode == _MockSubprocess.PIPE:
            stderr_value = _MockSubprocess._coerce_output(stderr_text, wants_text, kwargs)
        elif stderr_mode == _MockSubprocess.DEVNULL:
            pass
        elif stderr_text:
            try:
                sys.stderr.write(stderr_text)
                sys.stderr.flush()
            except Exception:
                pass

        result = _MockCompletedProcess(args, returncode=returncode, stdout=stdout_value, stderr=stderr_value)
        if check:
            result.check_returncode()
        return result

    @staticmethod
    def _execute(argv, kwargs):
        if not argv:
            return 127, "", "subprocess command not supported in PythonIDE iOS sandbox\n"

        if not _MockSubprocess._is_python_command(argv[0]):
            return _MockSubprocess._unsupported(argv, kwargs)

        child_args = list(argv[1:])
        if not child_args:
            return 0, "", ""

        if child_args[0] in ("--version", "-V"):
            return 0, "Python %s\n" % sys.version.split()[0], ""

        stdin_data = _MockSubprocess._decode_input(kwargs.get("input"), kwargs)
        cwd = kwargs.get("cwd")
        env = kwargs.get("env")
        previous_cwd = None
        previous_argv = sys.argv[:]
        previous_stdin = sys.stdin
        previous_environ = os.environ.copy()
        stdout_buffer = io.StringIO()
        stderr_buffer = io.StringIO()

        try:
            if cwd:
                previous_cwd = os.getcwd()
                os.chdir(str(cwd))
            if env is not None:
                os.environ.clear()
                os.environ.update({str(key): str(value) for key, value in dict(env).items()})
            if stdin_data:
                sys.stdin = io.StringIO(stdin_data)

            with contextlib.redirect_stdout(stdout_buffer), contextlib.redirect_stderr(stderr_buffer):
                if child_args[0] == "-c":
                    if len(child_args) < 2:
                        return 2, "", "python3: argument expected for the -c option\n"
                    code = child_args[1]
                    sys.argv = ["-c"] + child_args[2:]
                    namespace = {
                        "__name__": "__main__",
                        "__file__": "<string>",
                        "__package__": None,
                        "__builtins__": builtins,
                    }
                    exec(compile(code, "<string>", "exec"), namespace, namespace)
                elif child_args[0] == "-m":
                    if len(child_args) < 2:
                        return 2, "", "python3: argument expected for the -m option\n"
                    module = child_args[1]
                    sys.argv = [module] + child_args[2:]
                    runpy.run_module(module, run_name="__main__", alter_sys=True)
                else:
                    script = child_args[0]
                    if not os.path.exists(script):
                        return 2, "", "python3: can't open file '%s': no such file\n" % script
                    if os.path.isdir(script):
                        return 2, "", "python3: can't open file '%s': is a directory\n" % script
                    sys.argv = [script] + child_args[1:]
                    runpy.run_path(script, run_name="__main__")
            return 0, stdout_buffer.getvalue(), stderr_buffer.getvalue()
        except SystemExit as exc:
            code = exc.code
            if code is None:
                returncode = 0
            elif isinstance(code, int):
                returncode = code
            else:
                returncode = 1
                stderr_buffer.write(str(code) + "\n")
            return returncode, stdout_buffer.getvalue(), stderr_buffer.getvalue()
        except Exception:
            traceback.print_exc(file=stderr_buffer)
            return 1, stdout_buffer.getvalue(), stderr_buffer.getvalue()
        finally:
            sys.argv = previous_argv
            sys.stdin = previous_stdin
            if previous_cwd is not None:
                try:
                    os.chdir(previous_cwd)
                except Exception:
                    pass
            if env is not None:
                os.environ.clear()
                os.environ.update(previous_environ)


def _make_subprocess_compat_module():
    """Return a module-shaped, sandbox-safe subset of ``subprocess``."""
    module = types.ModuleType(
        "subprocess",
        "PythonIDE iOS sandbox-compatible subprocess module",
    )
    module.__file__ = __file__
    module.__package__ = ""
    module._pythonide_is_compat = True
    module.PIPE = _MockSubprocess.PIPE
    module.STDOUT = _MockSubprocess.STDOUT
    module.DEVNULL = _MockSubprocess.DEVNULL
    module.CompletedProcess = _MockCompletedProcess
    module.CalledProcessError = _MockSubprocess.CalledProcessError
    module.SubprocessError = _MockSubprocess.SubprocessError
    module.TimeoutExpired = _MockSubprocess.TimeoutExpired
    module.Popen = _SandboxedPopen
    module.run = _MockSubprocess.run
    module.call = _MockSubprocess.call
    module.check_call = _MockSubprocess.check_call
    module.check_output = _MockSubprocess.check_output
    module.getoutput = _MockSubprocess.getoutput
    module.getstatusoutput = _MockSubprocess.getstatusoutput
    module._optim_args_from_interpreter_flags = _MockSubprocess._optim_args_from_interpreter_flags
    module._args_from_interpreter_flags = _MockSubprocess._args_from_interpreter_flags
    module.__all__ = [
        "PIPE",
        "STDOUT",
        "DEVNULL",
        "CompletedProcess",
        "CalledProcessError",
        "SubprocessError",
        "TimeoutExpired",
        "Popen",
        "run",
        "call",
        "check_call",
        "check_output",
        "getoutput",
        "getstatusoutput",
    ]
    return module


class _UnbufferedWrapper:
    def __init__(self, stream):
        self.stream = stream

    def write(self, data):
        self.stream.write(data)
        self.stream.flush()
        return len(data)

    def flush(self):
        self.stream.flush()

    def isatty(self):
        return True

    def __getattr__(self, attr):
        return getattr(self.stream, attr)


def _cleanup_threads():
    try:
        main_thread = threading.main_thread()
        start = time.time()
        timeout = 3.0
        while time.time() - start < timeout:
            threads = [
                t for t in threading.enumerate()
                if t != main_thread and t.is_alive() and not t.daemon
            ]
            if not threads:
                break
            for thread in threads:
                remaining = timeout - (time.time() - start)
                if remaining <= 0:
                    break
                try:
                    thread.join(timeout=min(0.2, remaining))
                except Exception:
                    pass
        for thread in threading.enumerate():
            if thread != main_thread and thread.is_alive() and not thread.daemon:
                try:
                    thread.daemon = True
                except Exception:
                    pass
    except Exception:
        pass


def _cleanup_rich():
    try:
        if "rich.live" not in sys.modules:
            return
        import rich.live

        for module in list(sys.modules.values()):
            if module is None or not hasattr(module, "__dict__"):
                continue
            for value in list(vars(module).values()):
                if isinstance(value, rich.live.Live):
                    try:
                        if value._live_render:
                            value.stop()
                    except Exception:
                        pass
    except Exception:
        pass


def _install_resource_guards():
    try:
        threading.stack_size(_PYTHONIDE_THREAD_STACK_SIZE)
    except Exception:
        pass

    def capture_thread_provenance():
        owner = None
        execution_context = None
        try:
            import storage as _pythonide_storage
            candidate = _pythonide_storage._capture_namespace_owner()
            if isinstance(candidate, dict) and candidate.get("version") == 2:
                owner = dict(candidate)
        except Exception:
            pass
        try:
            import miniapp_execution_context as _pythonide_execution_context
            candidate = _pythonide_execution_context._capture_for_child()
            if isinstance(candidate, dict):
                execution_context = dict(candidate)
        except Exception:
            pass
        return owner, execution_context

    def run_with_thread_provenance(function, owner, execution_context, args, kwargs):
        native_bound = False
        context_installed = False
        try:
            if execution_context is not None:
                import miniapp_execution_context as _pythonide_execution_context
                _pythonide_execution_context._install_snapshot(execution_context)
                context_installed = True
            if owner is not None:
                import storage as _pythonide_storage
                native_bound = _pythonide_storage._bind_native_thread_owner(owner)
            return function(*args, **kwargs)
        finally:
            if native_bound:
                try:
                    _pythonide_storage._clear_native_thread_owner()
                except Exception:
                    pass
            if context_installed:
                try:
                    _pythonide_execution_context.clear_current()
                except Exception:
                    pass

    try:
        if not getattr(threading.Thread, "_pythonide_guarded_start", False):
            original_start = threading.Thread.start

            def guarded_start(self, *args, **kwargs):
                active_threads = 0
                try:
                    active_threads = sum(1 for thread in threading.enumerate() if thread.is_alive())
                except Exception:
                    active_threads = 0
                if active_threads >= _PYTHONIDE_MAX_THREADS:
                    raise RuntimeError(
                        "Python IDE thread limit exceeded "
                        f"({_PYTHONIDE_MAX_THREADS}). Reduce concurrent workers."
                    )
                try:
                    self._pythonide_run_generation = getattr(threading.current_thread(), "_pythonide_run_generation", None)
                except Exception:
                    pass
                owner, execution_context = capture_thread_provenance()
                if owner is not None:
                    self._pythonide_storage_owner_v2 = dict(owner)
                if execution_context is not None:
                    self._pythonide_miniapp_execution_context_v1 = dict(
                        execution_context
                    )
                if not getattr(self, "_pythonide_run_context_wrapped", False):
                    original_run = self.run

                    def run_with_context(*run_args, **run_kwargs):
                        return run_with_thread_provenance(
                            original_run,
                            owner,
                            execution_context,
                            run_args,
                            run_kwargs,
                        )

                    self.run = run_with_context
                    self._pythonide_run_context_wrapped = True
                return original_start(self, *args, **kwargs)

            threading.Thread.start = guarded_start
            threading.Thread._pythonide_guarded_start = True
    except Exception:
        pass

    # ``_thread.start_new_thread`` bypasses ``threading.Thread.start``. Keep
    # the same immutable provenance for callers that deliberately use the
    # low-level API instead of silently creating an unscoped native caller.
    try:
        import _thread as _pythonide_low_thread
        if not getattr(_pythonide_low_thread, "_pythonide_context_guarded", False):
            original_start_new_thread = _pythonide_low_thread.start_new_thread

            def guarded_start_new_thread(function, args, kwargs=None):
                parent_generation = getattr(threading.current_thread(), "_pythonide_run_generation", None)
                owner, execution_context = capture_thread_provenance()
                call_kwargs = kwargs or {}

                def low_level_run(*run_args, **run_kwargs):
                    thread = threading.current_thread()
                    previous_generation = getattr(thread, "_pythonide_run_generation", None)
                    thread._pythonide_run_generation = parent_generation
                    try:
                        merged_kwargs = dict(call_kwargs)
                        merged_kwargs.update(run_kwargs)
                        return run_with_thread_provenance(
                            function, owner, execution_context, run_args, merged_kwargs,
                        )
                    finally:
                        if previous_generation is None:
                            try:
                                del thread._pythonide_run_generation
                            except AttributeError:
                                pass
                        else:
                            thread._pythonide_run_generation = previous_generation

                return original_start_new_thread(low_level_run, args, {})

            _pythonide_low_thread.start_new_thread = guarded_start_new_thread
            _pythonide_low_thread._pythonide_context_guarded = True
    except Exception:
        pass

    try:
        import concurrent.futures.thread as _cf_thread

        executor_class = _cf_thread.ThreadPoolExecutor
        if not getattr(executor_class, "_pythonide_guarded_init", False):
            original_init = executor_class.__init__
            original_shutdown = executor_class.shutdown

            def guarded_init(self, max_workers=None, *args, **kwargs):
                if max_workers is not None and max_workers > _PYTHONIDE_MAX_THREADPOOL_WORKERS:
                    _warn_once(
                        "threadpool_cap",
                        "[PythonIDE] ThreadPoolExecutor max_workers capped at "
                        f"{_PYTHONIDE_MAX_THREADPOOL_WORKERS} "
                        f"(requested {max_workers}) to protect the app process.",
                    )
                    max_workers = _PYTHONIDE_MAX_THREADPOOL_WORKERS
                original_init(self, max_workers, *args, **kwargs)
                _track_executor(self)

            def guarded_shutdown(self, *args, **kwargs):
                _untrack_executor(self)
                return original_shutdown(self, *args, **kwargs)

            executor_class.__init__ = guarded_init
            executor_class.shutdown = guarded_shutdown
            executor_class._pythonide_guarded_init = True
            try:
                import concurrent.futures as _cf

                _cf.ThreadPoolExecutor = executor_class
            except Exception:
                pass
    except Exception:
        pass

    _install_socket_guards()
    _install_ssl_guards()
    _install_http_timeout_guards()
    _install_threadpool_log_filter()


def _install_threadpool_log_filter():
    try:
        import concurrent.futures._base as _cf_base
        import logging

        logger = _cf_base.LOGGER
        if getattr(logger, "_pythonide_systemexit_filter", False):
            return

        class _SystemExitWorkerFilter(logging.Filter):
            def filter(self, record):
                try:
                    if record.getMessage() != "Exception in worker":
                        return True
                    exc_info = record.exc_info
                    return not (exc_info and exc_info[0] is SystemExit)
                except Exception:
                    return True

        logger.addFilter(_SystemExitWorkerFilter())
        logger._pythonide_systemexit_filter = True
    except Exception:
        pass


def _install_socket_guards():
    try:
        import socket
    except Exception:
        return

    try:
        if getattr(socket, "_pythonide_socket_guarded", False):
            return

        socket_semaphore = threading.BoundedSemaphore(_PYTHONIDE_MAX_SOCKET_CONCURRENCY)
        socket_state = threading.local()

        def with_socket_slot(func):
            def guarded(*args, **kwargs):
                depth = getattr(socket_state, "depth", 0)
                if depth > 0:
                    return func(*args, **kwargs)
                if not socket_semaphore.acquire(timeout=30):
                    raise TimeoutError(
                        "Timed out waiting for Python IDE socket concurrency slot "
                        f"({_PYTHONIDE_MAX_SOCKET_CONCURRENCY})"
                    )
                socket_state.depth = depth + 1
                try:
                    return func(*args, **kwargs)
                finally:
                    socket_state.depth = depth
                    try:
                        socket_semaphore.release()
                    except Exception:
                        pass

            return guarded

        original_create_connection = socket.create_connection
        default_timeout_marker = getattr(socket, "_GLOBAL_DEFAULT_TIMEOUT", object())

        def guarded_create_connection(
            address,
            timeout=default_timeout_marker,
            source_address=None,
            *args,
            **kwargs,
        ):
            if timeout is default_timeout_marker or timeout is None:
                timeout = _PYTHONIDE_SOCKET_CONNECT_TIMEOUT
            return with_socket_slot(original_create_connection)(
                address,
                timeout,
                source_address,
                *args,
                **kwargs,
            )

        socket.create_connection = guarded_create_connection

        socket_class = socket.socket

        if hasattr(socket_class, "__init__"):
            original_socket_init = socket_class.__init__

            def guarded_socket_init(self, *args, **kwargs):
                original_socket_init(self, *args, **kwargs)
                _track_socket(self)

            socket_class.__init__ = guarded_socket_init

        if hasattr(socket_class, "close"):
            original_close = socket_class.close

            def guarded_close(self, *args, **kwargs):
                _untrack_socket(self)
                return original_close(self, *args, **kwargs)

            socket_class.close = guarded_close

        if hasattr(socket_class, "connect"):
            original_connect = socket_class.connect

            def guarded_connect(self, address):
                _track_socket(self)

                def run_connect():
                    previous_timeout = self.gettimeout()
                    changed_timeout = previous_timeout is None
                    if changed_timeout:
                        self.settimeout(_PYTHONIDE_SOCKET_CONNECT_TIMEOUT)
                    try:
                        return original_connect(self, address)
                    finally:
                        if changed_timeout:
                            try:
                                self.settimeout(previous_timeout)
                            except Exception:
                                pass

                return with_socket_slot(run_connect)()

            socket_class.connect = guarded_connect

        if hasattr(socket_class, "connect_ex"):
            original_connect_ex = socket_class.connect_ex

            def guarded_connect_ex(self, address):
                _track_socket(self)

                def run_connect_ex():
                    previous_timeout = self.gettimeout()
                    changed_timeout = previous_timeout is None
                    if changed_timeout:
                        self.settimeout(_PYTHONIDE_SOCKET_CONNECT_TIMEOUT)
                    try:
                        return original_connect_ex(self, address)
                    finally:
                        if changed_timeout:
                            try:
                                self.settimeout(previous_timeout)
                            except Exception:
                                pass

                return with_socket_slot(run_connect_ex)()

            socket_class.connect_ex = guarded_connect_ex

        socket._pythonide_socket_guarded = True
    except Exception:
        pass


def _install_ssl_guards():
    try:
        import ssl
    except Exception:
        return

    try:
        if getattr(ssl, "_pythonide_ssl_guarded", False):
            return

        tls_semaphore = threading.BoundedSemaphore(_PYTHONIDE_MAX_TLS_CONCURRENCY)
        tls_state = threading.local()
        cert_lock = threading.RLock()

        def with_tls_slot(func):
            def guarded(*args, **kwargs):
                depth = getattr(tls_state, "depth", 0)
                if depth > 0:
                    return func(*args, **kwargs)
                if not tls_semaphore.acquire(timeout=30):
                    raise TimeoutError(
                        "Timed out waiting for Python IDE TLS concurrency slot "
                        f"({_PYTHONIDE_MAX_TLS_CONCURRENCY})"
                    )
                tls_state.depth = depth + 1
                try:
                    return func(*args, **kwargs)
                finally:
                    tls_state.depth = depth
                    try:
                        tls_semaphore.release()
                    except Exception:
                        pass

            return guarded

        original_create_default_context = ssl.create_default_context

        def guarded_create_default_context(*args, **kwargs):
            with cert_lock:
                return original_create_default_context(*args, **kwargs)

        ssl.create_default_context = guarded_create_default_context

        context_class = ssl.SSLContext
        if hasattr(context_class, "load_default_certs"):
            original_load_default_certs = context_class.load_default_certs

            def guarded_load_default_certs(self, *args, **kwargs):
                with cert_lock:
                    return original_load_default_certs(self, *args, **kwargs)

            context_class.load_default_certs = guarded_load_default_certs

        if hasattr(context_class, "set_default_verify_paths"):
            original_set_default_verify_paths = context_class.set_default_verify_paths

            def guarded_set_default_verify_paths(self, *args, **kwargs):
                with cert_lock:
                    return original_set_default_verify_paths(self, *args, **kwargs)

            context_class.set_default_verify_paths = guarded_set_default_verify_paths

        if hasattr(context_class, "wrap_socket"):
            context_class.wrap_socket = with_tls_slot(context_class.wrap_socket)

        if hasattr(ssl, "SSLSocket") and hasattr(ssl.SSLSocket, "do_handshake"):
            ssl.SSLSocket.do_handshake = with_tls_slot(ssl.SSLSocket.do_handshake)

        ssl._pythonide_ssl_guarded = True
    except Exception:
        pass


def _install_http_timeout_guards():
    try:
        import requests

        session_class = requests.sessions.Session
        if not getattr(session_class, "_pythonide_timeout_guarded_request", False):
            original_request = session_class.request

            def guarded_request(self, method, url, **kwargs):
                if kwargs.get("timeout") is None:
                    kwargs["timeout"] = (
                        _PYTHONIDE_SOCKET_CONNECT_TIMEOUT,
                        _PYTHONIDE_SOCKET_READ_TIMEOUT,
                    )
                return original_request(self, method, url, **kwargs)

            session_class.request = guarded_request
            session_class._pythonide_timeout_guarded_request = True
    except Exception:
        pass

    try:
        import urllib3.connectionpool as _urllib3_connectionpool
        import urllib3.util.timeout as _urllib3_timeout

        Timeout = _urllib3_timeout.Timeout
        default_timeout_markers = (
            getattr(Timeout, "DEFAULT_TIMEOUT", object()),
            getattr(_urllib3_timeout, "_Default", object()),
            getattr(_urllib3_timeout, "_GLOBAL_DEFAULT_TIMEOUT", object()),
        )

        def should_replace_timeout(value):
            if value is None:
                return True
            return any(value is marker for marker in default_timeout_markers)

        for pool_class in (
            getattr(_urllib3_connectionpool, "HTTPConnectionPool", None),
            getattr(_urllib3_connectionpool, "HTTPSConnectionPool", None),
        ):
            if pool_class is None or getattr(pool_class, "_pythonide_timeout_guarded_urlopen", False):
                continue
            original_urlopen = pool_class.urlopen

            def guarded_urlopen(self, method, url, *args, _original_urlopen=original_urlopen, **kwargs):
                if len(args) < 6 and should_replace_timeout(kwargs.get("timeout")):
                    kwargs["timeout"] = Timeout(
                        connect=_PYTHONIDE_SOCKET_CONNECT_TIMEOUT,
                        read=_PYTHONIDE_SOCKET_READ_TIMEOUT,
                    )
                return _original_urlopen(self, method, url, *args, **kwargs)

            pool_class.urlopen = guarded_urlopen
            pool_class._pythonide_timeout_guarded_urlopen = True
    except Exception:
        pass

    try:
        import socket
        import urllib.request as _urllib_request

        if not getattr(_urllib_request, "_pythonide_timeout_guarded_urlopen", False):
            original_urlopen = _urllib_request.urlopen
            default_timeout_marker = getattr(socket, "_GLOBAL_DEFAULT_TIMEOUT", object())

            def guarded_urlopen(*args, **kwargs):
                if len(args) < 3:
                    timeout = kwargs.get("timeout", default_timeout_marker)
                    if timeout is default_timeout_marker or timeout is None:
                        kwargs["timeout"] = _PYTHONIDE_SOCKET_READ_TIMEOUT
                return original_urlopen(*args, **kwargs)

            _urllib_request.urlopen = guarded_urlopen
            _urllib_request._pythonide_timeout_guarded_urlopen = True
    except Exception:
        pass


def _install_bundle_paths():
    bundle = os.path.dirname(sys.argv[0])
    try:
        if bundle in sys.path:
            try:
                sys.path.remove(bundle)
            except Exception:
                pass
        sys.path.insert(0, bundle)
    except Exception:
        pass

    user_paths = [
        os.path.join(os.path.expanduser("~"), "Documents", "PythonEnvironment", "default", "site-packages"),
        os.path.join(os.path.expanduser("~"), "Documents", "site-packages"),
        os.path.join(os.path.expanduser("~"), "Documents", "PythonSitePackages"),
        os.path.join(os.path.expanduser("~"), "Documents", "Wheels"),
    ]
    try:
        for path in list(sys.path):
            for user_path in user_paths:
                if path and isinstance(path, str) and path.startswith(user_path):
                    try:
                        sys.path.remove(path)
                    except Exception:
                        pass
    except Exception:
        pass

def _install_wheels_bootstrap():
    jedi_parso_whlnames = ("jedi-", "parso-")
    preinstalled_distributions = set()

    def normalize_distribution_name(name):
        normalized = []
        previous_separator = False
        for char in name.lower():
            if char.isalnum():
                normalized.append(char)
                previous_separator = False
            elif not previous_separator:
                normalized.append("_")
                previous_separator = True
        return "".join(normalized).strip("_")

    def wheel_distribution_name(filename):
        if not filename.lower().endswith(".whl"):
            return None
        parts = filename[:-4].split("-")
        if len(parts) < 5:
            return None
        return normalize_distribution_name(parts[0])

    def collect_preinstalled_distributions(directory):
        try:
            if not os.path.isdir(directory):
                return
            for item in os.listdir(directory):
                if not item.endswith(".dist-info"):
                    continue
                stem = item[:-10]
                if "-" not in stem:
                    continue
                distribution, _version = stem.rsplit("-", 1)
                normalized = normalize_distribution_name(distribution)
                if normalized:
                    preinstalled_distributions.add(normalized)
        except Exception:
            pass

    def add_path(path, front=True):
        try:
            if os.path.exists(path) and path not in sys.path:
                if front:
                    sys.path.insert(0, path)
                else:
                    sys.path.append(path)
        except Exception:
            pass

    def add_whl(path, front=True):
        filename = os.path.basename(path)
        distribution = wheel_distribution_name(filename)
        if distribution and distribution in preinstalled_distributions:
            return
        name = filename.lower()
        add_path(path, front=front and not any(name.startswith(prefix) for prefix in jedi_parso_whlnames))

    home = os.path.expanduser("~")
    docs = os.path.join(home, "Documents")
    managed_site = os.path.join(docs, "PythonEnvironment", "default", "site-packages")
    legacy_site = os.path.join(docs, "site-packages")
    documents_site = os.path.join(docs, "PythonSitePackages")
    site_directories = [managed_site, legacy_site, documents_site]
    app_base = None
    for path in list(sys.path):
        if ".app" not in path:
            continue
        app_base = path[: path.find(".app") + 4]
        site_directories.append(os.path.join(app_base, "PythonSitePackages"))
        break

    for directory in site_directories:
        collect_preinstalled_distributions(directory)
        add_path(directory)

    for name in ("PythonSitePackages", "Wheels"):
        directory = os.path.join(docs, name)
        if name != "PythonSitePackages":
            add_path(directory)
        if name == "Wheels" and os.path.isdir(directory):
            try:
                for item in os.listdir(directory):
                    if item.lower().endswith(".whl"):
                        add_whl(os.path.join(directory, item))
            except Exception:
                pass

    if app_base:
        for name in ("PythonSitePackages", "Wheels"):
            directory = os.path.join(app_base, name)
            if name != "PythonSitePackages":
                add_path(directory, front=False)
            if name == "Wheels" and os.path.isdir(directory):
                try:
                    for item in os.listdir(directory):
                        if item.lower().endswith(".whl"):
                            add_whl(os.path.join(directory, item), front=False)
                except Exception:
                    pass


def _install_workspace_patch():
    workspace = os.environ.get("PY_WORKSPACE") or os.path.join(os.path.expanduser("~"), "Documents", "Workspace")
    try:
        os.makedirs(workspace, exist_ok=True)
    except Exception:
        pass
    try:
        os.chdir(os.environ.get("PY_WORKSPACE", workspace))
    except Exception:
        pass
    globals()["__APP_WS__"] = workspace
    if not hasattr(builtins, "__IPS_REAL_OPEN__"):
        builtins.__IPS_REAL_OPEN__ = builtins.open

    def safe_open(path, *args, **kwargs):
        try:
            if not os.path.isabs(path):
                path = os.path.join(os.getcwd(), str(path))
        except Exception:
            pass
        return builtins.__IPS_REAL_OPEN__(path, *args, **kwargs)

    builtins.open = safe_open


def _matplotlib_config_dir():
    current = os.environ.get("MPLCONFIGDIR")
    if current:
        try:
            os.makedirs(current, exist_ok=True)
            probe = os.path.join(current, ".pythonide-write-test")
            with open(probe, "w", encoding="utf-8") as handle:
                handle.write("ok")
            try:
                os.remove(probe)
            except Exception:
                pass
            return current
        except Exception:
            pass

    candidates = [
        os.path.join(os.path.expanduser("~"), "Library", "Caches", "matplotlib"),
        os.path.join(os.path.expanduser("~"), "Documents", ".matplotlib"),
        os.path.join(os.getcwd(), ".matplotlib"),
        os.path.join(os.environ.get("TMPDIR", "/tmp"), "matplotlib"),
    ]
    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            os.environ["MPLCONFIGDIR"] = path
            return path
        except Exception:
            continue
    return current


def _matplotlib_cjk_font_candidates():
    names = (
        "NotoSansCJKsc-Regular.otf",
        "NotoSansSC-Regular.otf",
        "NotoSansSC-Regular.ttf",
        "SourceHanSansSC-Regular.otf",
    )
    direct_candidates = []
    roots = []

    try:
        env_font = os.environ.get("PYTHONIDE_MATPLOTLIB_CJK_FONT", "")
        for candidate in env_font.split(os.pathsep):
            if not candidate:
                continue
            if os.path.isfile(candidate):
                direct_candidates.append(candidate)
            elif os.path.isdir(candidate):
                roots.append(candidate)
    except Exception:
        pass

    try:
        module_paths = [
            globals().get("__file__"),
            getattr(globals().get("__spec__"), "origin", None),
        ]
        for module_path in module_paths:
            if module_path:
                runtime_dir = os.path.dirname(os.path.realpath(os.path.abspath(module_path)))
                roots.append(os.path.join(runtime_dir, "fonts"))
                roots.append(os.path.join(os.path.dirname(runtime_dir), "runtime", "fonts"))
    except Exception:
        pass

    try:
        runtime_package = sys.modules.get("runtime")
        for package_path in getattr(runtime_package, "__path__", []) or []:
            roots.append(os.path.join(str(package_path), "fonts"))
    except Exception:
        pass

    try:
        for entry in list(sys.path):
            if not entry:
                continue
            text = str(entry)
            if os.path.basename(text) == "pyboot":
                roots.append(os.path.join(text, "runtime", "fonts"))
            roots.append(os.path.join(text, "pyboot", "runtime", "fonts"))
    except Exception:
        pass

    try:
        bundle = os.path.dirname(sys.argv[0])
        roots.extend([
            os.path.join(bundle, "pyboot", "runtime", "fonts"),
            os.path.join(bundle, "PythonSitePackages", "pythonide_fonts"),
            os.path.join(bundle, "PythonSitePackages", "matplotlib", "mpl-data", "fonts", "ttf"),
        ])
    except Exception:
        pass

    documents = os.path.join(os.path.expanduser("~"), "Documents")
    roots.extend([
        os.path.join(documents, "PythonIDEFonts"),
        os.path.join(documents, "PythonSitePackages", "pythonide_fonts"),
    ])

    seen = set()
    for path in direct_candidates:
        key = os.path.realpath(path) if path else ""
        if path and key not in seen and os.path.isfile(path):
            seen.add(key)
            yield path
    for root in roots:
        root_key = os.path.realpath(root) if root else ""
        if not root or root_key in seen:
            continue
        seen.add(root_key)
        for name in names:
            path = os.path.join(root, name)
            if os.path.isfile(path):
                yield path


def _configure_matplotlib_defaults():
    matplotlib = sys.modules.get("matplotlib")
    font_manager = sys.modules.get("matplotlib.font_manager")
    if matplotlib is None or font_manager is None:
        return
    if getattr(matplotlib, "_pythonide_defaults_configured", False):
        return

    # The import hook can observe matplotlib.font_manager while that module is
    # still initializing.  Committing the configured flag at that point makes
    # a transient addfont failure permanent for the lifetime of the Python
    # process.  Wait for a complete module and commit only after registration
    # and rcParams both succeed.
    module_spec = getattr(font_manager, "__spec__", None)
    if getattr(module_spec, "_initializing", False):
        return
    if not hasattr(font_manager, "fontManager") or not hasattr(font_manager, "FontProperties"):
        return

    _matplotlib_config_dir()

    cjk_families = []
    cjk_paths = []
    for path in _matplotlib_cjk_font_candidates():
        try:
            font_manager.fontManager.addfont(path)
            family = font_manager.FontProperties(fname=path).get_name()
            if family and family not in cjk_families:
                cjk_families.append(family)
                cjk_paths.append(path)
        except Exception:
            continue

    if not cjk_families:
        _warn_once(
            "matplotlib_cjk_font_missing",
            "[PythonIDE] 未找到可用的 matplotlib 中文字体，中文图表可能出现缺字警告。"
        )
        return

    try:
        existing = list(matplotlib.rcParams.get("font.sans-serif", []))
        sans_serif = cjk_families + [name for name in existing if name not in cjk_families]
        matplotlib.rcParams["font.family"] = "sans-serif"
        matplotlib.rcParams["font.sans-serif"] = sans_serif
        matplotlib.rcParams["axes.unicode_minus"] = False
        os.environ["PYTHONIDE_MATPLOTLIB_CJK_FONT"] = cjk_paths[0]
        matplotlib._pythonide_defaults_configured = True
    except Exception:
        pass


def _patch_image_showers():
    def patch_pil_show():
        try:
            pil_image = sys.modules.get("PIL.Image")
            if pil_image is None:
                return

            original = pil_image.Image.show
            if getattr(original, "_pythonide_ios_wrapped", False):
                return

            def inline_show(image, title=None):
                import base64
                import io

                buffer = io.BytesIO()
                try:
                    candidate = image
                    max_side = 800
                    width, height = candidate.size
                    if width > max_side or height > max_side:
                        ratio = min(max_side / width, max_side / height)
                        candidate = candidate.resize((int(width * ratio), int(height * ratio)), pil_image.LANCZOS)
                    if candidate.mode in ("RGBA", "P", "LA"):
                        candidate = candidate.convert("RGB")
                    candidate.save(buffer, format="JPEG", quality=82)
                    b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
                    if len(b64) <= 2700000:
                        print("__PYIMG_BEGIN__" + b64 + "__PYIMG_END__", flush=True)
                    else:
                        original(image, title=title)
                except Exception:
                    original(image, title=title)

            inline_show._pythonide_ios_wrapped = True
            inline_show._pythonide_original = original
            pil_image.Image.show = inline_show
        except Exception:
            pass

    def patch_matplotlib_show():
        try:
            _configure_matplotlib_defaults()
            plt = sys.modules.get("matplotlib.pyplot")
            pylab_helpers = sys.modules.get("matplotlib._pylab_helpers")
            if plt is None or pylab_helpers is None:
                return
            Gcf = pylab_helpers.Gcf

            original = plt.show
            if getattr(original, "_pythonide_ios_wrapped", False):
                return

            def inline_show(*args, **kwargs):
                import base64
                import io

                managers = list(Gcf.get_all_fig_managers())
                if not managers:
                    return original(*args, **kwargs)
                for manager in managers:
                    try:
                        figure = manager.canvas.figure
                        buffer = io.BytesIO()
                        figure.savefig(buffer, format="png", bbox_inches="tight")
                        b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
                        if len(b64) <= 2700000:
                            print("__PYIMG_BEGIN__" + b64 + "__PYIMG_END__", flush=True)
                        else:
                            print("[matplotlib 图像过大，已跳过内联显示]", flush=True)
                    except Exception:
                        try:
                            original(*args, **kwargs)
                        except Exception:
                            pass
                try:
                    plt.close("all")
                except Exception:
                    pass

            inline_show._pythonide_ios_wrapped = True
            inline_show._pythonide_original = original
            plt.show = inline_show
        except Exception:
            pass

    def patch_webbrowser_open():
        try:
            wb = sys.modules.get("webbrowser")
            if wb is None:
                return

            original = wb.open
            if getattr(original, "_pythonide_ios_wrapped", False):
                return
            image_exts = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")

            def inline_open(url, *args, **kwargs):
                try:
                    path = url
                    if isinstance(path, str) and (path.startswith("file://") or "/" in path or path.endswith(image_exts)):
                        if path.startswith("file://"):
                            path = path[7:]
                        if not os.path.isabs(path):
                            path = os.path.join(os.getcwd(), path)
                        if os.path.isfile(path) and path.lower().endswith(image_exts):
                            with open(path, "rb") as handle:
                                import base64

                                b64 = base64.b64encode(handle.read()).decode("ascii")
                            if len(b64) <= 2700000:
                                print("__PYIMG_BEGIN__" + b64 + "__PYIMG_END__", flush=True)
                                return True
                except Exception:
                    pass
                return original(url, *args, **kwargs)

            inline_open._pythonide_ios_wrapped = True
            inline_open._pythonide_original = original
            wb.open = inline_open
        except Exception:
            pass

    def patch_plotly_show():
        try:
            pbd = sys.modules.get("plotly.basedatatypes")
            pio = sys.modules.get("plotly.io")
            if pbd is None or pio is None:
                return

            original = pio.show
            if getattr(original, "_pythonide_ios_wrapped", False):
                return

            def inline_show(fig, *args, **kwargs):
                import base64

                try:
                    if not isinstance(fig, pbd.BaseFigure):
                        return original(fig, *args, **kwargs)
                    html = pio.to_html(fig, full_html=True, include_plotlyjs=True, config={"responsive": True})
                    b64 = base64.b64encode(html.encode("utf-8")).decode("ascii")
                    if len(b64) > 10485760:
                        html = pio.to_html(fig, full_html=True, include_plotlyjs="cdn", config={"responsive": True})
                        b64 = base64.b64encode(html.encode("utf-8")).decode("ascii")
                    if len(b64) <= 10485760:
                        print("__PYHTML_BEGIN__" + b64 + "__PYHTML_END__", flush=True)
                    else:
                        print("[Plotly 图表过大，已跳过内联显示]", flush=True)
                except Exception:
                    try:
                        original(fig, *args, **kwargs)
                    except Exception:
                        pass

            def figure_show(self, *args, **kwargs):
                return inline_show(self, *args, **kwargs)

            inline_show._pythonide_ios_wrapped = True
            inline_show._pythonide_original = original
            figure_show._pythonide_ios_wrapped = True
            pio.show = inline_show
            pbd.BaseFigure.show = figure_show
        except Exception:
            pass

    try:
        from runtime import ips_lazy_imports

        ips_lazy_imports.register("PIL", patch_pil_show)
        ips_lazy_imports.register("matplotlib", _configure_matplotlib_defaults)
        ips_lazy_imports.register("matplotlib", patch_matplotlib_show)
        ips_lazy_imports.register("webbrowser", patch_webbrowser_open)
        ips_lazy_imports.register("plotly", patch_plotly_show)
    except Exception:
        pass


def _patch_legacy_tls():
    try:
        import requests
        import ssl
        from urllib3.util.ssl_ import create_urllib3_context

        context = create_urllib3_context()
        cafile = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE")
        if cafile and os.path.exists(cafile):
            try:
                context.load_verify_locations(cafile=cafile)
            except Exception:
                pass
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED

        class LegacyTLSAdapter(requests.adapters.HTTPAdapter):
            def init_poolmanager(self, *args, **kwargs):
                kwargs["ssl_context"] = context
                return super().init_poolmanager(*args, **kwargs)

            def proxy_manager_for(self, proxy, **kwargs):
                kwargs["ssl_context"] = context
                return super().proxy_manager_for(proxy, **kwargs)

        original_session = requests.Session

        class PatchedSession(original_session):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.mount("https://", LegacyTLSAdapter())

        requests.Session = PatchedSession
        try:
            requests.sessions.Session = PatchedSession
        except Exception:
            pass
        try:
            requests.api.sessions.Session = PatchedSession
        except Exception:
            pass
        _install_http_timeout_guards()
    except Exception:
        pass


def _apply_numpy_accelerate_fpe_suppression():
    """Disable spurious BLAS FPE reporting from Apple Accelerate on iOS."""
    try:
        np = sys.modules.get("numpy")
        if np is None:
            return False
        if getattr(np, "_pythonide_accelerate_fpe_configured", False):
            return True

        umath = np._core._multiarray_umath
        if hasattr(umath, "_blas_supports_fpe"):
            umath._blas_supports_fpe(False)
            np._pythonide_accelerate_fpe_configured = True
            return True
    except Exception:
        pass
    return False


def _install_numpy_accelerate_fpe_fix():
    """NumPy only auto-configures Accelerate FPE suppression on macOS (darwin).

    On iOS, Accelerate can still raise bogus divide/overflow warnings during
    matmul even when results are finite. Apply the same suppression here.
    """
    if sys.platform not in ("darwin", "ios"):
        return

    warnings.filterwarnings(
        "ignore",
        message=r".* encountered in matmul",
        category=RuntimeWarning,
    )

    try:
        from runtime import ips_lazy_imports

        ips_lazy_imports.register("numpy", _apply_numpy_accelerate_fpe_suppression)
    except Exception:
        pass


def install():
    sys.setrecursionlimit(5000)
    sys.dont_write_bytecode = True
    warnings.filterwarnings("ignore", message=".*[Ss]equence[Mm]atcher.*", category=UserWarning)
    warnings.filterwarnings("ignore", message=".*[Ll]evenshtein.*", category=UserWarning)
    warnings.filterwarnings("ignore", message=r".*urllib3.*chardet.*charset_normalizer.*doesn't match")
    warnings.filterwarnings("ignore", message=r".*RequestsDependencyWarning.*")
    warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"urllib3\..*")
    current_subprocess = sys.modules.get("subprocess")
    if not isinstance(current_subprocess, types.ModuleType) or not getattr(
        current_subprocess,
        "_pythonide_is_compat",
        False,
    ):
        sys.modules["subprocess"] = _make_subprocess_compat_module()
    os.environ["FORCE_COLOR"] = "1"
    os.environ["TERM"] = "xterm-256color"
    os.environ["COLORTERM"] = "truecolor"
    os.environ["PYTHONUNBUFFERED"] = "1"
    sys.stdout = _UnbufferedWrapper(sys.stdout)
    sys.stderr = _UnbufferedWrapper(sys.stderr)
    if not hasattr(builtins, "_real_print"):
        builtins._real_print = builtins.print

    def flushed_print(*args, **kwargs):
        builtins._real_print(*args, **kwargs)
        sys.stdout.flush()

    builtins.print = flushed_print
    _install_numpy_accelerate_fpe_fix()
    _install_resource_guards()
    atexit.register(_cleanup_threads)
    atexit.register(_cleanup_rich)
    _install_bundle_paths()
    _install_wheels_bootstrap()
    from runtime import ips_pro_libraries
    ips_pro_libraries.install()
    _install_workspace_patch()
    _matplotlib_config_dir()
    _patch_image_showers()
    try:
        from runtime import ips_pygame
        ips_pygame.install()
    except Exception:
        pass
    _patch_legacy_tls()
