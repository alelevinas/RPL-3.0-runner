import shutil
import subprocess
import sys

from runner import Runner


class CRunner(Runner):
    def __init__(self, path, test_type, stdout=sys.stdout, stderr=sys.stderr):
        super().__init__(path, test_type, stdout, stderr)

    def generate_files(self):
        shutil.copy("/c_Makefile", self.path + "/Makefile")

    def lint(self):
        self.stage = "LINT"
        self.logger.info("Static Analysis Started (cppcheck)")
        with self.files_to_lint(".c", ".h") as (folder, names):
            sources = [name for name in names if name.endswith(".c")]
            if not sources:
                return
            cmd = ["cppcheck", "--enable=all", "--suppress=missingIncludeSystem", "--suppress=unmatchedSuppression"]
            # It also reports on what the sources #include.
            cmd += [f"--suppress=*:{name}" for name in sorted(self.hidden_files())]
            self.exec_cmd(("cppcheck", subprocess.Popen(
                cmd + sources,
                cwd=folder,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )), timeout=10)
        self.logger.info("Static Analysis Ended")

    def build_cmd(self):
        if self.test_type == "IO":
            return ("Building", self.start(["make", "-k", "build"]))
        self.build_student_files()
        return ("Building", self.start(["make", "-k", "build_unit_test"]))
