// egpuctl - locks the eGPU's PCIe link speed before the NVIDIA driver loads.
//
// main() empties the environment (S2), checks all arguments (args.c, S3), then runs one
// command.

#include <stdio.h>
#include <stdlib.h>

#include "args.h"
#include "blocks.h"
#include "clock.h"
#include "exit_codes.h"
#include "output.h"
#include "run.h"
#include "status.h"
#include "texts.h"

// The help for one command, or the overview without one. A write error is ignored, as in
// output.c.
static void print_help(FILE *out, const struct command_info *topic)
{
    (void)fprintf(out, "%s\n", topic != nullptr ? topic->help : TXT_HELP);
}

// Reports a command line that doesn't fit the grammar, and exits with 1.
[[noreturn]] static void fail_args(enum args_error error, const struct args *args)
{
    // An unknown command gets only the overview and leaves nothing in the journal, as in v4.
    if (error == ARGS_UNKNOWN_COMMAND || error == ARGS_OK) {
        print_help(stderr, nullptr);
        exit(EXIT_FAILED);
    }

    // Anything else is a failure like any other. On the terminal the command's help comes
    // first, as v4 printed its usage first.
    if (!args->json) {
        print_help(stderr, args->info);
    }
    char shown[ARGS_SHOWN_SIZE] = "";
    if (args->bad_arg != nullptr) {
        args_show(shown, args->bad_arg);
    }
    switch (error) {
    case ARGS_OK:
    case ARGS_UNKNOWN_COMMAND:
        break;   // handled above
    case ARGS_NO_ACTION:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_NO_ACTION, args->info->name, args->info->needs);
    case ARGS_TWO_ACTIONS:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_TWO_ACTIONS, args->info->name,
                    args->first_action, shown);
    case ARGS_BAD_PLAN:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_BAD_PLAN, args->info->plans);
    case ARGS_BAD_GEN:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_GEN);
    case ARGS_BAD_CLOCKS:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_CLOCKS);
    case ARGS_BAD_GPU:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_GPU);
    case ARGS_UNEXPECTED:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_UNEXPECTED, args->info->name, shown);
    case ARGS_REPEATED:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_REPEATED, shown);
    }
    exit(EXIT_FAILED);   // not reached
}

int main(int argc, char *argv[])
{
    // S2: egpuctl takes nothing from its environment. Its own code reads none, but its libraries
    // would: libpci's pci_alloc() reads XDG_CACHE_HOME, and glibc's syslog() reads TZ for the
    // time it writes. So the environment is emptied before anything else runs. The programs
    // egpuctl starts get a fixed one of their own (program.c).
    if (clearenv() != 0) {
        (void)fprintf(stderr, "%s\n", TXT_ENVIRONMENT_NOT_CLEARED);
        return EXIT_FAILED;
    }

    struct args args;
    const enum args_error error = args_parse(argc, argv, &args);
    output_init(args.json);
    if (error != ARGS_OK) {
        fail_args(error, &args);
    }

    switch (args.command) {
    case COMMAND_HELP:
        print_help(stdout, args.topic);
        return EXIT_DONE;

    case COMMAND_VERSION:
        if (args.json) {
            struct json *json = output_done_begin(TXT_VERSION, EGPUCTL_VERSION,
                                                  EGPUCTL_INTERFACE_VERSION);
            json_add_string(json, "version", EGPUCTL_VERSION);
            json_add_int(json, "interface", EGPUCTL_INTERFACE_VERSION);
            output_done_end();
        } else {
            (void)printf(TXT_VERSION "\n", EGPUCTL_VERSION, EGPUCTL_INTERFACE_VERSION);
        }
        return EXIT_DONE;

    case COMMAND_STATUS:
        status_command(&args);
        return EXIT_DONE;

    case COMMAND_LINK:   // --lock GEN or --unlock, or with --plan its dry run
        if (args.action == ACTION_UNLOCK) {
            unlock_command(&args);
        } else {
            run_command(&args);
        }
        return EXIT_DONE;

    case COMMAND_CLOCK:   // --lock CLOCKS or --unlock, or with --plan its plan
        clock_command(&args);
        return EXIT_DONE;

    case COMMAND_SYSTEM:
        if (args.action == ACTION_PREPARE) {
            blocks_prepare(&args);
        } else {
            blocks_restore(&args);
        }
        return EXIT_DONE;
    }
    return EXIT_FAILED;   // not reached: every command returns or exits above
}
