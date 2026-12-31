import shutil
import subprocess
import sys
from pathlib import Path

from runner import Runner

# pylint reads the libraries that the code imports, and these are huge: with little CPU
# it takes more than the 10 seconds it has. It gets an empty module in their place, and doesn't report on them.
BIG_LIBRARIES = ("numpy", "pandas")

class PythonRunner(Runner):
    def __init__(self, path, test_type, stdout=sys.stdout, stderr=sys.stderr):
        super().__init__(path, test_type, stdout, stderr)

    def generate_files(self):
        shutil.copy("/python_Makefile", self.path + "/Makefile")
        if self.test_type != "IO":
            shutil.copy(
                "/usr/unit_test_wrapper.py", self.path + "/unit_test_wrapper.py"
            )
        else:
            shutil.copy(
                "/usr/custom_IO_main.py", self.path + "/custom_IO_main.py"
            )

    def lint(self):
        self.stage = "LINT"
        self.logger.info("Static Analysis Started (pylint)")
        with self.files_to_lint(".py") as (folder, names):
            if not names:
                return
            for library in BIG_LIBRARIES:
                module = Path(folder, f"{library}.py")
                if not module.exists():  # a student's file can have that name
                    module.write_text("def __getattr__(name): ...\n")
            cmd = ["pylint", "--rcfile=/dev/null", f"--ignored-modules={','.join(BIG_LIBRARIES)}",
                   "--disable=all", "--enable=E,W,R", "--exit-zero"] + names
            self.exec_cmd(("pylint", subprocess.Popen(
                cmd,
                cwd=folder,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )), timeout=10)
        self.logger.info("Static Analysis Ended")

    def build_cmd(self):
        """
        We are using (pyinstaller)[https://pyinstaller.readthedocs.io/en/stable/usage.html] 
        to generate a binary file and then executing it in the 
        """
        if self.test_type == "IO":
            build_command = "build_io"
        else:
            build_command = "build_unit_test"

        return ("Building", self.start(["make", "-k", build_command]))
