// args.h - the command table and the argument grammar (S3).
//
// args_parse() checks every argument before egpuctl does anything. The grammar (since step 18):
//
//   egpuctl [help]                       -h and --help mean help
//   egpuctl COMMAND help                 that command's help; -h and --help do the same
//   egpuctl version [--json]
//   egpuctl status [--json] [--gpu ADDRESS]
//   egpuctl link ACTION [--json] [--gpu ADDRESS] [--force]
//       ACTION   --lock GEN, or --plan lock GEN
//   egpuctl system ACTION [--json]
//       ACTION   --prepare, --restore, --plan prepare or --plan restore
//
//   GEN       1, 2, 3 or 4
//   ADDRESS   a full PCI address in lowercase, such as 0000:03:00.0 (v4's pattern)
//
// The command comes first. A command that has actions takes exactly one; then its options, in
// any order, each at most once. --lock takes GEN as the next argument; --plan takes the action
// to plan, and then that action's own argument; --gpu takes ADDRESS. help, -h or --help
// anywhere after a command shows that command's help instead, whatever else is there. Anything
// else is an error.

#ifndef EGPUCTL_ARGS_H
#define EGPUCTL_ARGS_H

#include <stddef.h>

enum command {
    COMMAND_HELP,
    COMMAND_VERSION,
    COMMAND_STATUS,
    COMMAND_LINK,
    COMMAND_SYSTEM,
};

// What link and system are asked to do
enum action {
    ACTION_NONE,      // the commands without actions
    ACTION_LOCK,      // link --lock GEN: v4's run, with clocks at the driver's defaults
    ACTION_PREPARE,   // system --prepare: v4's prepare
    ACTION_RESTORE,   // system --restore: v4's uninstall
};

// The options as bits, so a command can list the ones it takes
enum option : unsigned {
    OPTION_JSON = 0x1,
    OPTION_GPU = 0x2,
    OPTION_FORCE = 0x4,
};

// One row of the command table
struct command_info {
    const char *name;           // as typed
    enum command command;
    unsigned options;           // the OPTION_... bits it takes
    unsigned actions;           // the actions it takes, as bits 1u << ACTION_...; 0 for none
    const char *needs;          // for a command with actions: what to give it, TXT_ARGS_NEEDS_...
    const char *plans;          // the same: what --plan takes after it, TXT_ARGS_PLANS_...
    const char *help;           // its help text, TXT_HELP_...
};

// A full PCI address, such as 0000:03:00.0, with its terminating NUL
constexpr size_t PCI_ADDRESS_SIZE = sizeof "0000:03:00.0";

// The clocks a run left, as the lock record keeps them: v4's CLOCKS. link --lock leaves them at
// the driver's defaults, "none"; a record that an earlier egpuctl's run 4 low wrote in this boot
// says "low" (step 18).
enum clocks {
    CLOCKS_NONE,   // driver defaults
    CLOCKS_LOW,    // v4's low: graphics clocks 210-1000 MHz, minimum power limit
    CLOCKS_P0,     // v4's p0: GPU pinned at high clocks
};

// CLOCKS as v4 checked it, ^(low|p0|none)$; the lock record keeps it the same way.
[[nodiscard]] bool args_parse_clocks(const char *arg, enum clocks *clocks);

// CLOCKS as v4 took it: "low", "p0" or "none"
[[nodiscard]] const char *args_clocks_name(enum clocks clocks);

// Whether TEXT is a full PCI address, as v4's BDF_RE checks one:
//   ^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$
// v4 also used it to walk the PCI path in sysfs, and so does egpu.c.
[[nodiscard]] bool args_is_pci_address(const char *text);

// The command line, as args_parse() found it
struct args {
    enum command command;               // what to do
    const struct command_info *info;    // the command typed first, or nullptr
    const struct command_info *topic;   // for help: the command to explain, or nullptr
    enum action action;                 // for link and system
    bool plan;                          // --plan: show what the action would do, change nothing
    unsigned gen;                       // --lock: 1-4
    bool json;                          // also set after an error, if the command takes
                                        // --json and it is there, so the error goes out
                                        // as JSON
    bool force;
    char gpu[PCI_ADDRESS_SIZE];         // the ADDRESS after --gpu, or ""
    const char *bad_arg;                // after an error: the argument at fault, or
                                        // nullptr if one is missing
    const char *first_action;           // after ARGS_TWO_ACTIONS: the action given before
                                        // bad_arg, as the table spells it
};

enum args_error {
    ARGS_OK,
    ARGS_UNKNOWN_COMMAND,   // the first argument isn't a command
    ARGS_NO_ACTION,         // link or system without an action
    ARGS_TWO_ACTIONS,       // a second action, such as --plan after --lock
    ARGS_BAD_PLAN,          // --plan without one of the command's actions after it
    ARGS_BAD_GEN,           // GEN is missing or isn't 1-4
    ARGS_BAD_GPU,           // no full PCI address after --gpu
    ARGS_UNEXPECTED,        // an argument or option the command doesn't take
    ARGS_REPEATED,          // an option given twice
};

// Fills ARGS from the command line. After any error but ARGS_UNKNOWN_COMMAND, args->info is
// the command whose arguments are wrong.
[[nodiscard]] enum args_error args_parse(int argc, char *const argv[], struct args *args);

// How much of an argument args_show() shows
constexpr size_t ARGS_SHOWN_MAX = 40;
constexpr size_t ARGS_SHOWN_SIZE = ARGS_SHOWN_MAX + sizeof "...";

// Copies ARG into SHOWN for a message: printable ASCII as it is, any other byte as '?', and
// after ARGS_SHOWN_MAX characters only "...". So a bad argument can't put control codes on
// the terminal, and a message that shows one stays short.
void args_show(char shown[static ARGS_SHOWN_SIZE], const char *arg);

#endif
