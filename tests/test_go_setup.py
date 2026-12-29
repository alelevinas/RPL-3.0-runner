import os
import re
import time

import pytest

import go_cache

RUNNER_SERVER = os.path.join(os.path.dirname(__file__), "..", "runner_server")
DAY = 24 * 60 * 60


def _read(name):
    with open(os.path.join(RUNNER_SERVER, name)) as f:
        return f.read()


def test_go_mod_lists_testifys_dependencies():
    """Go 1.17+ modules must list indirect dependencies. Without them every unit-test build failed
    with "go: updates to go.mod needed" (the image's old `go get` step used to patch go.mod)."""
    go_mod = _read("go.mod")
    for dep in ("github.com/stretchr/testify", "github.com/davecgh/go-spew", "github.com/pmezard/go-difflib", "gopkg.in/yaml.v3"):
        assert dep in go_mod, dep


def test_image_keeps_the_go_module_cache():
    """Cleaning the module cache right after downloading made every runner fetch testify from the
    internet on its first Go unit-test submission."""
    instructions = "\n".join(l for l in _read("Dockerfile").splitlines() if not l.lstrip().startswith("#"))
    assert "go mod download" in instructions
    assert not re.search(r"go clean[^\n]*-modcache", instructions)


def test_image_compiles_a_go_unit_test_while_it_is_built():
    """Otherwise the first Go submission of each runner compiles testify itself and times out."""
    dockerfile = _read("Dockerfile")
    assert "go test -c" in dockerfile
    assert go_cache.IMAGE_FILES_LIST in dockerfile
    for package in ("testify/assert", "testify/require"):
        assert package in _read("go_warmup/unit_test.go")


@pytest.fixture
def cache(tmp_path):
    """A cache with one file from the image and one a submission left, both 10 days old."""
    old = time.time() - 10 * DAY
    for name in ("from-image", "from-submission"):
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, (old, old))
    files_list = tmp_path / "list.txt"
    files_list.write_text(f"{tmp_path}/from-image\n{tmp_path}/no-longer-there\n")
    return tmp_path, str(files_list)


def _age(path):
    return time.time() - path.stat().st_mtime


@pytest.mark.parametrize("last_cleanup", [None, "not a number", 2 * DAY])
def test_image_files_are_kept_when_go_is_about_to_clean(cache, last_cleanup):
    path, files_list = cache
    if last_cleanup is not None:
        value = last_cleanup if isinstance(last_cleanup, str) else str(int(time.time() - last_cleanup))
        (path / "trim.txt").write_text(value)
    assert go_cache.keep_image_cache(str(path), files_list) == 1
    assert _age(path / "from-image") < 60
    assert _age(path / "from-submission") > 9 * DAY


def test_nothing_is_marked_when_go_cleaned_recently(cache):
    path, files_list = cache
    (path / "trim.txt").write_text(str(int(time.time() - 3600)))
    assert go_cache.keep_image_cache(str(path), files_list) == 0


def test_a_missing_list_is_not_an_error(cache):
    assert go_cache.keep_image_cache(str(cache[0]), "/no/such/list") == 0
