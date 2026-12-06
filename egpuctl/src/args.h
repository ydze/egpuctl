/**
 * @file args.h
 * @brief The commands, actions and options egpuctl knows, and the parser of its command line (S3).
 *
 * @details Declares the command table's rows, the parsed command line, struct args, and
 * args_parse(), which checks every argument against the grammar before egpuctl does anything;
 * with them the checks of CLOCKS and of a PCI address, and args_show(), which makes any outside
 * text safe to show in a message. Checking the whole command line first is needed because
 * egpuctl runs as root: a command line that doesn't fit must stop it before it reads or changes
 * anything (S3). It is used at the start of every call, and later wherever a command looks at
 * what was asked for.
 *
 * @see args.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_ARGS_H
#define EGPUCTL_ARGS_H

#include <stddef.h>

/** @brief The commands egpuctl runs. */
enum command {
    /** help, -h, --help or no command at all: the overview, or a command's help. */
    COMMAND_HELP,
    /** version: the program's version and the interface's. */
    COMMAND_VERSION,
    /** status: the blocks, the link and the lock. */
    COMMAND_STATUS,
    /** link: lock or unlock the GPU's PCIe link. */
    COMMAND_LINK,
    /** clock: lock the GPU's clocks, or put them back at the driver's defaults. */
    COMMAND_CLOCK,
    /** system: put the blocks on the driver's automatic loading in place, or remove them. */
    COMMAND_SYSTEM,
};

/** @brief What link, clock and system are asked to do. */
enum action {
    /** For the commands without actions. */
    ACTION_NONE,
    /**
     * link --lock GEN: v4's run, with the clocks at the driver's defaults; clock --lock CLOCKS:
     * the clocks CLOCKS asks for.
     */
    ACTION_LOCK,
    /**
     * link --unlock: Link Control 2 back at the PCIe defaults; clock --unlock: the clocks back at
     * the driver's defaults.
     */
    ACTION_UNLOCK,
    /** system --prepare: v4's prepare. */
    ACTION_PREPARE,
    /** system --restore: v4's uninstall. */
    ACTION_RESTORE,
};

/** @brief The options, as bits, so that a command can list the ones it takes. */
enum option : unsigned {
    /** --json: JSON lines on stdout instead of messages for the terminal. */
    OPTION_JSON = 0x1,
    /** --gpu ADDRESS: the GPU at ADDRESS, instead of the one found on the bus. */
    OPTION_GPU = 0x2,
    /** --force: go on when the port above the GPU isn't a switch's downstream port. */
    OPTION_FORCE = 0x4,
};

/** @brief One row of the command table: a command, the options it takes, and its texts. */
struct command_info {
    /** Its name, as typed. */
    const char *name;
    /** Which command it is. */
    enum command command;
    /** The OPTION_ bits of the options it takes. */
    unsigned options;
    /** For a command with actions: what to give it, a TXT_ARGS_NEEDS_ text; else nullptr. */
    const char *needs;
    /** For a command with actions: what --plan takes, a TXT_ARGS_PLANS_ text; else nullptr. */
    const char *plans;
    /** Its help text, a TXT_HELP_ text. */
    const char *help;
};

/** @brief Size of a full PCI address, such as 0000:03:00.0, with its NUL. */
constexpr size_t PCI_ADDRESS_SIZE = sizeof "0000:03:00.0";

/**
 * @brief CLOCKS: what clock --lock takes, and what the lock record and the clock record keep.
 *
 * @details clock --lock takes low or none, and the clock record keeps that. The lock record keeps
 * v4's CLOCKS: link --lock leaves the clocks at the driver's defaults, "none", but a record that
 * v4 or an older egpuctl wrote with run 4 low or run 4 p0 says "low" or "p0".
 */
enum clocks {
    /** The driver's defaults. */
    CLOCKS_NONE,
    /**
     * clock's low: the lowest memory clock the driver lists, and the lowest graphics clock it
     * lists with it. In the lock record, v4's low: graphics clocks 210-1000 MHz, the power limit
     * at its minimum.
     */
    CLOCKS_LOW,
    /** v4's p0, in the lock record only: the GPU pinned at high clocks. */
    CLOCKS_P0,
};

/**
 * @brief Parses CLOCKS as v4 checked it: "low", "p0" or "none".
 *
 * @details Accepts exactly one of v4's three names, `^(low|p0|none)$`, and nothing else. It is
 * needed to read the CLOCKS member of a record, which v4 or an older egpuctl may have written
 * with any of the three; clock --lock itself takes only low and none, which args_parse() checks.
 * It is used whenever a lock record or a clock record is read.
 *
 * @param[in]  arg     NUL-terminated text to parse.
 * @param[out] clocks  Receives the value; set only on success.
 *
 * @retval true   @p arg is one of the three names.
 * @retval false  Otherwise.
 */
[[nodiscard]] bool args_parse_clocks(const char *arg, enum clocks *clocks);

/**
 * @brief Returns the name of a CLOCKS value, as v4 spelled it: "low", "p0" or "none".
 *
 * @details Gives the name args_parse_clocks() takes back. It is needed so that messages, JSON
 * lines and the records spell CLOCKS as v4 did. It is used whenever a CLOCKS value is shown,
 * written into a record, or compared with one read from a record.
 *
 * @param[in] clocks  A CLOCKS value.
 *
 * @return Its name, a string literal.
 */
[[nodiscard]] const char *args_clocks_name(enum clocks clocks);

