import io
import json
import os
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import limits


class RunnerError(Exception):
    def __init__(self, stage, message):
        super().__init__(message)
        self.stage = stage
        self.message = message

class TimeOutError(RunnerError):
    def __init__(self, stage, message):
        super().__init__(stage, message)

class GraderError(Exception):
    """The server couldn't do its part (a full disk, no processes left). It says nothing about the student's
    program, so it isn't a result: the worker tries again."""

# What the compilers print when it's the server that has a problem.
SERVER_PROBLEMS = [b"No space left on device", b"Resource temporarily unavailable"]
# With less than this, not even that message can be written.
MIN_FREE_DISK = 20 * limits.MB
# Never part of the static analysis: the tests, and the runner's own files.
NOT_THE_STUDENTS = {"unit_test", "unit_test_wrapper", "custom_IO_main"}

class Runner:
    """
    Base clase with the necessary steps to prepare, build and run an assignment
    either with unit tests or IO tests.
    """

    BUILD_TIMEOUT = 40
    RUN_TIMEOUT = 20
    # For all the steps together. gunicorn (Dockerfile) drops a submission at 60 seconds, without a result.
    TOTAL_TIMEOUT = 50
    CHECK_INTERVAL = 0.1
    MAX_OUTPUT = 1024 * 1024  # the result keeps less: see executor.py

    def __init__(self, path, test_type, stdout=sys.stdout, stderr=sys.stderr):
        """
        Receives a path where all the files are and the test_type (I/O or unit)
        """
        self.path = path
        self.test_type = test_type
        self.stage = "PREPARING"
        self.stdout = stdout
        self.stderr = stderr
        self.logger = get_logger(stdout)
        self.lint_report = ""
        self.deadline = time.monotonic() + self.TOTAL_TIMEOUT
        self.memory_limit = limits.program_memory_limit()
        limits.adopt_orphans()

    def process(self):
        """
        Only public function. Does all the work.
        - generate_files must be implemented by a custom runner extending this class.
        - Lint runs static analysis tools.
        - Build depends on the custom runner's generated Makefile and executes 'make -k build'
        - Run command just executes 'make -k run' and pipes the input files in case it IO tested
        """
        self.generate_files()
        self.lint_apart()
        self.build()
        return self.run()

    def lint_apart(self):
        """
        Runs lint() and keeps what it writes in lint_report, not in stdout. The result has room for a
        limited text, and a long report used to leave no room for the program's output, so correct
        solutions failed.
        """
        stdout = self.stdout
        self.stdout = io.StringIO()
        self.logger = get_logger(self.stdout)
        try:
            self.lint()
        except Exception as e:
            self.logger.warning(f"Static analysis failed: {e}")
        finally:
            self.lint_report = self.stdout.getvalue()
            self.stdout = stdout
            self.logger = get_logger(stdout)

    def lint(self):
        """
        Static analysis phase. Should be implemented by child classes.
        """
        pass

    def hidden_files(self):
        """Names of the files that the teacher hid from the students."""
        try:
            with open(os.path.join(self.path, "files_metadata"), encoding="utf-8") as f:
                return {name for name, options in json.load(f).items() if options.get("display") == "hidden"}
        except (OSError, ValueError, AttributeError):
            return set()  # older activities have no metadata

    @contextmanager
    def files_to_lint(self, *extensions):
        """
        A folder with a copy of the code, and the names in it that the student can see. The report quotes
        the code, so the tests aren't even there. The hidden files are, because the others can use them,
        but don't report on them. Only code is copied: pylint runs what a pylintrc tells it to.
        """
        with tempfile.TemporaryDirectory(prefix="lint.", ignore_cleanup_errors=True) as folder:
            names = []
            for file in sorted(Path(self.path).iterdir()):
                if file.suffix in extensions and file.stem not in NOT_THE_STUDENTS and file.is_file():
                    shutil.copy(file, folder)
                    names.append(file.name)
            hidden = self.hidden_files()
            yield folder, [name for name in names if name not in hidden]

    def remaining_time(self, timeout):
        """The step's own limit, or what's left for the whole submission when that's less."""
        return min(timeout, max(0, self.deadline - time.monotonic()))

    def exec_cmd(self, cmd, timeout):
        """
        Waits for a command and logs its output.
        Receives the command name (just for logging) and the actual subprocess.Popen instance, which
        has to be started with start_new_session=True so that all of its processes can be found.
        Everything between 'start_*' and 'end_*' is what the student will see as output.
        Raises TimeOutError or RunnerError if the command had to be stopped.
        """
        cmd_name, cmd_cmd = cmd
        self.logger.info(cmd_name)
        self.logger.info(f"start_{self.stage}")
        output, problem = self._wait_for(cmd_cmd, self.remaining_time(timeout))
        output = output.decode("utf-8", "replace").rstrip()
        if problem is None:
            self.log(output)
            self.logger.info(f"end_{self.stage}")
            return output

        self.log({"TIMEOUT": "TIMEOUT", "MEMORY": "MEMORY LIMIT", "PROCESSES": "PROCESS LIMIT"}[problem])
        if output:
            self.log(output)
        if problem == "TIMEOUT":
            raise TimeOutError(self.stage, f"Error en {cmd_name}. TIMEOUT")
        if problem == "PROCESSES":
            raise RunnerError(
                self.stage,
                f"Error en {cmd_name}. El programa creó demasiados procesos (el máximo es {limits.MAX_PROCESSES}).",
            )
        raise RunnerError(
            self.stage,
            f"Error en {cmd_name}. El programa usó demasiada memoria "
            f"(el máximo es {self.memory_limit // limits.MB} MB). Fijate si tiene una recursión infinita "
            "o un ciclo que no termina.",
        )

    def _limit_exceeded(self, process):
        """"PROCESSES", "MEMORY" or None."""
        processes, memory = limits.in_use(process.pid)
        if processes > limits.MAX_PROCESSES:
            return "PROCESSES"
        return "MEMORY" if memory > self.memory_limit else None

    def _wait_for(self, process, timeout):
        """
        Reads the output until the program closes it, and stops the program if it takes too long or
        uses too much memory or too many processes. Returns the output and None, "TIMEOUT", "MEMORY" or
        "PROCESSES".
        Only the start of the output is kept: a program that prints forever used to fill the memory of
        this server.
        """
        deadline = time.monotonic() + timeout
        output = bytearray()
        problem = None
        next_check = 0
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    now = time.monotonic()
                    if now >= deadline:
                        # Ended, but it left something running that keeps the output open.
                        problem = None if process.poll() is not None else "TIMEOUT"
                        break
                    if now >= next_check:
                        problem = self._limit_exceeded(process)
                        if problem:
                            break
                        next_check = now + self.CHECK_INTERVAL
                    if not selector.select(min(self.CHECK_INTERVAL, deadline - now)):
                        continue
                    data = os.read(process.stdout.fileno(), 65536)
                    if not data:
                        break
                    output += data[: self.MAX_OUTPUT - len(output)]
            # It can close its output and keep running.
            while problem is None and process.poll() is None:
                if time.monotonic() >= deadline:
                    problem = "TIMEOUT"
                else:
                    problem = self._limit_exceeded(process)
                    time.sleep(0.02)
        finally:
            # Also after a normal end: whatever it left running would slow down the next submission.
            limits.kill_started(process.pid)
            process.wait()
            process.stdout.close()
        return bytes(output), problem

    def start(self, cmd, stdin=subprocess.DEVNULL, limited=False):
        """Starts a command in the submission's folder, as exec_cmd needs it. `limited` is for the
        student's program; compilers can need more, so those are only watched."""
        return subprocess.Popen(
            cmd,
            cwd=self.path,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=self.stderr,
            start_new_session=True,
            preexec_fn=limits.limit_process if limited else None,
        )

    def raise_if_the_server_failed(self, output):
        """After a failed build: is it the code, or this server?"""
        try:
            output = output + os.pread(self.stderr.fileno(), 65536, 0)
        except (AttributeError, OSError, ValueError):
            pass  # not a file, in some tests
        if shutil.disk_usage(self.path).free < MIN_FREE_DISK:
            raise GraderError(f"{self.stage}: the disk is full")
        for problem in SERVER_PROBLEMS:
            if problem in output:
                raise GraderError(f"{self.stage}: {problem.decode()}")

    def build_student_files(self):
        """Compiles the student's files alone, so that their errors aren't mixed with the tests'."""
        process = self.start(["make", "-k", "build_pre_unit_test"])
        output, problem = self._wait_for(process, self.remaining_time(self.BUILD_TIMEOUT))
        self.log(output.decode("utf-8", "replace").rstrip())
        if problem == "TIMEOUT":
            raise TimeOutError(self.stage, "Error de compilación. TIMEOUT")
        if problem:
            raise RunnerError(self.stage, "Error de compilación. Se usó demasiada memoria o demasiados procesos")
        if process.returncode != 0:
            self.raise_if_the_server_failed(output)
            self.my_print(f"BUILD ERROR: error_code --> {process.returncode}")
            raise RunnerError(self.stage, f"Error de compilación. Codigo Error {process.returncode}")

    def build(self):
        """
        Build process.
        If build fails raises RunnerError.
        Heavily depends on the generated Makefile in the generate_files step.
        """
        self.stage = "BUILD"
        self.logger.info("Build Started")
        build_cmd = self.build_cmd()
        output = self.exec_cmd(build_cmd, self.BUILD_TIMEOUT)

        cmd_name, cmd_cmd = build_cmd
        if cmd_cmd.returncode != 0:
            self.raise_if_the_server_failed(output.encode())
            self.my_print(f"BUILD ERROR: error_code --> {cmd_cmd.returncode}")
            raise RunnerError(
                self.stage, f"Error en {cmd_name}. Codigo Error {cmd_cmd.returncode}"
            )

        self.logger.info("Build Ended")

    def run(self):
        """
        Run process.
        If returncode is not 0, raises RunnerError.
        Heavily depends on the generated Makefile in the generate_files step.
        """
        self.logger.info("Run Started")

        self.stage = "RUN"

        for cmd_name, cmd_cmd in self.run_cmd():
            self.exec_cmd((cmd_name, cmd_cmd), self.RUN_TIMEOUT)
            if cmd_cmd.returncode != 0:
                self.logger.info("RUN ERROR")
                raise RunnerError(
                    self.stage,
                    f"Error en {cmd_name}. Codigo Error {cmd_cmd.returncode}",
                )
        self.logger.info("RUN OK")

        self.logger.info("Run Ended")
        return 0

    def generate_files(self):
        """
        Step aimed to prepare the environment for the assignment to be successfuly run, this includes:
            - Adding a custom Makefile  <----- IMPORTANT ----->
            - Any extra files the activity needs
        """
        raise NotImplementedError()

    def build_cmd(self):
        return ("Building", self.start(["make", "-k", "build"]))

    def run_cmd(self):
        """
        Yields tuples with the structure (<process_name>, <subprocess.Popen instance>)
        If it's an IO test, there will probably be multiple test scenarios therefore many runs.
        They start one at a time, when asked for: started together, they shared the time and the memory,
        and the ones after an infinite loop were never stopped.
        """
        if self.test_type != "IO":
            yield "Running Unit Tests", self.start(["make", "-k", "run_unit_test"], limited=True)
            return

        # In number order: the API matches the outputs to its tests by position, and by name alone
        # IO_test_10 comes before IO_test_2.
        io_input_files = sorted(Path(self.path).glob("IO_test_*"), key=lambda path: (len(path.name), path.name))
        if not io_input_files:
            yield "SIN UNIT TEST", self.start(["make", "-k", "run"], limited=True)
        for input_file in io_input_files:
            with open(input_file, "rb") as f:
                process = self.start(["make", "-k", "run"], stdin=f, limited=True)
            yield f"IO TEST: {input_file.name}", process

    def my_print(self, m):
        print(m, file=self.stdout)

    def log_divider(self, message, fill, align, width):
        self.my_print(
            "{message:{fill}{align}{width}}".format(
                message=message, fill=fill, align=align, width=width,
            )
        )

    def log(self, output):
        '''
        Used to write results of the executions
        '''
        # self.log_divider(f"{self.stage} OUTPUT:", ":", '^', 150)
        self.my_print(output)
        # self.log_divider(f"END {self.stage} OUTPUT:", ":", '^', 150)


def get_logger(stdout):
    import logging

    logger = logging.getLogger("RPL-3.0")
    handler = logging.StreamHandler(stdout)
    formatter = logging.Formatter("%(asctime)s %(name)-12s %(levelname)-8s %(message)s")
    handler.setFormatter(formatter)
    # Need to overwrite handlers to dismiss previous runs stdout file descriptors
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)

    return logger
