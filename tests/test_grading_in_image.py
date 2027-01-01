"""Submissions graded with the image's own makefiles and libraries. Only inside the runner's image."""

import io
import os
import tarfile

import pytest

pytestmark = pytest.mark.skipif(not os.path.isfile("/leftovers.py"), reason="only inside the runner's image")

C, GO, RUST = "c_std11", "go_1.19", "rust_1.88.0"
CRITERION = "#include <criterion/criterion.h>\nint f(int);\n"


@pytest.fixture
def grade(tmp_path):
    from executor import process

    def grade(lang, files, mode="unit_test", cflags=""):
        path = tmp_path / "s.tar"
        with tarfile.open(path, "w") as tar:
            for name, text in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(text.encode())
                tar.addfile(info, io.BytesIO(text.encode()))
        grade.path = path
        result = process(lang, mode, str(path), cflags)
        tests = (result["unit_test_suite_result_summary"] or {}).get("single_test_reports", [])
        return result, {test["name"]: test for test in tests}

    return grade


FORK = """#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>
int f(int x) {
    int status;
    pid_t child = fork();
    if (child == 0) HOW(0);
    waitpid(child, &status, 0);
    return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? x * x : -1;
}
"""


@pytest.mark.parametrize("how", ["exit", "_exit"])
def test_c_a_child_process_can_end_with_exit_0(grade, how):
    result, tests = grade(C, {"main.c": FORK.replace("HOW", how),
                              "unit_test.c": CRITERION + "Test(a, uno) { cr_assert(f(2) == 4); }\n"})
    assert tests["uno"]["status"] == "PASSED", result


def test_c_exit_0_in_the_test_itself_still_fails(grade):
    _, tests = grade(C, {"main.c": "#include <stdlib.h>\nint f(int x) { exit(0); }\n",
                         "unit_test.c": CRITERION + "Test(a, uno) { cr_assert(f(2) == 4); }\n"})
    assert tests["uno"]["status"] == "FAILED"
    assert "exit(0)" in tests["uno"]["messages"]


def test_c_skipped_tests(grade):
    _, tests = grade(C, {"main.c": "int f(int x) { return x * x; }\n", "unit_test.c": CRITERION + (
        "Test(a, uno) { cr_assert(f(2) == 4); }\nTest(a, dos, .disabled = true) {}\n"
        'Test(a, tres) { cr_skip("no"); }\n')})
    assert tests["uno"]["status"] == "PASSED"
    assert {tests["dos"]["status"], tests["tres"]["status"]} == {"SKIPPED"}


def test_c_linker_flags_are_only_for_their_own_submission(grade):
    files = {"IO_test_0.txt": "1", "main.c": '#include <math.h>\n#include <stdio.h>\nint main() { double x; '
                                             'scanf("%lf", &x); printf("%.2f", sin(x)); return 0; }\n'}
    status = [grade(C, files, "IO", flags)[0]["tests_execution_result_status"] for flags in ("", "-lm", "")]
    assert status == ["ERROR", "OK", "ERROR"]


def test_go_half_an_accented_letter_in_a_message(grade):
    _, tests = grade(GO, {"main.go": "package main\n\nfunc main() {}\n", "unit_test.go": (
        'package main\n\nimport "testing"\n\n'
        'func TestUno(t *testing.T) { t.Errorf("dio %s", "ñandu"[:1]) }\n')})
    assert tests["TestUno"]["status"] == "FAILED"
    assert "dio" in tests["TestUno"]["messages"]
    tests["TestUno"]["messages"].encode("utf-8")


RUST_TEST = "use student_package::*;\n#[test]\nfn uno() { assert_eq!(f(2), 4); }\n#[test]\nfn dos() { assert_eq!(f(3), 9); }\n"


@pytest.mark.parametrize("code, uno, dos", [
    ("x * x", "PASSED", "PASSED"),
    ("x + 2", "PASSED", "FAILED"),
    ("std::process::exit(0)", "FAILED", "FAILED"),
    ("if x == 3 { std::process::exit(3) } x * x", "PASSED", "FAILED"),
])
def test_rust_a_test_that_does_not_reach_its_end_fails(grade, code, uno, dos):
    _, tests = grade(RUST, {"src/lib.rs": f"pub fn f(x: i32) -> i32 {{ {code} }}\n", "tests/unit_test.rs": RUST_TEST})
    assert (tests["uno"]["status"], tests["dos"]["status"]) == (uno, dos)


def test_rust_a_test_can_print_a_lot_and_leave_something_running(grade):
    _, tests = grade(RUST, {"src/lib.rs": "pub fn f() {}\n", "tests/unit_test.rs": (
        '#[test]\nfn uno() { let s = "&".repeat(1 << 20); for _ in 0..120 { println!("{}", s); } }\n'
        '#[test]\nfn dos() { std::process::Command::new("sleep").arg("30").spawn().unwrap(); }\n')})
    assert (tests["uno"]["status"], tests["dos"]["status"]) == ("PASSED", "PASSED")


def test_the_uploaded_file_is_deleted(grade):
    result, _ = grade("python_3.10", {"main.py": "", "assignment_main.py": "", "IO_test_0.txt": ""}, "IO")
    assert result["tests_execution_result_status"] == "OK"
    assert not os.path.exists(grade.path)
