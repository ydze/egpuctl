/**
 * @file args.c
 * @brief The command table, the action table, and the parser that checks a command line (S3).
 *
 * @details Implements args.h: the table of commands with the options they take and their texts,
 * the table of the actions each command takes, and a parser that walks the command line once and
 * stops at the first argument that doesn't fit. Keeping the grammar in tables is needed so that
 * each command's actions, options and texts are listed in one place, and the parser is the same
 * for every command. It runs at the start of every call of egpuctl.
 *
 * @see args.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "args.h"

#include <string.h>

#include "texts.h"

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/**
 * @brief Every command, with the options it takes and its texts.
 *
 * @details Fields left out are zero: a command without options, or without actions, which then
 * has no needs or plans text.
 */
static const struct command_info commands[] = {
    {
        .name = "link",
        .command = COMMAND_LINK,
        .options = OPTION_JSON | OPTION_GPU | OPTION_FORCE,
        .needs = TXT_ARGS_NEEDS_LINK,
        .plans = TXT_ARGS_PLANS_LINK,
        .help = TXT_HELP_LINK,
    },
    {
        .name = "clock",
        .command = COMMAND_CLOCK,
        .options = OPTION_JSON | OPTION_GPU,
        .needs = TXT_ARGS_NEEDS_CLOCK,
        .plans = TXT_ARGS_PLANS_CLOCK,
        .help = TXT_HELP_CLOCK,
    },
    {
        .name = "status",
        .command = COMMAND_STATUS,
        .options = OPTION_JSON | OPTION_GPU,
        .help = TXT_HELP_STATUS,
    },
    {
        .name = "system",
        .command = COMMAND_SYSTEM,
        .options = OPTION_JSON,
        .needs = TXT_ARGS_NEEDS_SYSTEM,
        .plans = TXT_ARGS_PLANS_SYSTEM,
        .help = TXT_HELP_SYSTEM,
    },
    {
        .name = "help",
        .command = COMMAND_HELP,
        .help = TXT_HELP_HELP,
    },
    {
        .name = "version",
        .command = COMMAND_VERSION,
        .options = OPTION_JSON,
        .help = TXT_HELP_VERSION,
    },
};

/** @brief Every option, by the name it is typed with. */
static const struct option_info {
    /** Its name, as typed. */
    const char *name;
    /** Its bit. */
    enum option option;
} options[] = {
    {
        .name = "--json",
        .option = OPTION_JSON,
    },
    {
        .name = "--gpu",
        .option = OPTION_GPU,
    },
    {
        .name = "--force",
        .option = OPTION_FORCE,
    },
};

/** @brief What an action takes as the argument after it. */
enum action_argument {
    /** Nothing. */
    TAKES_NOTHING,
    /** GEN, for link's --lock. */
    TAKES_GEN,
    /** CLOCKS, for clock's --lock. */
    TAKES_CLOCKS,
};

/**
 * @brief Every action, with the command that takes it.
 *
 * @details Each row gives the option that asks for the action, the word that names it after
 * --plan, and what follows it. A command's actions are its rows here.
 */
static const struct action_info {
    /** The command that takes it. */
    enum command command;
    /** The option that asks for it, such as "--lock". */
    const char *option;
    /** The word that names it after --plan, such as "lock". */
    const char *word;
    /** What it asks for. */
    enum action action;
    /** What follows the option, or the word after --plan. */
    enum action_argument argument;
} actions[] = {
    {
        .command = COMMAND_LINK,
        .option = "--lock",
        .word = "lock",
        .action = ACTION_LOCK,
        .argument = TAKES_GEN,
    },
    {
        .command = COMMAND_LINK,
        .option = "--unlock",
        .word = "unlock",
        .action = ACTION_UNLOCK,
        .argument = TAKES_NOTHING,
    },
    {
        .command = COMMAND_CLOCK,
        .option = "--lock",
        .word = "lock",
        .action = ACTION_LOCK,
        .argument = TAKES_CLOCKS,
    },
    {
        .command = COMMAND_CLOCK,
        .option = "--unlock",
        .word = "unlock",
        .action = ACTION_UNLOCK,
        .argument = TAKES_NOTHING,
    },
    {
        .command = COMMAND_SYSTEM,
        .option = "--prepare",
        .word = "prepare",
        .action = ACTION_PREPARE,
        .argument = TAKES_NOTHING,
    },
    {
        .command = COMMAND_SYSTEM,
        .option = "--restore",
        .word = "restore",
        .action = ACTION_RESTORE,
        .argument = TAKES_NOTHING,
    },
};

