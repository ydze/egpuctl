/**
 * @file test_args.c
 * @brief Unit test of args.c: the command table and the grammar of the command line, every
 * command, action and option, and every error.
 *
 * @details Calls args_parse() with command lines and checks what it reports: the command, its
 * action and options, or the error, the argument at fault and what asked for the first of two
 * actions. It covers help in every form, unknown commands with the old command names among them,
 * version, link's and clock's --lock, --unlock and --plan, status, system, options before and after
 * the action, each at most once, GEN, CLOCKS and ADDRESS wrong in many ways, an argv without even
 * the program's name and a very long argument; then the names of CLOCKS both ways, and
 * args_show(), which makes a text safe to show in a message. It is needed because the grammar keeps
 * a command line egpuctl doesn't know from reaching any action, which runs as root (S3);
 * args_parse() is called directly, so the grammar is tested without running any command. It runs as
 * CTest's test args; the check cli runs egpuctl with command lines it refuses and checks its
 * messages, and the fuzz target fuzz_args feeds args_parse() any command line.
 *
 * @see args.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "args.h"
#include "check.h"

/**
 * @brief What args_parse() must report for a command line.
 *
 * @details A field a case leaves out is zero, false or nullptr, as in any compound literal.
 */
struct expect {
    /** The error, or ARGS_OK. */
    enum args_error error;
    /** The command, without an error. */
    enum command command;
    /** The name in the row args.info points to; nullptr for none. */
    const char *info;
    /** The name in the row args.topic points to; nullptr for none. */
    const char *topic;
    /** The argument at fault; nullptr for none. */
    const char *bad_arg;
    /** After ARGS_TWO_ACTIONS: what asked for the first action, such as --lock or --plan. */
    const char *first_action;
    /** The action, without an error. */
    enum action action;
    /** Whether --plan was given. */
    bool plan;
    /** For link: the GEN after --lock or --plan lock. */
    unsigned gen;
    /** For clock: the CLOCKS after --lock or --plan lock. */
    enum clocks clocks;
    /** Whether --json was given; after an error too. */
    bool json;
    /** Whether --force was given. */
    bool force;
    /** The ADDRESS after --gpu; nullptr for "". */
    const char *gpu;
};

/**
 * @brief Tells whether two texts are the same, or both nullptr.
 *
 * @details It is needed to compare the names and arguments args_parse() reports, any of which may
 * be nullptr. It is used by check_parse().
 *
 * @param[in] a  One text, or nullptr.
 * @param[in] b  The other, or nullptr.
 *
 * @retval true   They are the same.
 * @retval false  They aren't.
 */
static bool same(const char *a, const char *b)
{
    return a == b || (a != nullptr && b != nullptr && strcmp(a, b) == 0);
}

/**
 * @brief Returns the name of a row of the command table, or nullptr for none.
 *
 * @details It is needed to compare args.info and args.topic with the names a case expects. It is
 * used by check_parse().
 *
 * @param[in] info  The row, or nullptr.
 *
 * @return Its name, or nullptr.
 */
static const char *name_of(const struct command_info *info)
{
    return info != nullptr ? info->name : nullptr;
}

/**
 * @brief Returns @p s, or "(null)" for nullptr.
 *
 * @details It is needed to print a text that may be nullptr. It is used by check_parse() when a
 * case fails.
 *
 * @param[in] s  The text, or nullptr.
 *
 * @return @p s, or "(null)".
 */
static const char *or_null(const char *s)
{
    return s != nullptr ? s : "(null)";
}

/**
 * @brief Checks that args_parse() of egpuctl followed by @p words reports @p want.
 *
 * @details Copies the words into an argv of their own, so that bad_arg can be checked to point into
 * it, and fills the result with garbage first, so that a field args_parse() forgets shows. Without
 * an error every field but first_action must match; after one, the argument at fault, the command's
 * row, --json and, after ARGS_TWO_ACTIONS, what asked for the first action; an unknown command has
 * no row, and its --json isn't seen. A failure prints the arguments, what it got and what it
 * wanted, first_action aside. It is needed so that each case is one line of the test. It is used
 * through PARSE().
 *
 * @param[in] line   The test's line, which a failure names.
 * @param[in] words  The arguments after egpuctl, ending with nullptr.
 * @param[in] want   What args_parse() must report.
 */
