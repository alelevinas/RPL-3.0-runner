import shutil
import sys

from runner import Runner

class RustRunner(Runner):
    def __init__(self, path, test_type, stdout=sys.stdout, stderr=sys.stderr):
        print("RustRunner")
        super().__init__(path, test_type, stdout, stderr)

    def generate_files(self):
        print("Generating files for RustRunner")
        shutil.copy("/rust_Makefile", self.path + "/Makefile")
        shutil.copy("/rust_parser.py", self.path)
        shutil.copy("/nextest.toml", self.path)
        shutil.copy("/home/runner/.aux_config_cargo/Cargo.toml", self.path)
        shutil.copy("/home/runner/.aux_config_cargo/Cargo.lock", self.path)


    def build_cmd(self):
        if self.test_type == "IO":
            return ("Building", self.start(["make", "-k", "build_io"]))
        self.build_student_files()
        return ("Building", self.start(["make", "-k", "build_unit_test"]))
