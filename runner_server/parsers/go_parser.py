import re
import sys
import json

# The API keeps the first 10,000 characters of a message; a test can print millions.
MAX_MESSAGE_LENGTH = 100_000
STATUSES = {"PASS": "PASSED", "FAIL": "FAILED", "SKIP": "SKIPPED"}
UNFINISHED_MESSAGE = (
    "El programa se cortó antes de terminar este test. Suele pasar por una recursión infinita, "
    "por usar demasiada memoria o por llamar a os.Exit."
)
NOT_STARTED_MESSAGE = "El programa se cortó antes de empezar los tests."
NO_TESTS_MESSAGE = "No se corrió ningún test."


def parse(file):
    tests = []
    by_name = {}

    message = ""
    ended = False
    for line in file:
        if line.strip() in ("FAIL", "PASS"):
            ended = True
            continue
        new_test = re.findall(r"=== RUN\s*(.*)", line)
        result = re.search(r"--- (PASS|FAIL|SKIP): (\S+)", line)
        if new_test:
            by_name[new_test[0]] = {"name": new_test[0]}
            tests.append(by_name[new_test[0]])
        elif result and result[2] in by_name:
            # By name, not "the last one": with t.Run the results come after several tests started.
            test = by_name[result[2]]
            test["status"] = STATUSES[result[1]]
            test["messages"] = None
            if result[1] == "FAIL":
                test["messages"] = message
                message = ""
        elif len(message) < MAX_MESSAGE_LENGTH:
            message += line[:MAX_MESSAGE_LENGTH]

    for test in tests:
        if "status" not in test:
            # Go prints no result for a test when the whole program dies in it.
            test["status"] = "ERROR"
            test["messages"] = f"{UNFINISHED_MESSAGE}\n{message}".strip()
            message = ""

    if tests and message and not ended:
        # A panic: Go prints the test's result first, and then what happened.
        failed = [test for test in tests if test["status"] == "FAILED"]
        if failed:
            failed[-1]["messages"] = f"{failed[-1]['messages'] or ''}{message}".strip()

    if not tests:
        # Without this, "no test failed" counted as passed.
        reason = NO_TESTS_MESSAGE if ended else NOT_STARTED_MESSAGE
        tests.append({"name": "Inicio del programa", "status": "ERROR", "messages": f"{reason}\n{message}".strip()})

    def amount(status):
        return sum(test["status"] == status for test in tests)

    return {
        "single_test_reports": tests,
        "amount_passed": amount("PASSED"),
        "amount_failed": amount("FAILED"),
        "amount_errored": amount("ERROR")
    }

def main():
    sys.stdin.reconfigure(errors="replace")  # a test can print anything
    result = parse(sys.stdin)
    with open("unit_test_results_output.json", "w") as of:
        of.write(json.dumps(result, indent=4))

if __name__ == "__main__":
    main()
