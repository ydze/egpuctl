// egpuctl - locks the eGPU's PCIe link speed before the NVIDIA driver loads.
//
// main() checks all arguments first (args.c, S3), then runs one command. Only help, version
// and install are written so far; the other commands say they aren't written yet.

#include <stdarg.h>
#include <stdio.h>

#include "args.h"
#include "exit_codes.h"
#include "texts.h"

// The help for one command, or the overview without one
static void print_help(FILE *out, const struct command_info *topic)
{
    fprintf(out, "%s\n", topic != nullptr ? topic->help : TXT_HELP);
}

// A failure as v4 shows it: a blank line, then "[X] text", on stderr. The output code of
// step 3 takes this over and adds the journal and JSON.
[[gnu::format(printf, 1, 2)]]
static void print_fail(const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    fputs("\n[X] ", stderr);
    vfprintf(stderr, format, ap);
    fputc('\n', stderr);
    va_end(ap);
}

// As in v4: the help, then what is wrong. An unknown command gets only the overview.
static void print_args_error(enum args_error error, const struct args *args)
{
    if (error == ARGS_UNKNOWN_COMMAND) {
        print_help(stderr, nullptr);
        return;
    }
    print_help(stderr, args->info);

    char shown[ARGS_SHOWN_SIZE];
    switch (error) {
    case ARGS_OK:
    case ARGS_UNKNOWN_COMMAND:
        break;
    case ARGS_BAD_GEN:
        print_fail(TXT_ARGS_GEN);
        break;
    case ARGS_BAD_CLOCKS:
        print_fail(TXT_ARGS_CLOCKS);
        break;
    case ARGS_BAD_GPU:
        print_fail(TXT_ARGS_GPU);
        break;
    case ARGS_UNEXPECTED:
        args_show(shown, args->bad_arg);
        print_fail(TXT_ARGS_UNEXPECTED, args->info->name, shown);
        break;
    case ARGS_REPEATED:
        args_show(shown, args->bad_arg);
        print_fail(TXT_ARGS_REPEATED, shown);
        break;
    }
}

int main(int argc, char *argv[])
{
    struct args args;
    const enum args_error error = args_parse(argc, argv, &args);
    if (error != ARGS_OK) {
        print_args_error(error, &args);
        return EXIT_FAILED;
    }

    switch (args.command) {
    case COMMAND_HELP:
        print_help(stdout, args.topic);
        return EXIT_DONE;

    case COMMAND_VERSION:
        if (args.json) {
            fprintf(stderr, TXT_NOT_WRITTEN_YET "\n", "version --json");
            return EXIT_FAILED;
        }
        printf(TXT_VERSION "\n", EGPUCTL_VERSION, EGPUCTL_INTERFACE_VERSION);
        return EXIT_DONE;

    case COMMAND_INSTALL:
        // It fails, so a script that still calls it notices.
        fprintf(stderr, "%s\n", TXT_INSTALL_GONE);
        return EXIT_FAILED;

    case COMMAND_RUN:
    case COMMAND_STATUS:
    case COMMAND_PREPARE:
    case COMMAND_UNDO:
        fprintf(stderr, TXT_NOT_WRITTEN_YET "\n", args.info->name);
        return EXIT_FAILED;
    }
    return EXIT_FAILED;   // not reached: the switch returns for every command
}
