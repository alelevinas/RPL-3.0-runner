import pytest
import os
import subprocess
import tarfile
from unittest.mock import patch
from c_runner import CRunner
from executor import process
from python_runner import PythonRunner

class TestLinting:
    @patch("runner.Runner.exec_cmd")
    @patch("subprocess.Popen")
    def test_c_runner_lint_calls_cppcheck(self, mock_popen, mock_exec_cmd):
        
        runner = CRunner("/tmp/test", "unit_test")
        runner.lint()
        
        # Verify cppcheck was called
        args, kwargs = mock_popen.call_args
        assert "cppcheck" in args[0]
        assert "--enable=all" in args[0]

    @patch("runner.Runner.exec_cmd")
    @patch("subprocess.Popen")
    @patch("pathlib.Path.glob")
    def test_python_runner_lint_calls_pylint(self, mock_glob, mock_popen, mock_exec_cmd):
        # Setup mocks
        mock_glob.return_value = ["file1.py"]
        
        runner = PythonRunner("/tmp/test", "unit_test")
        runner.lint()
        
        # Verify pylint was called
        args, kwargs = mock_popen.call_args
        assert "pylint" in args[0]
        assert "--enable=E,W,R" in args[0]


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
