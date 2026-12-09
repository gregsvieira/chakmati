import os
import subprocess
import sys
import time

from chakmati.shared.parent import parent_pid_from, pid_alive, watch_parent


def test_a_missing_or_invalid_parent_pid_means_no_watching():
    assert parent_pid_from({}) is None
    assert parent_pid_from({"CHAKMATI_PARENT_PID": ""}) is None
    assert parent_pid_from({"CHAKMATI_PARENT_PID": "abc"}) is None
    assert parent_pid_from({"CHAKMATI_PARENT_PID": "-5"}) is None
    assert parent_pid_from({"CHAKMATI_PARENT_PID": "0"}) is None


def test_a_valid_parent_pid_is_read():
    assert parent_pid_from({"CHAKMATI_PARENT_PID": "4242"}) == 4242


def test_the_watcher_calls_exit_once_the_parent_is_gone():
    states = iter([True, True, False])
    calls = []
    watch_parent(1234, alive=lambda pid: next(states), exit_now=lambda: calls.append("exit"), sleep=lambda s: None, interval=0)
    assert calls == ["exit"]


def test_the_watcher_keeps_running_while_the_parent_lives():
    ticks = {"n": 0}

    def alive(pid):
        ticks["n"] += 1
        return ticks["n"] < 5

    calls = []
    watch_parent(1234, alive=alive, exit_now=lambda: calls.append("exit"), sleep=lambda s: None, interval=0)
    assert ticks["n"] == 5 and calls == ["exit"]


def test_pid_alive_sees_this_process_and_a_dead_one():
    assert pid_alive(os.getpid()) is True
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    time.sleep(0.05)
    assert pid_alive(child.pid) is False


def test_end_to_end_a_process_watching_a_parent_ends_when_the_parent_is_killed():
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    code = (
        "import os, time\n"
        "from chakmati.shared.parent import start_parent_watchdog\n"
        "start_parent_watchdog()\n"
        "time.sleep(30)\n"
    )
    env = {**os.environ, "CHAKMATI_PARENT_PID": str(parent.pid)}
    watcher = subprocess.Popen([sys.executable, "-c", code], env=env)
    try:
        time.sleep(1.0)
        assert watcher.poll() is None  # the parent is alive: the watcher keeps running
        parent.kill()
        parent.wait()
        watcher.wait(timeout=10)       # within a few seconds it ends by itself
        assert watcher.returncode is not None
    finally:
        for p in (watcher, parent):
            if p.poll() is None:
                p.kill()
