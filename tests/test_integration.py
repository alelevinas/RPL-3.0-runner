"""
Layer 2 integration tests: call executor.process() end-to-end with real source files.

Each test builds a tar archive from fixture source files, patches the runner's
generate_files() to use local makefiles (instead of Docker's /), and asserts on
the returned TestsExecutionLogDTO dict.

Run with:
    pytest tests/test_integration.py -v -m integration

All tests are marked @pytest.mark.integration and skipped when the required
language toolchain is not on PATH. For full coverage, run these tests inside
the Docker container built from runner_server/Dockerfile.
"""

import os
import shutil
import sys
import tarfile
import tempfile

import pytest
from pathlib import Path

# conftest.py adds runner_server/ and its subdirs to sys.path
from executor import process
from python_runner import PythonRunner
from c_runner import CRunner
from go_runner import GoRunner
from rust_runner import RustRunner

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(REPO_ROOT, "tests", "fixtures")
MAKEFILES = os.path.join(REPO_ROOT, "runner_server", "makefiles")
LIBS_PYTHON = os.path.join(REPO_ROOT, "runner_server", "libs", "python")

# TestsExecutionResultStatus.SUCCESS has string value "OK"
STATUS_OK = "OK"
STATUS_ERROR = "ERROR"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _has_cmd(*cmds):
    return all(shutil.which(c) is not None for c in cmds)


def _build_tar(fixture_dir: str, dest_path: str):
    """Pack all files under fixture_dir (flat) into a .tar archive."""
    with tarfile.open(dest_path, "w") as tar:
        for name in os.listdir(fixture_dir):
            full = os.path.join(fixture_dir, name)
            if os.path.isfile(full):
                tar.add(full, arcname=name)


def _build_tar_recursive(fixture_dir: str, dest_path: str):
    """Pack all files (including subdirs) under fixture_dir into a .tar archive."""
    with tarfile.open(dest_path, "w") as tar:
        for root, dirs, files in os.walk(fixture_dir):
            for fname in files:
                full = os.path.join(root, fname)
                arcname = os.path.relpath(full, fixture_dir)
                tar.add(full, arcname=arcname)


def _patch_python_generate(monkeypatch, test_type):
    """
    Override PythonRunner.generate_files to write a test-compatible Makefile
    and copy the required Python lib files, using the local Python interpreter
    instead of the image's /usr/bin/python3.
    """
    interp = sys.executable

    def fake_generate(self):
        if test_type == "IO":
            makefile = (
                f"ARCHIVOS = $(wildcard *.py)\n\n"
                f"build_io: $(ARCHIVOS)\n"
                f"\t@true\n\n"
                f"run:\n"
                f"\t{interp} custom_IO_main.py\n"
            )
            shutil.copy(os.path.join(LIBS_PYTHON, "custom_IO_main.py"), self.path)
        else:
            makefile = (
                f"ARCHIVOS = $(wildcard *.py)\n\n"
                f"build_unit_test: $(ARCHIVOS)\n"
                f"\t@true\n\n"
                f"run_unit_test:\n"
                f"\t{interp} unit_test_wrapper.py\n"
            )
            shutil.copy(os.path.join(LIBS_PYTHON, "unit_test_wrapper.py"), self.path)

        with open(os.path.join(self.path, "Makefile"), "w") as f:
            f.write(makefile)

    monkeypatch.setattr(PythonRunner, "generate_files", fake_generate)


def _patch_c_generate(monkeypatch):
    def fake_generate(self):
        shutil.copy(os.path.join(MAKEFILES, "c_Makefile"), os.path.join(self.path, "Makefile"))
    monkeypatch.setattr(CRunner, "generate_files", fake_generate)


def _patch_go_generate(monkeypatch):
    def fake_generate(self):
        shutil.copy(os.path.join(MAKEFILES, "go_Makefile"), os.path.join(self.path, "Makefile"))
        shutil.copy(os.path.join(REPO_ROOT, "runner_server", "go.mod"), self.path)
        shutil.copy(os.path.join(REPO_ROOT, "runner_server", "go.sum"), self.path)
        shutil.copy(os.path.join(REPO_ROOT, "runner_server", "parsers", "go_parser.py"), self.path)
    monkeypatch.setattr(GoRunner, "generate_files", fake_generate)


