import io
import json
import os
import subprocess
import tarfile
from unittest.mock import patch

import pytest

from c_runner import CRunner
from executor import process
from python_runner import PythonRunner

METADATA = json.dumps({"oculto.py": {"display": "hidden"}, "oculto.c": {"display": "hidden"},
                       "oculto.h": {"display": "hidden"}, "main.c": {"display": "read_write"}})


LIBRARIES = {"numpy.py", "pandas.py"}


class TestLinting:
    """The report quotes the code and the student sees it, so it can't be about what they can't see."""

    def lint(self, runner_class, tmp_path, files):
        for name, text in files.items():
            (tmp_path / name).write_text(text)
        runner = runner_class(str(tmp_path), "unit_test", io.StringIO(), subprocess.DEVNULL)
        seen = {}

        def popen(cmd, cwd, **_kwargs):
            seen.update(cmd=cmd, folder=sorted(os.listdir(cwd)))

        with patch("subprocess.Popen", popen), patch.object(runner_class, "exec_cmd"):
            runner.lint()
        return seen

    def test_c(self, tmp_path):
        seen = self.lint(CRunner, tmp_path, {
            "main.c": "", "tad.h": "", "oculto.c": "", "oculto.h": "", "unit_test.c": "", "files_metadata": METADATA})
        assert seen["cmd"][:2] == ["cppcheck", "--enable=all"]
        assert [arg for arg in seen["cmd"][1:] if not arg.startswith("--")] == ["main.c"]
        assert "--suppress=*:oculto.h" in seen["cmd"]
        assert "unit_test.c" not in seen["folder"]

    def test_python(self, tmp_path):
        seen = self.lint(PythonRunner, tmp_path, {
            "assignment_main.py": "", "otro.py": "", "oculto.py": "", "unit_test.py": "", "custom_IO_main.py": "",
            "unit_test_wrapper.py": "", "files_metadata": METADATA, "pylintrc": "", "setup.cfg": ""})
        assert seen["cmd"][0] == "pylint"
        assert seen["cmd"][-2:] == ["assignment_main.py", "otro.py"]
        # The hidden file is there because the others can import it, but pylint isn't asked about it.
        assert [f for f in seen["folder"] if f not in LIBRARIES] == ["assignment_main.py", "oculto.py", "otro.py"]

    def test_a_students_pylint_configuration_is_not_used(self, tmp_path):
        """It can run code, and that code could print the tests."""
        seen = self.lint(PythonRunner, tmp_path, {"assignment_main.py": "", "pylintrc": "", "pyproject.toml": ""})
        assert "--rcfile=/dev/null" in seen["cmd"]
        assert [f for f in seen["folder"] if f not in LIBRARIES] == ["assignment_main.py"]

    def test_the_big_libraries_are_replaced_with_empty_ones(self, tmp_path):
        """Reading pandas took longer than the time limit."""
        seen = self.lint(PythonRunner, tmp_path, {"assignment_main.py": "", "numpy.py": "x = 1"})
        assert LIBRARIES <= set(seen["folder"])
        assert seen["cmd"][-2:] == ["assignment_main.py", "numpy.py"]
        assert "--ignored-modules=numpy,pandas" in seen["cmd"]

    @pytest.mark.parametrize("metadata", [None, "no es json", "[]", "{}"])
    def test_without_metadata_nothing_is_hidden(self, tmp_path, metadata):
        files = {"assignment_main.py": "", "oculto.py": ""}
        if metadata is not None:
            files["files_metadata"] = metadata
        assert self.lint(PythonRunner, tmp_path, files)["cmd"][-2:] == ["assignment_main.py", "oculto.py"]

    def test_nothing_to_look_at(self, tmp_path):
        assert self.lint(CRunner, tmp_path, {"unit_test.c": ""}) == {}


class TestLintReportAndProgramOutput:
    """A long report must not take the place of the program's output in the result."""

    def grade(self, tmp_path, report, outputs):
        def run_cmd(self):
            for output in outputs:
                with open(os.path.join(self.path, "salida.txt"), "w") as f:
                    f.write(output)
                yield "IO TEST", self.start(["cat", "salida.txt"])

        def lint(self):
            self.stage = "LINT"
            self.log(report)
            self.logger.info("Static Analysis Ended")

        tar = tmp_path / "entrega.tar"
        tarfile.open(tar, "w").close()
        with patch.object(PythonRunner, "generate_files", lambda self: None), \
                patch.object(PythonRunner, "lint", lint), \
                patch.object(PythonRunner, "build", lambda self: None), \
                patch.object(PythonRunner, "run_cmd", run_cmd):
            return process("python_3.10", "IO", str(tar))

    def test_all_the_outputs_arrive_with_a_long_report(self, tmp_path):
        result = self.grade(tmp_path, "main.py:1:0: C0114 aviso\n" * 1000, ["10", "14"])
        assert result["all_student_only_outputs_from_iotests_runs"] == ["10", "14"]
        stdout = result["tests_execution_stdout"]
        assert len(stdout) == 9999
        assert stdout.index("end_RUN") < stdout.index("C0114")

    def test_a_short_report_is_shown_whole(self, tmp_path):
        result = self.grade(tmp_path, "C0114 aviso", ["10"])
        assert "C0114 aviso" in result["tests_execution_stdout"]
        assert "Static Analysis Ended" in result["tests_execution_stdout"]

    def test_long_outputs_arrive_whole_up_to_what_a_test_can_expect(self, tmp_path):
        result = self.grade(tmp_path, "", ["a" * 20_000, "b" * 20_000, "c" * 100_000])
        assert [len(o) for o in result["all_student_only_outputs_from_iotests_runs"]] == [20_000, 20_000, 65_536]
        assert len(result["tests_execution_stdout"]) == 9999

    def test_what_the_report_says_is_not_an_output(self, tmp_path):
        result = self.grade(tmp_path, "start_RUN\n99\nend_RUN", ["10"])
        assert result["all_student_only_outputs_from_iotests_runs"] == ["10"]
