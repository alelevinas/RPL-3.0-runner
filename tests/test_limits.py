"""What stops a program that would take the runner down. The memory ones need Linux."""

import io
import subprocess
import sys
import time

import pytest

import limits
from runner import Runner, RunnerError, TimeOutError

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux's /proc")


@pytest.fixture
def runner(tmp_path):
    r = Runner(str(tmp_path), "IO", io.StringIO(), subprocess.DEVNULL)
    r.stage = "RUN"
    return r


def start(runner, code, **kwargs):
    return "test", runner.start([sys.executable, "-c", code], **kwargs)


def test_output_is_logged(runner):
    assert runner.exec_cmd(start(runner, "print('hola ñandú')"), 10) == "hola ñandú"
    assert "hola ñandú\n" in runner.stdout.getvalue()


def test_infinite_loop_times_out(runner):
    process = start(runner, "print('antes', flush=True)\nwhile True: pass")
    with pytest.raises(TimeOutError) as e:
        runner.exec_cmd(process, 1)
    assert e.value.stage == "RUN"
    assert "antes" in runner.stdout.getvalue()
    assert process[1].returncode is not None


def test_all_the_steps_share_one_limit(runner):
    runner.deadline = time.monotonic() + 0.5
    started = time.monotonic()
    with pytest.raises(TimeOutError):
        runner.exec_cmd(start(runner, "import time; time.sleep(30)"), 20)
    assert time.monotonic() - started < 5


def test_endless_output_is_not_kept(runner):
    with pytest.raises(TimeOutError):
        runner.exec_cmd(start(runner, "while True: print('x' * 1000)"), 1)
    assert len(runner.stdout.getvalue()) <= runner.MAX_OUTPUT + 1000


def test_what_a_program_leaves_running_is_stopped(runner, tmp_path):
    code = ("import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(60)'], stdout=subprocess.DEVNULL).pid)")
    pid = runner.exec_cmd(start(runner, code), 10)
    time.sleep(0.2)
    state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
    assert state == "" or state.startswith("Z")


def test_io_tests_run_one_at_a_time_and_in_order(runner, tmp_path):
    for i in range(12):
        (tmp_path / f"IO_test_{i}.txt").write_text(str(i))
    (tmp_path / "Makefile").write_text("run:\n\t@test ! -e busy && touch busy && sleep 0.05 && cat && rm busy\n")
    assert [runner.exec_cmd(cmd, 10) for cmd in runner.run_cmd()] == [str(i) for i in range(12)]


@linux
def test_too_much_memory_in_one_process(runner):
    process = start(runner, "x = bytearray(1500 * 1024 * 1024)", limited=True)
    runner.exec_cmd(process, 20)
    assert process[1].returncode == 1  # MemoryError


@linux
def test_too_much_memory_between_all_the_processes(runner):
    runner.memory_limit = 150 * limits.MB
    code = "import os, time\nfor _ in range(3): os.fork()\nx = bytearray(b'1') * (40 * 1024 * 1024)\ntime.sleep(20)"
    with pytest.raises(RunnerError, match="demasiada memoria"):
        runner.exec_cmd(start(runner, code), 15)


@pytest.mark.parametrize("container_limit, expected", [
    (str(800 * limits.MB), 600), (str(512 * limits.MB), 312), (str(256 * limits.MB), 128), ("max", 600)])
def test_the_limit_leaves_room_for_the_server(tmp_path, container_limit, expected):
    path = tmp_path / "memory.max"
    path.write_text(container_limit + "\n")
    assert limits.program_memory_limit([str(path)]) == expected * limits.MB
