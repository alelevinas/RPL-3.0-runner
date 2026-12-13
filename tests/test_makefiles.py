import os
import re

MAKEFILES = os.path.join(os.path.dirname(__file__), "..", "runner_server", "makefiles")


def test_python_makefile_uses_the_images_default_python():
    """The integration tests replace this Makefile, so they cannot catch a wrong interpreter path.
    It pinned /usr/bin/python3.10, which does not exist in the Python 3.12 image: every Python
    submission failed to build with make error 127."""
    with open(os.path.join(MAKEFILES, "python_Makefile")) as f:
        content = f.read()
    assert re.findall(r"/usr/bin/python3\.\d+", content) == []
    assert "/usr/bin/python3 " in content
