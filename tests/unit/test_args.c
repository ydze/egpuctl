// test_args.c - unit tests for the command table and the argument grammar (args.c, S3).
//
// args_parse() is called directly, so the grammar of run, prepare and undo is tested without
// running any command.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "args.h"
#include "check.h"

// What args_parse() must report. Fields left out are zero, false or nullptr.
struct expect {
    enum args_error error;
    enum command command;
    const char *info;      // name in the row args.info points to; nullptr: none
    const char *topic;     // the same for args.topic
    const char *bad_arg;   // nullptr: none
    unsigned gen;
    enum clocks clocks;
    bool dry_run, json, force;
    const char *gpu;       // nullptr: ""
};

static bool same(const char *a, const char *b)
{
    return a == b || (a != nullptr && b != nullptr && strcmp(a, b) == 0);
}

static const char *name_of(const struct command_info *info)
{
    return info != nullptr ? info->name : nullptr;
}

static const char *or_null(const char *s)
{
    return s != nullptr ? s : "(null)";
}

static void check_parse(int line, const char *const words[], struct expect want)
{
    char *argv[32];
    int argc = 0;
    argv[argc++] = strdup("egpuctl");
    for (size_t i = 0; words[i] != nullptr; i++) {
        argv[argc++] = strdup(words[i]);
    }
    argv[argc] = nullptr;

    struct args got;
    memset(&got, 0xa5, sizeof got);   // garbage, so a field args_parse() forgets shows up
    const enum args_error error = args_parse(argc, argv, &got);

    bool ok = error == want.error && same(got.bad_arg, want.bad_arg);
    if (got.bad_arg != nullptr) {   // it must point into argv itself
        bool in_argv = false;
        for (int i = 0; i < argc; i++) {
            in_argv = in_argv || got.bad_arg == argv[i];
        }
        ok = ok && in_argv;
    }
    if (error == ARGS_OK) {
        ok = ok && got.command == want.command && same(name_of(got.info), want.info)
            && same(name_of(got.topic), want.topic) && got.gen == want.gen
            && got.clocks == want.clocks && got.dry_run == want.dry_run
            && got.json == want.json && got.force == want.force
            && memchr(got.gpu, '\0', sizeof got.gpu) != nullptr
            && strcmp(got.gpu, want.gpu != nullptr ? want.gpu : "") == 0;
    } else if (error != ARGS_UNKNOWN_COMMAND) {
        ok = ok && same(name_of(got.info), want.info) && got.json == want.json;
    } else {
        ok = ok && !got.json;
    }

    if (!check_that(ok, line, "args_parse")) {
        printf("  arguments:");
        for (int i = 1; i < argc; i++) {
            printf(" [%s]", argv[i]);
        }
        printf("\n  got:  error %d command %d info %s topic %s bad_arg %s gen %u clocks %d"
               " dry_run %d json %d force %d gpu [%.*s]\n",
               error, got.command, or_null(name_of(got.info)), or_null(name_of(got.topic)),
               or_null(got.bad_arg), got.gen, got.clocks, got.dry_run, got.json, got.force,
               (int)sizeof got.gpu, got.gpu);
        printf("  want: error %d command %d info %s topic %s bad_arg %s gen %u clocks %d"
               " dry_run %d json %d force %d gpu [%s]\n",
               want.error, want.command, or_null(want.info), or_null(want.topic),
               or_null(want.bad_arg), want.gen, want.clocks, want.dry_run, want.json,
               want.force, want.gpu != nullptr ? want.gpu : "");
    }
    for (int i = 0; i < argc; i++) {
        free(argv[i]);
    }
}

static void check_show(int line, const char *arg, const char *want)
{
    char buffer[ARGS_SHOWN_SIZE + 16];
    memset(buffer, 'Z', sizeof buffer);
    args_show(buffer, arg);
    bool ok = strcmp(buffer, want) == 0;
    for (size_t i = ARGS_SHOWN_SIZE; i < sizeof buffer; i++) {
        ok = ok && buffer[i] == 'Z';   // nothing written past ARGS_SHOWN_SIZE
    }
    if (!check_that(ok, line, "args_show")) {
        printf("  gave [%s], want [%s]\n", buffer, want);
    }
}

