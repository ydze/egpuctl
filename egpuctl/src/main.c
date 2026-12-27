/**
 * @file main.c
 * @brief egpuctl's entry point: empties the environment, checks the arguments, runs one command.
 *
 * @details Holds main(), which empties the environment, parses and checks every argument, sets up
 * the output for the terminal or for JSON lines and then runs the one command asked for, and the
 * report of a command line that doesn't fit the grammar. It is needed as the one place where a call
 * of egpuctl becomes a command, so that nothing runs before the environment is empty (S2) and the
 * whole command line is known to be right (S3). It runs on every call of egpuctl, from a terminal
 * or the tray: as root, through sudo or pkexec, or as the user, for help and version.
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <stdlib.h>

#include "args.h"
#include "blocks.h"
#include "clock.h"
#include "exit_codes.h"
#include "lock.h"
#include "output.h"
#include "status.h"
#include "texts.h"

/**
 * @brief Prints the help for one command, or the overview when there is none.
 *
 * @details Writes the command's help text, or the overview, TXT_HELP, with a line break. A write
 * error is ignored, as everywhere in output.c (R2). It is needed for egpuctl help and egpuctl
 * COMMAND help, and to show the usage above the error for a command line that doesn't fit. It is
 * used on stdout when help is asked for, and on stderr for a bad command line.
 *
 * @param[in] out    Where to print: stdout or stderr.
 * @param[in] topic  The command to explain, or nullptr for the overview.
 */
static void print_help(FILE *out, const struct command_info *topic)
{
    (void)fprintf(out, "%s\n", topic != nullptr ? topic->help : TXT_HELP);
}

/**
 * @brief Reports a command line that doesn't fit the grammar, then exits with EXIT_FAILED.
 *
 * @details An unknown command gets only the overview, on stderr, and leaves nothing in the
 * journal, as it names no command whose run could be recorded. Any other error is a failure like
 * any other, reported through output_fail(): on the terminal after the command's help, so that the
 * way to use it is right above what was wrong, and with --json as a result line with the result
 * code bad-arguments. It is needed so that a bad command line stops egpuctl before it reads or
 * changes anything (S3), with a message that says what is wrong. It is used right after the
 * command line is parsed, when args_parse() has found an error.
 *
 * @param[in] error  What args_parse() found wrong.
 * @param[in] args   What args_parse() made of the command line: the command, and the argument at
 *                   fault.
 */
[[noreturn]] static void fail_args(enum args_error error, const struct args *args)
{
    // An unknown command gets only the overview, which lists the commands there are, and leaves
    // nothing in the journal.
    if (error == ARGS_UNKNOWN_COMMAND || error == ARGS_OK) {
        print_help(stderr, nullptr);
        exit(EXIT_FAILED);
    }

    // Anything else is a failure like any other. On the terminal the command's help comes
    // first, so that the failure's reason is the last line.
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
        // Handled above.
        break;
    case ARGS_NO_ACTION:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_NO_ACTION, args->info->name, args->info->needs);
    case ARGS_TWO_ACTIONS:
        output_fail(RESULT_BAD_ARGUMENTS, TXT_ARGS_TWO_ACTIONS, args->info->name, args->first_action, shown);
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
    // Not reached: output_fail() exits.
    exit(EXIT_FAILED);
}

/**
 * @brief Runs egpuctl: empties the environment, checks the arguments, then runs one command.
 *
 * @details Empties the environment before anything else, parses every argument, sets up the
 * output for the terminal or for JSON lines, and runs the command asked for: help, version,
 * status, link, clock or system. A command that fails doesn't return here: it exits through
 * output_fail() with EXIT_FAILED. It is needed as the program's one way in, so that nothing runs
 * before the environment is empty (S2) and the whole command line is known to be right (S3). It
 * runs on every call of egpuctl.
 *
 * @param[in] argc  Number of arguments, the program's name included.
 * @param[in] argv  The arguments, the program's name first.
 *
 * @retval EXIT_DONE    The command did its job.
 * @retval EXIT_FAILED  The environment couldn't be emptied.
 */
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
            struct json *json = output_done_begin(TXT_VERSION, EGPUCTL_VERSION, EGPUCTL_INTERFACE_VERSION);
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

    // --lock GEN or --unlock, or with --plan what either would do.
    case COMMAND_LINK:
        if (args.action == ACTION_UNLOCK) {
            unlock_command(&args);
        } else {
            lock_command(&args);
        }
        return EXIT_DONE;

    // --lock CLOCKS or --unlock, or with --plan what either would do.
    case COMMAND_CLOCK:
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
    // Not reached: every command returns or exits above.
    return EXIT_FAILED;
}