/** @brief The option that asks for a plan of an action, instead of the action. */
static constexpr char PLAN[] = "--plan";

/** @brief The names of the CLOCKS values, as the command line and the records spell them. */
static const char *const clocks_names[] = {
    [CLOCKS_NONE] = "none",
    [CLOCKS_LOW] = "low",
    [CLOCKS_P0] = "p0",
};

/**
 * @brief Tells whether @p arg asks for help: help, -h or --help.
 *
 * @details Compares @p arg with the three spellings of help. It is needed because help can be
 * asked for as the command, for the overview, or after a command, for that command's help. It is
 * used for the first argument and for each argument after it.
 *
 * @param[in] arg  An argument.
 *
 * @retval true   @p arg is help, -h or --help.
 * @retval false  Otherwise.
 */
static bool is_help(const char *arg)
{
    return strcmp(arg, "help") == 0 || strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0;
}

/**
 * @brief Finds the command table's row for @p name.
 *
 * @details Looks @p name up in the command table, with -h and --help as other names for help. It
 * is needed to turn the first argument into a command. It is used once in every call, on the
 * first argument.
 *
 * @param[in] name  The first argument.
 *
 * @return The command's row, or nullptr if @p name is no command.
 */
[[nodiscard]] static const struct command_info *find_command(const char *name)
{
    if (is_help(name)) {
        name = "help";
    }
    for (size_t i = 0; i < ARRAY_SIZE(commands); i++) {
        if (strcmp(name, commands[i].name) == 0) {
            return &commands[i];
        }
    }
    return nullptr;
}

/**
 * @brief Finds the option table's row for @p name.
 *
 * @details Looks @p name up among the options of every command; whether this command takes it is
 * checked separately. It is needed to tell an option from an argument the command doesn't take.
 * It is used for each argument that is neither one of the command's actions nor --plan.
 *
 * @param[in] name  An argument.
 *
 * @return The option's row, or nullptr if @p name is no option.
 */
[[nodiscard]] static const struct option_info *find_option(const char *name)
{
    for (size_t i = 0; i < ARRAY_SIZE(options); i++) {
        if (strcmp(name, options[i].name) == 0) {
            return &options[i];
        }
    }
    return nullptr;
}

/**
 * @brief Finds the action of @p info's command that @p arg names.
 *
 * @details Looks among the command's own rows of the action table for @p arg: as the action's
 * option, such as --lock, or, after --plan, as its word, such as lock. It is needed because two
 * commands can share an option that means something else for each, as link's and clock's --lock
 * do. It is used for each argument, and for the one after --plan.
 *
 * @param[in] info  The command's row.
 * @param[in] arg   An argument.
 * @param[in] word  Whether to match the action's word, as after --plan, instead of its option.
 *
 * @return The action's row, or nullptr if @p arg names none of the command's actions.
 */
[[nodiscard]] static const struct action_info *find_action(const struct command_info *info, const char *arg, bool word)
{
    for (size_t i = 0; i < ARRAY_SIZE(actions); i++) {
        if (actions[i].command == info->command && strcmp(arg, word ? actions[i].word : actions[i].option) == 0) {
            return &actions[i];
        }
    }
    return nullptr;
}

/**
 * @brief Tells whether @p info's command has actions, and so needs one of them.
 *
 * @details Looks for the command in the action table. It is needed because link, clock and system
 * each need exactly one action, while for the other commands --plan is an argument they don't
 * take. It is used for each argument, to know whether --plan can be one, and once all are taken,
 * to check that an action was given.
 *
 * @param[in] info  The command's row.
 *
 * @retval true   It has actions: link, clock or system.
 * @retval false  It has none.
 */
[[nodiscard]] static bool has_actions(const struct command_info *info)
{
    for (size_t i = 0; i < ARRAY_SIZE(actions); i++) {
        if (actions[i].command == info->command) {
            return true;
        }
    }
    return false;
}

/**
 * @brief Parses GEN: one digit from 1 to 4.
 *
 * @details Accepts exactly `^[1-4]$`, the PCIe generations link --lock can lock the link at. It is
 * needed so that link --lock gets only a speed it can write into Link Control 2. It is used for
 * the argument after link's --lock, or after --plan lock.
 *
 * @param[in]  arg  The argument.
 * @param[out] gen  Receives the generation; set only on success.
 *
 * @retval true   @p arg is 1, 2, 3 or 4.
 * @retval false  Otherwise.
 */
