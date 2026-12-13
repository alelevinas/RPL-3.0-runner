import json
import os
import unittest


def _restore_removed_unittest_aliases():
    """Python 3.12 removed TestCase's deprecated aliases (assertEquals, failUnless, ...).
    Hundreds of teachers' test suites still use them, so put them back before importing those tests."""
    aliases = {
        "assertEquals": "assertEqual", "failUnlessEqual": "assertEqual",
        "assertNotEquals": "assertNotEqual", "failIfEqual": "assertNotEqual",
        "assertAlmostEquals": "assertAlmostEqual", "failUnlessAlmostEqual": "assertAlmostEqual",
        "assertNotAlmostEquals": "assertNotAlmostEqual", "failIfAlmostEqual": "assertNotAlmostEqual",
        "assert_": "assertTrue", "failUnless": "assertTrue", "failIf": "assertFalse",
        "failUnlessRaises": "assertRaises", "assertRaisesRegexp": "assertRaisesRegex",
        "assertRegexpMatches": "assertRegex", "assertNotRegexpMatches": "assertNotRegex",
    }
    for old_name, new_name in aliases.items():
        if not hasattr(unittest.TestCase, old_name):
            setattr(unittest.TestCase, old_name, getattr(unittest.TestCase, new_name))

    if not hasattr(unittest.TestCase, "assertDictContainsSubset"):
        def assertDictContainsSubset(self, subset, dictionary, msg=None):
            missing = [k for k in subset if k not in dictionary]
            mismatched = [k for k in subset if k in dictionary and subset[k] != dictionary[k]]
            if missing or mismatched:
                detail = ", ".join([f"missing: {k!r}" for k in missing] +
                                   [f"{k!r}: expected {subset[k]!r}, got {dictionary[k]!r}" for k in mismatched])
                self.fail(self._formatMessage(msg, detail))
        unittest.TestCase.assertDictContainsSubset = assertDictContainsSubset


_restore_removed_unittest_aliases()

import unit_test  # noqa: E402  module implemented by the teacher with the activitie's unit tests


# We implement our own TestResult class so that we can then present UnitTest results however we want
# See available overridable methods here https://docs.python.org/3.4/library/unittest.html#unittest.TestResult

class RplTestResult(unittest.TestResult):

    def __init__(self, stream=None, descriptions=None, verbosity=None):
        super().__init__(stream, descriptions, verbosity)
        self.passed = []

    def addSuccess(self, test):
        self.passed.append(test)
        super().addSuccess(test)

    def stopTestRun(self):
        tests = [{"name": test._testMethodName, "status": "PASSED", "messages": None} for test in self.passed]

        tests.extend([{"name": test._testMethodName, "status": "FAILED", "messages": exception} for test, exception in
                      self.failures])

        tests.extend([{"name": test._testMethodName, "status": "ERROR", "messages": exception} for test, exception in
                      self.errors])

        tests.extend([{"name": test._testMethodName, "status": "SKIPPED", "messages": reason} for test, reason in
                      self.skipped])

        result = {
            "amount_passed": len(self.passed),
            "amount_failed": len(self.failures),
            "amount_errored": len(self.errors),
            'single_test_reports': tests
        }

        # print(json.dumps(result, indent=4))

        with open("unit_test_results_output.json", "w") as of:
            of.write(json.dumps(result, indent=4))

        super().stopTestRun()


if __name__ == '__main__':
    nullf = open(os.devnull, 'w')

    testToRun = unittest.TextTestRunner(stream=nullf, descriptions=True,
                                        verbosity=2, failfast=False, buffer=False,
                                        resultclass=RplTestResult)
    suite = unittest.TestLoader().loadTestsFromTestCase(unit_test.TestMethods)
    testToRun.run(suite)
