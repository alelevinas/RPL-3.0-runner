"""What a submission leaves behind doesn't reach the next one."""

import os
import subprocess

import pytest

from leftovers import WRITABLE_FOLDERS, remove_ipc, remove_leftovers

RUNNER_SERVER = os.path.join(os.path.dirname(__file__), "..", "runner_server")

not_root = pytest.mark.skipif(os.getuid() == 0, reason="root owns everything")


@not_root
def test_everything_of_this_user_is_deleted(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "queda.txt").write_text("x")
    home = tmp_path / "home"
    (home / ".cache/algo").mkdir(parents=True)
    (home / ".cache/algo/x.txt").write_text("x")
    (home / "entrega.tar").write_text("x")
    (home / "enlace").symlink_to(outside)
    (home / "roto").symlink_to("/no/existe")
    closed = home / "cerrada" / "adentro"
    closed.mkdir(parents=True)
    (closed / "x").write_text("x")
    closed.chmod(0)
    closed.parent.chmod(0)

    assert remove_leftovers([str(home), str(tmp_path / "no-existe")]) == 0

    assert list(home.iterdir()) == []
    assert (outside / "queda.txt").exists()  # a link is deleted, not followed


@not_root
def test_the_images_files_stay(monkeypatch, tmp_path):
    """They belong to root."""
    (tmp_path / "de-la-imagen").write_text("x")
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    assert remove_leftovers([str(tmp_path)]) == 0
    assert (tmp_path / "de-la-imagen").exists()


def test_the_image_gives_the_runner_user_nothing_to_change():
    with open(os.path.join(RUNNER_SERVER, "Dockerfile")) as f:
        dockerfile = f.read()
    assert "chown -R runner" not in dockerfile
    assert "chown root:root /home/runner" in dockerfile


@pytest.mark.skipif(not os.path.isfile("/leftovers.py"), reason="only inside the runner's image")
def test_every_folder_that_can_be_written_is_cleaned():
    writable = set()
    for folder, folders, _files in os.walk("/"):
        if folder == "/":
            folders[:] = [f for f in folders if f not in ("proc", "sys", "workspace")]
        if os.access(folder, os.W_OK):
            writable.add(folder)
            folders[:] = []
    assert writable <= set(WRITABLE_FOLDERS), writable - set(WRITABLE_FOLDERS)


@pytest.mark.skipif(not os.path.isfile("/leftovers.py"), reason="only inside the runner's image")
def test_shared_memory_and_queues_are_deleted():
    def how_many():
        return sum(len(open(f"/proc/sysvipc/{kind}").readlines()) - 1 for kind in ("shm", "msg", "sem"))

    subprocess.run(["ipcmk", "--shmem", "4096", "--queue", "--semaphore", "1"], check=True, capture_output=True)
    assert how_many() == 3
    remove_ipc()
    assert how_many() == 0


def test_shared_memory_that_cannot_be_deleted_is_not_an_error(monkeypatch):
    def no_more_processes(*_, **__):
        raise BlockingIOError(11, "Resource temporarily unavailable")

    monkeypatch.setattr("leftovers.sys.platform", "linux")
    monkeypatch.setattr("leftovers.os.getuid", lambda: 98989)
    monkeypatch.setattr("leftovers.subprocess.run", no_more_processes)
    remove_ipc()
