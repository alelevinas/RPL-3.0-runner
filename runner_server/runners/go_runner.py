import shutil
import sys
from os import listdir

from runner import Runner


class GoRunner(Runner):
    def __init__(self, path, test_type, stdout=sys.stdout, stderr=sys.stderr):
        print("GoRunner")
        super().__init__(path, test_type, stdout, stderr)

    def generate_files(self):
        shutil.copy("/go_Makefile", self.path + "/Makefile")
        print(listdir("/"))
        shutil.copy("/go.mod", self.path)
        shutil.copy("/go.sum", self.path)
        shutil.copy("/go_parser.py", self.path)

    def build_cmd(self):
        if self.test_type == "IO":
            return ("Building", self.start(["make", "-k", "build"]))
        self.build_student_files()
        return ("Building", self.start(["make", "-k", "build_unit_test"]))