def _patch_rust_generate(monkeypatch):
    def fake_generate(self):
        shutil.copy(os.path.join(MAKEFILES, "rust_Makefile"), os.path.join(self.path, "Makefile"))
        shutil.copy(os.path.join(REPO_ROOT, "runner_server", "parsers", "rust_parser.py"), self.path)
        shutil.copy(os.path.join(REPO_ROOT, "runner_server", "nextest.toml"), self.path)
        shutil.copy(os.path.join(REPO_ROOT, "runner_server", "Cargo.toml"), self.path)
        shutil.copy(os.path.join(REPO_ROOT, "runner_server", "Cargo.lock"), self.path)
    monkeypatch.setattr(RustRunner, "generate_files", fake_generate)


# ---------------------------------------------------------------------------
# Executor error-handling paths (no compiler needed)
# ---------------------------------------------------------------------------

class TestExecutorErrorPaths:
    """Test executor.process() error-handling without running real student code."""

    def test_unknown_lang_returns_error_status(self):
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            with tarfile.open(tar_path, "w"):
                pass
            result = process("unsupported_lang", "IO", tar_path)
            assert result["tests_execution_result_status"] == STATUS_ERROR
            assert "unsupported_lang" in result["tests_execution_exit_message"]
        finally:
            Path(tar_path).unlink(missing_ok=True)

    def test_empty_tar_does_not_raise(self, monkeypatch):
        """An empty submission tar should not crash the executor — it returns a result dict."""
        _patch_python_generate(monkeypatch, "IO")
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            with tarfile.open(tar_path, "w"):
                pass
            result = process("python_3.10", "IO", tar_path)
            assert "tests_execution_result_status" in result
        finally:
            Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Python — IO tests
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_cmd("python3", "make"), reason="python3 or make not found")
class TestPythonIO:
    def test_successful_run_produces_output(self, monkeypatch):
        _patch_python_generate(monkeypatch, "IO")
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar(os.path.join(FIXTURES, "python", "io"), tar_path)
            result = process("python_3.10", "IO", tar_path)
            assert result["tests_execution_result_status"] == STATUS_OK
            assert len(result["all_student_only_outputs_from_iotests_runs"]) == 1
            assert "10" in result["all_student_only_outputs_from_iotests_runs"][0]
        finally:
            Path(tar_path).unlink(missing_ok=True)

    def test_syntax_error_returns_error_status(self, monkeypatch):
        _patch_python_generate(monkeypatch, "IO")
        with tempfile.TemporaryDirectory() as fixture:
            with open(os.path.join(fixture, "assignment_main.py"), "w") as f:
                f.write("def broken(:\n    pass\n")
            shutil.copy(
                os.path.join(FIXTURES, "python", "io", "IO_test_1"),
                os.path.join(fixture, "IO_test_1"),
            )
            with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as tf:
                tar_path = tf.name
            try:
                _build_tar(fixture, tar_path)
                result = process("python_3.10", "IO", tar_path)
                assert result["tests_execution_result_status"] in (STATUS_ERROR, "TIME_OUT")
            finally:
                Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Python — unit tests
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_cmd("python3", "make"), reason="python3 or make not found")
class TestPythonUnit:
    def _run_unit(self, monkeypatch, fixture_dir):
        _patch_python_generate(monkeypatch, "unit_test")
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar(fixture_dir, tar_path)
            return process("python_3.10", "unit_test", tar_path)
        finally:
            Path(tar_path).unlink(missing_ok=True)

    def test_passing_unit_tests(self, monkeypatch):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(FIXTURES, "python", "unit", "assignment_main.py"), tmp)
            shutil.copy(
                os.path.join(FIXTURES, "python", "unit", "unit_test.py"),
                os.path.join(tmp, "unit_test.py"),
            )
            result = self._run_unit(monkeypatch, tmp)
        assert result["tests_execution_result_status"] == STATUS_OK
        summary = result.get("unit_test_suite_result_summary")
        if summary:
            assert summary["amount_passed"] == 2
            assert summary["amount_failed"] == 0

    def test_failing_unit_tests_still_success_execution(self, monkeypatch):
        """Runner itself succeeds; test failures are reported inside the summary."""
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(FIXTURES, "python", "unit", "assignment_main.py"), tmp)
            shutil.copy(
                os.path.join(FIXTURES, "python", "unit", "unit_test_failing.py"),
                os.path.join(tmp, "unit_test.py"),
            )
            result = self._run_unit(monkeypatch, tmp)
        assert result["tests_execution_result_status"] == STATUS_OK
        summary = result.get("unit_test_suite_result_summary")
        if summary:
            assert summary["amount_failed"] >= 1


