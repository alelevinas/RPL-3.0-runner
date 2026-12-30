import pytest
import subprocess
from unittest.mock import patch
from c_runner import CRunner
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
