// args.h - the command table and the argument grammar (S3).
//
// args_parse() checks every argument before egpuctl does anything. The grammar:
//
//   egpuctl [help [COMMAND]]          -h and --help mean help
//   egpuctl version [--json]
//   egpuctl run GEN CLOCKS [--dry-run] [--json] [--gpu ADDRESS] [--force]
//   egpuctl status [--json] [--gpu ADDRESS]
//   egpuctl prepare [--dry-run] [--json]
//   egpuctl undo                      uninstall is another name for it
//   egpuctl install                   only says why it's gone
//
//   GEN       1, 2, 3 or 4
//   CLOCKS    low, p0 or none
//   ADDRESS   a full PCI address in lowercase, such as 0000:03:00.0 (v4's pattern)
//
// The command comes first. Its options follow in any order, mixed with its arguments, and
// each option at most once. -h or --help anywhere after a command shows that command's help
// instead, whatever else is there. Anything else is an error.

#ifndef EGPUCTL_ARGS_H
#define EGPUCTL_ARGS_H

#include <stddef.h>

enum command {
    COMMAND_HELP,
    COMMAND_VERSION,
    COMMAND_RUN,
    COMMAND_STATUS,
    COMMAND_PREPARE,
    COMMAND_UNDO,
    COMMAND_INSTALL,
};

enum clocks {
    CLOCKS_NONE,   // driver defaults
    CLOCKS_LOW,    // graphics clocks 210-1000 MHz, minimum power limit
    CLOCKS_P0,     // GPU pinned at high clocks
};

// What a command takes besides options
enum takes {
    TAKES_NOTHING,
    TAKES_GEN_CLOCKS,   // run
    TAKES_COMMAND,      // help: optionally, the command to explain
};

// The options as bits, so a command can list the ones it takes
enum option : unsigned {
    OPTION_DRY_RUN = 0x1,
    OPTION_JSON = 0x2,
    OPTION_GPU = 0x4,
    OPTION_FORCE = 0x8,
};

// One row of the command table
struct command_info {
    const char *name;       // as typed
    enum command command;
    enum takes takes;
    unsigned options;       // the OPTION_... bits it takes
    const char *help;       // its help text, TXT_HELP_...
};

// A full PCI address, such as 0000:03:00.0, with its terminating NUL
constexpr size_t PCI_ADDRESS_SIZE = sizeof "0000:03:00.0";

// CLOCKS as v4 checks it, ^(low|p0|none)$; the lock record keeps it the same way.
[[nodiscard]] bool args_parse_clocks(const char *arg, enum clocks *clocks);

// CLOCKS as typed: "low", "p0" or "none"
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
    unsigned gen;                       // run: 1-4
    enum clocks clocks;                 // run
    bool dry_run;
    bool json;                          // also set after an error, if the command takes
                                        // --json and it is there, so the error goes out
                                        // as JSON
    bool force;
    char gpu[PCI_ADDRESS_SIZE];         // the ADDRESS after --gpu, or ""
    const char *bad_arg;                // after an error: the argument at fault, or
                                        // nullptr if one is missing
};

enum args_error {
    ARGS_OK,
    ARGS_UNKNOWN_COMMAND,   // the first argument, or the one after help, isn't a command
    ARGS_BAD_GEN,           // GEN is missing or isn't 1-4
    ARGS_BAD_CLOCKS,        // CLOCKS is missing or isn't low, p0 or none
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