/**
 * @brief Tells whether @p text is a full PCI address in lowercase, such as 0000:03:00.0.
 *
 * @details Checks @p text position by position against v4's BDF_RE,
 * `^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$`. It is needed because an address becomes part of
 * a path under /sys, so only text in the exact form of a device's folder name may get that far;
 * v4 used the same pattern to walk the PCI path in sysfs. It is used whenever an address comes
 * from outside the code: the ADDRESS after --gpu, a folder name in /sys/bus/pci/devices or in a
 * device's path, and the GPU named in a record.
 *
 * @param[in] text  NUL-terminated text to check.
 *
 * @retval true   @p text is such an address.
 * @retval false  Otherwise.
 */
[[nodiscard]] bool args_is_pci_address(const char *text);

/** @brief The command line, as args_parse() found it. */
struct args {
    /** What to do. */
    enum command command;
    /** The row of the command typed first; nullptr for none, or one that isn't a command. */
    const struct command_info *info;
    /** For help: the command to explain; nullptr for the overview. */
    const struct command_info *topic;
    /** For link, clock and system: the action asked for. */
    enum action action;
    /** --plan: show what the action would do, change nothing. */
    bool plan;
    /** For link --lock: the PCIe generation to lock the link at, 1 to 4. */
    unsigned gen;
    /** For clock --lock: CLOCKS_LOW or CLOCKS_NONE. */
    enum clocks clocks;
    /**
     * --json. Also set after an error, when the command takes --json and it is there, so that the
     * error goes out as JSON too.
     */
    bool json;
    /** --force. */
    bool force;
    /** The ADDRESS after --gpu, or "". */
    char gpu[PCI_ADDRESS_SIZE];
    /** After an error: the argument at fault, or nullptr where one is missing. */
    const char *bad_arg;
    /** After ARGS_TWO_ACTIONS: the action given before bad_arg, as the table spells it. */
    const char *first_action;
};

/** @brief What args_parse() found wrong with a command line, if anything. */
enum args_error {
    /** Nothing: the command line fits the grammar. */
    ARGS_OK,
    /** The first argument isn't a command. */
    ARGS_UNKNOWN_COMMAND,
    /** link, clock or system without an action. */
    ARGS_NO_ACTION,
    /** A second action, such as --plan after --lock. */
    ARGS_TWO_ACTIONS,
    /** --plan without one of the command's actions after it. */
    ARGS_BAD_PLAN,
    /** GEN is missing, or isn't 1 to 4. */
    ARGS_BAD_GEN,
    /** CLOCKS is missing, or isn't low or none. */
    ARGS_BAD_CLOCKS,
    /** No full PCI address after --gpu. */
    ARGS_BAD_GPU,
    /** An argument or an option the command doesn't take. */
    ARGS_UNEXPECTED,
    /** An option given twice. */
    ARGS_REPEATED,
};

/**
 * @brief Parses the whole command line into @p args, and checks it against the grammar.
 *
 * @details The command comes first. A command that has actions takes exactly one, and then its
 * options, in any order, each at most once: link's --lock takes GEN as the next argument, clock's
 * --lock CLOCKS, --plan the action to plan and then that action's own argument, and --gpu
 * ADDRESS. help, -h or --help anywhere after a command asks for that command's help instead,
 * whatever else is there; anything else that doesn't fit is an error. Parsing the whole line
 * first is needed so that egpuctl, which runs as root, does nothing at all with a command line
 * that doesn't fit (S3). It is used once in every call, before any command runs.
 *
 * @par Grammar
 * Every command line args_parse() accepts; anything else is an error.
 * @verbatim
 *   egpuctl [help]                       -h and --help mean help
 *   egpuctl COMMAND help                 that command's help; -h and --help do the same
 *   egpuctl version [--json]
 *   egpuctl status [--json] [--gpu ADDRESS]
 *   egpuctl link ACTION [--json] [--gpu ADDRESS] [--force]
 *       ACTION   --lock GEN, --unlock, --plan lock GEN or --plan unlock
 *   egpuctl clock ACTION [--json] [--gpu ADDRESS]
 *       ACTION   --lock CLOCKS, --unlock, --plan lock CLOCKS or --plan unlock
 *   egpuctl system ACTION [--json]
 *       ACTION   --prepare, --restore, --plan prepare or --plan restore
 *
 *   GEN       1, 2, 3 or 4
 *   CLOCKS    low or none
 *   ADDRESS   a full PCI address in lowercase, such as 0000:03:00.0 (v4's pattern)
 * @endverbatim
 *
 * @param[in]  argc  Number of arguments, the program's name included.
 * @param[in]  argv  The arguments.
 * @param[out] args  Receives the command line; after an error, what was found up to it.
 *
 * @retval ARGS_OK  The command line fits; @p args holds it.
 * @return Otherwise the first error found. After any error but ARGS_UNKNOWN_COMMAND,
 *         @p args->info is the command whose arguments are wrong.
 */
[[nodiscard]] enum args_error args_parse(int argc, char *const argv[], struct args *args);

/** @brief How many characters of a text args_show() shows before it cuts the text short. */
constexpr size_t ARGS_SHOWN_MAX = 40;

/** @brief Size of the buffer args_show() fills: ARGS_SHOWN_MAX characters, "..." and the NUL. */
constexpr size_t ARGS_SHOWN_SIZE = ARGS_SHOWN_MAX + sizeof "...";

/**
 * @brief Copies @p arg into @p shown in a form that is safe to show in a message.
 *
 * @details Copies printable ASCII as it is and any other byte as '?', and after ARGS_SHOWN_MAX
 * characters puts only "...". It is needed because text from outside egpuctl can hold control
 * codes that would act on the terminal, and a long one would swamp the message. It is used
 * whenever a message shows text egpuctl didn't write itself, such as a bad argument, the name of
 * a driver, or a value read from a file.
 *
 * @param[out] shown  Receives the text, NUL-terminated.
 * @param[in]  arg    NUL-terminated text to show.
 */
void args_show(char shown[static ARGS_SHOWN_SIZE], const char *arg);

#endif
