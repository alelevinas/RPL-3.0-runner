import os
import re

RUNNER_SERVER = os.path.join(os.path.dirname(__file__), "..", "runner_server")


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
    for package in ("testify/assert", "testify/require"):
        assert package in _read("go_warmup/unit_test.go")


def test_submissions_cannot_change_the_images_go_cache():
    """1777 on its folders: a submission, or Go's own daily clean-up, can add files but not delete the
    image's. Before, in a runner older than five days, Go deleted them and the next build timed out."""
    assert re.search(r'find "\$GOCACHE" -type d -exec chmod 1777', _read("Dockerfile"))