#define ARGV(...) ((const char *const[]){ __VA_ARGS__ __VA_OPT__(,) nullptr })
#define PARSE(words, ...) check_parse(__LINE__, words, (struct expect){ __VA_ARGS__ })
#define SHOW(arg, want) check_show(__LINE__, arg, want)

static char long_arg[100001];

int main(void)
{
    // The overview
    PARSE(ARGV(), .command = COMMAND_HELP);
    PARSE(ARGV("help"), .command = COMMAND_HELP, .info = "help");
    PARSE(ARGV("-h"), .command = COMMAND_HELP, .info = "help");
    PARSE(ARGV("--help"), .command = COMMAND_HELP, .info = "help");

    // help COMMAND
    PARSE(ARGV("help", "run"), .command = COMMAND_HELP, .info = "help", .topic = "run");
    PARSE(ARGV("help", "status"), .command = COMMAND_HELP, .info = "help", .topic = "status");
    PARSE(ARGV("help", "prepare"), .command = COMMAND_HELP, .info = "help", .topic = "prepare");
    PARSE(ARGV("help", "undo"), .command = COMMAND_HELP, .info = "help", .topic = "undo");
    PARSE(ARGV("help", "uninstall"), .command = COMMAND_HELP, .info = "help", .topic = "uninstall");
    PARSE(ARGV("help", "install"), .command = COMMAND_HELP, .info = "help", .topic = "install");
    PARSE(ARGV("help", "help"), .command = COMMAND_HELP, .info = "help", .topic = "help");
    PARSE(ARGV("help", "version"), .command = COMMAND_HELP, .info = "help", .topic = "version");
    PARSE(ARGV("-h", "run"), .command = COMMAND_HELP, .info = "help", .topic = "run");
    PARSE(ARGV("--help", "status"), .command = COMMAND_HELP, .info = "help", .topic = "status");

    // COMMAND --help, whatever else is there
    PARSE(ARGV("run", "--help"), .command = COMMAND_HELP, .info = "run", .topic = "run");
    PARSE(ARGV("run", "-h"), .command = COMMAND_HELP, .info = "run", .topic = "run");
    PARSE(ARGV("run", "4", "none", "--help"),
          .command = COMMAND_HELP, .info = "run", .topic = "run");
    PARSE(ARGV("run", "9", "bogus", "--json", "--json", "-h"),
          .command = COMMAND_HELP, .info = "run", .topic = "run");
    PARSE(ARGV("run", "--gpu", "--help"), .command = COMMAND_HELP, .info = "run", .topic = "run");
    PARSE(ARGV("status", "--help"), .command = COMMAND_HELP, .info = "status", .topic = "status");
    PARSE(ARGV("prepare", "-h"), .command = COMMAND_HELP, .info = "prepare", .topic = "prepare");
    PARSE(ARGV("uninstall", "--help"),
          .command = COMMAND_HELP, .info = "uninstall", .topic = "uninstall");
    PARSE(ARGV("install", "--help"),
          .command = COMMAND_HELP, .info = "install", .topic = "install");
    PARSE(ARGV("version", "-h"), .command = COMMAND_HELP, .info = "version", .topic = "version");
    PARSE(ARGV("help", "-h"), .command = COMMAND_HELP, .info = "help", .topic = "help");
    PARSE(ARGV("help", "run", "--help"), .command = COMMAND_HELP, .info = "help", .topic = "help");

    // help errors
    PARSE(ARGV("help", "frobnicate"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "frobnicate");
    PARSE(ARGV("help", ""), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "");
    PARSE(ARGV("help", "run", "status"),
          .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "status");
    PARSE(ARGV("help", "--json"), .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "--json");

    // Unknown commands
    PARSE(ARGV("frobnicate"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "frobnicate");
    PARSE(ARGV(""), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "");
    PARSE(ARGV("RUN", "4", "none"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "RUN");
    PARSE(ARGV("--json", "run", "4", "none"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "--json");
    PARSE(ARGV("-help"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "-help");
    PARSE(ARGV("--version"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "--version");
    PARSE(ARGV("run4"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "run4");

    // version
    PARSE(ARGV("version"), .command = COMMAND_VERSION, .info = "version");
    PARSE(ARGV("version", "--json"), .command = COMMAND_VERSION, .info = "version", .json = true);
    PARSE(ARGV("version", "--json", "--json"),
          .error = ARGS_REPEATED, .info = "version", .bad_arg = "--json", .json = true);
    PARSE(ARGV("version", "extra", "--json"),
          .error = ARGS_UNEXPECTED, .info = "version", .bad_arg = "extra", .json = true);
    PARSE(ARGV("version", "--dry-run"),
          .error = ARGS_UNEXPECTED, .info = "version", .bad_arg = "--dry-run");
    PARSE(ARGV("version", "1"), .error = ARGS_UNEXPECTED, .info = "version", .bad_arg = "1");

    // run: GEN and CLOCKS, checked as v4 does, GEN first
    PARSE(ARGV("run", "1", "low"),
          .command = COMMAND_RUN, .info = "run", .gen = 1, .clocks = CLOCKS_LOW);
    PARSE(ARGV("run", "2", "p0"),
          .command = COMMAND_RUN, .info = "run", .gen = 2, .clocks = CLOCKS_P0);
    PARSE(ARGV("run", "3", "none"),
          .command = COMMAND_RUN, .info = "run", .gen = 3, .clocks = CLOCKS_NONE);
    PARSE(ARGV("run", "4", "none"),
          .command = COMMAND_RUN, .info = "run", .gen = 4, .clocks = CLOCKS_NONE);
    PARSE(ARGV("run"), .error = ARGS_BAD_GEN, .info = "run");
    PARSE(ARGV("run", "4"), .error = ARGS_BAD_CLOCKS, .info = "run");
    PARSE(ARGV("run", "0", "none"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "0");
    PARSE(ARGV("run", "5", "none"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "5");
    PARSE(ARGV("run", "04", "none"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "04");
    PARSE(ARGV("run", "4 ", "none"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "4 ");
    PARSE(ARGV("run", "", "none"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "");
    PARSE(ARGV("run", "-4", "none"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "-4");
    PARSE(ARGV("run", "four", "none"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "four");
    PARSE(ARGV("run", "none", "4"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "none");
    PARSE(ARGV("run", "x", "y"), .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "x");
    PARSE(ARGV("run", "4", "NONE"), .error = ARGS_BAD_CLOCKS, .info = "run", .bad_arg = "NONE");
    PARSE(ARGV("run", "4", "P0"), .error = ARGS_BAD_CLOCKS, .info = "run", .bad_arg = "P0");
    PARSE(ARGV("run", "4", "lo"), .error = ARGS_BAD_CLOCKS, .info = "run", .bad_arg = "lo");
    PARSE(ARGV("run", "4", "lowx"), .error = ARGS_BAD_CLOCKS, .info = "run", .bad_arg = "lowx");
    PARSE(ARGV("run", "4", ""), .error = ARGS_BAD_CLOCKS, .info = "run", .bad_arg = "");
    PARSE(ARGV("run", "4", "none", "extra"),
          .error = ARGS_UNEXPECTED, .info = "run", .bad_arg = "extra");
    PARSE(ARGV("run", "4", "none", "4"), .error = ARGS_UNEXPECTED, .info = "run", .bad_arg = "4");

    // run: options, anywhere after the command, each at most once
    PARSE(ARGV("run", "4", "none", "--dry-run"),
          .command = COMMAND_RUN, .info = "run", .gen = 4, .dry_run = true);
    PARSE(ARGV("run", "4", "none", "--json"),
          .command = COMMAND_RUN, .info = "run", .gen = 4, .json = true);
    PARSE(ARGV("run", "4", "none", "--force"),
          .command = COMMAND_RUN, .info = "run", .gen = 4, .force = true);
    PARSE(ARGV("run", "4", "none", "--gpu", "0000:03:00.0"),
          .command = COMMAND_RUN, .info = "run", .gen = 4, .gpu = "0000:03:00.0");
    PARSE(ARGV("run", "4", "none", "--dry-run", "--json", "--gpu", "0000:03:00.0", "--force"),
          .command = COMMAND_RUN, .info = "run", .gen = 4, .dry_run = true, .json = true,
          .force = true, .gpu = "0000:03:00.0");
    PARSE(ARGV("run", "--json", "4", "--dry-run", "none"),
          .command = COMMAND_RUN, .info = "run", .gen = 4, .dry_run = true, .json = true);
    PARSE(ARGV("run", "--gpu", "abcd:ef:1f.7", "2", "p0"),
          .command = COMMAND_RUN, .info = "run", .gen = 2, .clocks = CLOCKS_P0,
          .gpu = "abcd:ef:1f.7");
    PARSE(ARGV("run", "4", "none", "--json", "--json"),
          .error = ARGS_REPEATED, .info = "run", .bad_arg = "--json", .json = true);
    PARSE(ARGV("run", "9", "none", "--json"),
          .error = ARGS_BAD_GEN, .info = "run", .bad_arg = "9", .json = true);
    PARSE(ARGV("run", "4", "none", "--gpu", "--json"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "--json", .json = true);
    PARSE(ARGV("run", "4", "none", "--gpu", "0000:03:00.0", "--gpu", "0000:03:00.0"),
          .error = ARGS_REPEATED, .info = "run", .bad_arg = "--gpu");
    PARSE(ARGV("run", "4", "none", "--gpu"), .error = ARGS_BAD_GPU, .info = "run");
    PARSE(ARGV("run", "4", "none", "--gpu", ""),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "");
    PARSE(ARGV("run", "4", "none", "--gpu", "0000:03:00"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "0000:03:00");
    PARSE(ARGV("run", "4", "none", "--gpu", "0000:03:00.8"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "0000:03:00.8");
    PARSE(ARGV("run", "4", "none", "--gpu", "0000:0A:00.0"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "0000:0A:00.0");
    PARSE(ARGV("run", "4", "none", "--gpu", "0000:03:00.0 "),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "0000:03:00.0 ");
    PARSE(ARGV("run", "4", "none", "--gpu", "00000:03:00.0"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "00000:03:00.0");
    PARSE(ARGV("run", "4", "none", "--gpu", "0000-03:00.0"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "0000-03:00.0");
    PARSE(ARGV("run", "4", "none", "--gpu", "03:00.0"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "03:00.0");
    PARSE(ARGV("run", "4", "none", "--gpu", "--force"),
          .error = ARGS_BAD_GPU, .info = "run", .bad_arg = "--force");
    PARSE(ARGV("run", "4", "none", "--gpu=0000:03:00.0"),
          .error = ARGS_UNEXPECTED, .info = "run", .bad_arg = "--gpu=0000:03:00.0");
    PARSE(ARGV("run", "4", "none", "--frobnicate"),
          .error = ARGS_UNEXPECTED, .info = "run", .bad_arg = "--frobnicate");
    PARSE(ARGV("run", "4", "none", "--"), .error = ARGS_UNEXPECTED, .info = "run", .bad_arg = "--");
    PARSE(ARGV("run", "4", "none", "--JSON"),
          .error = ARGS_UNEXPECTED, .info = "run", .bad_arg = "--JSON");
    PARSE(ARGV("run", "4", "none", "-j"), .error = ARGS_UNEXPECTED, .info = "run", .bad_arg = "-j");
    PARSE(ARGV("run", "--dry-run"), .error = ARGS_BAD_GEN, .info = "run");
    PARSE(ARGV("run", "4", "--json"), .error = ARGS_BAD_CLOCKS, .info = "run", .json = true);

    // status
    PARSE(ARGV("status"), .command = COMMAND_STATUS, .info = "status");
    PARSE(ARGV("status", "--json"), .command = COMMAND_STATUS, .info = "status", .json = true);
    PARSE(ARGV("status", "--gpu", "0000:03:00.0", "--json"),
          .command = COMMAND_STATUS, .info = "status", .json = true, .gpu = "0000:03:00.0");
    PARSE(ARGV("status", "--force"),
          .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--force");
    PARSE(ARGV("status", "--force", "--json"),
          .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--force", .json = true);
    PARSE(ARGV("status", "--dry-run"),
          .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--dry-run");
    PARSE(ARGV("status", "4"), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "4");
    PARSE(ARGV("status", "--gpu"), .error = ARGS_BAD_GPU, .info = "status");

    // prepare
    PARSE(ARGV("prepare"), .command = COMMAND_PREPARE, .info = "prepare");
    PARSE(ARGV("prepare", "--dry-run", "--json"),
          .command = COMMAND_PREPARE, .info = "prepare", .dry_run = true, .json = true);
    PARSE(ARGV("prepare", "--gpu", "0000:03:00.0"),
          .error = ARGS_UNEXPECTED, .info = "prepare", .bad_arg = "--gpu");
    PARSE(ARGV("prepare", "--force"),
          .error = ARGS_UNEXPECTED, .info = "prepare", .bad_arg = "--force");
    PARSE(ARGV("prepare", "--json", "--force"),
          .error = ARGS_UNEXPECTED, .info = "prepare", .bad_arg = "--force", .json = true);
    PARSE(ARGV("prepare", "now"), .error = ARGS_UNEXPECTED, .info = "prepare", .bad_arg = "now");

    // undo and uninstall
    PARSE(ARGV("undo"), .command = COMMAND_UNDO, .info = "undo");
    PARSE(ARGV("uninstall"), .command = COMMAND_UNDO, .info = "uninstall");
    PARSE(ARGV("undo", "--json"), .error = ARGS_UNEXPECTED, .info = "undo", .bad_arg = "--json");
    PARSE(ARGV("undo", "--dry-run"),
          .error = ARGS_UNEXPECTED, .info = "undo", .bad_arg = "--dry-run");
    PARSE(ARGV("uninstall", "now"),
          .error = ARGS_UNEXPECTED, .info = "uninstall", .bad_arg = "now");
    PARSE(ARGV("uninstall", "--json"),
          .error = ARGS_UNEXPECTED, .info = "uninstall", .bad_arg = "--json");

    // install
    PARSE(ARGV("install"), .command = COMMAND_INSTALL, .info = "install");
    PARSE(ARGV("install", "4"), .error = ARGS_UNEXPECTED, .info = "install", .bad_arg = "4");

    // CLOCKS as typed, and back
    CHECK(strcmp(args_clocks_name(CLOCKS_NONE), "none") == 0);
    CHECK(strcmp(args_clocks_name(CLOCKS_LOW), "low") == 0);
    CHECK(strcmp(args_clocks_name(CLOCKS_P0), "p0") == 0);
    for (int i = CLOCKS_NONE; i <= CLOCKS_P0; i++) {
        enum clocks parsed = CLOCKS_NONE;
        CHECK(args_parse_clocks(args_clocks_name((enum clocks)i), &parsed) && (int)parsed == i);
    }

    // argc 0: no argv[0] at all
    {
        char *argv[] = { nullptr };
        struct args got;
        CHECK(args_parse(0, argv, &got) == ARGS_OK && got.command == COMMAND_HELP
              && got.topic == nullptr);
    }

    // A very long argument
    memset(long_arg, 'a', sizeof long_arg - 1);
    PARSE(ARGV("status", long_arg),
          .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = long_arg);

    // args_show
    SHOW("", "");
    SHOW("abc", "abc");
    SHOW(" ~", " ~");
    SHOW("\x1b[31mred", "?[31mred");
    SHOW("\x7f", "?");
    SHOW("\xc3\xa4", "??");
    SHOW("\t\n\r", "???");
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",          // 39 characters: all shown
         "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",         // 40: all shown
         "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaab",        // 41: cut after 40
         "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa...");
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\x01",      // 40, the last a control code
         "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa?");
    SHOW(long_arg, "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa...");

    return check_summary();
}
