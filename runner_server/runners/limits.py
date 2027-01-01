"""Keeps a student's program from taking the runner down with it.

In production the runner is one container with a fixed amount of memory. When a program passes it, the
kernel kills the whole container, the submission gets no result and the next ones wait for a restart.
So a program gets less than that: RLIMIT_DATA makes its allocations fail at the limit, and the sum over
all of its processes is watched while it runs."""

import ctypes
import os
import resource
import signal
import sys
import time

MB = 1024 * 1024
# What the server itself needs, out of the container's memory.
RESERVED_FOR_SERVER = 200 * MB
MAX_PROGRAM_MEMORY = 600 * MB
MIN_PROGRAM_MEMORY = 128 * MB
MAX_FILE_SIZE = 100 * MB
# They are counted, like the memory. Not with RLIMIT_NPROC: it counts those of the same user in every
# container of the computer, so one program would make the others fail.
MAX_PROCESSES = 100
KILL_TIMEOUT = 10  # seconds
# In the image, every process is gunicorn's first one (PID 1), this server or something a submission started.
# server.py sets it: anywhere else, kill_started would end the programs of whoever runs the tests.
ALONE_IN_CONTAINER = False
PR_SET_CHILD_SUBREAPER = 36  # from <sys/prctl.h>
MEMORY_LIMIT_FILES = [
    "/sys/fs/cgroup/memory.max",  # cgroup v2
    "/sys/fs/cgroup/memory/memory.limit_in_bytes",  # cgroup v1
]


def program_memory_limit(limit_files=MEMORY_LIMIT_FILES):
    """Bytes that a submission's processes can use together."""
    for path in limit_files:
        try:
            with open(path) as f:
                container_limit = int(f.read())  # "max" when there is no limit
        except (OSError, ValueError):
            continue
        return max(MIN_PROGRAM_MEMORY, min(MAX_PROGRAM_MEMORY, container_limit - RESERVED_FOR_SERVER))
    return MAX_PROGRAM_MEMORY


def limit_process():
    """Runs in the child, right before the program starts (Popen's preexec_fn)."""
    if not sys.platform.startswith("linux"):
        return
    memory = program_memory_limit()
    resource.setrlimit(resource.RLIMIT_DATA, (memory, memory))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_SIZE, MAX_FILE_SIZE))
    os.nice(19)  # the server has to be able to stop it, with the little CPU there is


def adopt_orphans():
    """Makes this process the parent of those whose own parent ends, so that everything a program starts can
    be found, counted and stopped, also in other sessions."""
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)


def _started_pids(session_id=None, zombies=False):
    """Every process started by the one that leads this session: those still in it, and all the other
    descendants of this server, which grades one submission at a time. With `zombies`, those that ended
    and are waiting for this process to collect them."""
    children, found = {}, set()
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat") as f:
                # pid (command) state ppid pgrp session ...; the command can have spaces and ")".
                state, parent, _, session = f.read().rpartition(")")[2].split()[:4]
        except OSError:
            continue  # it ended meanwhile
        children.setdefault(int(parent), []).append((int(name), state))
        if int(session) == session_id and state != "Z":
            found.add(int(name))
    if zombies:
        return [pid for pid, state in children.get(os.getpid(), []) if state == "Z" and pid != session_id]
    pending = [os.getpid()]
    while pending:
        for pid, state in children.get(pending.pop(), []):
            pending.append(pid)
            if state != "Z":
                found.add(pid)
    return sorted(found - {os.getpid()})


def in_use(session_id):
    """How many processes the program has running, and their memory in bytes, without counting the
    libraries they share."""
    if not os.path.isdir("/proc"):
        return 0, 0
    total = 0
    pids = _started_pids(session_id)
    if len(pids) > MAX_PROCESSES:
        return len(pids), 0  # enough to stop it: don't lose time
    for pid in pids:
        try:
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith(("RssAnon:", "RssShmem:")):
                        total += int(line.split()[1]) * 1024
        except OSError:
            continue
    return len(pids), total


def _kill_at_once(session_id):
    """One signal for many processes. A program that never stops creating them (`for(;;)fork();`) makes them
    faster than they can be found and killed one by one."""
    try:
        if ALONE_IN_CONTAINER:
            os.kill(-1, signal.SIGKILL)  # every process except PID 1 and this one
        elif session_id:
            os.killpg(session_id, signal.SIGKILL)
    except OSError:
        pass  # there are none


def kill_started(session_id=None):
    """Kill everything the program started (or, without a session, everything this server did). Returns
    whether nothing is left."""
    _kill_at_once(session_id)
    if not os.path.isdir("/proc"):
        return True
    # What is left, for example in other sessions. A program can start processes while they're being killed,
    # so they are all stopped first, and look again until there are none.
    nothing_left = False
    deadline = time.monotonic() + KILL_TIMEOUT
    while time.monotonic() < deadline:
        pids = _started_pids(session_id)
        if not pids:
            nothing_left = True
            break
        for sent in (signal.SIGSTOP, signal.SIGKILL):
            for pid in pids:
                try:
                    os.kill(pid, sent)
                except OSError:
                    pass
        time.sleep(0.02)
    # Collect the adopted ones. The program itself is left for its Popen.
    for pid in _started_pids(session_id, zombies=True):
        try:
            os.waitpid(pid, os.WNOHANG)
        except OSError:
            pass
    return nothing_left
