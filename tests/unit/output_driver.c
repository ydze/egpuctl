// output_driver.c - prints each kind of message through output.c, for check_output.py.
//
//   output_driver text|json done|data|fail|late
//
// Prints every kind of message once, a few awkward ones, then ends the chosen way: done, done
// with data, failed, or done and then more messages and a failure, which must all go to the
// journal only.

#include <stdio.h>
#include <string.h>

#include "output.h"

static char too_long[3000];

int main(int argc, char *argv[])
{
    if (argc != 3) {
        return 2;
    }
    output_init(strcmp(argv[1], "json") == 0);

    output_step(0, 5, "Checks");
    output_info("GPU %s (functions: %s)", "0000:03:00.0", "0000:03:00.0 0000:03:00.1");
    output_warn("USB4 low-power states (CLx) are still enabled; '%s' + reboot turns them off",
                "sudo egpuctl prepare");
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
    if (strcmp(argv[2], "late") == 0) {
        output_done("Setup finished: Gen%d lock, clocks=%s", 4, "none");
        output_step(2, 5, "a step after the result");
        output_info("an info after the result");
        output_warn("a warning after the result");
        output_fail(RESULT_LOCK_NOT_TAKEN, "a failure after the result");
    }
    output_fail(RESULT_GEN_TOO_HIGH, "Gen%d is above what this link supports", 4);
}