static void check_parse(int line, const char *const words[], struct expect want)
{
    char *argv[32];
    int argc = 0;
    argv[argc++] = strdup("egpuctl");
    for (size_t i = 0; words[i] != nullptr; i++) {
        // Room for the nullptr too
        if ((size_t)argc + 1 >= sizeof argv / sizeof argv[0]) {
            printf("line %d: too many arguments for check_parse()\n", line);
            exit(EXIT_FAILURE);
        }
        argv[argc++] = strdup(words[i]);
    }
    argv[argc] = nullptr;

    struct args got;
    // Garbage, so a field args_parse() forgets shows up
    memset(&got, 0xa5, sizeof got);
    const enum args_error error = args_parse(argc, argv, &got);

    bool ok = error == want.error && same(got.bad_arg, want.bad_arg);
    // It must point into argv itself
    if (got.bad_arg != nullptr) {
        bool in_argv = false;
        for (int i = 0; i < argc; i++) {
            in_argv = in_argv || got.bad_arg == argv[i];
        }
        ok = ok && in_argv;
    }
    if (error == ARGS_OK) {
        ok = ok && got.command == want.command && same(name_of(got.info), want.info) && same(name_of(got.topic), want.topic) && got.action == want.action && got.plan == want.plan && got.gen == want.gen && got.clocks == want.clocks && got.json == want.json && got.force == want.force && memchr(got.gpu, '\0', sizeof got.gpu) != nullptr && strcmp(got.gpu, want.gpu != nullptr ? want.gpu : "") == 0;
    } else if (error != ARGS_UNKNOWN_COMMAND) {
        ok = ok && same(name_of(got.info), want.info) && got.json == want.json;
        if (error == ARGS_TWO_ACTIONS) {
            ok = ok && same(got.first_action, want.first_action);
        }
    } else {
        ok = ok && !got.json;
    }

    if (!check_that(ok, line, "args_parse")) {
        printf("  arguments:");
        for (int i = 1; i < argc; i++) {
            printf(" [%s]", argv[i]);
        }
        printf("\n  got:  error %d command %d info %s topic %s bad_arg %s action %d plan %d gen %u clocks %d json %d force %d gpu [%.*s]\n", error, got.command, or_null(name_of(got.info)), or_null(name_of(got.topic)), or_null(got.bad_arg), got.action, got.plan, got.gen, got.clocks, got.json, got.force, (int)sizeof got.gpu, got.gpu);
        printf("  want: error %d command %d info %s topic %s bad_arg %s action %d plan %d gen %u clocks %d json %d force %d gpu [%s]\n", want.error, want.command, or_null(want.info), or_null(want.topic), or_null(want.bad_arg), want.action, want.plan, want.gen, want.clocks, want.json, want.force, want.gpu != nullptr ? want.gpu : "");
    }
    for (int i = 0; i < argc; i++) {
        free(argv[i]);
    }
}

/**
 * @brief Checks that args_show() shows @p arg as @p want, and writes nothing past
 * ARGS_SHOWN_SIZE.
 *
 * @details Fills the buffer, larger than ARGS_SHOWN_SIZE, with 'Z' first, so that a byte written
 * past the end shows. A failure prints what it gave. It is needed so that each case is one line
 * of the test. It is used through SHOW().
 *
 * @param[in] line  The test's line, which a failure names.
 * @param[in] arg   The argument to show.
 * @param[in] want  What args_show() must give.
 */
static void check_show(int line, const char *arg, const char *want)
{
    char buffer[ARGS_SHOWN_SIZE + 16];
    memset(buffer, 'Z', sizeof buffer);
    args_show(buffer, arg);
    bool ok = strcmp(buffer, want) == 0;
    // Nothing written past ARGS_SHOWN_SIZE
    for (size_t i = ARGS_SHOWN_SIZE; i < sizeof buffer; i++) {
        ok = ok && buffer[i] == 'Z';
    }
    if (!check_that(ok, line, "args_show")) {
        printf("  gave [%s], want [%s]\n", buffer, want);
    }
}

/** @brief The words of a command line after egpuctl, as an array that ends with nullptr. */
#define ARGV(...) ((const char *const[]){ __VA_ARGS__ __VA_OPT__(,) nullptr })

/**
 * @brief Checks a command line with check_parse(): @p words, then the fields of struct expect
 * that the case sets, by name.
 */
#define PARSE(words, ...) check_parse(__LINE__, words, (struct expect){ __VA_ARGS__ })

/** @brief Checks an argument shown with check_show(). */
#define SHOW(arg, want) check_show(__LINE__, arg, want)

/**
 * @name The actions
 * The fields of struct expect that each action sets, for a case of PARSE().
 */
