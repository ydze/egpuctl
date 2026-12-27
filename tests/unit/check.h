/**
 * @file check.h
 * @brief What egpuctl's unit tests share: CHECK() counts a check and reports one that failed.
 *
 * @details CHECK() counts each check and prints a failed one with its line and its condition;
 * check_summary() prints the counts and gives main() its exit code. It is needed so that every
 * unit test counts and reports alike: CTest's log shows each test's count, so a test that stops
 * making some of its checks shows too, and a failure names its line. It is included by every unit
 * test in C, the test_*.c files, which run on their own as CTest's tests args, egpu, files, grub,
 * host, json, kmsg, nvidia, pcie, record and sysfs.
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_TESTS_CHECK_H
#define EGPUCTL_TESTS_CHECK_H

#include <stdio.h>
#include <stdlib.h>

/** @brief How many checks have been made. */
static int check_count;

/** @brief How many of them failed. */
static int check_failures;

/**
 * @brief Counts one check, and reports it with its line if it failed.
 *
 * @details Counts the check, and if @p ok is false also the failure, which it prints on stdout as
 * "FAIL line N: WHAT". It returns @p ok, so that a test can print more about a check that failed,
 * such as what it got and what it wanted. It is used by CHECK() for each check, and by a test's
 * own helpers that check something for a line of their caller.
 *
 * @param[in] ok    Whether the check passed.
 * @param[in] line  The test's line that made the check.
 * @param[in] what  What was checked, as a failure names it: CHECK()'s condition, or a helper's own
 *                  words, such as "args_parse".
 *
 * @return @p ok.
 */
[[maybe_unused]] static bool check_that(bool ok, int line, const char *what)
{
    check_count++;
    if (!ok) {
        check_failures++;
        printf("FAIL line %d: %s\n", line, what);
    }
    return ok;
}

/** @brief Checks @p condition through check_that(), which names it and its line if it fails. */
#define CHECK(condition) check_that((condition), __LINE__, #condition)

/**
 * @brief Prints how many checks were made and how many failed, and gives the test's exit code.
 *
 * @details Prints "N checks, M failed" on stdout, which CTest's log keeps. It is needed so that
 * every unit test ends the same way, and fails as CTest sees it as soon as one check has. It is
 * used as the last statement of each unit test's main(), as "return check_summary();".
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
[[maybe_unused]] static int check_summary(void)
{
    printf("%d checks, %d failed\n", check_count, check_failures);
    return check_failures == 0 ? EXIT_SUCCESS : EXIT_FAILURE;
}

#endif