[[nodiscard]] static bool parse_gen(const char *arg, unsigned *gen)
{
    if (arg[0] < '1' || arg[0] > '4' || arg[1] != '\0') {
        return false;
    }
    *gen = (unsigned)(arg[0] - '0');
    return true;
}

/**
 * @brief Parses CLOCKS as clock --lock takes it: low or none.
 *
 * @details Accepts exactly `^(low|none)$`. run's p0, which pinned the GPU at high clocks, isn't
 * one: clock locks only the lowest clocks the driver lists, or puts the driver's defaults back. It
 * is needed so that clock --lock gets only what it knows how to do. It is used for the argument
 * after clock's --lock, or after --plan lock.
 *
 * @param[in]  arg     The argument.
 * @param[out] clocks  Receives CLOCKS_LOW or CLOCKS_NONE; set only on success.
 *
 * @retval true   @p arg is low or none.
 * @retval false  Otherwise.
 */
[[nodiscard]] static bool parse_clocks(const char *arg, enum clocks *clocks)
{
    if (strcmp(arg, clocks_names[CLOCKS_LOW]) == 0) {
        *clocks = CLOCKS_LOW;
        return true;
    }
    if (strcmp(arg, clocks_names[CLOCKS_NONE]) == 0) {
        *clocks = CLOCKS_NONE;
        return true;
    }
    return false;
}

bool args_parse_clocks(const char *arg, enum clocks *clocks)
{
    for (size_t i = 0; i < ARRAY_SIZE(clocks_names); i++) {
        if (strcmp(arg, clocks_names[i]) == 0) {
            *clocks = (enum clocks)i;
            return true;
        }
    }
    return false;
}

const char *args_clocks_name(enum clocks clocks)
{
    return clocks_names[clocks];
}

/**
 * @brief Tells whether @p c is a lowercase hexadecimal digit.
 *
 * @details Accepts 0-9 and a-f, but not A-F. It is needed because sysfs names devices in
 * lowercase, so an address in uppercase names no device. It is used for each hexadecimal position
 * of a PCI address that is checked.
 *
 * @param[in] c  A character.
 *
 * @retval true   @p c is 0-9 or a-f.
 * @retval false  Otherwise.
 */
static bool is_lower_hex(char c)
{
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
}

bool args_is_pci_address(const char *text)
{
    // h: a lowercase hexadecimal digit, f: a function number, 0-7.
    static const char shape[] = "hhhh:hh:hh.f";
    for (size_t i = 0; i < sizeof shape - 1; i++) {
        const bool ok = shape[i] == 'h' ? is_lower_hex(text[i]) : shape[i] == 'f' ? (text[i] >= '0' && text[i] <= '7') : text[i] == shape[i];
        // A shorter text fails here too, where it ends: its NUL fits no position.
        if (!ok) {
            return false;
        }
    }
    return text[sizeof shape - 1] == '\0';
}

/**
 * @brief Takes an action, or --plan and the action after it, and then the action's argument.
 *
 * @details Starts at the argument at @p i: @p action is the action it named, or nullptr for
 * --plan, after which the next argument must name one of the command's actions by its word. Then
 * it takes GEN or CLOCKS if the action needs one; a missing GEN gets the same error as a wrong
 * one, which says what GEN must be, and so does CLOCKS. It is needed so that an action, its plan
 * and its argument are read the same way for every command. It is used for each argument that is
 * one of the command's actions or --plan.
 *
 * @param[in]     action  The action the argument named, or nullptr for --plan.
 * @param[in]     argc    Number of arguments.
 * @param[in]     argv    The arguments.
 * @param[in,out] i       Index of the argument; on return, of the last argument taken.
 * @param[in,out] args    Receives the action, --plan, GEN or CLOCKS, and the argument at fault.
 *
 * @retval ARGS_OK          The action, and its argument if it takes one, are in @p args.
 * @retval ARGS_BAD_PLAN    --plan isn't followed by one of the command's actions.
 * @retval ARGS_BAD_GEN     GEN is missing, or isn't 1 to 4.
 * @retval ARGS_BAD_CLOCKS  CLOCKS is missing, or isn't low or none.
 */
