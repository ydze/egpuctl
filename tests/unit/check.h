// check.h - what egpuctl's unit tests share: CHECK() counts a check and reports a failed one
// with its line; check_summary() prints the counts and gives main() its exit code.

#ifndef EGPUCTL_TESTS_CHECK_H
#define EGPUCTL_TESTS_CHECK_H

#include <stdio.h>
#include <stdlib.h>

static int check_count;
static int check_failures;

// Counts one check and returns OK, so a test can print details when it failed.
[[maybe_unused]] static bool check_that(bool ok, int line, const char *what)
{
    check_count++;
    if (!ok) {
        check_failures++;
        printf("FAIL line %d: %s\n", line, what);
    }
    return ok;
}

#define CHECK(condition) check_that((condition), __LINE__, #condition)

[[maybe_unused]] static int check_summary(void)
{
    printf("%d checks, %d failed\n", check_count, check_failures);
    return check_failures == 0 ? EXIT_SUCCESS : EXIT_FAILURE;
}

#endif
