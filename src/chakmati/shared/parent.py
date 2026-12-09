"""The engine must not outlive the app that started it.

The desktop app starts the engine and tells it its own process id (CHAKMATI_PARENT_PID). If the app is killed instead of quit
(an installer replacing it, a crash, "Force Quit"), nothing stops the engine: it keeps the port and the next app instance finds an
old engine, started with old settings, answering in its place. This watcher ends the engine when the app is gone.
"""

import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping

log = logging.getLogger(__name__)

ENV = "CHAKMATI_PARENT_PID"


def parent_pid_from(environ: Mapping[str, str]) -> int | None:
    raw = environ.get(ENV, "").strip()
    if not raw.isdigit():
        return None
    pid = int(raw)
    return pid if pid > 0 else None


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        # os.kill(pid, 0) on Windows would TERMINATE the process: ask the system for its exit code instead
        import ctypes

        process = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(process, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(process)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # it exists, it is just not ours
    return True


def _exit_now() -> None:
    log.warning("the app that started the engine is gone: stopping")
    if sys.platform == "win32":
        os._exit(0)
    os.kill(os.getpid(), signal.SIGTERM)  # a clean stop for uvicorn; the watcher thread is a daemon


def watch_parent(
    pid: int,
    alive: Callable[[int], bool] = pid_alive,
    exit_now: Callable[[], None] = _exit_now,
    sleep: Callable[[float], None] = time.sleep,
    interval: float = 2.0,
) -> None:
    """Blocks, checking every `interval` seconds; calls `exit_now` once, when `pid` is no longer running."""
    while alive(pid):
        sleep(interval)
    exit_now()


def start_parent_watchdog(environ: Mapping[str, str] = os.environ) -> threading.Thread | None:
    pid = parent_pid_from(environ)
    if pid is None:
        return None
    thread = threading.Thread(target=watch_parent, args=(pid,), name="parent-watchdog", daemon=True)
    thread.start()
    return thread