[[nodiscard]] static enum args_error parse_action(const struct action_info *action, int argc, char *const argv[], int *i, struct args *args)
{
    // --plan: the action to plan comes next.
    if (action == nullptr) {
        (*i)++;
        if (*i >= argc) {
            args->bad_arg = nullptr;
            return ARGS_BAD_PLAN;
        }
        args->bad_arg = argv[*i];
        action = find_action(args->info, argv[*i], true);
        if (action == nullptr) {
            return ARGS_BAD_PLAN;
        }
        args->plan = true;
    }
    args->action = action->action;
    if (action->argument == TAKES_NOTHING) {
        return ARGS_OK;
    }
    // A missing GEN gets the same message as a wrong one, which says what GEN must be; so does
    // CLOCKS.
    const enum args_error bad = action->argument == TAKES_GEN ? ARGS_BAD_GEN : ARGS_BAD_CLOCKS;
    (*i)++;
    if (*i >= argc) {
        args->bad_arg = nullptr;
        return bad;
    }
    args->bad_arg = argv[*i];
    const bool ok = action->argument == TAKES_GEN ? parse_gen(argv[*i], &args->gen) : parse_clocks(argv[*i], &args->clocks);
    return ok ? ARGS_OK : bad;
}

enum args_error args_parse(int argc, char *const argv[], struct args *args)
{
    *args = (struct args){
        .command = COMMAND_HELP,
    };

    // No command: the overview.
    if (argc < 2) {
        return ARGS_OK;
    }

    const struct command_info *info = find_command(argv[1]);
    if (info == nullptr) {
        args->bad_arg = argv[1];
        return ARGS_UNKNOWN_COMMAND;
    }
    args->info = info;
    args->command = info->command;

    // help, -h or --help after the command asks for its help; nothing else matters then.
    for (int i = 2; i < argc; i++) {
        if (is_help(argv[i])) {
            args->command = COMMAND_HELP;
            args->topic = info;
            return ARGS_OK;
        }
    }

    // With --json, even a wrong command line is reported as JSON.
    if ((info->options & OPTION_JSON) != 0) {
        for (int i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) {
                args->json = true;
            }
        }
    }

    // The options seen so far, and the action's option, as the table spells it.
    unsigned given = 0;
    const char *action_given = nullptr;
    for (int i = 2; i < argc; i++) {
        const char *arg = argv[i];
        // The argument at fault, if this one is wrong.
        args->bad_arg = arg;

        // One of the command's actions, or --plan for one of them
        const bool plan = has_actions(info) && strcmp(arg, PLAN) == 0;
        const struct action_info *action = plan ? nullptr : find_action(info, arg, false);
        if (plan || action != nullptr) {
            const char *option = plan ? PLAN : action->option;
            if (action_given != nullptr) {
                if (strcmp(option, action_given) == 0) {
                    return ARGS_REPEATED;
                }
                args->first_action = action_given;
                return ARGS_TWO_ACTIONS;
            }
            action_given = option;
            const enum args_error error = parse_action(action, argc, argv, &i, args);
            if (error != ARGS_OK) {
                return error;
            }
            continue;
        }

        const struct option_info *option = find_option(arg);
        if (option == nullptr || (info->options & option->option) == 0) {
            return ARGS_UNEXPECTED;
        }
        if ((given & option->option) != 0) {
            return ARGS_REPEATED;
        }
        given |= option->option;

        switch (option->option) {
        case OPTION_JSON:
            args->json = true;
            break;
        case OPTION_FORCE:
            args->force = true;
            break;
        case OPTION_GPU:
            if (i + 1 >= argc) {
                args->bad_arg = nullptr;
                return ARGS_BAD_GPU;
            }
            i++;
            args->bad_arg = argv[i];
            if (!args_is_pci_address(argv[i])) {
                return ARGS_BAD_GPU;
            }
            // Checked above: exactly this long.
            memcpy(args->gpu, argv[i], PCI_ADDRESS_SIZE);
            break;
        }
    }
    args->bad_arg = nullptr;

    if (has_actions(info) && action_given == nullptr) {
        return ARGS_NO_ACTION;
    }
    return ARGS_OK;
}

void args_show(char shown[static ARGS_SHOWN_SIZE], const char *arg)
{
    size_t n = 0;
    while (arg[n] != '\0' && n < ARGS_SHOWN_MAX) {
        const unsigned char c = (unsigned char)arg[n];
        shown[n] = (c >= 0x20 && c <= 0x7e) ? (char)c : '?';
        n++;
    }
    if (arg[n] != '\0') {
        memcpy(&shown[n], "...", sizeof "...");
    } else {
        shown[n] = '\0';
    }
}