# ---------------------------------------------------------------------------
# C — IO tests
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_cmd("gcc", "make"), reason="gcc or make not found")
class TestCIO:
    def test_successful_run(self, monkeypatch):
        _patch_c_generate(monkeypatch)
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar(os.path.join(FIXTURES, "c", "io"), tar_path)
            result = process("c_std11", "IO", tar_path)
            assert result["tests_execution_result_status"] == STATUS_OK
            assert len(result["all_student_only_outputs_from_iotests_runs"]) == 1
            assert "10" in result["all_student_only_outputs_from_iotests_runs"][0]
        finally:
            Path(tar_path).unlink(missing_ok=True)

    def test_compile_error_returns_error_status(self, monkeypatch):
        _patch_c_generate(monkeypatch)
        with tempfile.TemporaryDirectory() as fixture:
            with open(os.path.join(fixture, "main.c"), "w") as f:
                f.write("int main(void { return 0; }\n")  # syntax error
            shutil.copy(
                os.path.join(FIXTURES, "c", "io", "IO_test_1"),
                os.path.join(fixture, "IO_test_1"),
            )
            with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as tf:
                tar_path = tf.name
            try:
                _build_tar(fixture, tar_path)
                result = process("c_std11", "IO", tar_path)
                assert result["tests_execution_result_status"] == STATUS_ERROR
                assert result["tests_execution_stage"] == "BUILD"
            finally:
                Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# C — unit tests (requires Criterion from runner-libs/)
# ---------------------------------------------------------------------------

def _has_criterion():
    return os.path.exists("/usr/include/criterion/criterion.h") and _has_cmd("gcc", "make")


@pytest.mark.integration
@pytest.mark.skipif(not _has_criterion(), reason="Criterion not installed — run inside Docker")
class TestCUnit:
    def test_passing_unit_tests(self, monkeypatch):
        _patch_c_generate(monkeypatch)
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar(os.path.join(FIXTURES, "c", "unit"), tar_path)
            result = process("c_std11", "unit_test", tar_path)
            assert result["tests_execution_result_status"] == STATUS_OK
            summary = result.get("unit_test_suite_result_summary")
            if summary:
                assert summary["amount_passed"] == 2
        finally:
            Path(tar_path).unlink(missing_ok=True)

    @pytest.mark.parametrize("main_c", [
        "int add(int a, int b) { return a + b; }\n",
        "int add(int a, int b) { return a + b; }\nint main(void) { return add(0, 0); }\n",
    ], ids=["without main()", "with main()"])
    @pytest.mark.parametrize("header", ["int add(int, int);", '#include "main.c"'], ids=["declares", "includes"])
    def test_unit_tests_that_declare_or_include_the_students_code(self, monkeypatch, tmp_path, header, main_c):
        """Left out of the link, main.c was missing for the tests that only declare its functions."""
        _patch_c_generate(monkeypatch)
        fixture = tmp_path / "files"
        fixture.mkdir()
        (fixture / "main.c").write_text(main_c)
        (fixture / "unit_test.c").write_text(
            f"#include <criterion/criterion.h>\n{header}\n"
            "Test(s, good) { cr_assert_eq(add(2, 3), 5); }\nTest(s, bad) { cr_assert_eq(add(2, 3), 6); }\n")
        tar_path = str(tmp_path / "s.tar")
        _build_tar(str(fixture), tar_path)
        result = process("c_std11", "unit_test", tar_path)
        assert result["tests_execution_result_status"] == STATUS_OK, result["tests_execution_stderr"]
        summary = result["unit_test_suite_result_summary"]
        assert (summary["amount_passed"], summary["amount_failed"]) == (1, 1)

    def test_failing_unit_tests_still_success_execution(self, monkeypatch):
        _patch_c_generate(monkeypatch)
        with tempfile.TemporaryDirectory() as fixture:
            shutil.copy(os.path.join(FIXTURES, "c", "unit", "main.c"), fixture)
            with open(os.path.join(fixture, "unit_test.c"), "w") as f:
                f.write(
                    '#include <criterion/criterion.h>\n'
                    '#include "main.c"\n'
                    'Test(fail, test_wrong) { cr_assert_eq(add(2,3), 999); }\n'
                )
            with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as tf:
                tar_path = tf.name
            try:
                _build_tar(fixture, tar_path)
                result = process("c_std11", "unit_test", tar_path)
                assert result["tests_execution_result_status"] == STATUS_OK
                summary = result.get("unit_test_suite_result_summary")
                if summary:
                    assert summary["amount_failed"] >= 1
            finally:
                Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Go — IO tests
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_cmd("go", "make"), reason="go or make not found")
class TestGoIO:
    def test_successful_run(self, monkeypatch):
        _patch_go_generate(monkeypatch)
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar(os.path.join(FIXTURES, "go", "io"), tar_path)
            result = process("go_1.19", "IO", tar_path)
            assert result["tests_execution_result_status"] == STATUS_OK
            assert len(result["all_student_only_outputs_from_iotests_runs"]) == 1
            assert "10" in result["all_student_only_outputs_from_iotests_runs"][0]
        finally:
            Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Go — unit tests
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_cmd("go", "make"), reason="go or make not found")
class TestGoUnit:
    def test_passing_unit_tests(self, monkeypatch):
        _patch_go_generate(monkeypatch)
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar(os.path.join(FIXTURES, "go", "unit"), tar_path)
            result = process("go_1.19", "unit_test", tar_path)
            assert result["tests_execution_result_status"] == STATUS_OK
            summary = result.get("unit_test_suite_result_summary")
            if summary:
                assert summary["amount_passed"] == 2
        finally:
            Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Rust — IO tests (requires cargo + cargo-nextest)