/** @{ */
#define LOCK .command = COMMAND_LINK, .info = "link", .action = ACTION_LOCK
#define LINK_UNLOCK .command = COMMAND_LINK, .info = "link", .action = ACTION_UNLOCK
#define CLOCK_LOCK .command = COMMAND_CLOCK, .info = "clock", .action = ACTION_LOCK
#define CLOCK_UNLOCK .command = COMMAND_CLOCK, .info = "clock", .action = ACTION_UNLOCK
#define PREPARE .command = COMMAND_SYSTEM, .info = "system", .action = ACTION_PREPARE
#define RESTORE .command = COMMAND_SYSTEM, .info = "system", .action = ACTION_RESTORE
/** @} */

/** @brief An argument of 100000 characters, longer than any args_parse() expects. */
static char long_arg[100001];

/**
 * @brief Runs the test: every command line, the names of CLOCKS, and args_show().
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test args.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    // The overview
    PARSE(ARGV(), .command = COMMAND_HELP);
    PARSE(ARGV("help"), .command = COMMAND_HELP, .info = "help");
    PARSE(ARGV("-h"), .command = COMMAND_HELP, .info = "help");
    PARSE(ARGV("--help"), .command = COMMAND_HELP, .info = "help");

    // COMMAND help, -h or --help, whatever else is there
    PARSE(ARGV("link", "help"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("link", "-h"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("link", "--help"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("link", "--lock", "4", "help"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("link", "--lock", "9", "--bogus", "--json", "--json", "help"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("link", "--lock", "help"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("link", "--gpu", "--help"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("link", "--plan", "help"), .command = COMMAND_HELP, .info = "link", .topic = "link");
    PARSE(ARGV("clock", "help"), .command = COMMAND_HELP, .info = "clock", .topic = "clock");
    PARSE(ARGV("clock", "--lock", "-h"), .command = COMMAND_HELP, .info = "clock", .topic = "clock");
    PARSE(ARGV("clock", "--lock", "p0", "--force", "--help"), .command = COMMAND_HELP, .info = "clock", .topic = "clock");
    PARSE(ARGV("status", "help"), .command = COMMAND_HELP, .info = "status", .topic = "status");
    PARSE(ARGV("status", "--json", "-h"), .command = COMMAND_HELP, .info = "status", .topic = "status");
    PARSE(ARGV("system", "help"), .command = COMMAND_HELP, .info = "system", .topic = "system");
    PARSE(ARGV("system", "--prepare", "--restore", "-h"), .command = COMMAND_HELP, .info = "system", .topic = "system");
    PARSE(ARGV("system", "--plan", "--help"), .command = COMMAND_HELP, .info = "system", .topic = "system");
    PARSE(ARGV("version", "help"), .command = COMMAND_HELP, .info = "version", .topic = "version");
    PARSE(ARGV("help", "help"), .command = COMMAND_HELP, .info = "help", .topic = "help");
    PARSE(ARGV("help", "-h"), .command = COMMAND_HELP, .info = "help", .topic = "help");
    PARSE(ARGV("--help", "help"), .command = COMMAND_HELP, .info = "help", .topic = "help");
    PARSE(ARGV("-h", "--help"), .command = COMMAND_HELP, .info = "help", .topic = "help");
    PARSE(ARGV("help", "link", "help"), .command = COMMAND_HELP, .info = "help", .topic = "help");

    // help takes nothing else: a command's help is COMMAND help
    PARSE(ARGV("help", "link"), .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "link");
    PARSE(ARGV("-h", "status"), .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "status");
    PARSE(ARGV("help", "frobnicate"), .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "frobnicate");
    PARSE(ARGV("help", ""), .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "");
    PARSE(ARGV("help", "--json"), .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "--json");
    PARSE(ARGV("help", "--plan", "lock"), .error = ARGS_UNEXPECTED, .info = "help", .bad_arg = "--plan");

    // Unknown commands, the old command names among them
    PARSE(ARGV("frobnicate"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "frobnicate");
    PARSE(ARGV(""), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "");
    PARSE(ARGV("LINK", "--lock", "4"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "LINK");
    PARSE(ARGV("--json", "link", "--lock", "4"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "--json");
    PARSE(ARGV("--lock", "4"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "--lock");
    PARSE(ARGV("-help"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "-help");
    PARSE(ARGV("--version"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "--version");
    PARSE(ARGV("link4"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "link4");
    PARSE(ARGV("run", "4", "none"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "run");
    PARSE(ARGV("prepare"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "prepare");
    PARSE(ARGV("undo"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "undo");
    PARSE(ARGV("uninstall"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "uninstall");
    PARSE(ARGV("install"), .error = ARGS_UNKNOWN_COMMAND, .bad_arg = "install");

    // version
    PARSE(ARGV("version"), .command = COMMAND_VERSION, .info = "version");
    PARSE(ARGV("version", "--json"), .command = COMMAND_VERSION, .info = "version", .json = true);
    PARSE(ARGV("version", "--json", "--json"), .error = ARGS_REPEATED, .info = "version", .bad_arg = "--json", .json = true);
    PARSE(ARGV("version", "extra", "--json"), .error = ARGS_UNEXPECTED, .info = "version", .bad_arg = "extra", .json = true);
    PARSE(ARGV("version", "--plan", "lock"), .error = ARGS_UNEXPECTED, .info = "version", .bad_arg = "--plan");
    PARSE(ARGV("version", "1"), .error = ARGS_UNEXPECTED, .info = "version", .bad_arg = "1");

    // link --lock GEN: GEN is one digit, 1 to 4
    PARSE(ARGV("link", "--lock", "1"), LOCK, .gen = 1);
    PARSE(ARGV("link", "--lock", "2"), LOCK, .gen = 2);
    PARSE(ARGV("link", "--lock", "3"), LOCK, .gen = 3);
    PARSE(ARGV("link", "--lock", "4"), LOCK, .gen = 4);
    PARSE(ARGV("link", "--lock"), .error = ARGS_BAD_GEN, .info = "link");
    PARSE(ARGV("link", "--lock", "0"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "0");
    PARSE(ARGV("link", "--lock", "5"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "5");
    PARSE(ARGV("link", "--lock", "04"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "04");
    PARSE(ARGV("link", "--lock", "4 "), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "4 ");
    PARSE(ARGV("link", "--lock", ""), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "");
    PARSE(ARGV("link", "--lock", "-4"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "-4");
    PARSE(ARGV("link", "--lock", "four"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "four");
    PARSE(ARGV("link", "--lock", "none"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "none");
    PARSE(ARGV("link", "--lock", "--json"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "--json", .json = true);
    PARSE(ARGV("link", "--lock", "--force", "4"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "--force");

    // link: exactly one action
    PARSE(ARGV("link"), .error = ARGS_NO_ACTION, .info = "link");
    PARSE(ARGV("link", "--json"), .error = ARGS_NO_ACTION, .info = "link", .json = true);
    PARSE(ARGV("link", "--gpu", "0000:03:00.0", "--force"), .error = ARGS_NO_ACTION, .info = "link");
    PARSE(ARGV("link", "4", "--lock"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "4");
    PARSE(ARGV("link", "4", "none"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "4");
    PARSE(ARGV("link", "lock", "4"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "lock");
    PARSE(ARGV("link", "--lock", "4", "extra"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "extra");
    PARSE(ARGV("link", "--lock", "4", "4"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "4");
    PARSE(ARGV("link", "--lock", "4", "none"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "none");
    PARSE(ARGV("link", "--lock", "4", "--lock", "4"), .error = ARGS_REPEATED, .info = "link", .bad_arg = "--lock");
    PARSE(ARGV("link", "--lock", "4", "--lock"), .error = ARGS_REPEATED, .info = "link", .bad_arg = "--lock");
    PARSE(ARGV("link", "--lock=4"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--lock=4");
    PARSE(ARGV("link", "--LOCK", "4"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--LOCK");
    PARSE(ARGV("link", "--prepare"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--prepare");
    PARSE(ARGV("link", "--restore", "--lock", "4"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--restore");
    PARSE(ARGV("link", "--lock", "4", "--dry-run"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--dry-run");

    // link --plan lock GEN
    PARSE(ARGV("link", "--plan", "lock", "4"), LOCK, .plan = true, .gen = 4);
    PARSE(ARGV("link", "--json", "--plan", "lock", "1", "--force"), LOCK, .plan = true, .gen = 1, .json = true, .force = true);
    PARSE(ARGV("link", "--plan"), .error = ARGS_BAD_PLAN, .info = "link");
    PARSE(ARGV("link", "--plan", "prepare"), .error = ARGS_BAD_PLAN, .info = "link", .bad_arg = "prepare");
    PARSE(ARGV("link", "--plan", "--lock", "4"), .error = ARGS_BAD_PLAN, .info = "link", .bad_arg = "--lock");
    PARSE(ARGV("link", "--plan", "4"), .error = ARGS_BAD_PLAN, .info = "link", .bad_arg = "4");
    PARSE(ARGV("link", "--plan", "Lock", "4"), .error = ARGS_BAD_PLAN, .info = "link", .bad_arg = "Lock");
    PARSE(ARGV("link", "--plan", "--json"), .error = ARGS_BAD_PLAN, .info = "link", .bad_arg = "--json", .json = true);
    PARSE(ARGV("link", "--plan", "lock"), .error = ARGS_BAD_GEN, .info = "link");
    PARSE(ARGV("link", "--plan", "lock", "5"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "5");
    PARSE(ARGV("link", "--plan", "lock", "4", "--lock", "4"), .error = ARGS_TWO_ACTIONS, .info = "link", .bad_arg = "--lock", .first_action = "--plan");
    PARSE(ARGV("link", "--lock", "4", "--plan", "lock", "4"), .error = ARGS_TWO_ACTIONS, .info = "link", .bad_arg = "--plan", .first_action = "--lock");
    PARSE(ARGV("link", "--lock", "4", "--plan"), .error = ARGS_TWO_ACTIONS, .info = "link", .bad_arg = "--plan", .first_action = "--lock");
    PARSE(ARGV("link", "--plan", "lock", "4", "--plan", "lock", "4"), .error = ARGS_REPEATED, .info = "link", .bad_arg = "--plan");

    // link --unlock and --plan unlock: the unlock takes no argument of its own, only options
    PARSE(ARGV("link", "--unlock"), LINK_UNLOCK);
    PARSE(ARGV("link", "--plan", "unlock"), LINK_UNLOCK, .plan = true);
    PARSE(ARGV("link", "--force", "--unlock", "--gpu", "0000:03:00.0", "--json"), LINK_UNLOCK, .json = true, .force = true, .gpu = "0000:03:00.0");
    PARSE(ARGV("link", "--json", "--plan", "unlock", "--force"), LINK_UNLOCK, .plan = true, .json = true, .force = true);
    PARSE(ARGV("link", "--unlock", "4"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "4");
    PARSE(ARGV("link", "--unlock", "none"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "none");
    PARSE(ARGV("link", "--plan", "unlock", "4"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "4");
    PARSE(ARGV("link", "unlock"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "unlock");
    PARSE(ARGV("link", "--UNLOCK"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--UNLOCK");
    PARSE(ARGV("link", "--unlock", "--unlock"), .error = ARGS_REPEATED, .info = "link", .bad_arg = "--unlock");
    PARSE(ARGV("link", "--lock", "4", "--unlock"), .error = ARGS_TWO_ACTIONS, .info = "link", .bad_arg = "--unlock", .first_action = "--lock");
    PARSE(ARGV("link", "--unlock", "--lock", "4"), .error = ARGS_TWO_ACTIONS, .info = "link", .bad_arg = "--lock", .first_action = "--unlock");
    PARSE(ARGV("link", "--unlock", "--plan", "unlock"), .error = ARGS_TWO_ACTIONS, .info = "link", .bad_arg = "--plan", .first_action = "--unlock");
    PARSE(ARGV("link", "--plan", "unlock", "--unlock"), .error = ARGS_TWO_ACTIONS, .info = "link", .bad_arg = "--unlock", .first_action = "--plan");
    PARSE(ARGV("link", "--plan", "lock", "4", "--plan", "unlock"), .error = ARGS_REPEATED, .info = "link", .bad_arg = "--plan");
    PARSE(ARGV("link", "--plan", "--unlock"), .error = ARGS_BAD_PLAN, .info = "link", .bad_arg = "--unlock");
    PARSE(ARGV("link", "--plan", "Unlock"), .error = ARGS_BAD_PLAN, .info = "link", .bad_arg = "Unlock");
    PARSE(ARGV("link", "--lock", "--unlock"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "--unlock");
    PARSE(ARGV("link", "--unlock", "--gpu"), .error = ARGS_BAD_GPU, .info = "link");
    PARSE(ARGV("link", "--unlock", "--dry-run"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--dry-run");

    // link: options, anywhere after the command, each at most once
    PARSE(ARGV("link", "--lock", "4", "--json"), LOCK, .gen = 4, .json = true);
    PARSE(ARGV("link", "--lock", "4", "--force"), LOCK, .gen = 4, .force = true);
    PARSE(ARGV("link", "--lock", "4", "--gpu", "0000:03:00.0"), LOCK, .gen = 4, .gpu = "0000:03:00.0");
    PARSE(ARGV("link", "--gpu", "abcd:ef:1f.7", "--force", "--json", "--lock", "2"), LOCK, .gen = 2, .json = true, .force = true, .gpu = "abcd:ef:1f.7");
    PARSE(ARGV("link", "--lock", "4", "--json", "--json"), .error = ARGS_REPEATED, .info = "link", .bad_arg = "--json", .json = true);
    PARSE(ARGV("link", "--lock", "9", "--json"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "9", .json = true);
    PARSE(ARGV("link", "--lock", "4", "--gpu", "--json"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "--json", .json = true);
    PARSE(ARGV("link", "--lock", "4", "--gpu", "0000:03:00.0", "--gpu", "0000:03:00.0"), .error = ARGS_REPEATED, .info = "link", .bad_arg = "--gpu");
    PARSE(ARGV("link", "--lock", "4", "--gpu"), .error = ARGS_BAD_GPU, .info = "link");
    PARSE(ARGV("link", "--lock", "4", "--gpu", ""), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "0000:03:00"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "0000:03:00");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "0000:03:00.8"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "0000:03:00.8");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "0000:0A:00.0"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "0000:0A:00.0");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "0000:03:00.0 "), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "0000:03:00.0 ");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "00000:03:00.0"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "00000:03:00.0");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "0000-03:00.0"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "0000-03:00.0");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "03:00.0"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "03:00.0");
    PARSE(ARGV("link", "--lock", "4", "--gpu", "--force"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "--force");
    PARSE(ARGV("link", "--gpu", "--lock", "4"), .error = ARGS_BAD_GPU, .info = "link", .bad_arg = "--lock");
    PARSE(ARGV("link", "--lock", "4", "--gpu=0000:03:00.0"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--gpu=0000:03:00.0");
    PARSE(ARGV("link", "--lock", "4", "--frobnicate"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--frobnicate");
    PARSE(ARGV("link", "--lock", "4", "--"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--");
    PARSE(ARGV("link", "--lock", "4", "--JSON"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "--JSON");
    PARSE(ARGV("link", "--lock", "4", "-j"), .error = ARGS_UNEXPECTED, .info = "link", .bad_arg = "-j");

    // clock --lock CLOCKS and --unlock: CLOCKS is low or none, and no other word
    PARSE(ARGV("clock", "--lock", "low"), CLOCK_LOCK, .clocks = CLOCKS_LOW);
    PARSE(ARGV("clock", "--lock", "none"), CLOCK_LOCK, .clocks = CLOCKS_NONE);
    PARSE(ARGV("clock", "--unlock"), CLOCK_UNLOCK);
    PARSE(ARGV("clock", "--lock"), .error = ARGS_BAD_CLOCKS, .info = "clock");
    PARSE(ARGV("clock", "--lock", "p0"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "p0");
    PARSE(ARGV("clock", "--lock", "LOW"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "LOW");
    PARSE(ARGV("clock", "--lock", "low "), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "low ");
    PARSE(ARGV("clock", "--lock", "lo"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "lo");
    PARSE(ARGV("clock", "--lock", "lowest"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "lowest");
    PARSE(ARGV("clock", "--lock", ""), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "");
    PARSE(ARGV("clock", "--lock", "4"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "4");
    PARSE(ARGV("clock", "--lock", "--json"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "--json", .json = true);
    PARSE(ARGV("clock", "--lock", "--unlock"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "--unlock");

    // clock: exactly one action
    PARSE(ARGV("clock"), .error = ARGS_NO_ACTION, .info = "clock");
    PARSE(ARGV("clock", "--json", "--gpu", "0000:03:00.0"), .error = ARGS_NO_ACTION, .info = "clock", .json = true);
    PARSE(ARGV("clock", "low"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "low");
    PARSE(ARGV("clock", "lock", "low"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "lock");
    PARSE(ARGV("clock", "--unlock", "none"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "none");
    PARSE(ARGV("clock", "--lock", "low", "none"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "none");
    PARSE(ARGV("clock", "--lock", "low", "--unlock"), .error = ARGS_TWO_ACTIONS, .info = "clock", .bad_arg = "--unlock", .first_action = "--lock");
    PARSE(ARGV("clock", "--unlock", "--lock", "low"), .error = ARGS_TWO_ACTIONS, .info = "clock", .bad_arg = "--lock", .first_action = "--unlock");
    PARSE(ARGV("clock", "--unlock", "--unlock"), .error = ARGS_REPEATED, .info = "clock", .bad_arg = "--unlock");
    PARSE(ARGV("clock", "--lock", "low", "--lock", "low"), .error = ARGS_REPEATED, .info = "clock", .bad_arg = "--lock");
    PARSE(ARGV("clock", "--prepare"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "--prepare");
    PARSE(ARGV("clock", "--lock", "low", "--force"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "--force");
    PARSE(ARGV("clock", "--unlock", "--force", "--json"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "--force", .json = true);

    // clock --plan lock CLOCKS and --plan unlock
    PARSE(ARGV("clock", "--plan", "lock", "low"), CLOCK_LOCK, .plan = true, .clocks = CLOCKS_LOW);
    PARSE(ARGV("clock", "--plan", "lock", "none"), CLOCK_LOCK, .plan = true);
    PARSE(ARGV("clock", "--plan", "unlock"), CLOCK_UNLOCK, .plan = true);
    PARSE(ARGV("clock", "--plan"), .error = ARGS_BAD_PLAN, .info = "clock");
    PARSE(ARGV("clock", "--plan", "--unlock"), .error = ARGS_BAD_PLAN, .info = "clock", .bad_arg = "--unlock");
    PARSE(ARGV("clock", "--plan", "prepare"), .error = ARGS_BAD_PLAN, .info = "clock", .bad_arg = "prepare");
    PARSE(ARGV("clock", "--plan", "low"), .error = ARGS_BAD_PLAN, .info = "clock", .bad_arg = "low");
    PARSE(ARGV("clock", "--plan", "lock"), .error = ARGS_BAD_CLOCKS, .info = "clock");
    PARSE(ARGV("clock", "--plan", "lock", "p0"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "p0");
    PARSE(ARGV("clock", "--plan", "unlock", "none"), .error = ARGS_UNEXPECTED, .info = "clock", .bad_arg = "none");
    PARSE(ARGV("clock", "--plan", "unlock", "--unlock"), .error = ARGS_TWO_ACTIONS, .info = "clock", .bad_arg = "--unlock", .first_action = "--plan");
    PARSE(ARGV("clock", "--lock", "low", "--plan", "lock", "low"), .error = ARGS_TWO_ACTIONS, .info = "clock", .bad_arg = "--plan", .first_action = "--lock");

    // clock: options, anywhere after the command, each at most once
    PARSE(ARGV("clock", "--json", "--lock", "low"), CLOCK_LOCK, .clocks = CLOCKS_LOW, .json = true);
    PARSE(ARGV("clock", "--unlock", "--gpu", "0000:03:00.0", "--json"), CLOCK_UNLOCK, .json = true, .gpu = "0000:03:00.0");
    PARSE(ARGV("clock", "--gpu", "abcd:ef:1f.7", "--plan", "lock", "low"), CLOCK_LOCK, .plan = true, .clocks = CLOCKS_LOW, .gpu = "abcd:ef:1f.7");
    PARSE(ARGV("clock", "--unlock", "--gpu", "0000:03:00"), .error = ARGS_BAD_GPU, .info = "clock", .bad_arg = "0000:03:00");
    PARSE(ARGV("clock", "--unlock", "--json", "--json"), .error = ARGS_REPEATED, .info = "clock", .bad_arg = "--json", .json = true);
    PARSE(ARGV("clock", "--lock", "high", "--json"), .error = ARGS_BAD_CLOCKS, .info = "clock", .bad_arg = "high", .json = true);

    // link and clock take their own --lock: GEN for one, CLOCKS for the other; --unlock is
    // theirs alone
    PARSE(ARGV("link", "--lock", "low"), .error = ARGS_BAD_GEN, .info = "link", .bad_arg = "low");
    PARSE(ARGV("system", "--plan", "unlock"), .error = ARGS_BAD_PLAN, .info = "system", .bad_arg = "unlock");
    PARSE(ARGV("system", "--unlock"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "--unlock");
    PARSE(ARGV("status", "--unlock"), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--unlock");

    // status
    PARSE(ARGV("status"), .command = COMMAND_STATUS, .info = "status");
    PARSE(ARGV("status", "--json"), .command = COMMAND_STATUS, .info = "status", .json = true);
    PARSE(ARGV("status", "--gpu", "0000:03:00.0", "--json"), .command = COMMAND_STATUS, .info = "status", .json = true, .gpu = "0000:03:00.0");
    PARSE(ARGV("status", "--force"), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--force");
    PARSE(ARGV("status", "--force", "--json"), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--force", .json = true);
    PARSE(ARGV("status", "--plan", "lock", "4"), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--plan");
    PARSE(ARGV("status", "--lock", "4"), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "--lock");
    PARSE(ARGV("status", "4"), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = "4");
    PARSE(ARGV("status", "--gpu"), .error = ARGS_BAD_GPU, .info = "status");

    // system: exactly one action
    PARSE(ARGV("system", "--prepare"), PREPARE);
    PARSE(ARGV("system", "--restore"), RESTORE);
    PARSE(ARGV("system", "--plan", "prepare"), PREPARE, .plan = true);
    PARSE(ARGV("system", "--plan", "restore"), RESTORE, .plan = true);
    PARSE(ARGV("system", "--json", "--plan", "restore"), RESTORE, .plan = true, .json = true);
    PARSE(ARGV("system", "--restore", "--json"), RESTORE, .json = true);
    PARSE(ARGV("system", "--prepare", "--json"), PREPARE, .json = true);
    PARSE(ARGV("system"), .error = ARGS_NO_ACTION, .info = "system");
    PARSE(ARGV("system", "--json"), .error = ARGS_NO_ACTION, .info = "system", .json = true);
    PARSE(ARGV("system", "--prepare", "--restore"), .error = ARGS_TWO_ACTIONS, .info = "system", .bad_arg = "--restore", .first_action = "--prepare");
    PARSE(ARGV("system", "--restore", "--plan", "prepare"), .error = ARGS_TWO_ACTIONS, .info = "system", .bad_arg = "--plan", .first_action = "--restore");
    PARSE(ARGV("system", "--plan", "restore", "--prepare", "--json"), .error = ARGS_TWO_ACTIONS, .info = "system", .bad_arg = "--prepare", .first_action = "--plan", .json = true);
    PARSE(ARGV("system", "--prepare", "--prepare"), .error = ARGS_REPEATED, .info = "system", .bad_arg = "--prepare");
    PARSE(ARGV("system", "--plan", "prepare", "--plan", "restore"), .error = ARGS_REPEATED, .info = "system", .bad_arg = "--plan");
    PARSE(ARGV("system", "--plan"), .error = ARGS_BAD_PLAN, .info = "system");
    PARSE(ARGV("system", "--plan", "lock"), .error = ARGS_BAD_PLAN, .info = "system", .bad_arg = "lock");
    PARSE(ARGV("system", "--plan", "--prepare"), .error = ARGS_BAD_PLAN, .info = "system", .bad_arg = "--prepare");
    PARSE(ARGV("system", "--plan", "undo"), .error = ARGS_BAD_PLAN, .info = "system", .bad_arg = "undo");
    PARSE(ARGV("system", "--plan", "prepare", "4"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "4");

    // system: no other options
    PARSE(ARGV("system", "--lock", "4"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "--lock");
    PARSE(ARGV("system", "--prepare", "--gpu", "0000:03:00.0"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "--gpu");
    PARSE(ARGV("system", "--prepare", "--force"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "--force");
    PARSE(ARGV("system", "--prepare", "--json", "--force"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "--force", .json = true);
    PARSE(ARGV("system", "--prepare", "now"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "now");
    PARSE(ARGV("system", "prepare"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "prepare");
    PARSE(ARGV("system", "--dry-run", "--prepare"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "--dry-run");
    PARSE(ARGV("system", "--undo"), .error = ARGS_UNEXPECTED, .info = "system", .bad_arg = "--undo");

    // CLOCKS as the records keep it, and back
    CHECK(strcmp(args_clocks_name(CLOCKS_NONE), "none") == 0);
    CHECK(strcmp(args_clocks_name(CLOCKS_LOW), "low") == 0);
    for (int i = CLOCKS_NONE; i <= CLOCKS_LOW; i++) {
        enum clocks parsed = CLOCKS_NONE;
        CHECK(args_parse_clocks(args_clocks_name((enum clocks)i), &parsed) && (int)parsed == i);
    }

    // argc 0: no argv[0] at all
    {
        char *argv[] = { nullptr };
        struct args got;
        CHECK(args_parse(0, argv, &got) == ARGS_OK && got.command == COMMAND_HELP && got.topic == nullptr);
    }

    // A very long argument
    memset(long_arg, 'a', sizeof long_arg - 1);
    PARSE(ARGV("status", long_arg), .error = ARGS_UNEXPECTED, .info = "status", .bad_arg = long_arg);

    // args_show
    SHOW("", "");
    SHOW("abc", "abc");
    SHOW(" ~", " ~");
    SHOW("\x1b[31mred", "?[31mred");
    SHOW("\x7f", "?");
    SHOW("\xc3\xa4", "??");
    SHOW("\t\n\r", "???");
    // 39 characters: all shown
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
    // 40: all shown
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
    // 41: cut after 40
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaab", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa...");
    // 40, the last a control code
    SHOW("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\x01", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa?");
    SHOW(long_arg, "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa...");

    return check_summary();
}
