"""Keeps a student's program from taking the runner down with it.

In production the runner is one container with a fixed amount of memory. When a program passes it, the
kernel kills the whole container, the submission gets no result and the next ones wait for a restart.
So a program gets less than that: RLIMIT_DATA makes its allocations fail at the limit, and the sum over
all of its processes is watched while it runs."""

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


def _session_pids(session_id):
    """Every process started by the one that leads this session, also those in other process groups
    (cargo-nextest puts each test in its own)."""
    pids = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat") as f:
                # pid (command) state ppid pgrp session ...; the command can have spaces and ")".
                fields = f.read().rpartition(")")[2].split()
        except OSError:
            continue  # it ended meanwhile
        if int(fields[3]) == session_id and fields[0] != "Z":
            pids.append(int(name))
    return pids


def session_memory(session_id):
    """Bytes in use by the session's processes, without counting the libraries they share."""
    if not os.path.isdir("/proc"):
        return 0
    total = 0
    for pid in _session_pids(session_id):
        try:
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith(("RssAnon:", "RssShmem:")):
                        total += int(line.split()[1]) * 1024
        except OSError:
            continue
    return total


def kill_session(session_id):
    """Kill everything the program started. A program can start processes while they're being killed,
    so look again until there are none."""
    if not os.path.isdir("/proc"):
        try:
            os.killpg(session_id, signal.SIGKILL)
        except OSError:
            pass
        return
    for _ in range(50):
        pids = _session_pids(session_id)
        if not pids:
            return
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.02)