# ---------------------------------------------------------------------------

def _has_rust():
    return _has_cmd("cargo", "make") and shutil.which("cargo-nextest") is not None


@pytest.mark.integration
@pytest.mark.skipif(not _has_rust(), reason="cargo/nextest not found — run inside Docker")
class TestRustIO:
    def test_successful_run(self, monkeypatch):
        _patch_rust_generate(monkeypatch)
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar_recursive(os.path.join(FIXTURES, "rust", "io"), tar_path)
            result = process("rust_1.88.0", "IO", tar_path)
            assert result["tests_execution_result_status"] == STATUS_OK
        finally:
            Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Rust — unit tests
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_rust(), reason="cargo/nextest not found — run inside Docker")
class TestRustUnit:
    def test_passing_unit_tests(self, monkeypatch):
        _patch_rust_generate(monkeypatch)
        with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as f:
            tar_path = f.name
        try:
            _build_tar_recursive(os.path.join(FIXTURES, "rust", "unit"), tar_path)
            result = process("rust_1.88.0", "unit_test", tar_path)
            assert result["tests_execution_result_status"] == STATUS_OK
            summary = result.get("unit_test_suite_result_summary")
            if summary:
                assert summary["amount_passed"] == 2
        finally:
            Path(tar_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# What a student's program can't do. In the runner's image only.
# ---------------------------------------------------------------------------

def _grade(tmp_path, lang, mode, files, cflags=""):
    tar_path = tmp_path / "entrega.tar"
    with tarfile.open(tar_path, "w") as tar:
        for name, text in files.items():
            (tmp_path / name).write_text(text)
            tar.add(tmp_path / name, arcname=name)
    return process(lang, mode, str(tar_path), cflags)


C_TESTS = """#include <criterion/criterion.h>
#include "main.c"
Test(suma, uno) { int SECRETO = 7; cr_assert(f() == SECRETO); }
"""
in_image = pytest.mark.skipif(not os.path.isfile("/usr/rpl_exit_guard.c"), reason="only inside the runner's image")


@in_image
@pytest.mark.integration
class TestLimitsOfAProgram:
    @pytest.mark.parametrize("body, passed", [
        ("return 7;", 1), ("return 8;", 0), ("exit(0);", 0), ("_exit(0);", 0), ("_Exit(0);", 0), ("quick_exit(0);", 0), ("exit(1);", 0)])
    def test_c_exit_does_not_pass_a_test(self, tmp_path, body, passed):
        code = "#include <stdlib.h>\n#include <unistd.h>\nint f() { %s }\n" % body
        result = _grade(tmp_path, "c_std11", "unit_test", {"main.c": code, "unit_test.c": C_TESTS})
        summary = result["unit_test_suite_result_summary"]
        assert (summary["amount_passed"], summary["amount_failed"]) == (passed, 1 - passed)
        [report] = summary["single_test_reports"]
        assert ("llamó a exit(0)" in (report["messages"] or "")) == ("(0)" in body)

    def test_c_a_test_can_ask_for_an_exit_code(self, tmp_path):
        tests = "#include <criterion/criterion.h>\nint f();\nTest(s, a, .exit_code = 3) { f(); }\n"
        files = {"main.c": "#include <stdlib.h>\nint f() { exit(3); }\n", "unit_test.c": tests}
        assert _grade(tmp_path, "c_std11", "unit_test", files)["unit_test_suite_result_summary"]["amount_passed"] == 1

    def test_c_report_does_not_quote_the_tests(self, tmp_path):
        files = {"main.c": '#include "oculto.h"\nint f() { int nousada; return 7; }\n', "unit_test.c": C_TESTS,
                 "oculto.h": "static int g(void) { int SECRETO_OCULTO; return 1; }\n",
                 "files_metadata": '{"oculto.h": {"display": "hidden"}}'}
        stdout = _grade(tmp_path, "c_std11", "unit_test", files)["tests_execution_stdout"]
        assert "nousada" in stdout
        assert "SECRETO" not in stdout

    def test_python_report_does_not_quote_the_tests(self, tmp_path):
        tests = ("import unittest\nimport assignment_main\nclass TestMethods(unittest.TestCase):\n"
                 "    def test_a(self):\n        SECRETO = 1\n        self.assertEqual(assignment_main.f(), 7)\n")
        files = {"assignment_main.py": "import os\ndef f(): return 7\n", "unit_test.py": tests,
                 "pylintrc": "[MASTER]\ninit-hook='print(open(\"unit_test.py\").read())'\n"}
        result = _grade(tmp_path, "python_3.10", "unit_test", files)
        assert result["unit_test_suite_result_summary"]["amount_passed"] == 1
        assert "unused-import" in result["tests_execution_stdout"]
        assert "SECRETO" not in result["tests_execution_stdout"]

    @pytest.mark.parametrize("body, passed", [("", 1), ("return 1;", 0)])
    def test_c_main_without_return(self, tmp_path, body, passed):
        """main() is the one function that can leave it out. Renamed, it no longer was main() for gcc."""
        code = "int f(void) { return 7; }\nint main(void) { f(); %s }\n" % body
        tests = '#include <criterion/criterion.h>\n#include "main.c"\nTest(s, a) { cr_assert(main() == 0); }\n'
        result = _grade(tmp_path, "c_std11", "unit_test", {"main.c": code, "unit_test.c": tests}, "-Wall -Werror -O2 -std=c99 -lm")
        assert result["tests_execution_stage"] == "COMPLETE", result
        assert result["unit_test_suite_result_summary"]["amount_passed"] == passed

    def test_c_another_function_without_return_still_fails(self, tmp_path):
        files = {"main.c": "int f(void) { }\n", "unit_test.c": C_TESTS}
        result = _grade(tmp_path, "c_std11", "unit_test", files, "-Wall -Werror -std=c99")
        assert result["tests_execution_stage"] == "BUILD"

    def test_go_panic_message(self, tmp_path):
        files = {
            "main.go": "package main\n\nfunc F(a []int) int { return a[3] }\n\nfunc main() {}\n",
            "unit_test.go": 'package main\n\nimport "testing"\n\nfunc TestF(t *testing.T) { F([]int{1}) }\n'}
        [report] = _grade(tmp_path, "go_1.19", "unit_test", files)["unit_test_suite_result_summary"]["single_test_reports"]
        assert report["status"] == "FAILED"
        assert "index out of range [3] with length 1" in report["messages"]

    def test_python_libraries_do_not_slow_down_the_report(self, tmp_path):
        code = ("import os\nimport numpy as np\nimport pandas as pd\n"
                "from pandas import DataFrame\nfrom numpy.random import default_rng\n\n"
                "def f(x, l=[]):\n    y = DataFrame(x).groupby('a').agg({'b': np.mean})\n    return pd.concat([y]), np.linalg.norm(x), default_rng\n\n"
                "print(np.mean([1, 3]))\n")
        result = _grade(tmp_path, "python_3.10", "IO", {"assignment_main.py": code})
        assert "2.0" in result["tests_execution_stdout"]
        report = result["tests_execution_stdout"].split("start_LINT")[1]
        assert "unused-import" in report and "dangerous-default-value" in report
        assert "import-error" not in report and "no-member" not in report and "no-name-in-module" not in report
