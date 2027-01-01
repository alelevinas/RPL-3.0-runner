/* Linked into the C unit tests in place of exit() and its variants (see --wrap in c_Makefile): a test
 * has to reach its end, so exit(0) in the middle of one is a failed assertion, which the student sees next
 * to the test's name. With another code, the test fails unless it asks for that code (.exit_code).
 * Only in the test's own process: one created with fork() ends with exit(0) when everything is fine. */
#include <criterion/criterion.h>
#include <unistd.h>

static pid_t test_process;

/* Criterion starts the program again for each test. */
__attribute__((constructor)) static void remember_process(void) { test_process = getpid(); }

static void guard(int status) {
    if (status == 0 && getpid() == test_process) cr_assert_fail("El programa llamó a exit(0) en medio del test, así que el test no terminó.");
}

void __real_exit(int status);
void __real__exit(int status);
void __real__Exit(int status);
void __real_quick_exit(int status);

void __wrap_exit(int status) { guard(status); __real_exit(status); }
void __wrap__exit(int status) { guard(status); __real__exit(status); }
void __wrap__Exit(int status) { guard(status); __real__Exit(status); }
void __wrap_quick_exit(int status) { guard(status); __real_quick_exit(status); }
