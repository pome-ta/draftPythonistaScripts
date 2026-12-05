import base64
import builtins
import codecs
import io
import json
import os
import signal
import struct
import sys
import threading
import time
import types


_stop_notice_emitted = False
_CONTROL_MAX_PAYLOAD_BYTES = 64 * 1024
_LEGACY_STDIN_REQUEST_TOKEN = "\x01__IPS_PROMPT__\x01"


def _write_control_event(fd, event):
    if fd is None:
        return False
    try:
        payload = json.dumps(
            event,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        if not payload or len(payload) > _CONTROL_MAX_PAYLOAD_BYTES:
            return False
        frame = struct.pack(">I", len(payload)) + payload
        view = memoryview(frame)
        written = 0
        while written < len(view):
            count = os.write(fd, view[written:])
            if count <= 0:
                return False
            written += count
        return True
    except (BrokenPipeError, OSError, TypeError, ValueError):
        return False


def _reset_stop_notice_for_run():
    global _stop_notice_emitted
    _stop_notice_emitted = False


def emit_stop_notice_once():
    global _stop_notice_emitted
    if _stop_notice_emitted:
        return False
    _stop_notice_emitted = True
    print("\n已停止运行", file=sys.stderr)
    return True


_bootstrap = None


def _output_allowed(run_generation):
    global _bootstrap
    if run_generation is None:
        return True
    try:
        if _bootstrap is None:
            from runtime import ips_bootstrap
            _bootstrap = ips_bootstrap
        return _bootstrap.is_output_allowed(run_generation)
    except Exception:
        return False


class FDWriter:
    encoding = "utf-8"
    errors = "replace"

    def __init__(self, fd, run_generation=None):
        self.fd = fd
        self.run_generation = run_generation

    def write(self, data):
        if not _output_allowed(self.run_generation):
            try:
                return len(data)
            except Exception:
                return len(str(data))
        try:
            try:
                original_length = len(data)
            except Exception:
                original_length = len(str(data))
            if isinstance(data, str):
                payload = data.encode(self.encoding, self.errors)
            elif isinstance(data, (bytes, bytearray, memoryview)):
                payload = bytes(data)
            else:
                payload = str(data).encode(self.encoding, self.errors)
            if payload:
                written = os.write(self.fd, payload)
                if written < len(payload):
                    view = memoryview(payload)
                    while written < len(view):
                        if written <= 0:
                            raise OSError("pipe write made no progress")
                        if not _output_allowed(self.run_generation):
                            return original_length
                        count = os.write(self.fd, view[written:])
                        if count == 0:
                            raise OSError("pipe write made no progress")
                        written += count
            return original_length
        except Exception as exc:
            try:
                os.write(self.fd, ("[write-error] " + repr(exc) + "\n").encode("utf-8", "replace"))
            except Exception:
                pass
            return 0

    def flush(self):
        pass

    def reconfigure(self, *, encoding=None, errors=None):
        """Configure text errors while preserving the native pipe's UTF-8 ABI."""
        if encoding is not None and codecs.lookup(encoding).name != "utf-8":
            raise ValueError("PythonIDE standard streams require UTF-8 encoding")
        next_errors = errors
        if next_errors is None:
            # Match TextIOWrapper: an explicit encoding resets errors to strict.
            next_errors = "strict" if encoding is not None else self.errors
        codecs.lookup_error(next_errors)
        self.flush()
        self.errors = next_errors

    def isatty(self):
        return True

    def fileno(self):
        return self.fd

    def writable(self):
        return True


def _install_interruptible_sleep():
    import time as time_mod

    if hasattr(time_mod, "_original_sleep"):
        return
    time_mod._original_sleep = time_mod.sleep

    def interruptible_sleep(seconds):
        if seconds <= 0:
            return time_mod._original_sleep(0)
        mono = time_mod.monotonic
        slp = time_mod._original_sleep
        end = mono() + seconds
        while True:
            remaining = end - mono()
            if remaining <= 0:
                break
            slp(min(0.2, remaining))

    time_mod.sleep = interruptible_sleep


def _install_appfs(run_generation=None):
    owned_stdin, owned_stdout = sys.stdin, sys.stdout
    def b64(value):
        if isinstance(value, (bytes, bytearray, memoryview)):
            payload = bytes(value)
        else:
            payload = str(value).encode("utf-8", "replace")
        return base64.b64encode(payload).decode("ascii")

    def rpc(line):
        if not _output_allowed(run_generation):
            raise KeyboardInterrupt("Expired Python run")
        owned_stdout.write(line + "\n")
        owned_stdout.flush()
        if not _output_allowed(run_generation):
            raise KeyboardInterrupt("Expired Python run")
        response = owned_stdin.readline()
        return None if not response else response.rstrip("\n")

    def ok_payload(response):
        if response is None:
            raise Exception("no response")
        if response.startswith("__APPFS_OK__ "):
            return response[len("__APPFS_OK__ ") :]
        if response == "__APPFS_OK__":
            return ""
        if response.startswith("__APPFS_ERR__ "):
            try:
                message = base64.b64decode(response.split(" ", 1)[1]).decode("utf-8", "replace")
            except Exception:
                message = "appfs error"
            raise Exception(message)
        raise Exception("appfs error: " + response)

    def create_txt(name, content="", **kwargs):
        if content == "" and "content" in kwargs:
            content = kwargs["content"]
        ok_payload(rpc("__APPFS__ CREATE " + b64(name) + " " + b64(content)))
        return True

    def read_txt(name):
        payload = ok_payload(rpc("__APPFS__ READ " + b64(name)))
        try:
            return base64.b64decode(payload).decode("utf-8", "replace")
        except Exception:
            return ""

    def write_txt(name, content="", **kwargs):
        if content == "" and "content" in kwargs:
            content = kwargs["content"]
        ok_payload(rpc("__APPFS__ WRITE " + b64(name) + " " + b64(content) + " w"))
        return True

    def append_txt(name, content="", **kwargs):
        if content == "" and "content" in kwargs:
            content = kwargs["content"]
        ok_payload(rpc("__APPFS__ WRITE " + b64(name) + " " + b64(content) + " a"))
        return True

    def delete_txt(name):
        ok_payload(rpc("__APPFS__ DELETE " + b64(name)))
        return True

    def exists(name):
        payload = ok_payload(rpc("__APPFS__ EXISTS " + b64(name)))
        try:
            return base64.b64decode(payload).decode("utf-8", "replace") == "1"
        except Exception:
            return False

    appfs = types.ModuleType("appfs")
    appfs.create_txt = create_txt
    appfs.read_txt = read_txt
    appfs.write_txt = write_txt
    appfs.append_txt = append_txt
    appfs.delete_txt = delete_txt
    appfs.exists = exists
    sys.modules["appfs"] = appfs


def _install_appctrl(run_generation=None):
    def check_owner():
        if not _output_allowed(run_generation):
            raise KeyboardInterrupt("Expired Python run")

    class Ctrl:
        paused = False
        should_exit = False
        trace_enabled = False

    def trace(frame, event, arg):
        if not _output_allowed(run_generation):
            sys.settrace(None)
            return None
        if Ctrl.should_exit:
            raise SystemExit()
        if Ctrl.paused:
            try:
                sys.stdout.write("")
                sys.stdout.flush()
            except Exception:
                pass
            while Ctrl.paused and not Ctrl.should_exit:
                time.sleep(0.02)
            if Ctrl.should_exit:
                raise SystemExit()
        return trace

    def enable_trace():
        check_owner()
        if Ctrl.trace_enabled:
            return
        sys.settrace(trace)
        threading.settrace(trace)
        Ctrl.trace_enabled = True

    def disable_trace():
        check_owner()
        sys.settrace(None)
        threading.settrace(None)
        Ctrl.trace_enabled = False

    def pause():
        check_owner()
        enable_trace()
        Ctrl.paused = True

    def resume():
        check_owner()
        Ctrl.paused = False
        if not Ctrl.should_exit:
            disable_trace()

    def request_exit():
        check_owner()
        Ctrl.should_exit = True

    def request_force_cancel():
        check_owner()
        Ctrl.should_exit = True
        enable_trace()
        try:
            from runtime import ips_bootstrap

            ips_bootstrap.request_cancel(expected_generation=run_generation)
        except Exception:
            pass

    appctrl = types.ModuleType("appctrl")
    appctrl.pause = pause
    appctrl.resume = resume
    appctrl.is_paused = lambda: Ctrl.paused
    appctrl.request_exit = request_exit
    appctrl.request_force_cancel = request_force_cancel
    appctrl.enable_trace = enable_trace
    appctrl.disable_trace = disable_trace
    appctrl._trace = trace
    sys.modules["appctrl"] = appctrl

    # 默认关闭 trace，避免全程监控拖慢纯计算与多线程。
    disable_trace()


def _install_excepthook():
    def excepthook(exc_type, exc_value, exc_tb):
        if exc_type is KeyboardInterrupt:
            emit_stop_notice_once()
            return
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = excepthook


def _snapshot_runtime_baseline():
    sys.modules["__main__"].__ips_baseline__ = frozenset(list(vars(sys.modules["__main__"])) + ["__ips_baseline__"])
    sys.modules["__main__"].__ips_thread_snapshot__ = frozenset(
        thread.ident for thread in threading.enumerate() if thread.ident is not None
    )


def install(
    stdin_fd,
    stdout_fd,
    stderr_fd,
    run_generation=None,
    stdin_policy="interactive",
    stdin_payload=None,
    control_fd=None,
):
    global _bootstrap
    _reset_stop_notice_for_run()
    if run_generation is not None:
        try:
            from runtime import ips_bootstrap

            ips_bootstrap.begin_run_generation(run_generation)
            _bootstrap = ips_bootstrap
        except Exception:
            pass
    try:
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    except (OSError, ValueError):
        pass
    try:
        signal.signal(signal.SIGUSR1, signal.default_int_handler)
    except (OSError, ValueError):
        pass
    _install_interruptible_sleep()
    if not hasattr(os, "_real_close"):
        os._real_close = os.close
    normalized_control_fd = control_fd if isinstance(control_fd, int) and control_fd >= 0 else None
    protected_fds = [stdin_fd, stdout_fd, stderr_fd]
    if normalized_control_fd is not None:
        protected_fds.append(normalized_control_fd)
    os._protected_fds = frozenset(protected_fds)

    def protected_os_close(fd):
        if fd in os._protected_fds:
            return
        return os._real_close(fd)

    os.close = protected_os_close
    try:
        import subprocess

        if getattr(subprocess, "_pythonide_is_compat", False):
            raise ImportError

        if not hasattr(subprocess, "_real_Popen"):
            subprocess._real_Popen = subprocess.Popen
            subprocess._real_run = subprocess.run
            subprocess._real_call = subprocess.call
            subprocess._real_check_call = subprocess.check_call
            subprocess._real_check_output = subprocess.check_output

        subprocess.Popen = lambda *args, **kwargs: subprocess._real_Popen(*args, stdin=kwargs.pop("stdin", subprocess.DEVNULL), stdout=kwargs.pop("stdout", subprocess.DEVNULL), stderr=kwargs.pop("stderr", subprocess.DEVNULL), **kwargs)
        subprocess.run = lambda *args, **kwargs: subprocess._real_run(*args, stdin=kwargs.pop("stdin", subprocess.DEVNULL), stdout=kwargs.pop("stdout", subprocess.DEVNULL), stderr=kwargs.pop("stderr", subprocess.DEVNULL), **kwargs)
        subprocess.call = lambda *args, **kwargs: subprocess._real_call(*args, stdin=kwargs.pop("stdin", subprocess.DEVNULL), stdout=kwargs.pop("stdout", subprocess.DEVNULL), stderr=kwargs.pop("stderr", subprocess.DEVNULL), **kwargs)
        subprocess.check_call = lambda *args, **kwargs: subprocess._real_check_call(*args, stdin=kwargs.pop("stdin", subprocess.DEVNULL), stdout=kwargs.pop("stdout", subprocess.DEVNULL), stderr=kwargs.pop("stderr", subprocess.DEVNULL), **kwargs)
        subprocess.check_output = lambda *args, **kwargs: subprocess._real_check_output(*args, stdin=kwargs.pop("stdin", subprocess.DEVNULL), stderr=kwargs.pop("stderr", subprocess.DEVNULL), **kwargs)
    except ImportError:
        pass

    normalized_stdin_policy = str(stdin_policy or "interactive")
    if normalized_stdin_policy not in ("interactive", "reject", "preloaded"):
        normalized_stdin_policy = "interactive"
    preloaded_text = ""
    if normalized_stdin_policy == "preloaded":
        if isinstance(stdin_payload, str):
            preloaded_text = stdin_payload
        elif isinstance(stdin_payload, (bytes, bytearray, memoryview)):
            preloaded_text = bytes(stdin_payload).decode("utf-8", "replace")
        else:
            preloaded_text = "".join(
                str(value) if str(value).endswith("\n") else str(value) + "\n"
                for value in list(stdin_payload or [])
            )
    reject_message = (
        str(stdin_payload)
        if normalized_stdin_policy == "reject" and stdin_payload
        else "input() 需要应用内控制台。请使用“在应用中运行”快捷指令动作。"
    )

    sys.stdout = FDWriter(stdout_fd, run_generation)
    sys.stderr = FDWriter(stderr_fd, run_generation)

    class RejectingStdin(io.TextIOBase):
        """Fail every headless stdin path immediately instead of touching the pipe."""

        def readable(self):
            return True

        def seekable(self):
            return False

        def writable(self):
            return False

        def read(self, *args, **kwargs):
            raise RuntimeError(reject_message)

        def readline(self, *args, **kwargs):
            raise RuntimeError(reject_message)

        def readlines(self, *args, **kwargs):
            raise RuntimeError(reject_message)

        def __iter__(self):
            return self

        def __next__(self):
            raise RuntimeError(reject_message)

        def fileno(self):
            raise io.UnsupportedOperation(reject_message)

    class RunOwnedInput:
        def _check_owner(self):
            if not _output_allowed(run_generation):
                raise KeyboardInterrupt("Expired Python run")

        def read(self, *args, **kwargs):
            self._check_owner()
            return super().read(*args, **kwargs)

        def readline(self, *args, **kwargs):
            self._check_owner()
            return super().readline(*args, **kwargs)

        def readlines(self, *args, **kwargs):
            self._check_owner()
            return super().readlines(*args, **kwargs)

        def __next__(self):
            line = self.readline()
            if not line:
                raise StopIteration
            return line

    class RunOwnedStringInput(RunOwnedInput, io.StringIO):
        pass

    class RunOwnedTextInput(RunOwnedInput, io.TextIOWrapper):
        pass

    class RunOwnedRawInput(RunOwnedInput, io.FileIO):
        def readinto(self, *args, **kwargs):
            self._check_owner()
            return super().readinto(*args, **kwargs)

        def readall(self, *args, **kwargs):
            self._check_owner()
            return super().readall(*args, **kwargs)

    if normalized_stdin_policy == "preloaded":
        sys.stdin = RunOwnedStringInput(preloaded_text)
    elif normalized_stdin_policy == "reject":
        sys.stdin = RejectingStdin()
    else:
        sys.stdin = RunOwnedTextInput(RunOwnedRawInput(stdin_fd, closefd=False), encoding="utf-8", errors="replace")
    sys.__stdin__ = sys.stdin

    stdin_request_lock = threading.Lock()
    stdin_request_id = 0
    control_channel_active = normalized_control_fd is not None
    try:
        control_run_generation = int(run_generation) if run_generation is not None else 0
    except (TypeError, ValueError, OverflowError):
        control_run_generation = 0

    owned_stdin, owned_stdout = sys.stdin, sys.stdout
    def patched_input(prompt=""):
        nonlocal control_channel_active, stdin_request_id
        if not _output_allowed(run_generation):
            raise KeyboardInterrupt("Expired Python run")
        prompt_text = str(prompt)
        if normalized_stdin_policy == "reject":
            if prompt_text:
                owned_stdout.write(prompt_text)
                owned_stdout.flush()
            raise RuntimeError(reject_message)

        if normalized_stdin_policy == "preloaded":
            if prompt_text:
                owned_stdout.write(prompt_text)
                owned_stdout.flush()
            line = owned_stdin.readline()
            if line:
                return line.rstrip("\n")
            raise EOFError("No more preloaded input available")

        with stdin_request_lock:
            if not _output_allowed(run_generation):
                raise KeyboardInterrupt("Expired Python run")
            # Match Python's input() contract: make the prompt visible and flush
            # stdout before announcing that stdin is about to block.
            if prompt_text:
                owned_stdout.write(prompt_text)
            owned_stdout.flush()

            stdin_request_id += 1
            signal_allowed = _output_allowed(run_generation)
            event_written = signal_allowed and control_channel_active and _write_control_event(
                normalized_control_fd,
                {
                    "type": "stdin_requested",
                    "runGeneration": control_run_generation,
                    "requestID": stdin_request_id,
                    "prompt": prompt_text,
                },
            )
            if signal_allowed and not event_written:
                control_channel_active = False
                # Compatibility with hosts that have not installed a control fd,
                # and a fail-safe if that fd becomes unavailable mid-run.
                owned_stdout.write(_LEGACY_STDIN_REQUEST_TOKEN)
                owned_stdout.flush()

            # The app exposes one terminal composer. Serialize the complete
            # request/read transaction so concurrent Python threads cannot
            # surface multiple prompts that one UI responder cannot correlate.
            # The context manager releases the lock if a stop interrupts stdin.
            line = owned_stdin.readline()
        if not line:
            raise KeyboardInterrupt()
        return line.rstrip("\n")

    builtins.input = patched_input
    _install_appfs(run_generation)
    _install_appctrl(run_generation)
    _install_excepthook()
    _snapshot_runtime_baseline()
