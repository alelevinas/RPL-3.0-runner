"""Keeps the Go build cache that comes with the image.

About once a day, Go deletes the cache files that nobody used in the last 5 days. In a runner started
from an image older than that, the first build deleted almost everything the Dockerfile had compiled,
and the next one had to compile testify and what it needs again: about a minute of CPU, minutes with
the CPU a runner gets. It ended in "Error en Building. TIMEOUT".
"""

import os
import time

CACHE_DIR = os.environ.get("GOCACHE", "/go/cache")
IMAGE_FILES_LIST = "/go_cache_files.txt"  # written by the Dockerfile
# Go cleans when a day has passed since the date in trim.txt. Be a bit early.
CLEANUP_INTERVAL = 23 * 60 * 60


def _seconds_since_last_cleanup(cache_dir, now):
    try:
        with open(os.path.join(cache_dir, "trim.txt")) as f:
            return now - int(f.read())
    except (OSError, ValueError):
        return CLEANUP_INTERVAL


def keep_image_cache(cache_dir=CACHE_DIR, files_list=IMAGE_FILES_LIST):
    """If Go is about to clean its cache, mark the image's files as just used, so it keeps them.
    What submissions add is still cleaned. Returns how many files it marked."""
    now = time.time()
    if _seconds_since_last_cleanup(cache_dir, now) < CLEANUP_INTERVAL:
        return 0
    marked = 0
    try:
        with open(files_list) as f:
            for path in f.read().splitlines():
                try:
                    os.utime(path)
                    marked += 1
                except OSError:
                    pass  # the build still works without it, only slower
    except OSError:
        pass
    return marked
