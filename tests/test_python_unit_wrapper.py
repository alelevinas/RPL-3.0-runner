"""The Python unit-test wrapper must keep teachers' tests working on Python 3.12+, which removed
TestCase's deprecated aliases (assertEquals, failUnless, ...)."""
import json
import pathlib
import shutil
import subprocess
import sys

WRAPPER = pathlib.Path(__file__).parent.parent / "runner_server" / "libs" / "python" / "unit_test_wrapper.py"

TEACHER_TESTS = '''
import unittest

class TestMethods(unittest.TestCase):
    def test_old_aliases(self):
        self.assertEquals(2 + 2, 4)
        self.assertNotEquals(1, 2)
        self.assertAlmostEquals(0.1 + 0.2, 0.3)
        self.assert_(True)
        self.failUnless(True)
        self.failIf(False)
        self.assertRegexpMatches("abc", "b")
        self.assertDictContainsSubset({"a": 1}, {"a": 1, "b": 2})
        with self.assertRaisesRegexp(ValueError, "bad"):
            raise ValueError("bad input")

    def test_old_alias_still_fails_when_wrong(self):
        self.assertEquals(2 + 2, 5)

    def test_dict_subset_mismatch_fails(self):
        self.assertDictContainsSubset({"a": 1}, {"a": 2})
'''


def test_wrapper_restores_removed_unittest_aliases(tmp_path):
    shutil.copy(WRAPPER, tmp_path / "unit_test_wrapper.py")
    (tmp_path / "unit_test.py").write_text(TEACHER_TESTS)

    subprocess.run([sys.executable, "unit_test_wrapper.py"], cwd=tmp_path, check=True)

    result = json.loads((tmp_path / "unit_test_results_output.json").read_text())
    by_name = {t["name"]: t for t in result["single_test_reports"]}
    assert by_name["test_old_aliases"]["status"] == "PASSED", by_name["test_old_aliases"]["messages"]
    assert by_name["test_old_alias_still_fails_when_wrong"]["status"] == "FAILED"
    assert by_name["test_dict_subset_mismatch_fails"]["status"] == "FAILED"
    assert result["amount_errored"] == 0


def test_dockerfile_pins_pulp_with_bundled_solver():
    dockerfile = (pathlib.Path(__file__).parent.parent / "runner_server" / "Dockerfile").read_text()
    assert '"pulp==3.3.2"' in dockerfile
