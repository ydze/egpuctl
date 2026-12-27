/**
 * @file output_driver.c
 * @brief Prints each kind of message through output.c, for the check output.
 *
 * @details Prints every kind of message once, and a few awkward ones: two lines, quotes and a
 * backslash, a control code and UTF-8, and one too long for output.c's buffer. Then it ends the way
 * its second argument says: done, done with data, failed, or done and then more messages and a
 * failure, which must all go to the journal only. With hook, the failure has a hook
 * (output_on_fail()), which gives a warning of its own before it; unhooked sets one and takes it
 * away again; hook-late sets one, then ends as late does, so the hook must not run. It is needed
 * so that the check can compare what output.c prints on the terminal, as JSON lines and in the
 * journal with the messages as docs/helper/output.md has them, byte for byte. It runs only
 * from check_output.py, on a fake system whose journal the check reads, as CTest's test output.
 *
 * @par Usage
 * @verbatim
 *   output_driver text|json done|data|fail|late|hook|unhooked|hook-late
 * @endverbatim
 * Exits with 0 after done or data, with 1 after a failure, as output_fail() exits, and with 2 on a
 * wrong number of arguments.
 *
 * @see output.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <string.h>

#include "output.h"

/** @brief A message longer than output.c's buffer, all 'x'. */
static char too_long[3000];

/**
 * @brief The failure's hook: a warning that says what it was called with.
 *
 * @details Prints a warning with the failure's result code and text. It is needed to show that
 * the hook runs once, before the failure, and that a message it gives goes through the same
 * buffer as every other, leaving the failure's text as it was. It runs when the driver fails
 * after hook, and must not run after unhooked or hook-late.
 *
 * @param[in] code  The failure's result code.
 * @param[in] text  The failure's text.
 */
static void hook(enum result_code code, const char *text)
{
    output_warn("the hook: %s, %s", result_name(code), text);
}

/**
 * @brief Prints every kind of message, then ends as asked.
 *
 * @details Sets up the output for the terminal or for JSON lines, prints the messages, and ends
 * with output_done(), output_done_begin(), or output_fail(), which exits. It is needed as the
 * driver's program. It runs once per case of the check output.
 *
 * @param[in] argc  Number of arguments, the program's name included.
 * @param[in] argv  "text" or "json", then how to end.
 *
 * @retval 0  It ended with done or data.
 * @retval 2  A wrong number of arguments.
 */
int main(int argc, char *argv[])
{
    if (argc != 3) {
        return 2;
    }
    output_init(strcmp(argv[1], "json") == 0);

    output_step(0, 5, "Checks");
    output_info("GPU %s (functions: %s)", "0000:03:00.0", "0000:03:00.0 0000:03:00.1");
    output_warn("USB4 low-power states (CLx) are still enabled; '%s' + reboot turns them off", "sudo egpuctl prepare");
    output_step(3, 5, "Locking the GPU link to %s", "16GT/s (Gen4)");
    output_info("two lines:\n    the second with \"quotes\" and a \\ backslash");
    output_warn("a control code \x01 and UTF-8 \xc3\xa4");
    memset(too_long, 'x', sizeof too_long - 1);
    output_info("%s", too_long);

    if (strcmp(argv[2], "done") == 0) {
        output_done("Setup finished: Gen%d lock, clocks=%s", 4, "none");
        return 0;
    }
    if (strcmp(argv[2], "data") == 0) {
        struct json *json = output_done_begin("with %s", "data");
        json_add_int(json, "number", 7);
        json_add_bool(json, "flag", true);
        output_done_end();
        return 0;
    }
    if (strcmp(argv[2], "hook") == 0 || strcmp(argv[2], "hook-late") == 0) {
        output_on_fail(hook);
    }
    if (strcmp(argv[2], "unhooked") == 0) {
        output_on_fail(hook);
        output_on_fail(nullptr);
    }
    if (strcmp(argv[2], "late") == 0 || strcmp(argv[2], "hook-late") == 0) {
        output_done("Setup finished: Gen%d lock, clocks=%s", 4, "none");
        output_step(2, 5, "a step after the result");
        output_info("an info after the result");
        output_warn("a warning after the result");
        output_fail(RESULT_LOCK_NOT_TAKEN, "a failure after the result");
    }
    output_fail(RESULT_GEN_TOO_HIGH, "Gen%d is above what this link supports", 4);
}
