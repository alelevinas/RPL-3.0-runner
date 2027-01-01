"""Leaves the server as it was before a submission.

In the image, what the server needs belongs to root. Whatever belongs to the server's own user was created
by a submission, and is deleted when it ends."""

import logging
import os
import stat
import subprocess
import sys

LOG = logging.getLogger("RPL-3.0-leftovers")

# Every folder of the image where the server's user can write.
WRITABLE_FOLDERS = ["/home/runner", "/tmp", "/var/tmp", "/dev/shm", "/dev/mqueue", "/run/lock", "/go/cache"]


def remove_leftovers(folders=WRITABLE_FOLDERS):
    """Deletes everything in `folders` that belongs to this user. Returns how many things it couldn't."""
    if os.getuid() == 0:
        return 0  # everything would look like a leftover
    return sum(_clean(folder) for folder in folders if os.path.isdir(folder) and not os.path.islink(folder))


def remove_ipc():
    """Deletes this user's System V shared memory, queues and semaphores, which aren't in any folder."""
    if os.getuid() == 0 or not sys.platform.startswith("linux"):
        return
    try:
        subprocess.run(
            ["ipcrm", "--all"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=5
        )
    except (OSError, subprocess.SubprocessError) as e:  # no room for another process, for example
        LOG.warning("Could not delete the shared memory: %s", e)


def _clean(folder):
    failures = 0
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return 1
    for entry in entries:
        try:
            info = entry.stat(follow_symlinks=False)
            is_folder = stat.S_ISDIR(info.st_mode)
            if info.st_uid != os.getuid():
                # The image's own folder. There can be leftovers inside only if this user can write there.
                if is_folder and os.access(entry.path, os.W_OK):
                    failures += _clean(entry.path)
            elif is_folder:
                os.chmod(entry.path, 0o700)  # a program can leave a folder that not even it can open
                failures += _clean(entry.path)
                os.rmdir(entry.path)
            else:
                os.unlink(entry.path)
        except OSError as e:
            LOG.warning("Could not delete %s: %s", entry.path, e)
            failures += 1
    return failures
